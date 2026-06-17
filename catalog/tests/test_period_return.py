#!/usr/bin/env python3
"""Tests for catalog/derive.py::period_return_from_rows — the DESCRIPTIVE period-return
primitive the integrity gate recomputes against.

period_return reports the ordered %-change series of a price/level column over an ordering
column (e.g. a date) plus the total period return (last / first - 1). Strictly descriptive:
these tests assert the arithmetic, the drop-missing discipline, determinism, the
duplicate-period last-wins dedupe, the ascending sort, and the degenerate guards — never a
causal claim. Pure-stdlib unittest.
"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import period_return_from_rows


# Hand-computable fixture: prices 100 -> 110 -> 121 over three dates.
# pct_changes = [0.10, 0.10]; total return = 121/100 - 1 = 0.21.
def _three_dates():
    return [
        {"date": "2024-01-01", "price": 100.0},
        {"date": "2024-02-01", "price": 110.0},
        {"date": "2024-03-01", "price": 121.0},
    ]


class TestPeriodReturnCore(unittest.TestCase):

    def test_hand_computed_arithmetic(self):
        out = period_return_from_rows(_three_dates(), "price", "date")
        self.assertIsNotNone(out)
        self.assertEqual(out["n"], 3)
        self.assertEqual(out["first_period"], "2024-01-01")
        self.assertEqual(out["last_period"], "2024-03-01")
        self.assertEqual(out["first_price"], 100.0)
        self.assertEqual(out["last_price"], 121.0)
        self.assertAlmostEqual(out["total_return"], 0.21, places=12)
        self.assertEqual(len(out["returns"]), 2)
        self.assertAlmostEqual(out["returns"][0]["pct_change"], 0.10, places=12)
        self.assertAlmostEqual(out["returns"][1]["pct_change"], 0.10, places=12)
        self.assertEqual(out["returns"][0]["date"], "2024-02-01")
        self.assertEqual(out["returns"][1]["date"], "2024-03-01")

    def test_determinism(self):
        rows = _three_dates()
        a = period_return_from_rows(rows, "price", "date")
        b = period_return_from_rows(rows, "price", "date")
        self.assertEqual(a, b)

    def test_unsorted_input_is_sorted(self):
        # Same data shuffled out of chronological order -> identical result.
        rows = [
            {"date": "2024-03-01", "price": 121.0},
            {"date": "2024-01-01", "price": 100.0},
            {"date": "2024-02-01", "price": 110.0},
        ]
        out = period_return_from_rows(rows, "price", "date")
        self.assertEqual(out["first_period"], "2024-01-01")
        self.assertEqual(out["last_period"], "2024-03-01")
        self.assertAlmostEqual(out["total_return"], 0.21, places=12)

    def test_duplicate_period_last_wins(self):
        # Two rows share 2024-02-01; the LAST one (price 110) wins, the earlier (999) is dropped.
        rows = [
            {"date": "2024-01-01", "price": 100.0},
            {"date": "2024-02-01", "price": 999.0},
            {"date": "2024-02-01", "price": 110.0},
            {"date": "2024-03-01", "price": 121.0},
        ]
        out = period_return_from_rows(rows, "price", "date")
        self.assertEqual(out["n"], 3)  # three distinct periods
        self.assertAlmostEqual(out["returns"][0]["pct_change"], 0.10, places=12)
        self.assertAlmostEqual(out["total_return"], 0.21, places=12)

    def test_drops_missing_price_and_period(self):
        rows = [
            {"date": "2024-01-01", "price": 100.0},
            {"date": "2024-02-01", "price": None},       # missing price -> dropped
            {"date": "", "price": 200.0},                # blank period -> dropped
            {"date": "2024-03-01", "price": "not-a-num"},  # non-numeric price -> dropped
            {"date": "2024-04-01", "price": 110.0},
        ]
        out = period_return_from_rows(rows, "price", "date")
        self.assertEqual(out["n"], 2)
        self.assertEqual(out["first_period"], "2024-01-01")
        self.assertEqual(out["last_period"], "2024-04-01")
        self.assertAlmostEqual(out["total_return"], 0.10, places=12)

    def test_numeric_string_prices_coerce(self):
        rows = [
            {"date": "2024-01-01", "price": "100"},
            {"date": "2024-02-01", "price": "121"},
        ]
        out = period_return_from_rows(rows, "price", "date")
        self.assertAlmostEqual(out["total_return"], 0.21, places=12)

    def test_none_when_fewer_than_two_periods(self):
        self.assertIsNone(period_return_from_rows(
            [{"date": "2024-01-01", "price": 100.0}], "price", "date"))
        self.assertIsNone(period_return_from_rows([], "price", "date"))

    def test_none_on_zero_prior_price(self):
        # A zero price at an interior period makes the NEXT step's %-change undefined.
        rows = [
            {"date": "2024-01-01", "price": 100.0},
            {"date": "2024-02-01", "price": 0.0},
            {"date": "2024-03-01", "price": 50.0},
        ]
        self.assertIsNone(period_return_from_rows(rows, "price", "date"))

    def test_none_on_zero_first_price(self):
        rows = [
            {"date": "2024-01-01", "price": 0.0},
            {"date": "2024-02-01", "price": 50.0},
        ]
        self.assertIsNone(period_return_from_rows(rows, "price", "date"))


if __name__ == "__main__":
    unittest.main()
