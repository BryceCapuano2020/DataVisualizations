#!/usr/bin/env python3
"""Tests for agent/render_lint.py — the render-quality (legibility) lint.

Run from the repo root with either:

    python3 -m unittest discover -s agent
    python3 -m unittest agent.tests.test_render_lint

Covers the legibility tells the lint exists to catch BEFORE a browser verify:
  - point-label crowding: the 57-point connected scatter flagged; a small one is not;
  - too-many-series: a >8-category color legend flagged; <=8 is not;
  - annotation-out-of-range: a literal point/band coordinate outside the data flagged;
    an in-range annotation is not;
  - annotation-malformed / annotation-no-axis: an annotation that won't DRAW (unknown/
    missing type, missing required field, non-numeric coord on a quantitative axis,
    zero-width band, or a target axis the base spec lacks) flagged; a well-formed one is
    not, and a map/geoshape is exempt from the axis-presence warning;
  - a clean small chart raises NOTHING;
  - severities + --strict exit-code discipline via the CLI;
  - the four schema/examples do not false-alarm (no warn/fatal; advisories allowed).

Stdlib only (mirrors the scheduled-agent env — no pip), no network.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import render_lint  # noqa: E402

EXAMPLES_DIR = os.path.join(_REPO_ROOT, "schema", "examples")
EXAMPLE_FILES = [
    "example-story.json",
    "example-story-annotated.json",
    "map-comparison-story.json",
]


# ---------------------------------------------------------------------------
# Fixture builders.
# ---------------------------------------------------------------------------

def _ds(ds_id, columns, rows):
    return {
        "id": ds_id, "columns": columns, "rows": rows,
        "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }


def _bundle(datasets, visuals):
    return {
        "slug": "t", "title": "T", "dek": "d", "finding": "f",
        "expectation": "e", "topic_tags": ["t"], "status": "draft",
        "published_at": None, "datasets": datasets, "visuals": visuals,
        "articles": [],
    }


def _connected_scatter_visual(ds_id):
    """A connected scatter (line, both axes quantitative, ordered by a time field) —
    the frontend labels every point. This is the 57-point shape."""
    return {
        "id": "v1", "dataset_id": ds_id, "caption": "Trajectory of gdp vs co2 over time.",
        "vega_lite": {
            "mark": "line",
            "encoding": {
                "x": {"field": "gdp", "type": "quantitative"},
                "y": {"field": "co2", "type": "quantitative"},
                "order": {"field": "year"},
            },
        },
    }


def _checks(findings):
    return {f.check for f in findings}


def _by_check(findings, check):
    return [f for f in findings if f.check == check]


def _scatter_visual(ds_id, x="x", y="y", x_scale=None, mark="circle"):
    enc = {"x": {"field": x, "type": "quantitative"},
           "y": {"field": y, "type": "quantitative"}}
    if x_scale is not None:
        enc["x"]["scale"] = {"type": x_scale}
    return {"id": "v1", "dataset_id": ds_id, "caption": "c",
            "vega_lite": {"mark": mark, "encoding": enc}}


class TestSkewedLinearAxis(unittest.TestCase):
    # A right-skewed positive column on a linear x: max/median >> 20 -> suggest a log scale.
    _SKEWED = [1, 1, 2, 2, 3, 4, 5, 10, 50, 500]   # max 500 / median 3 = ~167x
    _NORMAL = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]  # max/median ~1.4x

    def _bundle_with(self, xcol, **vis_kw):
        ds = _ds("d", [{"name": "x", "type": "number"}, {"name": "y", "type": "number"}],
                 [{"x": v, "y": float(i)} for i, v in enumerate(xcol)])
        return _bundle([ds], [_scatter_visual("d", **vis_kw)])

    def test_skewed_column_suggests_log(self):
        findings = render_lint.run_render_checks(self._bundle_with(self._SKEWED))
        flagged = _by_check(findings, "axis-skew-suggest-log")
        self.assertEqual(len(flagged), 1, msg=f"expected one skew advisory: {findings}")
        self.assertEqual(flagged[0].severity, "advisory")
        self.assertIn("log", flagged[0].message)

    def test_normal_column_is_silent(self):
        findings = render_lint.run_render_checks(self._bundle_with(self._NORMAL))
        self.assertNotIn("axis-skew-suggest-log", _checks(findings))

    def test_already_log_scaled_is_silent(self):
        findings = render_lint.run_render_checks(
            self._bundle_with(self._SKEWED, x_scale="log"))
        self.assertNotIn("axis-skew-suggest-log", _checks(findings))

    def test_non_positive_value_is_silent(self):
        # A log scale is undefined with a zero/negative value -> never suggest it.
        col = list(self._SKEWED)
        col[0] = 0
        self.assertNotIn("axis-skew-suggest-log",
                         _checks(render_lint.run_render_checks(self._bundle_with(col))))

    def test_bar_mark_is_excluded(self):
        # A bar encodes magnitude from a zero baseline — a log axis is bad practice there.
        findings = render_lint.run_render_checks(
            self._bundle_with(self._SKEWED, mark="bar"))
        self.assertNotIn("axis-skew-suggest-log", _checks(findings))

    def test_advisory_never_fatal_under_strict(self):
        findings = render_lint.run_render_checks(self._bundle_with(self._SKEWED))
        self.assertEqual([f for f in findings if f.is_fatal(strict=True)
                          and f.check == "axis-skew-suggest-log"], [])


# ---------------------------------------------------------------------------
# Check 1: point-label crowding (the 57-point case).
# ---------------------------------------------------------------------------

class TestPointLabelCrowding(unittest.TestCase):

    def test_57_point_connected_scatter_flagged(self):
        rows = [{"year": 1965 + i, "gdp": 1000 + i, "co2": 5 + i * 0.1} for i in range(57)]
        ds = _ds("traj", [
            {"name": "year", "type": "number"},
            {"name": "gdp", "type": "number"},
            {"name": "co2", "type": "number"},
        ], rows)
        b = _bundle([ds], [_connected_scatter_visual("traj")])
        findings = render_lint.run_render_checks(b)
        self.assertIn("point-label-crowding", _checks(findings))
        f = _by_check(findings, "point-label-crowding")[0]
        self.assertEqual(f.severity, "warn")
        self.assertIn("57", f.message)

    def test_small_connected_scatter_not_flagged(self):
        rows = [{"year": 2010 + i, "gdp": 1000 + i, "co2": 5 + i} for i in range(8)]
        ds = _ds("traj", [
            {"name": "year", "type": "number"},
            {"name": "gdp", "type": "number"},
            {"name": "co2", "type": "number"},
        ], rows)
        b = _bundle([ds], [_connected_scatter_visual("traj")])
        findings = render_lint.run_render_checks(b)
        self.assertNotIn("point-label-crowding", _checks(findings))

    def test_explicit_text_layer_over_many_points_flagged(self):
        rows = [{"x": i, "y": i, "lbl": f"p{i}"} for i in range(40)]
        ds = _ds("pts", [
            {"name": "x", "type": "number"}, {"name": "y", "type": "number"},
            {"name": "lbl", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "pts", "caption": "Forty labelled points.",
            "vega_lite": {
                "layer": [
                    {"mark": "point",
                     "encoding": {"x": {"field": "x", "type": "quantitative"},
                                  "y": {"field": "y", "type": "quantitative"}}},
                    {"mark": "text",
                     "encoding": {"x": {"field": "x"}, "y": {"field": "y"},
                                  "text": {"field": "lbl"}}},
                ]
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("point-label-crowding", _checks(findings))

    def test_plain_time_line_not_flagged(self):
        """An ordinary time-series line (x is temporal/ordinal, no quant-quant) is NOT a
        connected scatter and gets no per-point labels — so no crowding finding."""
        rows = [{"year": str(1965 + i), "v": i} for i in range(57)]
        ds = _ds("series", [
            {"name": "year", "type": "date"}, {"name": "v", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "series", "caption": "A long time series.",
            "vega_lite": {"mark": "line",
                          "encoding": {"x": {"field": "year", "type": "temporal"},
                                       "y": {"field": "v", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("point-label-crowding", _checks(findings))


# ---------------------------------------------------------------------------
# Check 2: too many color/category series.
# ---------------------------------------------------------------------------

class TestTooManySeries(unittest.TestCase):

    def test_more_than_8_series_flagged(self):
        # 12 distinct countries on the color channel.
        rows = []
        for c in range(12):
            for yr in range(3):
                rows.append({"year": 2000 + yr, "v": c + yr, "country": f"C{c}"})
        ds = _ds("multi", [
            {"name": "year", "type": "number"}, {"name": "v", "type": "number"},
            {"name": "country", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "multi", "caption": "Twelve country lines.",
            "vega_lite": {"mark": "line",
                          "encoding": {"x": {"field": "year", "type": "quantitative"},
                                       "y": {"field": "v", "type": "quantitative"},
                                       "color": {"field": "country", "type": "nominal"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("too-many-series", _checks(findings))
        self.assertEqual(_by_check(findings, "too-many-series")[0].severity, "warn")

    def test_8_series_not_flagged(self):
        rows = []
        for c in range(8):
            for yr in range(3):
                rows.append({"year": 2000 + yr, "v": c + yr, "country": f"C{c}"})
        ds = _ds("multi", [
            {"name": "year", "type": "number"}, {"name": "v", "type": "number"},
            {"name": "country", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "multi", "caption": "Eight country lines.",
            "vega_lite": {"mark": "line",
                          "encoding": {"x": {"field": "year", "type": "quantitative"},
                                       "y": {"field": "v", "type": "quantitative"},
                                       "color": {"field": "country", "type": "nominal"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))

    def test_quantitative_color_not_flagged(self):
        """A quantitative color is a continuous scale (no legend list) — never flagged
        even with many distinct values."""
        rows = [{"x": i, "y": i, "heat": float(i)} for i in range(50)]
        ds = _ds("heat", [
            {"name": "x", "type": "number"}, {"name": "y", "type": "number"},
            {"name": "heat", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "heat", "caption": "A heatmap.",
            "vega_lite": {"mark": "rect",
                          "encoding": {"x": {"field": "x", "type": "ordinal"},
                                       "y": {"field": "y", "type": "ordinal"},
                                       "color": {"field": "heat", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))


# ---------------------------------------------------------------------------
# Check 3: annotation out of range.
# ---------------------------------------------------------------------------

class TestAnnotationRange(unittest.TestCase):

    def _line_ds_and_visual(self, annotations):
        rows = [{"year": 2000 + i, "v": 10 + i} for i in range(10)]  # year 2000..2009, v 10..19
        ds = _ds("series", [
            {"name": "year", "type": "number"}, {"name": "v", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "series", "caption": "A short series.",
            "annotations": annotations,
            "vega_lite": {"mark": "line",
                          "encoding": {"x": {"field": "year", "type": "quantitative"},
                                       "y": {"field": "v", "type": "quantitative"}}},
        }
        return ds, vis

    def test_point_annotation_outside_x_range_flagged(self):
        # year 1950 is before the series starts (2000) -> orphan marker / axis stretch.
        ds, vis = self._line_ds_and_visual([
            {"type": "point", "x": 1950, "y": 15, "text": "way too early"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))
        self.assertEqual(_by_check(findings, "annotation-out-of-range")[0].severity, "warn")

    def test_point_annotation_outside_y_range_flagged(self):
        ds, vis = self._line_ds_and_visual([
            {"type": "point", "x": 2005, "y": 999, "text": "off the top"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))

    def test_in_range_point_annotation_not_flagged(self):
        ds, vis = self._line_ds_and_visual([
            {"type": "point", "x": 2005, "y": 15, "text": "right in the middle"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))

    def test_threshold_in_range_not_flagged(self):
        ds, vis = self._line_ds_and_visual([
            {"type": "y-threshold", "value": 18, "label": "target"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))

    def test_reference_threshold_modestly_below_data_not_flagged(self):
        # A target line just below the data (an unmet SDG goal) is a legitimate
        # reference line, not an orphan marker — the example-story-annotated case.
        ds, vis = self._line_ds_and_visual([
            {"type": "y-threshold", "value": 5, "label": "target (not yet reached)"},
        ])  # data v in [10,19]; 5 is < one span (9) below -> allowed
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))

    def test_reference_threshold_absurdly_far_flagged(self):
        ds, vis = self._line_ds_and_visual([
            {"type": "y-threshold", "value": -500, "label": "stranded line"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))

    def test_band_far_outside_flagged(self):
        # data x in [2000,2009]; a band running to 2200 stretches the axis badly.
        ds, vis = self._line_ds_and_visual([
            {"type": "x-band", "start": 2005, "end": 2200, "label": "future"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))

    def test_band_slight_overhang_not_flagged(self):
        # A band that overhangs the data by less than one data-span is fine (shading an era).
        ds, vis = self._line_ds_and_visual([
            {"type": "x-band", "start": 2000, "end": 2012, "label": "era"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))

    def test_point_label_just_past_bound_within_tolerance_not_flagged(self):
        # A peak label display-rounded just past the max (e.g. 1.69 vs an actual max of
        # 1.6881) sits ON the data — the real oil 1973-peak annotation case. data v max=19,
        # span=9 -> tolerance 0.09; 19.05 is within it.
        ds, vis = self._line_ds_and_visual([
            {"type": "point", "x": 2005, "y": 19.05, "text": "1973 peak"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))

    def test_point_meaningfully_past_bound_still_flagged(self):
        # Past the tolerance it is a genuine orphan marker again (22 >> 19 + 0.09).
        ds, vis = self._line_ds_and_visual([
            {"type": "point", "x": 2005, "y": 22, "text": "stranded"},
        ])
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))

    def test_ordinal_annotation_off_axis_flagged(self):
        rows = [{"cat": c, "v": i} for i, c in enumerate(["A", "B", "C"])]
        ds = _ds("bars", [
            {"name": "cat", "type": "string"}, {"name": "v", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "bars", "caption": "Three bars.",
            "annotations": [{"type": "point", "x": "Z", "y": 1, "text": "no such cat"}],
            "vega_lite": {"mark": "bar",
                          "encoding": {"x": {"field": "cat", "type": "nominal"},
                                       "y": {"field": "v", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))


# ---------------------------------------------------------------------------
# Clean chart: nothing fires.
# ---------------------------------------------------------------------------

class TestCleanChart(unittest.TestCase):

    def test_clean_small_chart_raises_nothing(self):
        rows = [{"gdp": 1000 * i, "life": 60 + i, "region": "EU" if i % 2 else "AS"}
                for i in range(10)]
        ds = _ds("scatter", [
            {"name": "gdp", "type": "number"}, {"name": "life", "type": "number"},
            {"name": "region", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "scatter",
            "title": "Wealthier countries live longer",
            "caption": "Life expectancy against GDP per capita across ten countries.",
            "annotations": [{"type": "point", "x": 5000, "y": 65, "text": "midpoint"}],
            "vega_lite": {"mark": "point",
                          "encoding": {
                              "x": {"field": "gdp", "type": "quantitative",
                                    "title": "GDP per capita (int-$)"},
                              "y": {"field": "life", "type": "quantitative",
                                    "title": "Life expectancy (years)"},
                              "color": {"field": "region", "type": "nominal"},
                          }},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertEqual(findings, [])


# ---------------------------------------------------------------------------
# axis-raw-field-title: bar chart with raw-field-name titles should be flagged.
# ---------------------------------------------------------------------------

# Sentinel so we can distinguish "pass None as title" from "don't set title at all".
_MISSING = object()


class TestAxisRawFieldTitle(unittest.TestCase):
    """The advisory fires when x or y axis title is absent or equals the raw field name."""

    def _bar_bundle(self, x_title, y_title):
        rows = [{"country": c, "total": v}
                for c, v in [("India", 127010), ("China", 105560), ("Philippines", 42590)]]
        ds = _ds("totals", [
            {"name": "country", "type": "string"}, {"name": "total", "type": "number"},
        ], rows)
        enc_x = {"field": "country", "type": "nominal", "sort": "-y"}
        enc_y = {"field": "total", "type": "quantitative"}
        if x_title is not _MISSING:
            enc_x["title"] = x_title
        if y_title is not _MISSING:
            enc_y["title"] = y_title
        vis = {
            "id": "v-bar", "dataset_id": "totals",
            "caption": "Green cards by country of birth.",
            "vega_lite": {
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "mark": {"type": "bar"},
                "encoding": {"x": enc_x, "y": enc_y},
            },
        }
        return _bundle([ds], [vis])

    def test_raw_field_name_as_title_fires_advisory(self):
        """title='country' on x and title='total' on y → both should produce advisories."""
        findings = render_lint.run_render_checks(self._bar_bundle("country", "total"))
        checks = [f.check for f in findings]
        self.assertIn("axis-raw-field-title", checks,
                      f"expected axis-raw-field-title advisory; got {checks!r}")
        # Should be advisory severity, never warn/fatal.
        for f in findings:
            if f.check == "axis-raw-field-title":
                self.assertEqual(f.severity, "advisory")

    def test_missing_title_fires_advisory(self):
        """No title at all on either axis → advisories for both."""
        findings = render_lint.run_render_checks(self._bar_bundle(_MISSING, _MISSING))
        checks = [f.check for f in findings]
        self.assertIn("axis-raw-field-title", checks,
                      f"expected axis-raw-field-title when title absent; got {checks!r}")

    def test_human_readable_title_does_not_fire(self):
        """Explicit human-readable titles → no axis-raw-field-title advisory."""
        findings = render_lint.run_render_checks(
            self._bar_bundle("Country of birth", "Green cards issued"))
        raw_findings = [f for f in findings if f.check == "axis-raw-field-title"]
        self.assertEqual(raw_findings, [],
                         f"unexpected advisory with explicit titles: {raw_findings!r}")

    def test_humanized_capitalized_title_does_not_fire(self):
        """A title like 'Country' (capitalized) is acceptable — builder default output."""
        findings = render_lint.run_render_checks(
            self._bar_bundle("Country", "Total"))
        raw_findings = [f for f in findings if f.check == "axis-raw-field-title"]
        self.assertEqual(raw_findings, [],
                         f"unexpected advisory for capitalized title: {raw_findings!r}")


# ---------------------------------------------------------------------------
# Examples must not false-alarm.
# ---------------------------------------------------------------------------

class TestExamplesNoFalseAlarm(unittest.TestCase):

    def test_examples_have_no_warn_or_fatal(self):
        for fn in EXAMPLE_FILES:
            with open(os.path.join(EXAMPLES_DIR, fn), "r", encoding="utf-8") as f:
                bundle = json.load(f)
            findings = render_lint.run_render_checks(bundle)
            non_advisory = [f for f in findings if f.severity != "advisory"]
            self.assertEqual(
                non_advisory, [],
                f"{fn} unexpectedly raised non-advisory render findings: "
                f"{[repr(f) for f in non_advisory]}",
            )

    def test_examples_pass_strict_cli(self):
        for fn in EXAMPLE_FILES:
            path = os.path.join(EXAMPLES_DIR, fn)
            proc = subprocess.run(
                [sys.executable, os.path.join(_CORE_DIR, "render_lint.py"),
                 "--strict", path],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0,
                             f"{fn} failed render_lint --strict:\n{proc.stdout}\n{proc.stderr}")


# ---------------------------------------------------------------------------
# CLI / severity discipline.
# ---------------------------------------------------------------------------

class TestCLI(unittest.TestCase):

    def _run(self, bundle, *flags):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(bundle, tf)
            path = tf.name
        try:
            return subprocess.run(
                [sys.executable, os.path.join(_CORE_DIR, "render_lint.py"), *flags, path],
                capture_output=True, text=True,
            )
        finally:
            os.unlink(path)

    def test_warning_does_not_fail_without_strict(self):
        rows = [{"year": 1965 + i, "gdp": 1000 + i, "co2": 5 + i * 0.1} for i in range(57)]
        ds = _ds("traj", [
            {"name": "year", "type": "number"}, {"name": "gdp", "type": "number"},
            {"name": "co2", "type": "number"},
        ], rows)
        b = _bundle([ds], [_connected_scatter_visual("traj")])
        proc = self._run(b)
        self.assertEqual(proc.returncode, 0)  # warning, but no --strict -> exit 0
        self.assertIn("point-label-crowding", proc.stdout)

    def test_warning_fails_under_strict(self):
        rows = [{"year": 1965 + i, "gdp": 1000 + i, "co2": 5 + i * 0.1} for i in range(57)]
        ds = _ds("traj", [
            {"name": "year", "type": "number"}, {"name": "gdp", "type": "number"},
            {"name": "co2", "type": "number"},
        ], rows)
        b = _bundle([ds], [_connected_scatter_visual("traj")])
        proc = self._run(b, "--strict")
        self.assertEqual(proc.returncode, 1)  # --strict promotes the warning to fatal

    def test_json_output(self):
        rows = [{"year": 1965 + i, "gdp": 1000 + i, "co2": 5 + i * 0.1} for i in range(57)]
        ds = _ds("traj", [
            {"name": "year", "type": "number"}, {"name": "gdp", "type": "number"},
            {"name": "co2", "type": "number"},
        ], rows)
        b = _bundle([ds], [_connected_scatter_visual("traj")])
        proc = self._run(b, "--json")
        payload = json.loads(proc.stdout)
        self.assertTrue(any(f["check"] == "point-label-crowding" for f in payload["findings"]))


# ---------------------------------------------------------------------------
# Filter-transform simulation: count/range checks must reason about the rows that
# ACTUALLY render, not the raw dataset (the defiers-chart false-positive case).
# ---------------------------------------------------------------------------

class TestFilterTransformSimulation(unittest.TestCase):

    def _defiers_ds(self, n_entities=189):
        """A defiers-shaped dataset: many (189) entities, each with a residual_z; only 7
        are clear defiers (|z|>=2). Distinct entity names live on the color/detail/bar-x
        field — raw 189 >> 8 would cry wolf, but only 7 actually render."""
        rows = []
        for i in range(n_entities):
            # Make 7 entities defiers (|z| >= 2), the rest in [-1, 1].
            if i < 4:
                z = 2.0 + i * 0.1
            elif i < 7:
                z = -2.0 - i * 0.1
            else:
                z = (i % 3) - 1.0  # -1, 0, 1
            rows.append({"entity": f"E{i:03d}", "residual_z": z, "v": i})
        return _ds("defiers", [
            {"name": "entity", "type": "string"},
            {"name": "residual_z", "type": "number"},
            {"name": "v", "type": "number"},
        ], rows)

    def _defiers_visual(self, filter_expr, channel="color", mark="point"):
        enc = {
            "x": {"field": "v", "type": "quantitative"},
            "y": {"field": "residual_z", "type": "quantitative"},
            channel: {"field": "entity", "type": "nominal"},
        }
        return {
            "id": "v1", "dataset_id": "defiers", "caption": "Defiers above the model line.",
            "vega_lite": {
                "mark": mark,
                "transform": [{"filter": filter_expr}],
                "encoding": enc,
            },
        }

    def test_defiers_or_expression_no_too_many_series(self):
        # The regression: raw 189 entities, but the |z|>=2 filter leaves only 7 -> the
        # too-many-series / bar checks must count the FILTERED set, not cry wolf at 189.
        ds = self._defiers_ds()
        vis = self._defiers_visual("datum.residual_z >= 2 || datum.residual_z <= -2")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))
        self.assertNotIn("bar-too-many-categories", _checks(findings))

    def test_defiers_abs_expression_no_too_many_series(self):
        # Same shape via abs(datum.residual_z) >= 2 -> 7 survive -> no warning.
        ds = self._defiers_ds()
        vis = self._defiers_visual("abs(datum.residual_z) >= 2")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))

    def test_defiers_bar_categories_uses_filtered_rows(self):
        # A bar chart over the same shape but with >30 raw categories filtered to ~11:
        # no bar-too-many-categories advisory (the filtered count is small).
        ds = self._defiers_ds()
        vis = {
            "id": "v1", "dataset_id": "defiers", "caption": "Defiers bar chart.",
            "vega_lite": {
                "mark": "bar",
                "transform": [{"filter": "datum.residual_z >= 2 || datum.residual_z <= -2"}],
                "encoding": {
                    "x": {"field": "entity", "type": "nominal"},
                    "y": {"field": "residual_z", "type": "quantitative"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("bar-too-many-categories", _checks(findings))

    def test_field_predicate_oneof_reduces_set(self):
        rows = []
        for region in ["Europe", "Asia", "Africa", "Americas", "Oceania"]:
            for i in range(3):
                rows.append({"region": region, "country": f"{region}{i}", "v": i})
        ds = _ds("regions", [
            {"name": "region", "type": "string"},
            {"name": "country", "type": "string"},
            {"name": "v", "type": "number"},
        ], rows)
        # 15 distinct countries raw; filtering to Europe+Asia leaves 6 -> <= 8, no warning.
        vis = {
            "id": "v1", "dataset_id": "regions", "caption": "Countries by region.",
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": {"field": "region", "oneOf": ["Europe", "Asia"]}}],
                "encoding": {
                    "x": {"field": "v", "type": "quantitative"},
                    "y": {"field": "v", "type": "quantitative"},
                    "color": {"field": "country", "type": "nominal"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))

    def test_field_predicate_range_reduces_set(self):
        rows = [{"id": f"c{i}", "v": i} for i in range(50)]  # 50 distinct ids
        ds = _ds("ranged", [
            {"name": "id", "type": "string"}, {"name": "v", "type": "number"},
        ], rows)
        # range [0,5] keeps 6 ids -> <= 8, no warning. Without the filter, 50 would warn.
        vis = {
            "id": "v1", "dataset_id": "ranged", "caption": "Ranged.",
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": {"field": "v", "range": [0, 5]}}],
                "encoding": {
                    "x": {"field": "v", "type": "quantitative"},
                    "y": {"field": "v", "type": "quantitative"},
                    "color": {"field": "id", "type": "nominal"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("too-many-series", _checks(findings))

    def test_no_filter_still_warns(self):
        """Regression guard: a >8-category color field with NO filter STILL warns."""
        rows = []
        for c in range(12):
            rows.append({"v": c, "country": f"C{c}"})
        ds = _ds("multi", [
            {"name": "v", "type": "number"}, {"name": "country", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "multi", "caption": "Twelve unfiltered series.",
            "vega_lite": {
                "mark": "line",
                "encoding": {
                    "x": {"field": "v", "type": "quantitative"},
                    "y": {"field": "v", "type": "quantitative"},
                    "color": {"field": "country", "type": "nominal"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("too-many-series", _checks(findings))
        self.assertEqual(_by_check(findings, "too-many-series")[0].severity, "warn")

    def test_unsimulable_filter_no_false_positive(self):
        """A filter expression the simulator can't parse must NOT raise a too-many-series
        WARNING (no false positive — we can't prove crowding)."""
        rows = [{"v": c, "country": f"C{c}"} for c in range(40)]
        ds = _ds("multi", [
            {"name": "v", "type": "number"}, {"name": "country", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "multi",
            "title": "Countries behind an unknown filter",
            "caption": "Behind an unknown filter.",
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": "someUnknownFn(datum.country)"}],
                "encoding": {
                    "x": {"field": "v", "type": "quantitative"},
                    "y": {"field": "v", "type": "quantitative"},
                    "color": {"field": "country", "type": "nominal"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        warns = [f for f in _by_check(findings, "too-many-series") if f.severity == "warn"]
        self.assertEqual(warns, [], f"unsimulable filter produced a warning: {warns}")
        # No fatal either, even under --strict promotion semantics.
        self.assertFalse(any(f.is_fatal(strict=True) for f in findings))

    def test_unsimulable_filter_emits_advisory(self):
        rows = [{"v": c, "country": f"C{c}"} for c in range(40)]
        ds = _ds("multi", [
            {"name": "v", "type": "number"}, {"name": "country", "type": "string"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "multi", "caption": "Behind an unknown filter.",
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": "someUnknownFn(datum.country)"}],
                "encoding": {
                    "x": {"field": "v", "type": "quantitative"},
                    "y": {"field": "v", "type": "quantitative"},
                    "color": {"field": "country", "type": "nominal"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        advisories = [f for f in _by_check(findings, "too-many-series")
                      if f.severity == "advisory"]
        self.assertEqual(len(advisories), 1)


# ---------------------------------------------------------------------------
# Annotation range against the FILTERED (actually-plotted) data range.
# ---------------------------------------------------------------------------

class TestAnnotationRangeFiltered(unittest.TestCase):

    def test_annotation_in_filtered_range_not_flagged(self):
        # Raw y in [0, 100]; filter keeps y >= 50 -> plotted range [50, 100]. An annotation
        # at y=20 is INSIDE the full range but OUTSIDE the plotted range -> SHOULD flag.
        rows = [{"x": i, "y": i} for i in range(101)]
        ds = _ds("series", [
            {"name": "x", "type": "number"}, {"name": "y", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "series", "caption": "Filtered series.",
            "annotations": [{"type": "point", "x": 70, "y": 20, "text": "below the plotted floor"}],
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": "datum.y >= 50"}],
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": {"field": "y", "type": "quantitative"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("annotation-out-of-range", _checks(findings))

    def test_annotation_inside_plotted_range_passes(self):
        # Same filtered series; an annotation at y=75 sits inside the plotted [50,100] -> ok.
        rows = [{"x": i, "y": i} for i in range(101)]
        ds = _ds("series", [
            {"name": "x", "type": "number"}, {"name": "y", "type": "number"},
        ], rows)
        vis = {
            "id": "v1", "dataset_id": "series", "caption": "Filtered series.",
            "annotations": [{"type": "point", "x": 70, "y": 75, "text": "in the plotted band"}],
            "vega_lite": {
                "mark": "line",
                "transform": [{"filter": "datum.y >= 50"}],
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": {"field": "y", "type": "quantitative"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-out-of-range", _checks(findings))


# ---------------------------------------------------------------------------
# Filter-simulator unit tests (the safe evaluator directly).
# ---------------------------------------------------------------------------

class TestFilterSimulatorUnit(unittest.TestCase):

    def _filter(self, rows, expr):
        return render_lint._apply_filters(rows, {"transform": [{"filter": expr}]})

    def test_or_and_abs_expressions_equivalent(self):
        rows = [{"z": z} for z in (-3, -1.5, 0, 1.5, 3, -2, 2)]
        a = self._filter(rows, "datum.z >= 2 || datum.z <= -2")
        b = self._filter(rows, "abs(datum.z) >= 2")
        self.assertEqual([r["z"] for r in a], [-3, 3, -2, 2])
        self.assertEqual(a, b)

    def test_string_equality_and_oneof_object(self):
        rows = [{"region": r} for r in ("Europe", "Asia", "Africa")]
        eq = render_lint._apply_filters(rows, {"transform": [{"filter": "datum.region == 'Asia'"}]})
        self.assertEqual([r["region"] for r in eq], ["Asia"])
        obj = render_lint._apply_filters(
            rows, {"transform": [{"filter": {"field": "region", "oneOf": ["Europe", "Africa"]}}]})
        self.assertEqual([r["region"] for r in obj], ["Europe", "Africa"])

    def test_compound_and_or_not_objects(self):
        rows = [{"a": i, "b": i % 2} for i in range(6)]
        out = render_lint._apply_filters(rows, {"transform": [{"filter": {
            "and": [{"field": "a", "gte": 2}, {"not": {"field": "b", "equal": 0}}]}}]})
        self.assertEqual([r["a"] for r in out], [3, 5])

    def test_range_with_open_bound(self):
        rows = [{"v": i} for i in range(10)]
        out = render_lint._apply_filters(
            rows, {"transform": [{"filter": {"field": "v", "range": [None, 3]}}]})
        self.assertEqual([r["v"] for r in out], [0, 1, 2, 3])

    def test_valid_predicate(self):
        rows = [{"v": 1.0}, {"v": None}, {}, {"v": float("nan")}]
        out = render_lint._apply_filters(
            rows, {"transform": [{"filter": {"field": "v", "valid": True}}]})
        self.assertEqual(out, [{"v": 1.0}])

    def test_non_filter_transforms_passthrough(self):
        rows = [{"a": 1}, {"a": 2}]
        out = render_lint._apply_filters(rows, {"transform": [
            {"calculate": "datum.a * 2", "as": "double"},
            {"filter": "datum.a >= 2"},
            {"aggregate": [{"op": "sum", "field": "a", "as": "tot"}]},
        ]})
        self.assertEqual(out, [{"a": 2}])

    def test_missing_field_does_not_satisfy(self):
        rows = [{"z": 5}, {}]
        out = self._filter(rows, "datum.z >= 2")
        self.assertEqual(out, [{"z": 5}])

    def test_unsupported_expression_raises(self):
        with self.assertRaises(render_lint._FilterUnsupported):
            self._filter([{"x": 1}], "someUnknownFn(datum.x)")
        with self.assertRaises(render_lint._FilterUnsupported):
            self._filter([{"x": 1}], "datum.x +")  # malformed

    def test_no_arbitrary_code_execution(self):
        # The evaluator never touches Python builtins/attrs: a python-ish payload is just
        # an unknown identifier and is rejected, not executed.
        with self.assertRaises(render_lint._FilterUnsupported):
            self._filter([{"x": 1}], "__import__('os').system('echo hi')")


# ---------------------------------------------------------------------------
# Check 3b: annotation WELL-FORMEDNESS — does each annotation carry the fields it
# needs to DRAW? Mirrors the frontend contract in annotateSpec.ts.
# ---------------------------------------------------------------------------

class TestAnnotationWellformed(unittest.TestCase):

    def _xy_ds(self):
        """A quantitative x/y dataset (x in [2000,2009], y in [10,19])."""
        rows = [{"year": 2000 + i, "v": 10 + i} for i in range(10)]
        return _ds("series", [
            {"name": "year", "type": "number"}, {"name": "v", "type": "number"},
        ], rows)

    def _xy_visual(self, annotations, x_type="quantitative", y_type="quantitative"):
        enc = {}
        if x_type is not None:
            enc["x"] = {"field": "year", "type": x_type}
        if y_type is not None:
            enc["y"] = {"field": "v", "type": y_type}
        return {
            "id": "v1", "dataset_id": "series", "caption": "A short series chart.",
            "annotations": annotations,
            "vega_lite": {"mark": "line", "encoding": enc},
        }

    def _run(self, annotations, **kw):
        ds = self._xy_ds()
        vis = self._xy_visual(annotations, **kw)
        return render_lint.run_render_checks(_bundle([ds], [vis]))

    # --- clean annotated chart: no well-formedness warning -------------------

    def test_clean_annotated_chart_no_wellformed_warning(self):
        findings = self._run([
            {"type": "point", "x": 2005, "y": 15, "text": "midpoint"},
            {"type": "y-threshold", "value": 12, "label": "target"},
            {"type": "x-band", "start": 2002, "end": 2006, "label": "era"},
        ])
        checks = _checks(findings)
        self.assertNotIn("annotation-malformed", checks)
        self.assertNotIn("annotation-no-axis", checks)

    def test_example_annotated_story_no_wellformed_warning(self):
        with open(os.path.join(EXAMPLES_DIR, "example-story-annotated.json"),
                  "r", encoding="utf-8") as f:
            bundle = json.load(f)
        findings = render_lint.run_render_checks(bundle)
        checks = _checks(findings)
        self.assertNotIn("annotation-malformed", checks)
        self.assertNotIn("annotation-no-axis", checks)

    # --- missing required fields (point) ------------------------------------

    def test_point_missing_text_flagged(self):
        findings = self._run([{"type": "point", "x": 2005, "y": 15}])
        self.assertIn("annotation-malformed", _checks(findings))
        self.assertEqual(_by_check(findings, "annotation-malformed")[0].severity, "warn")

    def test_point_empty_text_flagged(self):
        findings = self._run([{"type": "point", "x": 2005, "y": 15, "text": "   "}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_point_missing_x_flagged(self):
        findings = self._run([{"type": "point", "y": 15, "text": "no x"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_point_missing_y_flagged(self):
        findings = self._run([{"type": "point", "x": 2005, "text": "no y"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_point_null_field_treated_as_missing(self):
        findings = self._run([{"type": "point", "x": 2005, "y": None, "text": "null y"}])
        self.assertIn("annotation-malformed", _checks(findings))

    # --- missing required fields (thresholds / bands) -----------------------

    def test_x_threshold_missing_value_flagged(self):
        findings = self._run([{"type": "x-threshold", "label": "no value"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_y_threshold_missing_value_flagged(self):
        findings = self._run([{"type": "y-threshold", "label": "no value"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_x_band_missing_start_flagged(self):
        findings = self._run([{"type": "x-band", "end": 2006, "label": "no start"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_y_band_missing_end_flagged(self):
        findings = self._run([{"type": "y-band", "start": 12, "label": "no end"}])
        self.assertIn("annotation-malformed", _checks(findings))

    def test_band_start_ge_end_flagged(self):
        findings = self._run([{"type": "x-band", "start": 2006, "end": 2002, "label": "rev"}])
        self.assertIn("annotation-malformed", _checks(findings))
        msgs = " ".join(f.message for f in _by_check(findings, "annotation-malformed"))
        self.assertIn(">=", msgs)

    def test_band_zero_width_flagged(self):
        findings = self._run([{"type": "x-band", "start": 2004, "end": 2004, "label": "z"}])
        self.assertIn("annotation-malformed", _checks(findings))

    # --- unknown type -------------------------------------------------------

    def test_unknown_type_flagged(self):
        findings = self._run([{"type": "diagonal", "x": 2005, "y": 15}])
        self.assertIn("annotation-malformed", _checks(findings))
        f = _by_check(findings, "annotation-malformed")[0]
        self.assertIn("diagonal", f.message)

    def test_missing_type_flagged(self):
        findings = self._run([{"x": 2005, "y": 15, "text": "typeless"}])
        self.assertIn("annotation-malformed", _checks(findings))

    # --- numeric-where-quantitative -----------------------------------------

    def test_non_numeric_value_on_quant_axis_flagged(self):
        findings = self._run([{"type": "y-threshold", "value": "high"}])
        self.assertIn("annotation-malformed", _checks(findings))
        msgs = " ".join(f.message for f in _by_check(findings, "annotation-malformed"))
        self.assertIn("quantitative", msgs)

    def test_non_numeric_coord_on_temporal_axis_not_flagged(self):
        # x axis is temporal: a string coord is stringified, structurally fine. No
        # numeric/malformed warning (range check, not well-formedness, owns in-domain).
        ds = _ds("series", [
            {"name": "year", "type": "date"}, {"name": "v", "type": "number"},
        ], [{"year": str(2000 + i), "v": 10 + i} for i in range(10)])
        vis = {
            "id": "v1", "dataset_id": "series", "caption": "Temporal-x series chart.",
            "annotations": [{"type": "x-threshold", "value": "2005"}],
            "vega_lite": {"mark": "line", "encoding": {
                "x": {"field": "year", "type": "temporal"},
                "y": {"field": "v", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-malformed", _checks(findings))

    def test_non_numeric_coord_on_ordinal_axis_not_flagged(self):
        ds = _ds("bars", [
            {"name": "cat", "type": "string"}, {"name": "v", "type": "number"},
        ], [{"cat": c, "v": i} for i, c in enumerate(["A", "B", "C"])])
        vis = {
            "id": "v1", "dataset_id": "bars", "caption": "Three ordinal bars.",
            "annotations": [{"type": "x-threshold", "value": "B"}],
            "vega_lite": {"mark": "bar", "encoding": {
                "x": {"field": "cat", "type": "ordinal"},
                "y": {"field": "v", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-malformed", _checks(findings))

    # --- axis presence ------------------------------------------------------

    def test_y_threshold_on_x_only_spec_flagged_no_axis(self):
        # Base encoding has only an x channel -> a y-threshold has no y axis to land on.
        findings = self._run([{"type": "y-threshold", "value": 15}], y_type=None)
        self.assertIn("annotation-no-axis", _checks(findings))
        self.assertEqual(_by_check(findings, "annotation-no-axis")[0].severity, "warn")

    def test_x_threshold_on_y_only_spec_flagged_no_axis(self):
        findings = self._run([{"type": "x-threshold", "value": 2005}], x_type=None)
        self.assertIn("annotation-no-axis", _checks(findings))

    def test_point_on_x_only_spec_flagged_no_axis(self):
        findings = self._run(
            [{"type": "point", "x": 2005, "y": 15, "text": "p"}], y_type=None)
        self.assertIn("annotation-no-axis", _checks(findings))

    def test_map_geoshape_annotation_not_flagged_no_axis(self):
        # A geoshape has no planar x/y axes; the frontend skips its annotations, so the
        # axis-presence check must NOT fire (missing-field/unknown-type still could).
        ds = _ds("regions", [
            {"name": "state", "type": "string"}, {"name": "v", "type": "number"},
        ], [{"state": "CA", "v": 1}, {"state": "TX", "v": 2}])
        vis = {
            "id": "v1", "dataset_id": "regions", "caption": "A choropleth map.",
            "annotations": [{"type": "y-threshold", "value": 1.5, "label": "mean"}],
            "vega_lite": {"mark": {"type": "geoshape"}, "encoding": {
                "color": {"field": "v", "type": "quantitative"}}},
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("annotation-no-axis", _checks(findings))

    # --- severity / strict discipline ---------------------------------------

    def test_malformed_blocks_under_strict(self):
        ds = self._xy_ds()
        vis = self._xy_visual([{"type": "y-threshold", "label": "no value"}])
        bundle = _bundle([ds], [vis])
        findings = render_lint.run_render_checks(bundle)
        self.assertTrue(any(f.is_fatal(strict=True) for f in findings
                            if f.check == "annotation-malformed"))
        self.assertFalse(any(f.is_fatal(strict=False) for f in findings
                             if f.check == "annotation-malformed"))


class TestPercentScaleMismatch(unittest.TestCase):
    """The percent-scale guard: a quantitative channel wired as a 0–1 fraction (axis
    format:"%" or stack:"normalize") whose column is actually on a 0–100 percent scale
    is flagged — the live "4353.000000%" stacked-bar tooltip bug — while a genuine 0–1
    fraction column under the same encoding is silent."""

    def _share_ds(self, values, field="share"):
        rows = [{"country": f"c{i}", field: v} for i, v in enumerate(values)]
        return _ds("shares", [
            {"name": "country", "type": "string"},
            {"name": field, "type": "number"},
        ], rows)

    def _normalize_bar(self, field="share", fmt_pct=True, stack_normalize=True):
        x = {"field": field, "type": "quantitative"}
        if stack_normalize:
            x["stack"] = "normalize"
        if fmt_pct:
            x["axis"] = {"format": "%"}
        return {
            "id": "v1", "dataset_id": "shares", "caption": "Composition by class.",
            "vega_lite": {
                "mark": "bar",
                "encoding": {
                    "x": x,
                    "y": {"field": "country", "type": "nominal"},
                    "color": {"field": "country", "type": "nominal"},
                },
            },
        }

    def test_0_100_share_under_normalize_and_pct_flagged(self):
        # The live failure shape: South Korea employment share = 60.68 on a 0–100 scale,
        # bound to x with stack:"normalize" + axis format:"%".
        ds = self._share_ds([60.68, 43.53, 38.74, 0.19])
        findings = render_lint.run_render_checks(_bundle([ds], [self._normalize_bar()]))
        self.assertIn("percent-scale-mismatch", _checks(findings))

    def test_0_1_fraction_under_normalize_and_pct_silent(self):
        # The corrected convention: the same channel, but the column is a 0–1 fraction.
        ds = self._share_ds([0.6068, 0.4353, 0.3874, 0.0019])
        findings = render_lint.run_render_checks(_bundle([ds], [self._normalize_bar()]))
        self.assertNotIn("percent-scale-mismatch", _checks(findings))

    def test_format_pct_alone_on_0_100_column_flagged(self):
        # axis format:"%" without stack:"normalize" is enough to assert a 0–1 fraction.
        ds = self._share_ds([43.53, 12.0])
        vis = self._normalize_bar(stack_normalize=False)
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("percent-scale-mismatch", _checks(findings))

    def test_stack_normalize_alone_on_0_100_column_flagged(self):
        # stack:"normalize" without a "%" format also asserts a 0–1 fraction.
        ds = self._share_ds([60.68, 38.74])
        vis = self._normalize_bar(fmt_pct=False)
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("percent-scale-mismatch", _checks(findings))

    def test_no_percent_intent_on_0_100_column_silent(self):
        # A plain percent column with NO "%"/normalize encoding is a legitimate 0–100
        # axis (e.g. a renewables-share-of-energy bar) — must not be flagged.
        ds = self._share_ds([60.68, 38.74])
        vis = self._normalize_bar(fmt_pct=False, stack_normalize=False)
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("percent-scale-mismatch", _checks(findings))

    def test_exactly_one_is_silent(self):
        # A column whose max is exactly 1.0 (a full-share row) is a valid 0–1 fraction.
        ds = self._share_ds([1.0, 0.4, 0.6])
        findings = render_lint.run_render_checks(_bundle([ds], [self._normalize_bar()]))
        self.assertNotIn("percent-scale-mismatch", _checks(findings))

    def test_flagged_inside_faceted_spec(self):
        # The percent intent can live in a facet/concat inner `spec` encoding.
        ds = self._share_ds([55.0, 45.0])
        vis = {
            "id": "v1", "dataset_id": "shares", "caption": "Faceted composition.",
            "vega_lite": {
                "facet": {"field": "country", "type": "nominal"},
                "spec": {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "share", "type": "quantitative",
                              "stack": "normalize", "axis": {"format": "%"}},
                        "y": {"field": "country", "type": "nominal"},
                    },
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertIn("percent-scale-mismatch", _checks(findings))

    def test_blocks_under_strict_only(self):
        ds = self._share_ds([60.68, 43.53])
        findings = render_lint.run_render_checks(_bundle([ds], [self._normalize_bar()]))
        mismatch = _by_check(findings, "percent-scale-mismatch")
        self.assertTrue(mismatch)
        self.assertTrue(all(f.is_fatal(strict=True) for f in mismatch))
        self.assertFalse(any(f.is_fatal(strict=False) for f in mismatch))


class TestTypologyBareClusterLegend(unittest.TestCase):
    """Guard: color bound to bare 'cluster' field with no 'cluster_label' column warns.
    Color bound to 'cluster_label' (builder default) is clean.
    """

    def _typology_ds(self, with_label_col=True):
        cols = [
            {"name": "entity", "type": "string"},
            {"name": "feat_a", "type": "number"},
            {"name": "feat_b", "type": "number"},
            {"name": "cluster", "type": "string"},
        ]
        if with_label_col:
            cols.append({"name": "cluster_label", "type": "string"})
        rows = [
            {"entity": "A", "feat_a": 1.0, "feat_b": 2.0, "cluster": "0",
             **({"cluster_label": "Profile 1"} if with_label_col else {})},
            {"entity": "B", "feat_a": 3.0, "feat_b": 4.0, "cluster": "1",
             **({"cluster_label": "Profile 2"} if with_label_col else {})},
        ]
        return {
            "id": "typ", "columns": cols, "rows": rows,
            "source_url": "https://example.com", "publisher": "Test",
            "license": "CC BY 4.0", "retrieved_at": "2026-06-16T00:00:00Z",
            "derived_from": ["some-parent"],
        }

    def _typology_vis(self, color_field="cluster_label"):
        return {
            "id": "v1", "dataset_id": "typ", "caption": "Cluster scatter.",
            "vega_lite": {
                "mark": {"type": "circle"},
                "encoding": {
                    "x": {"field": "feat_a", "type": "quantitative"},
                    "y": {"field": "feat_b", "type": "quantitative"},
                    "color": {"field": color_field, "type": "nominal", "title": "profile"},
                },
            },
        }

    def test_bare_cluster_color_no_label_col_warns(self):
        """Color=cluster with no cluster_label column -> typology-bare-cluster-legend warn."""
        ds = self._typology_ds(with_label_col=False)
        vis = self._typology_vis(color_field="cluster")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        flagged = _by_check(findings, "typology-bare-cluster-legend")
        self.assertEqual(len(flagged), 1, f"expected one finding; got {findings}")
        self.assertEqual(flagged[0].severity, "warn")

    def test_cluster_label_color_is_clean(self):
        """Color=cluster_label (builder default) is clean — no warning fired."""
        ds = self._typology_ds(with_label_col=True)
        vis = self._typology_vis(color_field="cluster_label")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("typology-bare-cluster-legend", _checks(findings))

    def test_bare_cluster_but_label_col_present_is_clean(self):
        """If cluster_label column exists in the dataset but color is on 'cluster', the
        dataset is correctly authored (label col present); no warning — the agent chose a
        custom encoding knowingly."""
        ds = self._typology_ds(with_label_col=True)
        vis = self._typology_vis(color_field="cluster")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("typology-bare-cluster-legend", _checks(findings))

    def test_non_typology_dataset_is_clean(self):
        """A dataset without a 'cluster' column is not a typology — no false alarm."""
        ds = _ds("plain", [{"name": "x", "type": "number"}, {"name": "y", "type": "number"}],
                 [{"x": 1.0, "y": 2.0}])
        vis = {
            "id": "v1", "dataset_id": "plain", "caption": "Plain scatter.",
            "vega_lite": {
                "mark": "circle",
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": {"field": "y", "type": "quantitative"},
                },
            },
        }
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertNotIn("typology-bare-cluster-legend", _checks(findings))

    def test_strict_promotes_to_fatal(self):
        """typology-bare-cluster-legend is severity='warn', so it's fatal under --strict."""
        ds = self._typology_ds(with_label_col=False)
        vis = self._typology_vis(color_field="cluster")
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        flagged = _by_check(findings, "typology-bare-cluster-legend")
        self.assertTrue(flagged)
        self.assertTrue(flagged[0].is_fatal(strict=True))
        self.assertFalse(flagged[0].is_fatal(strict=False))


# ---------------------------------------------------------------------------
# Title-legibility lints (visual-missing-title, title-equals-caption,
# title-too-long, title-raw-field-names).
# ---------------------------------------------------------------------------

class TestVisualTitleLints(unittest.TestCase):
    """Four title-legibility checks introduced to complement the existing axis /
    chart-level lints.  Each check: fires on the bad case, is silent on a good
    title; --strict fatality follows the severity policy (warn → fatal; advisory
    → never fatal)."""

    # ---- shared fixture helpers ------------------------------------------

    def _vis(self, title=None, caption="A clear, human-readable caption."):
        """Minimal visual dict — no vega_lite needed for title-only tests."""
        v = {"id": "v1", "dataset_id": "d", "caption": caption}
        if title is not None:
            v["title"] = title
        return v

    def _bundle_with_vis(self, title=None, caption="A clear, human-readable caption."):
        ds = _ds("d", [{"name": "x", "type": "number"}], [{"x": 1}])
        vis = self._vis(title=title, caption=caption)
        # No vega_lite key — title checks don't require a spec.
        return _bundle([ds], [vis])

    def _findings_for(self, title=None, caption="A clear, human-readable caption."):
        return render_lint.run_render_checks(self._bundle_with_vis(title, caption))

    # ---- 1. visual-missing-title -----------------------------------------

    def test_missing_title_fires_warn(self):
        """No title field at all → visual-missing-title warn."""
        findings = self._findings_for(title=None)
        flagged = _by_check(findings, "visual-missing-title")
        self.assertEqual(len(flagged), 1, f"expected one finding; got {findings}")
        self.assertEqual(flagged[0].severity, "warn")

    def test_empty_string_title_fires_warn(self):
        """Empty string title → visual-missing-title warn."""
        findings = self._findings_for(title="")
        self.assertIn("visual-missing-title", _checks(findings))

    def test_whitespace_only_title_fires_warn(self):
        """Whitespace-only title → visual-missing-title warn."""
        findings = self._findings_for(title="   ")
        self.assertIn("visual-missing-title", _checks(findings))

    def test_good_title_does_not_fire_missing(self):
        """A non-empty, human-readable title → no visual-missing-title."""
        findings = self._findings_for(title="Child mortality fell 62% since 1990")
        self.assertNotIn("visual-missing-title", _checks(findings))

    def test_missing_title_is_fatal_under_strict(self):
        """visual-missing-title is severity='warn' → fatal under --strict."""
        findings = self._findings_for(title=None)
        flagged = _by_check(findings, "visual-missing-title")
        self.assertTrue(flagged)
        self.assertTrue(flagged[0].is_fatal(strict=True))
        self.assertFalse(flagged[0].is_fatal(strict=False))

    # ---- 2. title-equals-caption ----------------------------------------

    def test_title_equals_caption_fires_warn(self):
        """title == caption (after case/whitespace normalisation) → title-equals-caption warn."""
        shared = "Child mortality fell 62% since 1990"
        findings = self._findings_for(title=shared, caption=shared)
        flagged = _by_check(findings, "title-equals-caption")
        self.assertEqual(len(flagged), 1, f"expected one finding; got {findings}")
        self.assertEqual(flagged[0].severity, "warn")

    def test_title_equals_caption_case_insensitive(self):
        """Case-normalised match also fires."""
        findings = self._findings_for(
            title="SOLAR SURGES AS EU COAL RETREATS",
            caption="solar surges as eu coal retreats",
        )
        self.assertIn("title-equals-caption", _checks(findings))

    def test_title_differs_from_caption_silent(self):
        """A distinct caption → no title-equals-caption."""
        findings = self._findings_for(
            title="Solar surges as EU coal retreats",
            caption="Between 2015 and 2024, EU solar generation tripled while coal "
                    "generation halved, reshaping the continent's power mix.",
        )
        self.assertNotIn("title-equals-caption", _checks(findings))

    def test_title_equals_caption_fatal_under_strict(self):
        """title-equals-caption is severity='warn' → fatal under --strict."""
        shared = "Richer countries lose fewer children"
        findings = self._findings_for(title=shared, caption=shared)
        flagged = _by_check(findings, "title-equals-caption")
        self.assertTrue(flagged)
        self.assertTrue(flagged[0].is_fatal(strict=True))
        self.assertFalse(flagged[0].is_fatal(strict=False))

    # ---- 3. title-too-long ----------------------------------------------

    def test_title_over_char_limit_fires_advisory(self):
        """Title > 70 chars → title-too-long advisory."""
        long_title = "A" * (render_lint.TITLE_MAX_CHARS + 1)
        findings = self._findings_for(title=long_title)
        flagged = _by_check(findings, "title-too-long")
        self.assertEqual(len(flagged), 1, f"expected one finding; got {findings}")
        self.assertEqual(flagged[0].severity, "advisory")

    def test_title_over_word_limit_fires_advisory(self):
        """Title > 12 words → title-too-long advisory."""
        long_title = " ".join([f"Word{i}" for i in range(render_lint.TITLE_MAX_WORDS + 1)])
        findings = self._findings_for(title=long_title)
        self.assertIn("title-too-long", _checks(findings))

    def test_short_title_silent(self):
        """A concise headline (well under both caps) → no title-too-long."""
        findings = self._findings_for(title="Solar surges as EU coal retreats")
        self.assertNotIn("title-too-long", _checks(findings))

    def test_title_too_long_never_fatal_under_strict(self):
        """title-too-long is advisory — never promoted to fatal under --strict."""
        long_title = "A" * (render_lint.TITLE_MAX_CHARS + 1)
        findings = self._findings_for(title=long_title)
        flagged = _by_check(findings, "title-too-long")
        self.assertTrue(flagged)
        self.assertFalse(any(f.is_fatal(strict=True) for f in flagged))

    # ---- 4. title-raw-field-names ----------------------------------------

    def test_snake_case_title_fires_advisory(self):
        """A bare snake_case title → title-raw-field-names advisory."""
        findings = self._findings_for(title="gdp_per_capita")
        flagged = _by_check(findings, "title-raw-field-names")
        self.assertEqual(len(flagged), 1, f"expected one finding; got {findings}")
        self.assertEqual(flagged[0].severity, "advisory")

    def test_multi_word_all_lowercase_no_connectives_fires_advisory(self):
        """All-lowercase words, no digits/punctuation, no natural-language connectives
        → title-raw-field-names advisory."""
        findings = self._findings_for(title="mortality rate gdp")
        self.assertIn("title-raw-field-names", _checks(findings))

    def test_capitalised_title_silent(self):
        """A properly capitalised headline → no title-raw-field-names."""
        findings = self._findings_for(title="Child mortality fell 62% since 1990")
        self.assertNotIn("title-raw-field-names", _checks(findings))

    def test_title_with_digits_silent(self):
        """A title containing digits (a year, a percentage) is clearly not a bare field
        name — no title-raw-field-names."""
        findings = self._findings_for(title="solar capacity tripled between 2010 and 2024")
        self.assertNotIn("title-raw-field-names", _checks(findings))

    def test_title_with_natural_lang_connective_silent(self):
        """An all-lowercase title that contains a natural-language connective word
        (e.g. 'and', 'in', 'for') should NOT fire — it reads as prose."""
        findings = self._findings_for(title="inequality in richer countries")
        self.assertNotIn("title-raw-field-names", _checks(findings))

    def test_title_raw_field_names_never_fatal_under_strict(self):
        """title-raw-field-names is advisory — never promoted to fatal under --strict."""
        findings = self._findings_for(title="gdp_per_capita")
        flagged = _by_check(findings, "title-raw-field-names")
        self.assertTrue(flagged)
        self.assertFalse(any(f.is_fatal(strict=True) for f in flagged))

    # ---- cross-check: all example fixtures are still clean ---------------

    def test_example_fixtures_no_new_warn_from_title_lints(self):
        """The example fixtures already carry good titles — no title lints should fire
        at warn/fatal severity on any of them (advisory-only pre-existing findings ok)."""
        title_lint_checks = {
            "visual-missing-title", "title-equals-caption",
            "title-too-long", "title-raw-field-names",
        }
        for fn in EXAMPLE_FILES:
            with open(os.path.join(EXAMPLES_DIR, fn), "r", encoding="utf-8") as f:
                bundle = json.load(f)
            findings = render_lint.run_render_checks(bundle)
            bad = [f for f in findings
                   if f.check in title_lint_checks and f.severity != "advisory"]
            self.assertEqual(
                bad, [],
                f"{fn} raised non-advisory title-lint finding(s): "
                f"{[repr(x) for x in bad]}",
            )


class TestBlankRender(unittest.TestCase):
    """The blank-render guard: a chart that PROVABLY plots nothing is fatal."""

    _COLS = [{"name": "x", "type": "number"}, {"name": "y", "type": "number"}]

    def _run(self, rows, vega=None):
        ds = _ds("d", self._COLS, rows)
        vis = {"id": "v1", "dataset_id": "d", "caption": "c",
               "vega_lite": vega or {"mark": "circle", "encoding": {
                   "x": {"field": "x", "type": "quantitative"},
                   "y": {"field": "y", "type": "quantitative"}}}}
        return render_lint.run_render_checks(_bundle([ds], [vis]))

    def _fatal(self, findings):
        return [f for f in findings if f.check == "blank-render" and f.severity == "fatal"]

    def test_empty_dataset_is_fatal(self):
        self.assertTrue(self._fatal(self._run([])))

    def test_all_filtered_out_is_fatal(self):
        rows = [{"x": 1.0, "y": 2.0}, {"x": 3.0, "y": 4.0}]
        vega = {"mark": "circle",
                "transform": [{"filter": "datum.x > 100"}],
                "encoding": {"x": {"field": "x", "type": "quantitative"},
                             "y": {"field": "y", "type": "quantitative"}}}
        self.assertTrue(self._fatal(self._run(rows, vega)))

    def test_quantitative_axis_all_null_is_fatal(self):
        rows = [{"x": None, "y": 2.0}, {"x": None, "y": 4.0}]
        self.assertTrue(self._fatal(self._run(rows)))

    def test_healthy_scatter_is_clean(self):
        rows = [{"x": 1.0, "y": 2.0}, {"x": 3.0, "y": 4.0}]
        self.assertEqual(self._fatal(self._run(rows)), [])

    def test_nominal_axis_no_numeric_not_flagged(self):
        # A nominal/category axis positions fine on string values — not our case.
        cols = [{"name": "name", "type": "string"}, {"name": "y", "type": "number"}]
        ds = _ds("d", cols, [{"name": "A", "y": 2.0}, {"name": "B", "y": 4.0}])
        vis = {"id": "v1", "dataset_id": "d", "caption": "c",
               "vega_lite": {"mark": "bar", "encoding": {
                   "x": {"field": "name", "type": "nominal"},
                   "y": {"field": "y", "type": "quantitative"}}}}
        findings = render_lint.run_render_checks(_bundle([ds], [vis]))
        self.assertEqual([f for f in findings if f.check == "blank-render"], [])

    def test_unsimulable_filter_skips_no_false_positive(self):
        # A filter we can't simulate -> we must NOT claim the chart is blank.
        rows = [{"x": 1.0, "y": 2.0}, {"x": 3.0, "y": 4.0}]
        vega = {"mark": "circle",
                "transform": [{"filter": "indexof(datum.tags, 'z') >= 0"}],
                "encoding": {"x": {"field": "x", "type": "quantitative"},
                             "y": {"field": "y", "type": "quantitative"}}}
        self.assertEqual(self._fatal(self._run(rows, vega)), [])


if __name__ == "__main__":
    unittest.main()
