#!/usr/bin/env python3
"""Tests for the Phase-5 macronutrient-supply component series.

Two layers, mirroring catalog/tests/test_fetch.py's style:
  * PARSE tests (no network): feed minimal OWID grapher CSV bytes to fetch.fetch_country_entry
    using each new manifest entry and assert the tidy output is well-formed.
  * MATERIALIZED tests (skip-if-absent): when catalog/data/<id>.csv has been fetched, assert
    the real series has plausible coverage and value ranges. Gate on data like the other
    catalog data tests so CI without network still passes.
"""

import csv
import io
import json
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch
from catalog.join import _read_tidy

_DATA = _REPO_ROOT / "catalog" / "data"
_MANIFEST = _REPO_ROOT / "catalog" / "manifest.json"

# id -> (raw value header, expected tidy value column, plausible [lo, hi] range)
_MACRO = {
    "calories-supply": ("Daily calorie supply per person", "calories_supply", (1000.0, 4500.0)),
    "protein-supply": ("Daily protein supply", "protein_supply", (10.0, 200.0)),
    "fat-supply": ("Daily fat supply", "fat_supply", (5.0, 250.0)),
}


def _manifest_entry(eid):
    man = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    for d in man["datasets"]:
        if d["id"] == eid:
            return d
    raise AssertionError(f"manifest missing {eid!r}")


def _owid_csv(value_header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Entity", "Code", "Year", value_header])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


class TestMacronutrientManifestEntries(unittest.TestCase):

    def test_all_three_entries_present_and_shaped(self):
        for eid, (vh, vcol, _rng) in _MACRO.items():
            entry = _manifest_entry(eid)
            self.assertEqual(entry["value_header"], vh)
            self.assertEqual(entry["value_columns"], [vcol])
            self.assertEqual(entry["entity_grain"], "country_year")
            self.assertIn("ourworldindata.org/grapher/", entry["source_url"])
            self.assertEqual(entry["license"], "CC BY 4.0")


class TestMacronutrientParse(unittest.TestCase):

    def test_each_entry_parses_owid_csv(self):
        """Each macronutrient manifest entry parses a minimal OWID CSV into tidy rows."""
        for eid, (vh, vcol, _rng) in _MACRO.items():
            entry = _manifest_entry(eid)
            raw = _owid_csv(vh, [
                ["United States", "USA", "2020", "100.5"],
                ["France", "FRA", "2020", "95.2"],
                ["World", "OWID_WRL", "2020", "80.0"],  # aggregate -> dropped
            ])
            headers, rows, coverage = fetch.fetch_country_entry(entry, raw)
            self.assertEqual(headers[-1], vcol, f"{eid}: tidy value column")
            self.assertEqual(coverage["rows"], 2, f"{eid}: aggregate dropped")
            self.assertEqual(coverage["distinct_iso3"], 2)
            iso3_vals = [r[0] for r in rows]
            self.assertIn("USA", iso3_vals)
            self.assertNotIn("OWID_WRL", iso3_vals)


class TestMacronutrientMaterialized(unittest.TestCase):
    """Skip-if-absent: gate the REAL fetched series on plausible coverage + ranges."""

    def _check(self, eid):
        path = _DATA / f"{eid}.csv"
        if not path.exists():
            self.skipTest(f"{eid}.csv not materialized (run catalog/fetch.py {eid})")
        headers, rows = _read_tidy(eid, _DATA)
        vcol = _MACRO[eid][1]
        self.assertIn(vcol, headers)
        self.assertIn("iso3", headers)
        self.assertIn("year", headers)
        # Plausible coverage: a global FAO series spans many countries and decades.
        isos = {r["iso3"] for r in rows}
        self.assertGreater(len(isos), 100, f"{eid}: expected 100+ countries")
        self.assertGreater(len(rows), 3000, f"{eid}: expected a long panel")
        # Values numeric and within the plausible physical range.
        lo, hi = _MACRO[eid][2]
        vals = []
        for r in rows:
            try:
                vals.append(float(r[vcol]))
            except (ValueError, TypeError):
                self.fail(f"{eid}: non-numeric value {r[vcol]!r}")
        self.assertTrue(vals)
        # The bulk of values must sit in range (allow a few source outliers).
        in_range = sum(1 for v in vals if lo <= v <= hi)
        self.assertGreater(in_range / len(vals), 0.95,
                           f"{eid}: <95% of values within {lo}..{hi}")

    def test_calories_supply(self):
        self._check("calories-supply")

    def test_protein_supply(self):
        self._check("protein-supply")

    def test_fat_supply(self):
        self._check("fat-supply")

    def test_macronutrients_join_with_obesity(self):
        """The macronutrients + obesity must share enough country-years to fit the model
        the Phase-5 question needs (skip if any series is unmaterialized)."""
        needed = ["obesity-adults", "fat-supply", "protein-supply", "calories-supply"]
        for eid in needed:
            if not (_DATA / f"{eid}.csv").exists():
                self.skipTest(f"{eid}.csv not materialized")
        # Intersect iso3 sets in a recent year that should be well-covered.
        def isos_in_year(eid, year):
            _h, rows = _read_tidy(eid, _DATA)
            return {r["iso3"] for r in rows if r.get("year") == year}
        common = None
        for eid in needed:
            s = isos_in_year(eid, "2020")
            common = s if common is None else (common & s)
        self.assertGreater(len(common or set()), 100,
                           "expected 100+ countries shared in 2020 across the macros + obesity")


if __name__ == "__main__":
    unittest.main()
