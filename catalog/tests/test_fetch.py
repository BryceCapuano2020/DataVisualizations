#!/usr/bin/env python3
"""Tests for catalog/fetch.py.

All tests are pure-stdlib unittest, run without network access.
Mock/stub all HTTP; use tempdir fixtures so nothing touches catalog/data/.
"""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock

# Ensure the repo root is importable so `from catalog.fetch import ...` works
# regardless of where pytest/unittest is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_owid_csv(value_col: str, rows: list[list]) -> bytes:
    """Build a minimal OWID grapher CSV with the given value column header."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Entity", "Code", "Year", value_col])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _make_fred_csv(series_id: str, rows: list[list]) -> bytes:
    """Build a minimal FRED single-series CSV."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["observation_date", series_id])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _minimal_entry(eid="test-dataset", value_header="My Value", value_col="my_value"):
    return {
        "id": eid,
        "title": "Test",
        "domain": "test",
        "entity_grain": "country_year",
        "join_keys": ["iso3", "year"],
        "source_url": "https://example.com/test.csv",
        "publisher": "Test Publisher",
        "license": "CC BY 4.0",
        "value_columns": [value_col],
        "value_header": value_header,
        "cadence": "annual",
        "notes": "Test entry",
    }


# ---------------------------------------------------------------------------
# Test 1: Atomic write — no partial file left after a simulated mid-write failure
# ---------------------------------------------------------------------------

