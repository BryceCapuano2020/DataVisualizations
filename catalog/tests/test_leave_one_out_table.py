#!/usr/bin/env python3
"""Tests for catalog/derive.py::leave_one_out_table — the full PER-DROPPED-UNIT point-stat
VECTOR behind the leave_one_out_influence SUMMARY.

The table is the same deterministic jackknife as leave_one_out_influence, but returns every
leave-out recompute ALIGNED to its unit (with None preserved in-place where a drop degenerates)
instead of collapsing them into a range/worst-case. The integrity gate recomputes this exact
vector element-wise by position, so the headline requirement is that the table AGREES with the
summary: same point/n/n_units, the finite values' min/max/count match the summary's loo_min/
loo_max/n_loo_ok, and the most-shifted unit (smallest-unit tie-break) matches the summary's
most_influential_index. These tests assert that agreement for a signed (pearson r) and a
magnitude (eta^2 / gini) statistic, per-row and per-entity alignment + order-independence, the
in-place null contract, the shared guards, and byte-identical determinism. Pure-stdlib unittest.
"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import leave_one_out_influence, leave_one_out_table

# Reuse the summary test's fixtures + headline-scalar adapters verbatim.
from catalog.tests.test_leave_one_out_influence import (
    _r_stat,
    _within_beta_stat,
    _eta2_stat,
    _gini_stat,
    _clean_positive_rows,
    _flip_rows,
    _two_group_rows,
    _gini_rows,
    _panel_rows,
)


def _finite(loo_values):
    return [v for v in loo_values if v is not None]


def _most_influential(table):
    """Reproduce the summary's index rule off the table: the unit with the largest |v - point|,
    ties broken toward the SMALLEST unit (units are pre-sorted, so a strict-> scan keeps it)."""
    point = table["point"]
    best_shift = -1.0
    best_unit = None
    for unit_id, v in zip(table["units"], table["loo_values"]):
        if v is None:
            continue
        shift = abs(v - point)
        if shift > best_shift:
            best_shift = shift
            best_unit = unit_id
    return best_unit


class TestTableAgreesWithSummary(unittest.TestCase):
    """The headline requirement: the vector must reduce to the same summary the gate certifies."""

    def _assert_agrees(self, rows, stat, entity_key=None):
        table = leave_one_out_table(rows, stat, entity_key=entity_key)
        infl = leave_one_out_influence(rows, stat, entity_key=entity_key)
        self.assertIsNotNone(table)
        self.assertIsNotNone(infl)
        self.assertEqual(table["point"], infl["point"])
        self.assertEqual(table["n"], infl["n"])
        self.assertEqual(table["n_units"], infl["n_units"])
        finite = _finite(table["loo_values"])
        self.assertEqual(len(finite), infl["n_loo_ok"])
        self.assertEqual(min(finite), infl["loo_min"])
        self.assertEqual(max(finite), infl["loo_max"])
        self.assertEqual(_most_influential(table), infl["most_influential_index"])

    def test_signed_pearson_r(self):
        # A signed stat with a sign-flipping outlier — exercises the influential-index agreement.
        self._assert_agrees(_flip_rows(), _r_stat("x", "y"))

    def test_magnitude_eta_squared(self):
        self._assert_agrees(_two_group_rows(), _eta2_stat("y", "g"))

    def test_magnitude_gini(self):
        self._assert_agrees(_gini_rows(), _gini_stat("v"))

    def test_per_entity_agrees(self):
        rows = _panel_rows()
        self._assert_agrees(
            rows, _within_beta_stat("ent", "y", [("x", "raw")], "x"),
            entity_key=lambda r: r["ent"])


class TestPerRowAlignment(unittest.TestCase):

    def test_units_are_positions_and_values_align(self):
        rows = _clean_positive_rows(20)
        stat = _r_stat("x", "y")
        table = leave_one_out_table(rows, stat)
        self.assertEqual(table["units"], list(range(20)))
        self.assertEqual(len(table["loo_values"]), 20)
        self.assertEqual(table["n_units"], 20)
        self.assertEqual(table["method"], "leave_one_out")
        # loo_values[i] is exactly statistic(rows without row i).
        for i in (0, 7, 19):
            expected = stat([r for j, r in enumerate(rows) if j != i])
            self.assertEqual(table["loo_values"][i], expected)


class TestPerEntityAlignment(unittest.TestCase):

    def test_units_are_sorted_entity_ids(self):
        rows = _panel_rows()
        table = leave_one_out_table(
            rows, _within_beta_stat("ent", "y", [("x", "raw")], "x"),
            entity_key=lambda r: r["ent"])
        self.assertEqual(table["units"], ["A", "B", "E"])      # sorted ids
        self.assertEqual(len(table["loo_values"]), 3)
        self.assertEqual(table["n"], 9)

    def test_order_independent(self):
        rows = _panel_rows()
        stat = _within_beta_stat("ent", "y", [("x", "raw")], "x")
        base = leave_one_out_table(rows, stat, entity_key=lambda r: r["ent"])
        rev = leave_one_out_table(
            list(reversed(rows)), stat, entity_key=lambda r: r["ent"])
        # Sorted ids => same units AND same per-unit values regardless of row order.
        self.assertEqual(base["units"], rev["units"])
        self.assertEqual(base["loo_values"], rev["loo_values"])


class TestNullPreservesAlignment(unittest.TestCase):

    def test_degenerate_drop_is_null_in_place(self):
        # eta^2 needs >= 2 groups. Group "C" is a singleton: dropping it leaves groups A & B
        # (still defined), but dropping enough leaves the recompute fine elsewhere — so we plant
        # a group that, when removed, makes the statistic undefined while >= 2 others stay finite.
        # Use pearson r with a column that goes constant only when a specific unit is dropped.
        #   rows: y = x for all but the last row; the last row holds the ONLY x-variation needed
        #   for the within-cluster... instead use a clean construction: a 2-point perfect cluster
        #   plus extras, where dropping one specific row collapses x to constant.
        # Simpler & explicit: build per-row r where dropping row 0 leaves x constant => r None.
        rows = [{"x": 0.0, "y": 0.0}]                       # the only x != 1.0
        rows += [{"x": 1.0, "y": float(i)} for i in range(1, 6)]  # x constant among these
        stat = _r_stat("x", "y")
        table = leave_one_out_table(rows, stat)
        self.assertIsNotNone(table)
        self.assertEqual(len(table["loo_values"]), len(rows))
        # Dropping row 0 leaves x all-constant => r undefined => None in place.
        self.assertIsNone(table["loo_values"][0])
        # The other drops keep some x-variation (row 0 remains) => finite.
        for k in range(1, len(rows)):
            self.assertIsNotNone(table["loo_values"][k])
        # And it still agrees with the summary (>= 2 finite, so no guard trips).
        infl = leave_one_out_influence(rows, stat)
        self.assertIsNotNone(infl)
        self.assertEqual(_finite(table["loo_values"]),
                         [v for v in table["loo_values"] if v is not None])
        self.assertEqual(len(_finite(table["loo_values"])), infl["n_loo_ok"])


class TestGuards(unittest.TestCase):

    def test_none_below_three_rows(self):
        self.assertIsNone(leave_one_out_table(
            [{"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 4.0}], _r_stat("x", "y")))

    def test_none_below_three_units(self):
        rows = ([{"ent": "A", "x": float(i), "y": float(i)} for i in range(4)] +
                [{"ent": "B", "x": float(i), "y": -float(i)} for i in range(4)])
        self.assertIsNone(leave_one_out_table(
            rows, _r_stat("x", "y"), entity_key=lambda r: r["ent"]))

    def test_none_when_point_undefined(self):
        rows = [{"x": float(i), "y": 5.0} for i in range(20)]   # constant y => r None
        self.assertIsNone(leave_one_out_table(rows, _r_stat("x", "y")))

    def test_none_when_statistic_always_degenerates(self):
        self.assertIsNone(leave_one_out_table(_clean_positive_rows(10), lambda rs: None))


class TestDeterminism(unittest.TestCase):

    def test_byte_identical(self):
        rows = _flip_rows()
        a = leave_one_out_table(rows, _r_stat("x", "y"))
        b = leave_one_out_table(rows, _r_stat("x", "y"))
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
