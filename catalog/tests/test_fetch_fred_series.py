#!/usr/bin/env python3
"""Tests for the national fred_series fetch path in catalog/fetch.py.

All tests are pure-stdlib unittest and run WITHOUT network access: every HTTP
call is patched via patch("catalog.fetch.http_get", side_effect=...) to return a
fake FRED single-series CSV byte string. Mirrors the fixture pattern in
test_fetch_stooq.py.
"""

import csv
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Ensure the repo root is importable so `from catalog.fetch import ...` works
# regardless of where pytest/unittest is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_fred_csv(series_id: str, rows: list[list]) -> bytes:
    """Build a minimal FRED single-series CSV.

    Header is `observation_date,<SERIESID>`. Each row in `rows` is
    [observation_date, value] (value may be a string like '.' or '' to model
    FRED's missing markers).
    """
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["observation_date", series_id])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# fetch_fred_series — tidy shape, parsing, sorting
# ---------------------------------------------------------------------------

class TestFetchFredSeries(unittest.TestCase):

    def test_tidy_shape_sorted_ascending_full_dates_and_typed(self):
        """Headers exactly [series_id, date, value]; rows sorted ascending by date;
        value parsed as float; series_id upper-cased; the FULL ISO date is kept."""
        # Deliberately out of order so the ascending sort is exercised.
        raw = _make_fred_csv("DGS10", [
            ["2020-01-03", "1.85"],
            ["2020-01-01", "1.92"],
            ["2020-01-02", "1.88"],
        ])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            headers, rows, coverage = fetch.fetch_fred_series("dgs10")

        self.assertEqual(headers, ["series_id", "date", "value"])
        # Ascending by FULL date (not collapsed to year).
        self.assertEqual([r[1] for r in rows],
                         ["2020-01-01", "2020-01-02", "2020-01-03"])
        # series_id upper-cased even though input was lower.
        self.assertTrue(all(r[0] == "DGS10" for r in rows))
        # value is float.
        self.assertIsInstance(rows[0][2], float)
        self.assertEqual(rows[0][2], 1.92)
        # The id is substituted into the URL AS-GIVEN (FRED ids are case-sensitive).
        self.assertIn("id=dgs10", seen[0])
        # Coverage mirrors the fetch_stooq shape.
        self.assertEqual(coverage["rows"], 3)
        self.assertEqual(coverage["series_id"], "DGS10")
        self.assertEqual(coverage["first_date"], "2020-01-01")
        self.assertEqual(coverage["last_date"], "2020-01-03")
        self.assertIn("id=dgs10", coverage["source_url"])

    def test_blank_dot_and_nonnumeric_rows_dropped(self):
        """Rows with a blank, '.' (FRED's missing marker), or non-numeric value
        are dropped."""
        raw = _make_fred_csv("CPIAUCSL", [
            ["2020-01-01", "100.0"],
            ["2020-02-01", "."],       # FRED missing marker -> drop
            ["2020-03-01", ""],        # blank -> drop
            ["2020-04-01", "n/a"],     # non-numeric -> drop
            ["2020-05-01", "101.5"],
        ])
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            _, rows, coverage = fetch.fetch_fred_series("CPIAUCSL")
        self.assertEqual([r[1] for r in rows], ["2020-01-01", "2020-05-01"])
        self.assertEqual(coverage["rows"], 2)

    def test_all_values_missing_raises_zero_rows(self):
        """If every row's value is unusable, 0 usable rows -> ValueError."""
        raw = _make_fred_csv("CPIAUCSL", [
            ["2020-01-01", "."],
            ["2020-02-01", ""],
        ])
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            with self.assertRaises(ValueError):
                fetch.fetch_fred_series("CPIAUCSL")

    def test_no_data_rows_raises(self):
        """A header-only CSV (no data rows) raises ValueError."""
        raw = b"observation_date,CPIAUCSL\n"
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            with self.assertRaises(ValueError):
                fetch.fetch_fred_series("CPIAUCSL")

    def test_source_url_override_used_verbatim(self):
        """An explicit source_url override is fetched verbatim (not the default URL)."""
        raw = _make_fred_csv("SP500", [["2020-01-01", "3200.0"]])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            fetch.fetch_fred_series("SP500", source_url="https://example.test/override?id=SP500")
        self.assertEqual(seen, ["https://example.test/override?id=SP500"])


# ---------------------------------------------------------------------------
# _parse_fred_series_csv vs _parse_fred_csv — date granularity contrast
# ---------------------------------------------------------------------------

class TestFredDateGranularity(unittest.TestCase):

    def test_series_parser_keeps_full_date_where_annual_collapses(self):
        """On the SAME fixture, _parse_fred_series_csv keeps the full YYYY-MM-DD date
        while _parse_fred_csv collapses each observation to its year."""
        raw = _make_fred_csv("DGS10", [
            ["2020-01-15", "1.80"],
            ["2020-06-15", "0.70"],
        ])
        series_obs = fetch._parse_fred_series_csv(raw)
        annual_obs = fetch._parse_fred_csv(raw)
        # Date-level path keeps the full ISO date.
        self.assertEqual([o[0] for o in series_obs], ["2020-01-15", "2020-06-15"])
        # Annual path collapses to the year only.
        self.assertEqual([o[0] for o in annual_obs], ["2020", "2020"])


# ---------------------------------------------------------------------------
# fetch_fred_series_entry — manifest-driven wrapper dispatch
# ---------------------------------------------------------------------------

class TestFetchFredSeriesEntry(unittest.TestCase):

    def _make_entry(self, series_id="DGS10",
                    source_url="https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"):
        return {
            "id": "fred-dgs10",
            "entity_grain": "fred_series",
            "join_keys": ["series_id", "date"],
            "source_url": source_url,
            "value_columns": ["value"],
            "cadence": "daily",
            "series_id": series_id,
        }

    def test_dispatches_to_fetch_fred_series_via_http_get(self):
        """fetch_fred_series_entry reads entry['series_id']/source_url and returns the
        tidy fetch_fred_series output; HTTP is mocked so there is no network."""
        raw = _make_fred_csv("DGS10", [
            ["2020-01-02", "1.88"],
            ["2020-01-01", "1.92"],
        ])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            headers, rows, coverage = fetch.fetch_fred_series_entry(self._make_entry())

        self.assertEqual(headers, ["series_id", "date", "value"])
        self.assertEqual([r[1] for r in rows], ["2020-01-01", "2020-01-02"])
        self.assertEqual(coverage["series_id"], "DGS10")
        # The entry's source_url was used verbatim.
        self.assertEqual(seen, ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"])

    def test_missing_series_id_raises(self):
        """An entry without a series_id fails loudly."""
        entry = self._make_entry()
        del entry["series_id"]
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_fred_series_entry(entry)
        self.assertIn("series_id", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
