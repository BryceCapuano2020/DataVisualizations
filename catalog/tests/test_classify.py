#!/usr/bin/env python3
"""Tests for the categorical entity classification (fetch parsing + classify.py loader).

Pure-stdlib unittest, no network. The fetch-parse tests build minimal OWID categorical
CSV bytes in memory; the loader tests write a tiny classifications.json to a tempdir. A
gate-on-materialized-data test (skip-if-absent) checks the REAL classifications.json when
it has been fetched, mirroring the catalog's other materialized-data tests.
"""

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch, classify

_REAL_CLASSIFICATIONS = _REPO_ROOT / "catalog" / "data" / "classifications.json"


def _owid_categorical_csv(value_header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Entity", "Code", "Year", value_header])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


class TestParseOwidCategorical(unittest.TestCase):

    def test_keeps_latest_year_per_country(self):
        """A year-varying classification (e.g. income) reduces to each country's LATEST
        label."""
        raw = _owid_categorical_csv("World Bank's income classification", [
            ["Albania", "ALB", "1990", "Lower-middle-income countries"],
            ["Albania", "ALB", "2010", "Upper-middle-income countries"],
            ["Albania", "ALB", "2022", "Upper-middle-income countries"],
            ["Chad", "TCD", "2022", "Low-income countries"],
        ])
        by_iso = fetch.parse_owid_categorical(raw, "World Bank's income classification")
        self.assertEqual(by_iso["ALB"][0], "Upper-middle-income countries")
        self.assertEqual(by_iso["ALB"][1], 2022)  # latest year retained
        self.assertEqual(by_iso["TCD"][0], "Low-income countries")

    def test_region_value_header_not_dropped(self):
        """The continents source's value column IS 'World region according to OWID' — the
        categorical picker must NOT drop it (the numeric picker does)."""
        raw = _owid_categorical_csv("World region according to OWID", [
            ["France", "FRA", "2023", "Europe"],
            ["Brazil", "BRA", "2023", "South America"],
        ])
        by_iso = fetch.parse_owid_categorical(raw, "World region according to OWID")
        self.assertEqual(by_iso["FRA"][0], "Europe")
        self.assertEqual(by_iso["BRA"][0], "South America")

    def test_aggregate_regions_and_blank_dropped(self):
        """OWID aggregate codes (non-3-alpha) and blank labels are dropped."""
        raw = _owid_categorical_csv("World region according to OWID", [
            ["World", "OWID_WRL", "2023", "World"],   # not a 3-alpha ISO3
            ["Nowhere", "USA", "2023", ""],           # blank label
            ["United States", "USA", "2023", "North America"],
        ])
        by_iso = fetch.parse_owid_categorical(raw, "World region according to OWID")
        self.assertNotIn("OWID_WRL", by_iso)
        self.assertEqual(by_iso["USA"][0], "North America")

    def test_schema_drift_raises(self):
        raw = _owid_categorical_csv("Some New Header", [["France", "FRA", "2023", "X"]])
        with self.assertRaises(ValueError) as ctx:
            fetch.parse_owid_categorical(raw, "World region according to OWID")
        self.assertIn("World region according to OWID", str(ctx.exception))


class TestFetchClassificationsMerge(unittest.TestCase):

    def test_merges_region_and_income_by_iso3(self):
        """fetch_classifications merges two sources (region + income) keyed by iso3 into
        one {iso3: {country, region, income_group}} payload."""
        region_csv = _owid_categorical_csv("World region according to OWID", [
            ["France", "FRA", "2023", "Europe"],
            ["Chad", "TCD", "2023", "Africa"],
        ])
        income_csv = _owid_categorical_csv("World Bank's income classification", [
            ["France", "FRA", "2022", "High-income countries"],
            ["Chad", "TCD", "2022", "Low-income countries"],
        ])
        calls = {"n": 0}
        responses = [region_csv, income_csv]

        def fake_http_get(url, timeout=60):
            r = responses[calls["n"]]
            calls["n"] += 1
            return r

        srcs = [
            {"id": "owid-continents", "dimension": "region",
             "source_url": "https://x/region.csv", "value_header": "World region according to OWID"},
            {"id": "world-bank-income-groups", "dimension": "income_group",
             "source_url": "https://x/income.csv", "value_header": "World Bank's income classification"},
        ]
        with tempfile.TemporaryDirectory() as td:
            from unittest.mock import patch
            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch("catalog.fetch.http_get", side_effect=fake_http_get):
                payload = fetch.fetch_classifications(srcs)
        self.assertEqual(payload["iso3"]["FRA"]["region"], "Europe")
        self.assertEqual(payload["iso3"]["FRA"]["income_group"], "High-income countries")
        self.assertEqual(payload["iso3"]["TCD"]["region"], "Africa")
        self.assertEqual(payload["iso3"]["TCD"]["income_group"], "Low-income countries")
        self.assertEqual(payload["coverage"]["distinct_iso3"], 2)
        self.assertEqual(payload["coverage"]["with_region"], 2)
        self.assertEqual(payload["coverage"]["with_income_group"], 2)


class TestClassifyLoader(unittest.TestCase):

    def _write_lookup(self, td):
        payload = {
            "version": 1, "retrieved_at": "2026-06-15T00:00:00Z",
            "iso3": {
                "FRA": {"country": "France", "region": "Europe",
                        "income_group": "High-income countries"},
                "NGA": {"country": "Nigeria", "region": "Africa",
                        "income_group": "Lower-middle-income countries"},
                "XXX": {"country": "Nowhere", "region": None, "income_group": None},
            },
            "coverage": {"distinct_iso3": 3, "with_region": 2, "with_income_group": 2},
        }
        (Path(td) / "classifications.json").write_text(json.dumps(payload),
                                                       encoding="utf-8")

    def setUp(self):
        classify._CACHE.clear()  # loader caches per data_dir; isolate each test

    def test_group_of_known_and_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_lookup(td)
            cls = classify.load_classifications(data_dir=td)
            self.assertEqual(classify.group_of("FRA", "region", cls=cls), "Europe")
            self.assertEqual(classify.group_of("NGA", "income_group", cls=cls),
                             "Lower-middle-income countries")
            # Missing value -> None, not a crash.
            self.assertIsNone(classify.group_of("XXX", "region", cls=cls))
            # Unknown iso3 -> None.
            self.assertIsNone(classify.group_of("ZZZ", "region", cls=cls))

    def test_unknown_dimension_raises(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_lookup(td)
            cls = classify.load_classifications(data_dir=td)
            with self.assertRaises(ValueError):
                classify.group_of("FRA", "not_a_dim", cls=cls)

    def test_missing_file_required_raises_else_none(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                classify.load_classifications(data_dir=td, required=True)
            self.assertIsNone(classify.load_classifications(data_dir=td, required=False))


@unittest.skipUnless(_REAL_CLASSIFICATIONS.exists(),
                     "classifications.json not materialized (run catalog/fetch.py)")
class TestMaterializedClassifications(unittest.TestCase):
    """Gate on the REAL materialized lookup, like the catalog's other data tests."""

    def test_plausible_coverage_and_known_labels(self):
        classify._CACHE.clear()
        cls = classify.load_classifications(
            data_dir=_REAL_CLASSIFICATIONS.parent, required=True)
        cov = cls.get("coverage", {})
        self.assertGreater(cov.get("distinct_iso3", 0), 150,
                           "expected 150+ classified countries")
        self.assertGreater(cov.get("with_region", 0), 150)
        self.assertGreater(cov.get("with_income_group", 0), 150)
        # Spot-check a few well-known classifications.
        self.assertEqual(classify.group_of("USA", "region", cls=cls), "North America")
        self.assertEqual(classify.group_of("USA", "income_group", cls=cls),
                         "High-income countries")
        self.assertEqual(classify.group_of("CHN", "region", cls=cls), "Asia")
        # Every income label is one of the four canonical World Bank tiers.
        income_levels = set()
        for rec in cls["iso3"].values():
            if rec.get("income_group"):
                income_levels.add(rec["income_group"])
        self.assertTrue(income_levels.issubset({
            "Low-income countries", "Lower-middle-income countries",
            "Upper-middle-income countries", "High-income countries"}),
            f"unexpected income labels: {income_levels}")


if __name__ == "__main__":
    unittest.main()
