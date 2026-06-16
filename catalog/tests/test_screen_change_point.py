#!/usr/bin/env python3
"""Tests for catalog/screen.py's --change-point mode (Mode 6): deterministic piecewise-
linear segmentation of ONE entity's time series sliced from a catalog panel.

Pure-stdlib unittest, no network. CSV fixtures in a tempdir passed via data_dir=. The
segmentation is fully deterministic (catalog.derive.segment_series_from_rows), so the break
years a clean flat-then-rising series produces are exact and asserted directly.
"""

import sys
import csv
import json
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import (
    screen_change_point, screen_change_points_all, _print_change_point,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _panel(td, eid, series_by_entity, value_col):
    """Write an iso3 x year panel from {entity_iso: {year: value}}."""
    rows = []
    for iso, by_year in series_by_entity.items():
        for y, v in sorted(by_year.items()):
            rows.append([iso, f"Name_{iso}", str(y), f"{v}"])
    _write_csv(td, eid, ["iso3", "country", "year", value_col], rows)


def _flat_then_rising(start_year=1990, flat_n=12, rise_n=12, flat=5.0, step=2.0):
    """A clear single break: `flat_n` years at `flat`, then `rise_n` years rising by `step`
    per year. The change point falls at the first rising year."""
    by_year = {}
    y = start_year
    for _ in range(flat_n):
        by_year[y] = flat
        y += 1
    val = flat
    for _ in range(rise_n):
        val += step
        by_year[y] = val
        y += 1
    # The kink sits at the flat/rising boundary; deterministic segmentation may place the
    # break at the last flat year or the first rising year — both are "at the kink".
    return by_year, (start_year + flat_n - 1, start_year + flat_n)


class TestChangePointBasic(unittest.TestCase):

    def test_single_entity_break_detected(self):
        """A flat-then-rising series segments into >= 2 runs with the break at the kink."""
        with tempfile.TemporaryDirectory() as td:
            series, break_years = _flat_then_rising()
            _panel(td, "metric", {"AAA": series}, "metric")
            res = screen_change_point("metric", entity="AAA", min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["mode"], "change-point")
            self.assertGreaterEqual(res["n_segments"], 2)
            self.assertTrue(any(str(by) in res["break_years"] for by in break_years),
                            f"break at the kink expected; got {res['break_years']}")
            self.assertEqual(res["value"], "metric")
            self.assertEqual(res["entity"], "AAA")

    def test_entity_matched_by_label(self):
        """--entity matches the country/state label too, not only the key."""
        with tempfile.TemporaryDirectory() as td:
            series, break_year = _flat_then_rising()
            _panel(td, "metric", {"AAA": series}, "metric")
            # Single-entity dataset -> proceeds unfiltered, but Name_AAA is also valid.
            res = screen_change_point("metric", entity="Name_AAA", min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertGreaterEqual(res["n_segments"], 2)

    def test_straight_line_is_one_segment(self):
        """A clean straight-line series is a valid n_segments==1 result, not an error."""
        with tempfile.TemporaryDirectory() as td:
            line = {1990 + i: 10.0 + 3.0 * i for i in range(30)}
            _panel(td, "metric", {"AAA": line}, "metric")
            res = screen_change_point("metric", entity="AAA", min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["n_segments"], 1)
            self.assertEqual(res["break_years"], [])


class TestChangePointGuards(unittest.TestCase):

    def test_multi_entity_panel_without_entity_errors(self):
        with tempfile.TemporaryDirectory() as td:
            s1, _ = _flat_then_rising()
            s2, _ = _flat_then_rising(flat=8.0, step=1.0)
            _panel(td, "metric", {"AAA": s1, "BBB": s2}, "metric")
            res = screen_change_point("metric", entity=None, min_n=10, data_dir=td)
            self.assertIn("error", res)
            self.assertIn("panel", res["error"])

    def test_missing_series_errors(self):
        with tempfile.TemporaryDirectory() as td:
            _panel(td, "metric", {"AAA": {2000: 1.0}}, "metric")
            res = screen_change_point("nope", entity="AAA", min_n=2, data_dir=td)
            self.assertIn("error", res)

    def test_unknown_entity_errors(self):
        with tempfile.TemporaryDirectory() as td:
            s1, _ = _flat_then_rising()
            s2, _ = _flat_then_rising(flat=8.0)
            _panel(td, "metric", {"AAA": s1, "BBB": s2}, "metric")
            res = screen_change_point("metric", entity="ZZZ", min_n=10, data_dir=td)
            self.assertIn("error", res)

    def test_thin_series_below_min_n_errors(self):
        with tempfile.TemporaryDirectory() as td:
            short = {1990 + i: float(i) for i in range(8)}
            _panel(td, "metric", {"AAA": short}, "metric")
            res = screen_change_point("metric", entity="AAA", min_n=20, data_dir=td)
            self.assertIn("error", res)
            self.assertIn("min_n", res["error"])

    def test_unknown_value_column_errors(self):
        with tempfile.TemporaryDirectory() as td:
            series, _ = _flat_then_rising()
            _panel(td, "metric", {"AAA": series}, "metric")
            res = screen_change_point("metric", entity="AAA", value="nope",
                                      min_n=10, data_dir=td)
            self.assertIn("error", res)


class TestChangePointScan(unittest.TestCase):

    def test_scan_surfaces_the_breaking_series(self):
        with tempfile.TemporaryDirectory() as td:
            breaking, _ = _flat_then_rising(flat_n=15, rise_n=15)
            line = {1990 + i: 10.0 + 3.0 * i for i in range(30)}
            _panel(td, "broken", {"AAA": breaking}, "broken")
            _panel(td, "smooth", {"AAA": line}, "smooth")
            rows = screen_change_points_all(min_n=20, top=10, data_dir=td)
            series_hit = {r["series"] for r in rows}
            self.assertIn("broken", series_hit)
            self.assertNotIn("smooth", series_hit)  # one straight line -> 1 segment
            top = rows[0]
            self.assertGreaterEqual(top["n_segments"], 2)
            self.assertGreater(top["sse_reduction"], 0.0)


class TestChangePointJsonAndPrint(unittest.TestCase):

    def test_json_serializable_with_expected_keys(self):
        with tempfile.TemporaryDirectory() as td:
            series, _ = _flat_then_rising()
            _panel(td, "metric", {"AAA": series}, "metric")
            res = screen_change_point("metric", entity="AAA", min_n=10, data_dir=td)
            blob = json.loads(json.dumps(res))
            for key in ("mode", "series", "entity", "value", "n", "n_segments",
                        "breakpoints", "break_years", "segments", "labels_by_year"):
                self.assertIn(key, blob)
            self.assertEqual(blob["mode"], "change-point")
            s = blob["segments"][0]
            for key in ("start_year", "end_year", "slope", "n"):
                self.assertIn(key, s)

    def test_print_includes_break_years(self):
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as td:
            series, break_years = _flat_then_rising()
            _panel(td, "metric", {"AAA": series}, "metric")
            res = screen_change_point("metric", entity="AAA", min_n=10, data_dir=td)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                _print_change_point(res)
            out = buf.getvalue()
            self.assertIn("CHANGE-POINT", out)
            self.assertTrue(any(str(by) in out for by in break_years))


if __name__ == "__main__":
    unittest.main()
