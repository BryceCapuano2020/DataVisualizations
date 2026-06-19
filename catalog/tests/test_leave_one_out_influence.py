#!/usr/bin/env python3
"""Tests for catalog/derive.py::leave_one_out_influence — the DETERMINISTIC jackknife
influence wrapper the integrity gate recomputes against.

leave_one_out_influence is the sibling of bootstrap_ci: same `statistic: rows -> scalar|None`
contract, but it recomputes the HEADLINE scalar with each single observation (or, optionally,
each whole ENTITY) removed and reports robustness — the worst-case shift, which point caused
it, and whether the SIGN survives dropping any one observation. It is exhaustive and
order-independent (no RNG), so two calls on identical rows return byte-identical summaries —
the property that lets the gate reproduce it. These tests assert: the point matches the
full-sample core; a planted outlier that FLIPS a correlation's sign is caught (sign_stable
False, right index flagged); a clean dataset is sign_stable True with a small shift;
row-order independence; the entity leave-out option; the degenerate/None contract; and that it
wraps pearson r, a regression beta, eta^2, gini, period_return, and historical_percentile.
Strictly descriptive — a sensitivity fact, never a causal claim. Pure-stdlib unittest.
"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import (
    leave_one_out_influence,
    regress_from_rows,
    within_regress_from_rows,
    eta_squared_from_rows,
    gini_from_rows,
    period_return_from_rows,
    historical_percentile_from_rows,
)
from catalog.join import _pearson


# --- Headline-scalar adapters (the exact `statistic` contract). ---

def _r_stat(field_x, field_y):
    def stat(rows):
        try:
            xs = [float(r[field_x]) for r in rows]
            ys = [float(r[field_y]) for r in rows]
        except (KeyError, TypeError, ValueError):
            return None
        return _pearson(xs, ys)
    return stat


def _beta_stat(outcome, specs, field):
    def stat(rows):
        core = regress_from_rows(rows, outcome, specs)
        if core is None:
            return None
        return core["predictors"][field]["beta_std"]
    return stat


def _within_beta_stat(entity, outcome, specs, field):
    def stat(rows):
        core = within_regress_from_rows(rows, entity, outcome, specs)
        if core is None:
            return None
        return core["predictors"][field]["beta_std"]
    return stat


def _eta2_stat(outcome, group):
    def stat(rows):
        core = eta_squared_from_rows(rows, outcome, group)
        return None if core is None else core["eta_squared"]
    return stat


def _gini_stat(field):
    return lambda rows: gini_from_rows(rows, field)


def _period_return_stat(price, period):
    def stat(rows):
        core = period_return_from_rows(rows, price, period)
        return None if core is None else core["total_return"]
    return stat


def _percentile_stat(move, observed):
    def stat(rows):
        core = historical_percentile_from_rows(rows, move, observed=observed)
        return None if core is None else core["percentile_rank"]
    return stat


# --- Fixtures. ---

def _clean_positive_rows(n=20):
    """A tight positive line y = 2x: dropping any one point leaves r ~= 1, sign stable."""
    return [{"x": float(i), "y": 2.0 * i} for i in range(n)]


def _flip_rows():
    """A small cluster with a strong POSITIVE trend, plus ONE far outlier that drags the overall
    correlation NEGATIVE. Full-sample r < 0; removing the outlier (last row) makes r > 0 — so the
    sign is NOT stable and the most-influential point is the outlier's index."""
    rows = [{"x": float(i), "y": float(i)} for i in range(8)]   # perfect +1 within the cluster
    rows.append({"x": 100.0, "y": -500.0})                      # the sign-flipping outlier
    return rows


def _two_group_rows():
    rows = [{"y": float(v), "g": "A"} for v in (1, 2, 3)]
    rows += [{"y": float(v), "g": "B"} for v in (5, 6, 7)]
    return rows


def _gini_rows():
    return [{"v": float(v)} for v in (1, 1, 2, 3, 5, 8, 13, 21)]