class TestAtomicWrites(unittest.TestCase):

    def test_atomic_text_write_no_partial_on_failure(self):
        """If _atomic_write_text fails mid-write, the destination must not exist."""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "output.csv"
            # Simulate failure by patching os.replace to raise
            with patch("catalog.fetch.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    fetch._atomic_write_text(target, "col1,col2\nval1,val2\n")
            # Target must NOT exist (the temp file should have been cleaned up)
            self.assertFalse(target.exists(),
                             "Destination file must not exist after a failed atomic write")
            # No stray temp files left in the directory
            leftover = [f for f in os.listdir(td) if not f.startswith(".tmp_")]
            self.assertEqual(leftover, [],
                             "No non-temp files should exist after failed write")

    def test_atomic_bytes_write_no_partial_on_failure(self):
        """If _atomic_write_bytes fails mid-write, the destination must not exist."""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "output.raw"
            with patch("catalog.fetch.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    fetch._atomic_write_bytes(target, b"\x00\x01\x02")
            self.assertFalse(target.exists())

    def test_atomic_text_write_success(self):
        """Happy-path: file is written with the correct content."""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "output.csv"
            fetch._atomic_write_text(target, "a,b\n1,2\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "a,b\n1,2\n")

    def test_atomic_text_write_replaces_existing(self):
        """Atomic write replaces an existing file cleanly."""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "output.csv"
            target.write_text("old content", encoding="utf-8")
            fetch._atomic_write_text(target, "new content")
            self.assertEqual(target.read_text(encoding="utf-8"), "new content")

    def test_write_outputs_uses_atomic_write(self):
        """write_outputs should produce both CSV and meta.json atomically."""
        entry = _minimal_entry()
        headers = ["iso3", "m49", "country", "year", "my_value"]
        rows = [["USA", "840", "United States", "2020", "1.5"]]
        coverage = {"rows": 1, "distinct_iso3": 1, "m49_mapped": 1, "m49_unmapped": 0}

        with tempfile.TemporaryDirectory() as td:
            with patch.object(fetch, "DATA_DIR", Path(td)):
                csv_path, meta = fetch.write_outputs(entry, headers, rows, coverage)
            self.assertTrue(Path(td, "test-dataset.csv").exists())
            self.assertTrue(Path(td, "test-dataset.meta.json").exists())
            loaded_meta = json.loads(Path(td, "test-dataset.meta.json").read_text())
            self.assertEqual(loaded_meta["row_count"], 1)
            self.assertIn("retrieved_at", loaded_meta)


# ---------------------------------------------------------------------------
# Test 2: Freshness skip vs --force
# ---------------------------------------------------------------------------

class TestFreshnessSkip(unittest.TestCase):

    def _write_fresh_meta(self, td: str, eid: str, age_hours: float = 0.5):
        """Write a meta.json with retrieved_at set to `age_hours` ago."""
        retrieved = datetime.now(timezone.utc) - timedelta(hours=age_hours)
        meta = {"retrieved_at": retrieved.strftime("%Y-%m-%dT%H:%M:%SZ")}
        Path(td, f"{eid}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        Path(td, f"{eid}.csv").write_text("iso3,year,val\n", encoding="utf-8")

    def test_is_fresh_returns_true_when_within_max_age(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_fresh_meta(td, "x", age_hours=1.0)
            with patch.object(fetch, "DATA_DIR", Path(td)):
                self.assertTrue(fetch._is_fresh("x", max_age_hours=24.0))

    def test_is_fresh_returns_false_when_beyond_max_age(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_fresh_meta(td, "x", age_hours=25.0)
            with patch.object(fetch, "DATA_DIR", Path(td)):
                self.assertFalse(fetch._is_fresh("x", max_age_hours=24.0))

    def test_is_fresh_returns_false_when_files_missing(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(fetch, "DATA_DIR", Path(td)):
                self.assertFalse(fetch._is_fresh("nonexistent", max_age_hours=24.0))

    def test_is_fresh_returns_false_when_csv_missing_but_meta_exists(self):
        with tempfile.TemporaryDirectory() as td:
            retrieved = datetime.now(timezone.utc)
            meta = {"retrieved_at": retrieved.strftime("%Y-%m-%dT%H:%M:%SZ")}
            Path(td, "x.meta.json").write_text(json.dumps(meta))
            # No x.csv
            with patch.object(fetch, "DATA_DIR", Path(td)):
                self.assertFalse(fetch._is_fresh("x", max_age_hours=24.0))

    def test_main_skips_fresh_entry_without_force(self):
        """main() should skip an entry whose outputs are fresh (no process_entry call)."""
        entry = _minimal_entry("skip-me")
        manifest = {"datasets": [entry]}
        with tempfile.TemporaryDirectory() as td:
            # Write fresh outputs
            retrieved = datetime.now(timezone.utc) - timedelta(hours=1)
            meta = {"retrieved_at": retrieved.strftime("%Y-%m-%dT%H:%M:%SZ")}
            Path(td, "skip-me.meta.json").write_text(json.dumps(meta))
            Path(td, "skip-me.csv").write_text("iso3,year,val\n")

            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch.object(fetch, "MANIFEST", MagicMock(read_text=lambda **kw: json.dumps(manifest))), \
                 patch("catalog.fetch.process_entry") as mock_process, \
                 patch("sys.argv", ["fetch.py"]):
                # Should not raise
                try:
                    fetch.main()
                except SystemExit as e:
                    self.fail(f"main() exited with code {e.code} unexpectedly")
            mock_process.assert_not_called()

    def test_main_fetches_fresh_entry_when_force(self):
        """With --force, main() calls process_entry even for a fresh entry."""
        entry = _minimal_entry("force-me")
        manifest = {"datasets": [entry]}
        with tempfile.TemporaryDirectory() as td:
            # Write fresh outputs
            retrieved = datetime.now(timezone.utc) - timedelta(hours=1)
            meta = {"retrieved_at": retrieved.strftime("%Y-%m-%dT%H:%M:%SZ")}
            Path(td, "force-me.meta.json").write_text(json.dumps(meta))
            Path(td, "force-me.csv").write_text("iso3,year,val\n")

            mock_result = {
                "id": "force-me", "rows": 1,
                "coverage": {"distinct_iso3": 1, "m49_mapped": 1},
                "csv": str(Path(td, "force-me.csv")),
            }
            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch.object(fetch, "MANIFEST", MagicMock(read_text=lambda **kw: json.dumps(manifest))), \
                 patch("catalog.fetch.process_entry", return_value=mock_result) as mock_process, \
                 patch("sys.argv", ["fetch.py", "--force"]):
                try:
                    fetch.main()
                except SystemExit as e:
                    if e.code != 0:
                        self.fail(f"main() exited {e.code}")
            mock_process.assert_called_once()


# ---------------------------------------------------------------------------
# Test 3: Coverage threshold failure and non-zero exit
# ---------------------------------------------------------------------------

class TestCoverageThreshold(unittest.TestCase):

    def _make_us_entry(self, eid="us-state-test"):
        return {
            "id": eid,
            "entity_grain": "us_state",
            "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id={STATE}TEST",
            "value_columns": ["test_value"],
            "cadence": "annual",
        }

    def test_fetch_us_state_raises_when_below_threshold(self):
        """fetch_us_state_entry must raise ValueError when coverage < threshold."""
        entry = self._make_us_entry()
        fred_ok = _make_fred_csv("ALTEST", [["2020-01-01", "5.0"], ["2021-01-01", "4.5"]])
        # Make ALL states fail except one (2% coverage, well below 90% threshold)

        def fake_http_get(url, timeout=60):
            if "AL" in url:
                return fred_ok
            raise urllib.error.URLError("simulated timeout")

        import urllib.error
        # Patch time.sleep so the transient-retry back-off doesn't actually wait
        # (every failing state is a transient URLError -> retried RETRY_MAX_ATTEMPTS).
        with patch("catalog.fetch.http_get", side_effect=fake_http_get), \
             patch("catalog.fetch.time.sleep"), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            with self.assertRaises(ValueError) as ctx:
                fetch.fetch_us_state_entry(entry)
            self.assertIn("coverage too low", str(ctx.exception).lower())

    def test_fetch_us_state_succeeds_above_threshold(self):
        """fetch_us_state_entry must succeed when enough states come through."""
        entry = self._make_us_entry()
        fred_csv = _make_fred_csv("XXTEST", [["2020-01-01", "5.0"]])

        # All states succeed
        with patch("catalog.fetch.http_get", return_value=fred_csv), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            headers, rows, coverage = fetch.fetch_us_state_entry(entry)
        self.assertEqual(coverage["states_ok"], len(fetch.USPS_TO_FIPS))
        self.assertGreater(len(rows), 0)

    def test_annual_reduction_mean_averages_subannual_obs(self):
        """annual_reduction='mean' averages all of a year's sub-annual obs; absent it keeps
        the last value. Drives off the manifest field, not a hardcoded id."""
        # Two quarters in 2020 (10, 20) and one obs in 2021 (8).
        fred = _make_fred_csv(
            "XXHPI", [["2020-03-01", "10"], ["2020-09-01", "20"], ["2021-06-01", "8"]])
        base = {
            "id": "us-state-subannual-test",
            "entity_grain": "us_state",
            "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id={STATE}HPI",
            "value_columns": ["v"],
            "cadence": "quarterly",
        }
        with patch("catalog.fetch.http_get", return_value=fred), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            mean_entry = dict(base, annual_reduction="mean")
            _, mean_rows, _ = fetch.fetch_us_state_entry(mean_entry)
            last_rows = fetch.fetch_us_state_entry(dict(base))[1]  # default: last value

        def _val(rows, year):
            return next(r[3] for r in rows if r[2] == year)

        # mean: 2020 -> (10+20)/2 = 15.0 (rounded 2dp); last: 2020 -> 20 (last quarter)
        self.assertEqual(_val(mean_rows, "2020"), 15.0)
        self.assertEqual(_val(last_rows, "2020"), 20.0)
        self.assertEqual(_val(mean_rows, "2021"), 8.0)

    def test_main_exits_nonzero_on_failed_entry(self):
        """main() must exit with code 1 if any entry fails."""
        entry = _minimal_entry("failing-entry")
        manifest = {"datasets": [entry]}
        with tempfile.TemporaryDirectory() as td:
            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch.object(fetch, "MANIFEST", MagicMock(read_text=lambda **kw: json.dumps(manifest))), \
                 patch("catalog.fetch.process_entry", side_effect=RuntimeError("boom")), \
                 patch("sys.argv", ["fetch.py"]):
                with self.assertRaises(SystemExit) as ctx:
                    fetch.main()
                self.assertEqual(ctx.exception.code, 1)

    def test_main_exits_zero_on_all_success(self):
        """main() must exit cleanly (or return) when all entries succeed."""
        entry = _minimal_entry("good-entry")
        manifest = {"datasets": [entry]}
        mock_result = {
            "id": "good-entry", "rows": 5,
            "coverage": {"distinct_iso3": 5, "m49_mapped": 5},
            "csv": "/tmp/good-entry.csv",
        }
        with tempfile.TemporaryDirectory() as td:
            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch.object(fetch, "MANIFEST", MagicMock(read_text=lambda **kw: json.dumps(manifest))), \
                 patch("catalog.fetch.process_entry", return_value=mock_result), \
                 patch("sys.argv", ["fetch.py"]):
                try:
                    fetch.main()
                except SystemExit as e:
                    self.assertIn(e.code, (0, None),
                                  f"Expected clean exit, got code {e.code}")


# ---------------------------------------------------------------------------
# Test 4: _pick_value_header matching and loud failure on drift
# ---------------------------------------------------------------------------

class TestPickValueHeader(unittest.TestCase):

    def test_exact_match(self):
        headers = ["Entity", "Code", "Year", "Life expectancy", "Some other col"]
        result = fetch._pick_value_header(headers, "Life expectancy")
        self.assertEqual(result, "Life expectancy")

    def test_substring_match_single(self):
        """Obesity column has a long name; the manifest value_header is a substring."""
        headers = [
            "Entity", "Code", "Year",
            "Obesity among adults, BMI >= 30 (% of adults)",
            "World region according to OWID",
        ]
        result = fetch._pick_value_header(headers, "Obesity among adults, BMI >= 30")
        self.assertEqual(result, "Obesity among adults, BMI >= 30 (% of adults)")

    def test_exact_match_takes_precedence_over_substring(self):
        """If the manifest's value_header is present exactly, use it directly."""
        headers = ["Entity", "Code", "Year", "Life expectancy", "Life expectancy extended"]
        result = fetch._pick_value_header(headers, "Life expectancy")
        self.assertEqual(result, "Life expectancy")

    def test_raises_on_missing_header(self):
        """If the expected header is absent, raise ValueError — never guess."""
        headers = ["Entity", "Code", "Year", "GDP per capita"]
        with self.assertRaises(ValueError) as ctx:
            fetch._pick_value_header(headers, "Life expectancy")
        self.assertIn("not found", str(ctx.exception))

    def test_raises_on_ambiguous_substring_match(self):
        """Multiple substring matches must raise, not guess."""
        headers = [
            "Entity", "Code", "Year",
            "Life expectancy at birth",
            "Life expectancy at age 65",
        ]
        with self.assertRaises(ValueError) as ctx:
            fetch._pick_value_header(headers, "Life expectancy")
        self.assertIn("Ambiguous", str(ctx.exception))

    def test_owid_region_column_excluded_from_candidates(self):
        """The 'World region according to OWID' column must be excluded."""
        headers = [
            "Entity", "Code", "Year",
            "World region according to OWID",
            "GDP per capita",
        ]
        result = fetch._pick_value_header(headers, "GDP per capita")
        self.assertEqual(result, "GDP per capita")

    def test_fetch_country_entry_raises_without_value_header_in_entry(self):
        """If the manifest entry lacks value_header, fail loudly."""
        entry = _minimal_entry()
        del entry["value_header"]
        raw = _make_owid_csv("My Value", [["United States", "USA", "2020", "1.5"]])
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_country_entry(entry, raw)
        self.assertIn("value_header", str(ctx.exception))

    def test_fetch_country_entry_raises_on_schema_drift(self):
        """If the CSV no longer has the expected header, fail loudly."""
        entry = _minimal_entry(value_header="Old Column Name")
        raw = _make_owid_csv("New Column Name", [["United States", "USA", "2020", "1.5"]])
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_country_entry(entry, raw)
        self.assertIn("Old Column Name", str(ctx.exception))

    def test_fetch_country_entry_succeeds_with_matching_header(self):
        """Happy path: correct value_header in manifest yields tidy rows."""
        entry = _minimal_entry(value_header="Life expectancy", value_col="life_expectancy")
        raw = _make_owid_csv("Life expectancy", [
            ["United States", "USA", "2020", "78.5"],
            ["France", "FRA", "2020", "82.1"],
        ])
        headers, rows, coverage = fetch.fetch_country_entry(entry, raw)
        self.assertEqual(headers[-1], "life_expectancy")
        self.assertEqual(coverage["rows"], 2)
        self.assertEqual(coverage["distinct_iso3"], 2)


# ---------------------------------------------------------------------------
# Test 5: http_get size cap
# ---------------------------------------------------------------------------

class TestHttpGetSizeCap(unittest.TestCase):

    def _make_mock_response(self, content: bytes):
        """Return a mock context-manager response that reads chunks of content."""
        resp = MagicMock()
        # Simulate chunked read: first call returns content, then b""
        chunk_size = 65536
        chunks = [content[i:i+chunk_size] for i in range(0, len(content), chunk_size)]
        chunks.append(b"")
        resp.read.side_effect = chunks
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    def test_raises_when_response_exceeds_cap(self):
        """http_get must raise ValueError when the response body exceeds MAX_RESPONSE_MB."""
        # Write just over the cap
        big_content = b"x" * (fetch._MAX_RESPONSE_BYTES + 1)
        mock_resp = self._make_mock_response(big_content)

        with patch("catalog.fetch.urllib.request.urlopen", return_value=mock_resp):
            with self.assertRaises(ValueError) as ctx:
                fetch.http_get("https://example.com/big.csv")
            self.assertIn("size cap", str(ctx.exception))

    def test_succeeds_when_response_under_cap(self):
        """http_get must succeed for responses within the size cap."""
        small_content = b"Entity,Code,Year,Value\nUSA,USA,2020,1.0\n"
        mock_resp = self._make_mock_response(small_content)

        with patch("catalog.fetch.urllib.request.urlopen", return_value=mock_resp):
            result = fetch.http_get("https://example.com/small.csv")
        self.assertEqual(result, small_content)

    def test_exactly_at_cap_succeeds(self):
        """A response exactly at the cap (not exceeding it) must succeed."""
        # Exactly at the cap: total == _MAX_RESPONSE_BYTES after all chunks
        # One chunk of exactly the cap size
        content = b"a" * fetch._MAX_RESPONSE_BYTES
        mock_resp = self._make_mock_response(content)

        with patch("catalog.fetch.urllib.request.urlopen", return_value=mock_resp):
            result = fetch.http_get("https://example.com/edge.csv")
        self.assertEqual(len(result), fetch._MAX_RESPONSE_BYTES)


# ---------------------------------------------------------------------------
# Test 6: integration — fetch_country_entry produces canonical tidy output
# ---------------------------------------------------------------------------

class TestFetchCountryEntry(unittest.TestCase):

    def test_fips_zero_padded_and_iso3_upper(self):
        """iso3 must be upper-case; m49 must be zero-padded."""
        entry = _minimal_entry(value_header="Life expectancy", value_col="life_expectancy")
        raw = _make_owid_csv("Life expectancy", [
            ["Afghanistan", "AFG", "2020", "65.0"],
        ])
        headers, rows, coverage = fetch.fetch_country_entry(entry, raw)
        iso3_col = headers.index("iso3")
        m49_col = headers.index("m49")
        self.assertEqual(rows[0][iso3_col], "AFG")
        # AFG -> M49=4 -> zero-padded "004"
        self.assertEqual(rows[0][m49_col], "004")

    def test_owid_aggregate_regions_dropped(self):
        """OWID aggregate region rows (no valid ISO3 code) must be dropped."""
        entry = _minimal_entry(value_header="Life expectancy", value_col="life_expectancy")
        raw = _make_owid_csv("Life expectancy", [
            ["World", "OWID_WRL", "2020", "72.0"],
            ["United States", "USA", "2020", "78.5"],
        ])
        _, rows, coverage = fetch.fetch_country_entry(entry, raw)
        iso3_values = [r[0] for r in rows]
        self.assertNotIn("OWID_WRL", iso3_values)
        self.assertIn("USA", iso3_values)
        self.assertEqual(coverage["rows"], 1)

    def test_empty_value_rows_skipped(self):
        """Rows with empty year or value must be skipped."""
        entry = _minimal_entry(value_header="Life expectancy", value_col="life_expectancy")
        raw = _make_owid_csv("Life expectancy", [
            ["United States", "USA", "", "78.5"],  # no year
            ["France", "FRA", "2020", ""],          # no value
            ["Germany", "DEU", "2020", "81.0"],     # valid
        ])
        _, rows, coverage = fetch.fetch_country_entry(entry, raw)
        self.assertEqual(coverage["rows"], 1)
        self.assertEqual(rows[0][0], "DEU")


# ---------------------------------------------------------------------------
# Test 7: inhabited dependent territories now carry their UN M49 code
# ---------------------------------------------------------------------------

class TestDependentTerritoryM49(unittest.TestCase):
    """OWID emits inhabited dependent territories (Puerto Rico, Greenland, Aruba,
    etc.) as their own ISO3 rows. They must map to their official UN M49 numeric
    code so they (a) join a world choropleth and (b) keep integrity's row-provenance
    key non-blank. Codes verified against the UN M49 / ISO-3166 numeric standard."""

    # (iso3, expected M49 as stored in the dict, expected zero-padded emit form)
    SAMPLE = [
        ("PRI", "630", "630"),   # Puerto Rico
        ("GRL", "304", "304"),   # Greenland
        ("ABW", "533", "533"),   # Aruba
        ("ASM", "16", "016"),    # American Samoa (M49 < 100 -> padded)
        ("BMU", "60", "060"),    # Bermuda
        ("VGB", "92", "092"),    # British Virgin Islands
        ("GUM", "316", "316"),   # Guam
        ("FRO", "234", "234"),   # Faroe Islands
        ("NCL", "540", "540"),   # New Caledonia
    ]

    def test_dict_contains_verified_codes(self):
        for iso3, stored, _ in self.SAMPLE:
            self.assertIn(iso3, fetch.ISO3_TO_M49,
                          f"{iso3} should now be mapped in ISO3_TO_M49")
            self.assertEqual(fetch.ISO3_TO_M49[iso3], stored,
                             f"{iso3} should map to UN M49 {stored}")

    def test_fetch_country_entry_emits_padded_m49_for_territories(self):
        """fetch_country_entry must emit a non-blank, zero-padded 3-digit m49 for
        a dependent-territory row."""
        entry = _minimal_entry(value_header="Life expectancy", value_col="life_expectancy")
        raw = _make_owid_csv("Life expectancy", [
            ["Puerto Rico", "PRI", "2020", "80.0"],
            ["American Samoa", "ASM", "2020", "73.0"],
            ["Greenland", "GRL", "2020", "71.0"],
        ])
        headers, rows, coverage = fetch.fetch_country_entry(entry, raw)
        iso3_col = headers.index("iso3")
        m49_col = headers.index("m49")
        emitted = {r[iso3_col]: r[m49_col] for r in rows}
        self.assertEqual(emitted["PRI"], "630")
        self.assertEqual(emitted["ASM"], "016")  # padded from 16
        self.assertEqual(emitted["GRL"], "304")
        # Every emitted m49 here is non-blank and 3 chars wide.
        for iso3, m49 in emitted.items():
            self.assertTrue(m49 and len(m49) == 3,
                            f"{iso3} emitted blank/short m49 {m49!r}")
        self.assertEqual(coverage["m49_unmapped"], 0)


# ---------------------------------------------------------------------------
# Test 8: us_county grain — roster fetch, 5-digit FIPS, dispatch routing
# ---------------------------------------------------------------------------

class TestFetchCountyEntry(unittest.TestCase):
    """The us_county path mirrors us_state but iterates ONE state's county roster,
    emits a 5-digit zero-padded county FIPS, and tidies to [fips, county, year, value].
    All HTTP is mocked so the test never touches the network."""

    def _make_county_entry(self, eid="ca-county-test", state_fips="06"):
        return {
            "id": eid,
            "entity_grain": "us_county",
            "join_keys": ["fips", "year"],
            "state_fips": state_fips,
            "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=LAUCN{FIPS}0000000003A",
            "value_columns": ["unemployment_rate"],
            "cadence": "annual",
        }

    def test_county_parse_yields_5digit_fips_and_tidy_shape(self):
        """fetch_county_entry emits [fips, county, year, value] with 5-digit FIPS and
        the {FIPS} template is substituted with each roster county's 5-digit code."""
        # Annual FRED CSV: one obs per year (date YYYY-01-01).
        fred = _make_fred_csv(
            "LAUCN0000", [["1990-01-01", "5.9"], ["1991-01-01", "8.0"]])
        seen_urls = []

        def fake_http_get(url, timeout=60):
            seen_urls.append(url)
            return fred

        with patch("catalog.fetch.http_get", side_effect=fake_http_get), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            headers, rows, coverage = fetch.fetch_county_entry(self._make_county_entry())

        self.assertEqual(headers, ["fips", "county", "year", "unemployment_rate"])
        # Every emitted fips is a 5-digit zero-padded string.
        for r in rows:
            self.assertEqual(len(r[0]), 5, f"fips {r[0]!r} should be 5 chars")
            self.assertTrue(r[0].isdigit())
            self.assertTrue(r[0].startswith("06"))
        # CA roster has 58 counties; all succeeded.
        self.assertEqual(coverage["counties_ok"], 58)
        self.assertEqual(coverage["counties_total"], 58)
        self.assertEqual(coverage["distinct_fips"], 58)
        # The {FIPS} template was substituted with the real 5-digit codes.
        self.assertTrue(any("LAUCN06037" in u for u in seen_urls),
                        "Los Angeles 06037 should be fetched")
        self.assertFalse(any("{FIPS}" in u for u in seen_urls),
                         "template placeholder must be fully substituted")
        # A specific tidy row carries the verbatim annual value.
        la_1990 = next(r for r in rows if r[0] == "06037" and r[2] == "1990")
        self.assertEqual(la_1990[1], "Los Angeles")
        self.assertEqual(la_1990[3], 5.9)

    def test_county_raises_below_coverage_threshold(self):
        """fetch_county_entry must raise when too few counties succeed."""
        fred = _make_fred_csv("LAUCN0000", [["1990-01-01", "5.9"]])

        def fake_http_get(url, timeout=60):
            # Only Los Angeles (06037) succeeds; all others fail.
            if "LAUCN06037" in url:
                return fred
            raise urllib.error.URLError("simulated timeout")

        import urllib.error
        # Patch time.sleep so the transient-retry back-off doesn't actually wait.
        with patch("catalog.fetch.http_get", side_effect=fake_http_get), \
             patch("catalog.fetch.time.sleep"), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            with self.assertRaises(ValueError) as ctx:
                fetch.fetch_county_entry(self._make_county_entry())
            self.assertIn("coverage too low", str(ctx.exception).lower())

    def test_county_raises_without_state_fips(self):
        """A us_county entry missing state_fips must fail loudly."""
        entry = self._make_county_entry()
        del entry["state_fips"]
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_county_entry(entry)
        self.assertIn("state_fips", str(ctx.exception))

    def test_county_raises_on_unknown_state_fips(self):
        """A state with no embedded roster must fail loudly, not silently emit 0 rows."""
        entry = self._make_county_entry(state_fips="99")
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_county_entry(entry)
        self.assertIn("roster", str(ctx.exception).lower())

    def test_process_entry_routes_us_county_to_fetch_county_entry(self):
        """process_entry must dispatch entity_grain 'us_county' to fetch_county_entry
        and write the templated multi-fetch .raw marker (like the us_state branch)."""
        entry = self._make_county_entry()
        fake_cov = {"rows": 2, "counties_ok": 58, "counties_total": 58,
                    "counties_failed": [], "distinct_fips": 58, "success_rate": 1.0}
        fake_out = (["fips", "county", "year", "unemployment_rate"],
                    [["06037", "Los Angeles", "1990", 5.9]], fake_cov)
        with tempfile.TemporaryDirectory() as td:
            with patch.object(fetch, "DATA_DIR", Path(td)), \
                 patch("catalog.fetch.fetch_county_entry", return_value=fake_out) as mock_cty:
                result = fetch.process_entry(entry)
            mock_cty.assert_called_once()
            # The templated multi-fetch marker .raw was written.
            raw = Path(td, "ca-county-test.raw").read_text()
            self.assertIn("counties_ok=58/58", raw)
            self.assertIn("LAUCN{FIPS}", raw)
            self.assertEqual(result["coverage"]["counties_ok"], 58)

    def test_california_roster_matches_geometry_count(self):
        """The embedded CA roster must hold all 58 counties, each a unique 5-digit
        FIPS under the '06' prefix with a non-empty name."""
        roster = fetch.COUNTY_ROSTERS["06"]
        self.assertEqual(len(roster), 58)
        fips_set = {f for f, _ in roster}
        self.assertEqual(len(fips_set), 58, "FIPS must be unique")
        for fips5, name in roster:
            self.assertEqual(len(fips5), 5)
            self.assertTrue(fips5.startswith("06"))
            self.assertTrue(name and name.strip())


class TestHttpGetRetry(unittest.TestCase):
    """http_get_retry: bounded retry + exponential back-off on TRANSIENT failures
    only (HTTP 429 / 5xx / connection-timeout URLErrors); permanent 4xx-other and
    non-HTTP errors are re-raised immediately. time.sleep is patched so no test waits.
    """

    @staticmethod
    def _http_error(code: int, headers=None):
        import urllib.error
        return urllib.error.HTTPError(
            url="https://fred/x", code=code, msg="err", hdrs=headers, fp=None)

    def test_succeeds_first_try_no_sleep(self):
        with patch("catalog.fetch.http_get", return_value=b"ok") as g, \
             patch("catalog.fetch.time.sleep") as slp:
            self.assertEqual(fetch.http_get_retry("u"), b"ok")
        self.assertEqual(g.call_count, 1)
        slp.assert_not_called()

    def test_retries_transient_5xx_then_succeeds(self):
        attempts = {"n": 0}

        def flaky(url, timeout=60, user_agent=None):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise self._http_error(503)
            return b"recovered"

        with patch("catalog.fetch.http_get", side_effect=flaky), \
             patch("catalog.fetch.time.sleep") as slp:
            self.assertEqual(fetch.http_get_retry("u", max_attempts=3), b"recovered")
        self.assertEqual(attempts["n"], 3)
        self.assertEqual(slp.call_count, 2)  # one wait before each of the 2 retries

    def test_retries_429_rate_limit(self):
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(429)) as g, \
             patch("catalog.fetch.time.sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=3)
        self.assertEqual(g.call_count, 3)  # all attempts exhausted

    def test_retries_url_error_timeout(self):
        with patch("catalog.fetch.http_get",
                   side_effect=urllib.error.URLError("timed out")) as g, \
             patch("catalog.fetch.time.sleep"):
            with self.assertRaises(urllib.error.URLError):
                fetch.http_get_retry("u", max_attempts=3)
        self.assertEqual(g.call_count, 3)

    def test_no_retry_on_404(self):
        """A permanent 4xx-other (404) is re-raised on the first try, never retried."""
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(404)) as g, \
             patch("catalog.fetch.time.sleep") as slp:
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=3)
        self.assertEqual(g.call_count, 1)
        slp.assert_not_called()

    def test_no_retry_on_403(self):
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(403)) as g, \
             patch("catalog.fetch.time.sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=3)
        self.assertEqual(g.call_count, 1)

    def test_no_retry_on_value_error(self):
        """A non-HTTP error (e.g. the size-cap / parse ValueError) is permanent."""
        with patch("catalog.fetch.http_get",
                   side_effect=ValueError("size cap")) as g, \
             patch("catalog.fetch.time.sleep"):
            with self.assertRaises(ValueError):
                fetch.http_get_retry("u", max_attempts=3)
        self.assertEqual(g.call_count, 1)

    def test_backoff_is_exponential_and_capped(self):
        waits = []
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(500)), \
             patch("catalog.fetch.time.sleep", side_effect=lambda s: waits.append(s)), \
             patch.object(fetch, "RETRY_BACKOFF_BASE_SEC", 1.0), \
             patch.object(fetch, "RETRY_BACKOFF_MAX_SEC", 8.0):
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=5)
        # base*2^0, base*2^1, base*2^2, base*2^3 -> 1,2,4,8 (capped at 8)
        self.assertEqual(waits, [1.0, 2.0, 4.0, 8.0])

    def test_retry_after_header_overrides_backoff(self):
        hdrs = {"Retry-After": "5"}
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(429, headers=hdrs)), \
             patch("catalog.fetch.time.sleep", side_effect=lambda s: waits.append(s)), \
             patch.object(fetch, "RETRY_BACKOFF_BASE_SEC", 1.0), \
             patch.object(fetch, "RETRY_BACKOFF_MAX_SEC", 8.0):
            waits = []
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=3)
        # Retry-After=5 wins over computed back-off (1, then 2).
        self.assertEqual(waits, [5.0, 5.0])

    def test_retry_after_capped_at_max(self):
        hdrs = {"Retry-After": "999"}
        with patch("catalog.fetch.http_get",
                   side_effect=self._http_error(503, headers=hdrs)), \
             patch("catalog.fetch.time.sleep", side_effect=lambda s: waits.append(s)), \
             patch.object(fetch, "RETRY_BACKOFF_MAX_SEC", 8.0):
            waits = []
            with self.assertRaises(urllib.error.HTTPError):
                fetch.http_get_retry("u", max_attempts=2)
        self.assertEqual(waits, [8.0])  # 999 clamped to the cap


if __name__ == "__main__":
    unittest.main()
