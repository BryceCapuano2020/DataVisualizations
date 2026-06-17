#!/usr/bin/env python3
"""Validation tests for the REAL catalog/manifest.json.

Pure-stdlib, NO network. Guards the structural invariants that fetch.py and the
agent rely on, so any future dataset addition (not just the current batch) is
checked for the right field set, unique ids, grain-correct join keys, and a
non-empty https source_url.
"""

import json
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_MANIFEST_PATH = _REPO_ROOT / "catalog" / "manifest.json"

# Fields every country_year (OWID grapher) dataset must carry. fetch.py's
# generic country-year path reads each of these.
_COUNTRY_YEAR_REQUIRED = [
    "id", "title", "domain", "entity_grain", "join_keys",
    "source_url", "publisher", "license", "value_columns",
    "value_header", "cadence", "notes",
]
# us_state entries are FRED-templated and have NO value_header (the value column
# header is the templated FRED series id, not an OWID column name).
_US_STATE_REQUIRED = [
    "id", "title", "domain", "entity_grain", "join_keys",
    "source_url", "publisher", "license", "value_columns",
    "cadence", "notes",
]
# us_county entries are FRED-templated like us_state but additionally declare the
# state whose county roster fetch.py iterates (state_fips). No value_header (the value
# column is the templated FRED series, not an OWID column).
_US_COUNTY_REQUIRED = [
    "id", "title", "domain", "entity_grain", "join_keys",
    "source_url", "publisher", "license", "value_columns",
    "state_fips", "cadence", "notes",
]
# ticker_date entries are Stooq daily price CSVs keyed on [ticker, date]. Like
# us_state/us_county they carry NO value_header (the value columns are the fixed
# close/volume series, not an OWID column name) but additionally declare the Stooq
# `ticker` symbol fetch.py downloads.
_TICKER_DATE_REQUIRED = [
    "id", "title", "domain", "entity_grain", "join_keys",
    "source_url", "publisher", "license", "value_columns",
    "ticker", "cadence", "notes",
]
# fred_series entries are NATIONAL single-series FRED CSVs keyed on [series_id, date]
# at full date granularity. Like the other FRED paths they carry NO value_header (the
# value column is the fixed `value` series, not an OWID column name) but additionally
# declare the FRED `series_id` fetch.py downloads.
_FRED_SERIES_REQUIRED = [
    "id", "title", "domain", "entity_grain", "join_keys",
    "source_url", "publisher", "license", "value_columns",
    "series_id", "cadence", "notes",
]

_GRAIN_JOIN_KEYS = {
    "country_year": ["iso3", "year"],
    "us_state": ["fips", "year"],
    "us_county": ["fips", "year"],
    "ticker_date": ["ticker", "date"],
    "fred_series": ["series_id", "date"],
}

# Required-field set per grain (fetch.py reads each of these on that grain's path).
_GRAIN_REQUIRED = {
    "country_year": _COUNTRY_YEAR_REQUIRED,
    "us_state": _US_STATE_REQUIRED,
    "us_county": _US_COUNTY_REQUIRED,
    "ticker_date": _TICKER_DATE_REQUIRED,
    "fred_series": _FRED_SERIES_REQUIRED,
}


def _load_manifest():
    with open(_MANIFEST_PATH, encoding="utf-8") as f:
        return json.load(f)


class TestManifestIsValidJson(unittest.TestCase):
    def test_loads(self):
        manifest = _load_manifest()
        self.assertIn("datasets", manifest)
        self.assertIsInstance(manifest["datasets"], list)
        self.assertGreater(len(manifest["datasets"]), 0)


