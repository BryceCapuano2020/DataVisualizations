#!/usr/bin/env python3
"""Tests for the Phase-5 region/income wiring of catalog/screen.py --reversals.

Pure-stdlib unittest, no network, no real catalog data. CSV fixtures + a synthetic
classification lookup are written to a tempdir and passed via data_dir=. The key fixture
INJECTS a Simpson's reversal that only a REGION (entity) grouping can see: pooled r is
positive, but within each region the sign is negative — exactly the flip a year-only scan
structurally cannot detect.
"""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import classify
from catalog.screen import (
    screen_reversals, screen_reversals_all, _entity_group_fns,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _write_classifications(td, iso_region, iso_income):
    payload = {
        "version": 1, "retrieved_at": "2026-06-15T00:00:00Z",
        "iso3": {iso: {"country": iso, "region": iso_region.get(iso),
                       "income_group": iso_income.get(iso)}
                 for iso in set(iso_region) | set(iso_income)},
        "coverage": {"distinct_iso3": len(set(iso_region) | set(iso_income))},
    }
    (Path(td) / "classifications.json").write_text(json.dumps(payload), encoding="utf-8")


class TestRegionGroupedReversal(unittest.TestCase):

    def setUp(self):
        classify._CACHE.clear()  # screen imports classify; isolate the lookup cache

    def _build_simpson_fixture(self, td):
        """Two regions, each an internally DOWNWARD x->y cloud, but the regions are offset
        so that pooling them yields an UPWARD trend — the textbook Simpson's reversal.

          region A: x in [0..29],  y = 100 - x  (negative slope, low x / high y)
          region B: x in [40..69], y = 200 - x  (negative slope, high x / higher y)
        Pooled, B sits up-and-to-the-right of A, so the pooled correlation is POSITIVE.
        """
        rows_x, rows_y = [], []
        iso_region = {}
        for i in range(30):                       # region A
            iso = f"A{i:03d}"
            x = float(i)
            y = 100.0 - x
            rows_x.append([iso, "2020", f"{x}"])
            rows_y.append([iso, "2020", f"{y}"])
            iso_region[iso] = "RegionA"
        for i in range(30):                       # region B
            iso = f"B{i:03d}"
            x = float(40 + i)
            y = 200.0 - x
            rows_x.append([iso, "2020", f"{x}"])
            rows_y.append([iso, "2020", f"{y}"])
            iso_region[iso] = "RegionB"
        _write_csv(td, "xseries", ["iso3", "year", "xseries"], rows_x)
        _write_csv(td, "yseries", ["iso3", "year", "yseries"], rows_y)
        # Income lookup mirrors region 1:1 here (just to exercise that dimension too).
        iso_income = {iso: ("Low-income countries" if reg == "RegionA"
                            else "High-income countries")
                      for iso, reg in iso_region.items()}
        _write_classifications(td, iso_region, iso_income)
        return iso_region

    def test_region_grouping_detects_injected_reversal(self):
        with tempfile.TemporaryDirectory() as td:
            self._build_simpson_fixture(td)
            fns, note = _entity_group_fns(data_dir=td)
            self.assertIsNone(note, "classifications.json should be found")
            self.assertIn("region", fns)

            res = screen_reversals(min_n=20, data_dir=td, group_key="region",
                                   group_fn=fns["region"])
            recs = res["records"]
            self.assertTrue(recs, "the injected region reversal must be detected")
            rec = recs[0]
            self.assertEqual(frozenset(rec["pair"]), frozenset(("xseries", "yseries")))
            # Pooled positive, within EVERY region negative — the flip.
            self.assertGreater(rec["pooled_r"], 0)
            self.assertEqual(rec["within_sign"], -1)
            self.assertGreaterEqual(rec["n_groups_checked"], 2)
            for w in rec["within"]:
                self.assertLess(w["r"], 0)

    def test_year_grouping_misses_what_region_finds(self):
        """The SAME fixture grouped by YEAR shows no reversal (all in one year) — proving
        the entity dimension surfaces flips a year-only scan cannot."""
        with tempfile.TemporaryDirectory() as td:
            self._build_simpson_fixture(td)
            year_res = screen_reversals(min_n=20, data_dir=td, group_key="year")
            self.assertEqual(year_res["records"], [],
                             "single-year fixture cannot yield a within-year reversal")

    def test_screen_reversals_all_runs_all_dimensions(self):
        """screen_reversals_all returns a well-formed, JSON-serializable result keyed by
        every grouping dimension (year + region + income_group)."""
        with tempfile.TemporaryDirectory() as td:
            self._build_simpson_fixture(td)
            out = screen_reversals_all(min_n=20, data_dir=td)
            # JSON-serializable end to end.
            blob = json.dumps(out)
            reparsed = json.loads(blob)
            self.assertIn("by_dimension", reparsed)
            dims = reparsed["by_dimension"]
            for d in ("year", "region", "income_group"):
                self.assertIn(d, dims, f"dimension {d} should run")
                self.assertIn("records", dims[d])
            # Region + income both catch the injected flip; year does not.
            self.assertTrue(dims["region"]["records"])
            self.assertTrue(dims["income_group"]["records"])
            self.assertFalse(dims["year"]["records"])

    def test_missing_classifications_skips_entity_dims_gracefully(self):
        """Without classifications.json, the entity dimensions are skipped (with a note),
        not crashed — year still runs."""
        classify._CACHE.clear()
        with tempfile.TemporaryDirectory() as td:
            # Write series but NO classifications.json.
            _write_csv(td, "a", ["iso3", "year", "a"],
                       [[f"C{i:03d}", "2020", f"{i}"] for i in range(30)])
            _write_csv(td, "b", ["iso3", "year", "b"],
                       [[f"C{i:03d}", "2020", f"{30 - i}"] for i in range(30)])
            fns, note = _entity_group_fns(data_dir=td)
            self.assertEqual(fns, {})
            self.assertIsNotNone(note)
            out = screen_reversals_all(min_n=20, data_dir=td)
            self.assertIn("year", out["by_dimension"])
            self.assertNotIn("region", out["by_dimension"])
            self.assertIsNotNone(out["note"])


if __name__ == "__main__":
    unittest.main()
