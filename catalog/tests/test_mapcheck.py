#!/usr/bin/env python3
"""Tests for catalog/mapcheck.py.

All tests are pure-stdlib unittest, no network access, no disk catalog data.
CSV fixtures are written to tempdir; the geometry id set is INJECTED via
geometry_ids= so tests are offline and deterministic.
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.mapcheck import (
    check_coverage,
    detect_key_column,
    topojson_feature_ids,
)


def _write_csv(td: str, eid: str, headers: list, rows: list) -> None:
    path = Path(td) / f"{eid}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


# A small but realistic world (M49) geometry id set: USA, France, Germany, Brazil, Japan.
WORLD_IDS = {"840", "250", "276", "076", "392"}
# A small US-state (FIPS) geometry id set: AL, AK, AZ, AR, CA.
STATE_IDS = {"01", "02", "04", "05", "06"}


# ---------------------------------------------------------------------------
# Match count + dropped list
# ---------------------------------------------------------------------------
class TestMatchAndDropped(unittest.TestCase):

    def test_correct_match_count_and_dropped_list(self):
        with tempfile.TemporaryDirectory() as td:
            # 4 dataset keys: 3 in geometry (840,250,276), 1 not (999 = fictional).
            _write_csv(td, "ds", ["iso3", "m49", "country", "year", "val"], [
                ["USA", "840", "United States", "2020", "1.0"],
                ["FRA", "250", "France", "2020", "2.0"],
                ["DEU", "276", "Germany", "2020", "3.0"],
                ["XXX", "999", "Atlantis", "2020", "4.0"],
            ])
            r = check_coverage("ds", geo="world", data_dir=td,
                               geometry_ids=WORLD_IDS)
            self.assertEqual(r["key"], "m49")  # auto-detected the m49 column
            self.assertEqual(r["matched"], 3)
            self.assertEqual(r["total"], 4)
            self.assertEqual(r["dropped"], ["999"])
            self.assertEqual(r["geometry_total"], 5)
            # Geometry ids 076 (Brazil) and 392 (Japan) have no data row.
            self.assertEqual(r["unmatched_geometry"], ["076", "392"])
            self.assertFalse(r["alpha3_vs_m49"])
            self.assertFalse(r["suspicious"])

    def test_full_coverage_has_no_dropped(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "ds", ["m49", "year", "val"], [
                ["840", "2020", "1"], ["250", "2020", "2"],
                ["276", "2020", "3"], ["076", "2020", "4"], ["392", "2020", "5"],
            ])
            r = check_coverage("ds", geo="world", data_dir=td,
                               geometry_ids=WORLD_IDS)
            self.assertEqual(r["matched"], 5)
            self.assertEqual(r["dropped"], [])
            self.assertEqual(r["unmatched_geometry"], [])
            self.assertEqual(r["match_rate"], 1.0)


# ---------------------------------------------------------------------------
# The high-value diagnostic: ISO alpha-3 keys vs an M49 world geometry
# ---------------------------------------------------------------------------
class TestAlpha3VsM49(unittest.TestCase):

    def test_iso3_keys_against_m49_geometry_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            # Dataset only has an iso3 geo key (no m49 column) — joining it directly to
            # a world map yields zero matches: the classic blank-map cause.
            _write_csv(td, "ds", ["iso3", "country", "year", "val"], [
                ["USA", "United States", "2020", "1.0"],
                ["FRA", "France", "2020", "2.0"],
                ["DEU", "Germany", "2020", "3.0"],
            ])
            r = check_coverage("ds", geo="world", data_dir=td,
                               geometry_ids=WORLD_IDS)
            self.assertEqual(r["key"], "iso3")  # fell back to iso3
            self.assertEqual(r["matched"], 0)
            self.assertTrue(r["alpha3_vs_m49"])
            self.assertTrue(r["suspicious"])
            self.assertIsNotNone(r["diagnosis"])
            self.assertIn("ISO alpha-3", r["diagnosis"])
            self.assertIn("m49", r["diagnosis"])

    def test_explicit_iso3_key_still_diagnosed(self):
        with tempfile.TemporaryDirectory() as td:
            # Dataset HAS an m49 column, but the author wrongly joined on iso3.
            _write_csv(td, "ds", ["iso3", "m49", "year", "val"], [
                ["USA", "840", "2020", "1.0"],
                ["FRA", "250", "2020", "2.0"],
            ])
            r = check_coverage("ds", geo="world", key="iso3", data_dir=td,
                               geometry_ids=WORLD_IDS)
            self.assertEqual(r["key"], "iso3")
            self.assertEqual(r["matched"], 0)
            self.assertTrue(r["alpha3_vs_m49"])

    def test_correct_m49_key_not_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "ds", ["iso3", "m49", "year", "val"], [
                ["USA", "840", "2020", "1.0"],
                ["FRA", "250", "2020", "2.0"],
            ])
            r = check_coverage("ds", geo="world", data_dir=td,
                               geometry_ids=WORLD_IDS)
            self.assertEqual(r["key"], "m49")
            self.assertEqual(r["matched"], 2)
            self.assertFalse(r["alpha3_vs_m49"])


# ---------------------------------------------------------------------------
# --year restricts which keys are checked on a panel dataset
# ---------------------------------------------------------------------------
class TestYearRestriction(unittest.TestCase):

    def test_year_restricts_checked_keys(self):
        with tempfile.TemporaryDirectory() as td:
            # 2019 has USA+France; 2020 adds Germany.
            _write_csv(td, "ds", ["m49", "year", "val"], [
                ["840", "2019", "1"],
                ["250", "2019", "2"],
                ["840", "2020", "3"],
                ["250", "2020", "4"],
                ["276", "2020", "5"],
            ])
            r19 = check_coverage("ds", geo="world", year=2019, data_dir=td,
                                 geometry_ids=WORLD_IDS)
            self.assertEqual(r19["total"], 2)
            self.assertEqual(r19["matched"], 2)
            self.assertFalse(r19["pooled"])
            self.assertEqual(r19["year"], 2019)

            r20 = check_coverage("ds", geo="world", year=2020, data_dir=td,
                                 geometry_ids=WORLD_IDS)
            self.assertEqual(r20["total"], 3)  # 276 now present
            self.assertEqual(r20["matched"], 3)

            pooled = check_coverage("ds", geo="world", data_dir=td,
                                    geometry_ids=WORLD_IDS)
            self.assertEqual(pooled["total"], 3)  # distinct across all years
            self.assertTrue(pooled["pooled"])


# ---------------------------------------------------------------------------
# US-states geometry + FIPS auto-detection
# ---------------------------------------------------------------------------
class TestUsStates(unittest.TestCase):

    def test_fips_auto_detected_and_matched(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "ds", ["fips", "state", "year", "val"], [
                ["01", "Alabama", "2020", "1"],
                ["06", "California", "2020", "2"],
                ["72", "Puerto Rico", "2020", "3"],  # not in our small state set
            ])
            r = check_coverage("ds", geo="us-states", data_dir=td,
                               geometry_ids=STATE_IDS)
            self.assertEqual(r["key"], "fips")
            self.assertEqual(r["matched"], 2)
            self.assertEqual(r["dropped"], ["72"])


# ---------------------------------------------------------------------------
# --json shape (the dict returned by check_coverage is the JSON payload)
# ---------------------------------------------------------------------------
class TestJsonShape(unittest.TestCase):

    def test_result_has_expected_keys_and_types(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "ds", ["m49", "year", "val"], [
                ["840", "2020", "1"], ["999", "2020", "2"],
            ])
            r = check_coverage("ds", geo="world", data_dir=td,
                               geometry_ids=WORLD_IDS)
            for field in ("dataset", "geo", "key", "year", "pooled", "matched",
                          "total", "geometry_total", "match_rate", "dropped",
                          "unmatched_geometry", "suspicious", "alpha3_vs_m49",
                          "diagnosis"):
                self.assertIn(field, r)
            self.assertIsInstance(r["matched"], int)
            self.assertIsInstance(r["total"], int)
            self.assertIsInstance(r["dropped"], list)
            self.assertIsInstance(r["unmatched_geometry"], list)
            self.assertIsInstance(r["match_rate"], float)
            self.assertIsInstance(r["suspicious"], bool)
            self.assertIsInstance(r["alpha3_vs_m49"], bool)
            import json as _json
            _json.dumps(r)  # must be JSON-serializable


# ---------------------------------------------------------------------------
# topojson id extraction (the parser used when fetching real geometry)
# ---------------------------------------------------------------------------
class TestTopojsonExtraction(unittest.TestCase):

    def test_extracts_string_ids_from_topojson_object(self):
        topo = {
            "objects": {
                "countries": {
                    "geometries": [
                        {"id": "840", "properties": {"name": "USA"}},
                        {"id": 250, "properties": {"name": "France"}},  # numeric id
                        {"properties": {"name": "no-id feature"}},      # skipped
                    ]
                }
            }
        }
        ids = topojson_feature_ids(topo, "countries")
        self.assertEqual(ids, {"840", "250"})  # numeric coerced to str

    def test_missing_object_raises(self):
        with self.assertRaises(ValueError):
            topojson_feature_ids({"objects": {}}, "countries")


# ---------------------------------------------------------------------------
# Key auto-detection edge: explicit unknown key errors
# ---------------------------------------------------------------------------
class TestKeyDetection(unittest.TestCase):

    def test_explicit_missing_key_raises(self):
        with self.assertRaises(ValueError):
            detect_key_column(["m49", "year", "val"], "world", explicit="nope")

    def test_prefers_native_key_type(self):
        # world prefers m49 even when iso3 also present
        self.assertEqual(
            detect_key_column(["iso3", "m49", "year"], "world"), "m49")


if __name__ == "__main__":
    unittest.main()