class TestDatasetEntries(unittest.TestCase):
    def setUp(self):
        self.datasets = _load_manifest()["datasets"]

    def test_every_entry_has_required_fields_for_its_grain(self):
        for entry in self.datasets:
            eid = entry.get("id", "<missing id>")
            grain = entry.get("entity_grain")
            self.assertIn(
                grain, _GRAIN_JOIN_KEYS,
                f"{eid}: unknown entity_grain {grain!r}",
            )
            required = _GRAIN_REQUIRED[grain]
            for field in required:
                self.assertIn(
                    field, entry,
                    f"{eid} ({grain}): missing required field {field!r}",
                )

    def test_ids_are_unique_nonempty_kebab(self):
        seen = set()
        for entry in self.datasets:
            eid = entry.get("id")
            self.assertTrue(eid, "dataset entry has empty/missing id")
            self.assertNotIn(eid, seen, f"duplicate dataset id {eid!r}")
            seen.add(eid)
            self.assertEqual(
                eid, eid.lower(),
                f"id {eid!r} should be lower-case kebab",
            )
            self.assertNotIn(" ", eid, f"id {eid!r} must not contain spaces")

    def test_join_keys_match_grain_convention(self):
        for entry in self.datasets:
            eid = entry["id"]
            grain = entry["entity_grain"]
            self.assertEqual(
                entry["join_keys"], _GRAIN_JOIN_KEYS[grain],
                f"{eid}: join_keys {entry['join_keys']!r} do not match "
                f"the {grain!r} convention {_GRAIN_JOIN_KEYS[grain]!r}",
            )

    def test_source_urls_are_https_and_nonempty(self):
        for entry in self.datasets:
            eid = entry["id"]
            url = entry.get("source_url", "")
            self.assertTrue(url, f"{eid}: empty source_url")
            self.assertTrue(
                url.startswith("https://"),
                f"{eid}: source_url must be https, got {url!r}",
            )

    def test_value_columns_nonempty_list(self):
        for entry in self.datasets:
            eid = entry["id"]
            vc = entry.get("value_columns")
            self.assertIsInstance(vc, list, f"{eid}: value_columns must be a list")
            self.assertGreater(len(vc), 0, f"{eid}: value_columns is empty")
            for col in vc:
                self.assertTrue(
                    col and isinstance(col, str),
                    f"{eid}: value_columns entry {col!r} must be a non-empty string",
                )

    def test_country_year_value_header_nonempty(self):
        for entry in self.datasets:
            if entry["entity_grain"] != "country_year":
                continue
            eid = entry["id"]
            vh = entry.get("value_header")
            self.assertTrue(
                vh and isinstance(vh, str),
                f"{eid}: country_year entry needs a non-empty value_header",
            )

    def test_us_state_source_url_has_state_placeholder(self):
        """us_state entries are FRED-templated: fetch.py substitutes a 2-letter
        USPS code for the literal '{STATE}' token in source_url for each of the
        50 states + DC. An entry without the placeholder would fetch the same
        (broken) URL 51 times, so require the token explicitly."""
        for entry in self.datasets:
            if entry["entity_grain"] != "us_state":
                continue
            eid = entry["id"]
            url = entry["source_url"]
            self.assertIn(
                "{STATE}", url,
                f"{eid}: us_state source_url must contain the '{{STATE}}' "
                f"placeholder fetch.py substitutes per state, got {url!r}",
            )

    def test_us_county_source_url_has_fips_placeholder(self):
        """us_county entries are FRED-templated: fetch.py substitutes each roster
        county's 5-digit FIPS for the literal '{FIPS}' token in source_url. An entry
        without the placeholder would fetch the same (broken) URL for every county."""
        for entry in self.datasets:
            if entry["entity_grain"] != "us_county":
                continue
            eid = entry["id"]
            url = entry["source_url"]
            self.assertIn(
                "{FIPS}", url,
                f"{eid}: us_county source_url must contain the '{{FIPS}}' "
                f"placeholder fetch.py substitutes per county, got {url!r}",
            )

    def test_us_county_has_state_fips(self):
        """us_county entries must declare a 2-char zero-padded state_fips selecting
        which state's county roster fetch.py iterates."""
        for entry in self.datasets:
            if entry["entity_grain"] != "us_county":
                continue
            eid = entry["id"]
            sf = entry.get("state_fips")
            self.assertTrue(sf and isinstance(sf, str),
                            f"{eid}: us_county needs a non-empty string state_fips")
            self.assertEqual(len(sf), 2, f"{eid}: state_fips must be 2 chars, got {sf!r}")

    def test_country_year_uses_owid_grapher_url(self):
        """Country-year entries are served by the generic OWID-grapher path, so
        their source_url must be a grapher .csv (guards against accidentally
        adding a non-grapher URL the generic fetch path can't parse)."""
        for entry in self.datasets:
            if entry["entity_grain"] != "country_year":
                continue
            eid = entry["id"]
            url = entry["source_url"]
            self.assertIn(
                "ourworldindata.org/grapher/", url,
                f"{eid}: country_year source_url should be an OWID grapher URL, got {url!r}",
            )
            self.assertIn(".csv", url, f"{eid}: grapher URL should request .csv, got {url!r}")


if __name__ == "__main__":
    unittest.main()