def _price_rows(n=12):
    rows = []
    p = 100.0
    for i in range(n):
        p *= 1.0 + (0.01 if i % 2 else 0.03)
        rows.append({"date": f"2024-{i + 1:02d}-01", "price": p})
    return rows


def _move_rows():
    return [{"move": float(v)} for v in (-3, -1, 0, 0, 1, 2, 2, 4, 5, 9)]


def _panel_rows():
    """Three entities x three years; entity E is an outlier whose removal moves the
    within-entity slope. Used to exercise the entity leave-out option."""
    rows = []
    for ent, base in (("A", 0.0), ("B", 10.0), ("E", 50.0)):
        for t, x in enumerate((1.0, 2.0, 3.0)):
            slope = 2.0 if ent != "E" else -2.0
            rows.append({"ent": ent, "x": x, "y": base + slope * x})
    return rows


class TestLOOContract(unittest.TestCase):

    def test_point_matches_full_sample_core(self):
        rows = _clean_positive_rows(20)
        out = leave_one_out_influence(rows, _r_stat("x", "y"))
        self.assertIsNotNone(out)
        self.assertEqual(out["point"], _r_stat("x", "y")(rows))
        self.assertEqual(out["n"], 20)
        self.assertEqual(out["n_units"], 20)
        self.assertEqual(out["method"], "leave_one_out")

    def test_clean_data_sign_stable_small_shift(self):
        # A clean NEGATIVE line: every loo r is ~-1, so the sign survives and (because the value
        # is itself negative) sign_meaningful is True — sign_stable genuinely informs here.
        rows = [{"x": float(i), "y": -2.0 * i} for i in range(20)]
        out = leave_one_out_influence(rows, _r_stat("x", "y"))
        self.assertTrue(out["sign_stable"])
        self.assertTrue(out["sign_meaningful"])
        self.assertLess(out["max_abs_shift"], 0.01)
        self.assertLessEqual(out["loo_min"], out["point"])
        self.assertLessEqual(out["point"], out["loo_max"])

    def test_sign_meaningful_false_when_no_negative_observed(self):
        # An all-positive clean correlation: no negative value is ever reached, so we honestly
        # report sign_meaningful False even though the statistic is signed in principle.
        out = leave_one_out_influence(_clean_positive_rows(20), _r_stat("x", "y"))
        self.assertTrue(out["sign_stable"])
        self.assertFalse(out["sign_meaningful"])

    def test_planted_outlier_flips_sign(self):
        rows = _flip_rows()
        stat = _r_stat("x", "y")
        point = stat(rows)
        self.assertLess(point, 0.0)                       # full-sample correlation is NEGATIVE
        out = leave_one_out_influence(rows, stat)
        self.assertFalse(out["sign_stable"])              # a single drop flips the direction
        self.assertTrue(out["sign_meaningful"])
        self.assertEqual(out["most_influential_index"], len(rows) - 1)  # the outlier row
        # Dropping the outlier must actually cross zero (the loo range straddles it).
        self.assertGreater(out["loo_max"], 0.0)

    def test_deterministic_byte_identical(self):
        rows = _flip_rows()
        a = leave_one_out_influence(rows, _r_stat("x", "y"))
        b = leave_one_out_influence(rows, _r_stat("x", "y"))
        self.assertEqual(a, b)

    def test_row_order_independence(self):
        rows = _flip_rows()
        reordered = list(reversed(rows))
        base = leave_one_out_influence(rows, _r_stat("x", "y"))
        rev = leave_one_out_influence(reordered, _r_stat("x", "y"))
        # The summary (shift, range, sign) is invariant to row order; only the per-row
        # most_influential_index is a position, so compare it via the identity of the outlier.
        for k in ("max_abs_shift", "loo_min", "loo_max", "sign_stable", "sign_meaningful"):
            self.assertEqual(base[k], rev[k])
        self.assertEqual(reordered[rev["most_influential_index"]], rows[-1])


