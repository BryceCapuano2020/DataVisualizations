#!/usr/bin/env python3
"""Tests for catalog/derive.py::historical_percentile_from_rows — the DESCRIPTIVE percentile-rank
primitive the integrity gate recomputes against.

historical_percentile reports where a single observed value sits within the historical
distribution of one numeric column — the midrank (Hazen) percentile rank
(#{v<observed} + 0.5*#{v==observed}) / N. Strictly descriptive: these tests assert the
arithmetic (including the half-credit tie handling), the observed default (last numeric row),
the drop-missing discipline, determinism, and the degenerate guard — never a causal claim.
Pure-stdlib unittest.
"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import historical_percentile_from_rows


def _rows(values):
    return [{"move": v} for v in values]


class TestHistoricalPercentileCore(unittest.TestCase):

    def test_hand_computed_no_ties(self):
        # vals [1,2,3,4,5], observed=4 -> (3 below + 0.5*1 equal)/5 = 0.7
        out = historical_percentile_from_rows(_rows([1, 2, 3, 4, 5]), "move", observed=4)
        self.assertIsNotNone(out)
        self.assertEqual(out["move_field"], "move")
        self.assertEqual(out["n"], 5)
        self.assertEqual(out["observed"], 4.0)
        self.assertAlmostEqual(out["percentile_rank"], 0.7, places=12)
        self.assertEqual(out["min"], 1.0)
        self.assertEqual(out["max"], 5.0)

    def test_hand_computed_top_value(self):
        # observed=5 -> (4 below + 0.5*1)/5 = 0.9
        out = historical_percentile_from_rows(_rows([1, 2, 3, 4, 5]), "move", observed=5)
        self.assertAlmostEqual(out["percentile_rank"], 0.9, places=12)

    def test_ties_get_half_credit(self):
        # [1,2,2,2,3] observed=2 -> (1 below + 0.5*3 equal)/5 = 0.5
        out = historical_percentile_from_rows(_rows([1, 2, 2, 2, 3]), "move", observed=2)
        self.assertAlmostEqual(out["percentile_rank"], 0.5, places=12)

    def test_observed_defaults_to_last_numeric_row(self):
        # No explicit observed -> use the last row's move value (3).
        # [1,2,3] observed=3 -> (2 below + 0.5*1)/3 = 2.5/3
        out = historical_percentile_from_rows(_rows([1, 2, 3]), "move")
        self.assertEqual(out["observed"], 3.0)
        self.assertAlmostEqual(out["percentile_rank"], 2.5 / 3.0, places=12)

    def test_observed_default_skips_trailing_missing(self):
        # The last row's move is missing -> default observed is the last CLEAN value (2).
        rows = [{"move": 1}, {"move": 2}, {"move": None}]
        out = historical_percentile_from_rows(rows, "move")
        self.assertEqual(out["n"], 2)  # missing dropped from the distribution too
        self.assertEqual(out["observed"], 2.0)
        # vals [1,2] observed=2 -> (1 + 0.5)/2 = 0.75
        self.assertAlmostEqual(out["percentile_rank"], 0.75, places=12)

    def test_drops_missing_and_non_numeric(self):
        rows = [
            {"move": 10.0},
            {"move": None},          # missing -> dropped
            {"move": "not-a-num"},   # non-numeric -> dropped
            {"move": ""},            # blank -> dropped
            {"move": 30.0},
        ]
        out = historical_percentile_from_rows(rows, "move", observed=30.0)
        self.assertEqual(out["n"], 2)
        # vals [10,30] observed=30 -> (1 + 0.5)/2 = 0.75
        self.assertAlmostEqual(out["percentile_rank"], 0.75, places=12)

    def test_numeric_string_values_coerce(self):
        out = historical_percentile_from_rows(_rows(["1", "2", "3", "4"]), "move", observed="3")
        self.assertEqual(out["n"], 4)
        self.assertEqual(out["observed"], 3.0)
        # [1,2,3,4] observed=3 -> (2 + 0.5)/4 = 0.625
        self.assertAlmostEqual(out["percentile_rank"], 0.625, places=12)

    def test_determinism(self):
        rows = _rows([5, 3, 1, 4, 2])
        a = historical_percentile_from_rows(rows, "move", observed=4)
        b = historical_percentile_from_rows(rows, "move", observed=4)
        self.assertEqual(a, b)

    def test_none_when_fewer_than_two_values(self):
        self.assertIsNone(historical_percentile_from_rows(_rows([5]), "move", observed=5))
        self.assertIsNone(historical_percentile_from_rows([], "move", observed=5))

    def test_none_when_default_observed_has_no_numeric_row(self):
        # N>=2 is impossible without numeric rows, but guard the empty/all-missing case.
        rows = [{"move": None}, {"move": "x"}]
        self.assertIsNone(historical_percentile_from_rows(rows, "move"))


if __name__ == "__main__":
    unittest.main()
