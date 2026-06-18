#!/usr/bin/env python3
"""Tests for the per-chart `title` + `provenance` the builder stamps on EVERY visual.

The bundle builder is the single visual-construction choke point (`add_visual`), so it
stamps two authoritative, validator-friendly fields on every emitted visual:

  * `title`  — an agent-supplied title ALWAYS wins; otherwise a short, lint-safe default
               is auto-derived from the encoded columns (humanized, not snake_case, and
               never identical to the caption).
  * `provenance` — {columns, n} computed from the rows the builder actually ships:
               `columns` = the dataset columns the spec ENCODES (⊆ the dataset's real
               columns), `n` = len(shipped rows). These satisfy the Go validator
               (validateTitleProvenance): every column resolves, n ≤ shipped rows.

These tests cover the choke point directly (add_visual) plus the public chart builders
that run over a fresh (catalog-independent) dataset, and assert the invariants for every
visual a bundle emits. Stdlib only.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.bundle_builder import (  # noqa: E402
    BundleBuilder,
    _collect_encoding_fields,
    _humanize_field,
)


def _fresh_bundle():
    """A bundle carrying one hand-built dataset (no catalog dependency)."""
    b = BundleBuilder("title-prov", "Title + provenance", "dek", topic_tags=["x"])
    cols = [
        {"name": "country", "type": "string"},
        {"name": "region", "type": "string"},
        {"name": "gdp_per_capita", "type": "number"},
        {"name": "life_expectancy", "type": "number"},
        {"name": "population", "type": "number"},
    ]
    rows = [
        {"country": "A", "region": "North", "gdp_per_capita": 1000.0,
         "life_expectancy": 60.0, "population": 5.0},
        {"country": "B", "region": "North", "gdp_per_capita": 2000.0,
         "life_expectancy": 65.0, "population": 9.0},
        {"country": "C", "region": "South", "gdp_per_capita": 4000.0,
         "life_expectancy": 70.0, "population": 3.0},
        {"country": "D", "region": "South", "gdp_per_capita": 8000.0,
         "life_expectancy": 75.0, "population": 12.0},
        {"country": "E", "region": "East", "gdp_per_capita": 16000.0,
         "life_expectancy": 80.0, "population": 7.0},
    ]
    ds = b.add_fresh_dataset(
        "world", cols, rows,
        source_url="https://example.org/data.csv",
        publisher="Example", license="CC-BY",
    )
    return b, ds, rows


def _assert_visual_invariants(tc, vis, dataset_columns, shipped_n):
    """Every emitted visual must carry a non-empty title and a well-formed provenance."""
    # title: present, a non-empty / non-whitespace string, and NOT equal to the caption.
    tc.assertIn("title", vis)
    tc.assertIsInstance(vis["title"], str)
    tc.assertTrue(vis["title"].strip(), f"title must be non-empty: {vis['title']!r}")
    tc.assertNotEqual(vis["title"], vis["caption"], "default title must differ from caption")
    # provenance: columns ⊆ the dataset's real columns; n == len(shipped rows).
    tc.assertIn("provenance", vis)
    prov = vis["provenance"]
    tc.assertEqual(prov["n"], shipped_n)
    tc.assertTrue(set(prov["columns"]).issubset(set(dataset_columns)),
                  f"provenance.columns {prov['columns']} not ⊆ dataset columns {dataset_columns}")
    # And every provenance column is one the spec actually encodes (a real encoded column).
    encoded = set(_collect_encoding_fields(vis["vega_lite"]))
    for col in prov["columns"]:
        tc.assertIn(col, encoded, f"provenance column {col!r} is not encoded by the spec")


class TestEncodingFieldHelper(unittest.TestCase):
    def test_collects_nested_encoding_facet_and_tooltip(self):
        spec = {
            "facet": {"field": "region", "type": "nominal"},
            "spec": {
                "encoding": {
                    "x": {"field": "gdp_per_capita", "type": "quantitative"},
                    "y": {"field": "life_expectancy", "type": "quantitative"},
                    "tooltip": [{"field": "country"}, {"field": "population"}],
                },
            },
        }
        got = _collect_encoding_fields(spec)
        self.assertEqual(
            set(got),
            {"region", "gdp_per_capita", "life_expectancy", "country", "population"},
        )

    def test_skips_transform_field_refs(self):
        spec = {
            "transform": [{"lookup": "iso3", "from": {"data": {}, "fields": ["foreign"]}}],
            "encoding": {"x": {"field": "gdp_per_capita", "type": "quantitative"}},
        }
        got = _collect_encoding_fields(spec)
        self.assertIn("gdp_per_capita", got)
        self.assertNotIn("foreign", got)
        self.assertNotIn("iso3", got)  # transform lookup key is not an encoding field

    def test_deduplicates_preserving_order(self):
        spec = {
            "layer": [
                {"encoding": {"x": {"field": "year"}, "y": {"field": "value"}}},
                {"encoding": {"x": {"field": "year"}, "y": {"field": "fitted"}}},
            ],
        }
        got = _collect_encoding_fields(spec)
        self.assertEqual(got, ["year", "value", "fitted"])


class TestDefaultTitle(unittest.TestCase):
    def test_humanizes_two_fields(self):
        t = BundleBuilder._default_title_for(["gdp_per_capita", "life_expectancy"], "cap")
        self.assertEqual(t, "GDP per capita by Life expectancy")

    def test_not_raw_snake_case(self):
        t = BundleBuilder._default_title_for(["gdp_per_capita", "life_expectancy"], "cap")
        self.assertNotIn("_", t)

    def test_single_field(self):
        t = BundleBuilder._default_title_for(["population"], "cap")
        self.assertEqual(t, "Population distribution")

    def test_never_equals_caption(self):
        # Pathological: the only field humanizes to exactly the caption text.
        cap = "Population distribution"
        t = BundleBuilder._default_title_for(["population"], cap)
        self.assertNotEqual(t, cap)

    def test_humanize_field_reused(self):
        # Sanity: the default is built on the shared _humanize_field helper.
        self.assertEqual(_humanize_field("gdp_per_capita"), "GDP per capita")


class TestAddVisualChokePoint(unittest.TestCase):
    def test_escape_hatch_stamps_title_and_provenance(self):
        b, ds, rows = _fresh_bundle()
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": "bar",
            "encoding": {
                "x": {"field": "country", "type": "nominal"},
                "y": {"field": "population", "type": "quantitative"},
            },
        }
        b.add_visual(ds, "A bar of population by country.", spec)
        vis = b.build()["visuals"][0]
        _assert_visual_invariants(
            self, vis, ["country", "region", "gdp_per_capita", "life_expectancy", "population"],
            len(rows))
        self.assertEqual(set(vis["provenance"]["columns"]), {"country", "population"})

    def test_agent_supplied_title_preserved_verbatim(self):
        b, ds, rows = _fresh_bundle()
        spec = {
            "mark": "circle",
            "encoding": {"x": {"field": "gdp_per_capita", "type": "quantitative"},
                         "y": {"field": "life_expectancy", "type": "quantitative"}},
        }
        custom = "Rich countries simply live longer"
        b.add_visual(ds, "caption here", spec, title=custom)
        vis = b.build()["visuals"][0]
        self.assertEqual(vis["title"], custom)

    def test_provenance_excludes_non_encoded_columns(self):
        b, ds, rows = _fresh_bundle()
        # Only x/y encode 2 of the 5 columns; provenance must not list the other 3.
        spec = {
            "mark": "circle",
            "encoding": {"x": {"field": "gdp_per_capita", "type": "quantitative"},
                         "y": {"field": "life_expectancy", "type": "quantitative"}},
        }
        b.add_visual(ds, "caption", spec)
        prov = b.build()["visuals"][0]["provenance"]
        self.assertEqual(set(prov["columns"]), {"gdp_per_capita", "life_expectancy"})
        self.assertNotIn("region", prov["columns"])
        self.assertEqual(prov["n"], len(rows))

    def test_provenance_n_within_shipped_rows(self):
        b, ds, rows = _fresh_bundle()
        spec = {"mark": "bar",
                "encoding": {"x": {"field": "country", "type": "nominal"},
                             "y": {"field": "population", "type": "quantitative"}}}
        b.add_visual(ds, "caption", spec)
        bundle = b.build()
        shipped = len(next(d for d in bundle["datasets"] if d["id"] == ds)["rows"])
        self.assertLessEqual(bundle["visuals"][0]["provenance"]["n"], shipped)


class TestPublicBuildersStampBoth(unittest.TestCase):
    """Every public chart builder that runs over a fresh dataset stamps title + provenance."""

    def _dataset_columns(self, bundle, ds_id):
        ds = next(d for d in bundle["datasets"] if d["id"] == ds_id)
        return [c["name"] for c in ds["columns"]], len(ds["rows"])

    def test_add_scatter(self):
        b, ds, rows = _fresh_bundle()
        b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                      caption="GDP lines up with longer lives here.",
                      stats_from=("gdp_per_capita", "life_expectancy"))
        bundle = b.build()
        cols, n = self._dataset_columns(bundle, ds)
        _assert_visual_invariants(self, bundle["visuals"][0], cols, n)

    def test_add_scatter_agent_title_wins(self):
        b, ds, rows = _fresh_bundle()
        b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                      caption="some caption", title="My real takeaway",
                      stats_from=("gdp_per_capita", "life_expectancy"))
        self.assertEqual(b.build()["visuals"][0]["title"], "My real takeaway")

    def test_add_bubble(self):
        b, ds, rows = _fresh_bundle()
        b.add_bubble(ds, x="gdp_per_capita", y="life_expectancy", size="population",
                     caption="Three measures at once.")
        bundle = b.build()
        cols, n = self._dataset_columns(bundle, ds)
        vis = bundle["visuals"][0]
        _assert_visual_invariants(self, vis, cols, n)
        self.assertEqual(set(vis["provenance"]["columns"]),
                         {"gdp_per_capita", "life_expectancy", "population"})

    def test_add_small_multiples(self):
        b, ds, rows = _fresh_bundle()
        b.add_small_multiples(ds, x="gdp_per_capita", y="life_expectancy", facet="region",
                              caption="Faceted by region.")
        bundle = b.build()
        cols, n = self._dataset_columns(bundle, ds)
        _assert_visual_invariants(self, bundle["visuals"][0], cols, n)

    def test_add_concentration(self):
        b, ds, rows = _fresh_bundle()
        b.add_concentration(ds, value="population", top_k=2, category="country",
                            caption="Population is concentrated.")
        bundle = b.build()
        cols, n = self._dataset_columns(bundle, ds)
        _assert_visual_invariants(self, bundle["visuals"][0], cols, n)


if __name__ == "__main__":
    unittest.main()