class TestLOOEntityLeaveOut(unittest.TestCase):

    def test_per_entity_drops_whole_group(self):
        rows = _panel_rows()
        stat = _within_beta_stat("ent", "y", [("x", "raw")], "x")
        out = leave_one_out_influence(rows, stat, entity_key=lambda r: r["ent"])
        self.assertIsNotNone(out)
        self.assertEqual(out["n"], 9)
        self.assertEqual(out["n_units"], 3)               # 3 entities, not 9 rows
        self.assertEqual(out["point"], stat(rows))
        # Entity E (the contrarian-slope outlier) is the most influential to remove.
        self.assertEqual(out["most_influential_index"], "E")

    def test_entity_id_reported_not_position(self):
        rows = _panel_rows()
        out = leave_one_out_influence(
            rows, _within_beta_stat("ent", "y", [("x", "raw")], "x"),
            entity_key=lambda r: r["ent"])
        self.assertIn(out["most_influential_index"], {"A", "B", "E"})


class TestLOOGuards(unittest.TestCase):

    def test_none_below_three_rows(self):
        self.assertIsNone(leave_one_out_influence(
            [{"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 4.0}], _r_stat("x", "y")))

    def test_none_when_point_undefined(self):
        rows = [{"x": float(i), "y": 5.0} for i in range(20)]  # constant y => r is None
        self.assertIsNone(leave_one_out_influence(rows, _r_stat("x", "y")))

    def test_none_below_three_units(self):
        # Two entities only => fewer than three leave-out units => nothing to certify.
        rows = ([{"ent": "A", "x": float(i), "y": float(i)} for i in range(4)] +
                [{"ent": "B", "x": float(i), "y": -float(i)} for i in range(4)])
        self.assertIsNone(leave_one_out_influence(
            rows, _r_stat("x", "y"), entity_key=lambda r: r["ent"]))

    def test_none_when_statistic_always_degenerates(self):
        self.assertIsNone(leave_one_out_influence(_clean_positive_rows(10), lambda rs: None))


class TestLOOWrapsEachCertifiedCore(unittest.TestCase):
    """The SAME wrapper characterizes the influence on each primitive's headline scalar."""

    def _assert_basic(self, out):
        self.assertIsNotNone(out)
        self.assertGreaterEqual(out["max_abs_shift"], 0.0)
        self.assertLessEqual(out["loo_min"], out["point"])
        self.assertLessEqual(out["point"], out["loo_max"])
        self.assertEqual(out["method"], "leave_one_out")

    def test_pearson_r(self):
        out = leave_one_out_influence(_clean_positive_rows(20), _r_stat("x", "y"))
        self._assert_basic(out)
        self.assertTrue(out["sign_stable"])

    def test_regression_beta(self):
        rows = _clean_positive_rows(20)
        out = leave_one_out_influence(rows, _beta_stat("y", [("x", "raw")], "x"))
        self._assert_basic(out)

    def test_eta_squared_sign_not_meaningful(self):
        out = leave_one_out_influence(_two_group_rows(), _eta2_stat("y", "g"))
        self._assert_basic(out)
        self.assertGreaterEqual(out["loo_min"], 0.0)          # magnitude-only
        self.assertFalse(out["sign_meaningful"])              # always >= 0 => sign uninformative
        self.assertTrue(out["sign_stable"])                   # trivially true

    def test_gini_sign_not_meaningful(self):
        out = leave_one_out_influence(_gini_rows(), _gini_stat("v"))
        self._assert_basic(out)
        self.assertFalse(out["sign_meaningful"])

    def test_period_return(self):
        out = leave_one_out_influence(_price_rows(12), _period_return_stat("price", "date"))
        self._assert_basic(out)

    def test_historical_percentile_sign_not_meaningful(self):
        out = leave_one_out_influence(_move_rows(), _percentile_stat("move", observed=2.0))
        self._assert_basic(out)
        self.assertGreaterEqual(out["loo_min"], 0.0)
        self.assertLessEqual(out["loo_max"], 1.0)
        self.assertFalse(out["sign_meaningful"])


if __name__ == "__main__":
    unittest.main()
