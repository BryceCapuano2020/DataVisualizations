#!/usr/bin/env python3
"""Tests for the Stooq ticker_date fetch path in catalog/fetch.py.

All tests are pure-stdlib unittest and run WITHOUT network access: every HTTP
call is patched via patch("catalog.fetch.http_get", side_effect=...) to return a
fake Stooq CSV byte string. Mirrors the fixture pattern in test_fetch.py.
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

def _make_stooq_csv(rows: list[list], with_volume: bool = True) -> bytes:
    """Build a minimal Stooq daily-price CSV.

    with_volume=True  -> header Date,Open,High,Low,Close,Volume
    with_volume=False -> header Date,Open,High,Low,Close (no Volume column)
    Each row in `rows` is [date, open, high, low, close, (volume)].
    """
    buf = io.StringIO()
    w = csv.writer(buf)
    if with_volume:
        w.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])
    else:
        w.writerow(["Date", "Open", "High", "Low", "Close"])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# fetch_stooq — tidy shape, parsing, sorting
# ---------------------------------------------------------------------------

class TestFetchStooq(unittest.TestCase):

    def test_tidy_shape_sorted_ascending_and_typed(self):
        """Headers exactly [ticker, date, close, volume]; rows sorted ascending by
        date; close parsed as float, volume as int, ticker lower-cased."""
        # Deliberately out of order so the ascending sort is exercised.
        raw = _make_stooq_csv([
            ["2020-01-03", "1", "2", "0.5", "1.50", "300"],
            ["2020-01-01", "1", "2", "0.5", "1.10", "100"],
            ["2020-01-02", "1", "2", "0.5", "1.20", "200"],
        ])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            headers, rows, coverage = fetch.fetch_stooq("SPY")

        self.assertEqual(headers, ["ticker", "date", "close", "volume"])
        # Ascending by date.
        self.assertEqual([r[1] for r in rows],
                         ["2020-01-01", "2020-01-02", "2020-01-03"])
        # Ticker lower-cased even though input was upper.
        self.assertTrue(all(r[0] == "spy" for r in rows))
        # close is float, volume is int.
        self.assertIsInstance(rows[0][2], float)
        self.assertEqual(rows[0][2], 1.10)
        self.assertIsInstance(rows[0][3], int)
        self.assertEqual(rows[0][3], 100)
        # Default URL lower-cases the ticker.
        self.assertIn("s=spy", seen[0])
        # Coverage mirrors the us_state shape (rows/ticker/first/last/source_url).
        self.assertEqual(coverage["rows"], 3)
        self.assertEqual(coverage["ticker"], "spy")
        self.assertEqual(coverage["first_date"], "2020-01-01")
        self.assertEqual(coverage["last_date"], "2020-01-03")
        self.assertIn("s=spy", coverage["source_url"])

    def test_no_volume_column_yields_zero_volume(self):
        """A Date,Open,High,Low,Close CSV (no Volume) parses with volume 0."""
        raw = _make_stooq_csv([
            ["2021-05-01", "1", "2", "0.5", "9.99"],
            ["2021-05-02", "1", "2", "0.5", "10.01"],
        ], with_volume=False)
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            headers, rows, coverage = fetch.fetch_stooq("qqq")
        self.assertEqual(headers, ["ticker", "date", "close", "volume"])
        self.assertEqual([r[3] for r in rows], [0, 0])
        self.assertTrue(all(isinstance(r[3], int) for r in rows))
        self.assertEqual(rows[0][2], 9.99)

    def test_no_data_body_raises(self):
        """Stooq's literal 'No data' body raises ValueError."""
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: b"No data"):
            with self.assertRaises(ValueError) as ctx:
                fetch.fetch_stooq("bogus")
        self.assertIn("no data", str(ctx.exception).lower())

    def test_empty_body_raises(self):
        """An empty response body raises ValueError."""
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: b""):
            with self.assertRaises(ValueError):
                fetch.fetch_stooq("spy")

    def test_blank_and_dash_close_rows_dropped(self):
        """Rows with a blank or '-' close (Stooq's missing markers) are dropped;
        a non-numeric close is also dropped."""
        raw = _make_stooq_csv([
            ["2020-01-01", "1", "2", "0.5", "1.10", "100"],
            ["2020-01-02", "1", "2", "0.5", "", "200"],     # blank close -> drop
            ["2020-01-03", "1", "2", "0.5", "-", "300"],     # dash close -> drop
            ["2020-01-04", "1", "2", "0.5", "n/a", "400"],   # non-numeric -> drop
            ["2020-01-05", "1", "2", "0.5", "1.50", "500"],
        ])
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            _, rows, coverage = fetch.fetch_stooq("spy")
        self.assertEqual([r[1] for r in rows], ["2020-01-01", "2020-01-05"])
        self.assertEqual(coverage["rows"], 2)

    def test_all_closes_blank_raises_zero_rows(self):
        """If every row's close is unusable, 0 usable rows -> ValueError."""
        raw = _make_stooq_csv([
            ["2020-01-01", "1", "2", "0.5", "", "100"],
            ["2020-01-02", "1", "2", "0.5", "-", "200"],
        ])
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            with self.assertRaises(ValueError) as ctx:
                fetch.fetch_stooq("spy")
        self.assertIn("0 usable rows", str(ctx.exception))

    def test_source_url_override_used_verbatim(self):
        """An explicit source_url override is fetched verbatim (not the default URL)."""
        raw = _make_stooq_csv([["2020-01-01", "1", "2", "0.5", "1.10", "100"]])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            fetch.fetch_stooq("spy", source_url="https://example.test/override?s=spy")
        self.assertEqual(seen, ["https://example.test/override?s=spy"])


# ---------------------------------------------------------------------------
# fetch_ticker_date_entry — manifest-driven wrapper dispatch
# ---------------------------------------------------------------------------

class TestFetchTickerDateEntry(unittest.TestCase):

    def _make_entry(self, ticker="spy", source_url="https://stooq.com/q/d/l/?s=spy&i=d"):
        entry = {
            "id": "stooq-spy",
            "entity_grain": "ticker_date",
            "join_keys": ["ticker", "date"],
            "source_url": source_url,
            "value_columns": ["close", "volume"],
            "cadence": "daily",
            "ticker": ticker,
        }
        return entry

    def test_dispatches_to_fetch_stooq_via_http_get(self):
        """fetch_ticker_date_entry reads entry['ticker']/source_url and returns the
        tidy fetch_stooq output; HTTP is mocked so there is no network."""
        raw = _make_stooq_csv([
            ["2020-01-02", "1", "2", "0.5", "1.20", "200"],
            ["2020-01-01", "1", "2", "0.5", "1.10", "100"],
        ])
        seen = []

        def fake_http_get(url, timeout=60):
            seen.append(url)
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            headers, rows, coverage = fetch.fetch_ticker_date_entry(self._make_entry())

        self.assertEqual(headers, ["ticker", "date", "close", "volume"])
        self.assertEqual([r[1] for r in rows], ["2020-01-01", "2020-01-02"])
        self.assertEqual(coverage["ticker"], "spy")
        # The entry's source_url was used verbatim.
        self.assertEqual(seen, ["https://stooq.com/q/d/l/?s=spy&i=d"])

    def test_missing_ticker_raises(self):
        """An entry without a ticker fails loudly."""
        entry = self._make_entry()
        del entry["ticker"]
        with self.assertRaises(ValueError) as ctx:
            fetch.fetch_ticker_date_entry(entry)
        self.assertIn("ticker", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
