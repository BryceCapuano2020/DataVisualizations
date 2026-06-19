#!/usr/bin/env python3
"""Tests for catalog/derive.py::bootstrap_ci — the DETERMINISTIC percentile-bootstrap
confidence-interval wrapper the integrity gate recomputes against.

bootstrap_ci puts a percentile CI around the HEADLINE scalar of ANY certified statistic by
resampling the shipped rows with replacement and re-running the statistic. It is fully
deterministic (seeded by a SHA-256 of the rows + knobs), so two calls on identical rows return
byte-identical intervals — the property that lets the gate reproduce it. These tests assert:
the CI brackets the point estimate, determinism, narrowing as n grows, the degenerate/None
contract, and that it wraps pearson r, a regression beta/r^2, eta^2, gini, period_return, and
historical_percentile. Strictly descriptive — a sampling-variability fact, never a causal claim.
Pure-stdlib unittest.
"""

import random
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import (
    bootstrap_ci,
    regress_from_rows,
    eta_squared_from_rows,
    gini_from_rows,
    period_return_from_rows,
    historical_percentile_from_rows,
)
from catalog.join import _pearson


# --- Headline-scalar adapters: each maps a row list -> the statistic's headline scalar
# (or None when the resample degenerates), the exact `statistic` contract bootstrap_ci wants. ---

def _r_stat(field_x, field_y):
    def stat(rows):
        try:
            xs = [float(r[field_x]) for r in rows]
            ys = [float(r[field_y]) for r in rows]
        except (KeyError, TypeError, ValueError):
            return None
        return _pearson(xs, ys)  # None if n<3 or a constant column
    return stat


def _r2_stat(outcome, specs):
    def stat(rows):
        core = regress_from_rows(rows, outcome, specs)
        return None if core is None else core["r2"]
    return stat


def _beta_stat(outcome, specs, field):
    def stat(rows):
        core = regress_from_rows(rows, outcome, specs)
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

def _xy_rows(n, slope=2.0, noise=0.5, seed=0):
    """A noisy linear (x, y) panel: y = slope*x + noise*eps, deterministic per seed."""
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        x = float(i)
        y = slope * x + rnd.gauss(0.0, 1.0) * noise * n
        rows.append({"x": x, "y": y})
    return rows


def _two_group_rows():
    # group A=[1,2,3], B=[5,6,7]; eta^2 = 24/28 (hand-computable).
    rows = []
    for v in (1, 2, 3):
        rows.append({"y": float(v), "g": "A"})
    for v in (5, 6, 7):
        rows.append({"y": float(v), "g": "B"})
    return rows


def _gini_rows():
    return [{"v": float(v)} for v in (1, 1, 2, 3, 5, 8, 13, 21)]


def _price_rows(n=12, seed=1):
    rnd = random.Random(seed)
    rows = []
    p = 100.0
    for i in range(n):
        p *= 1.0 + rnd.uniform(-0.02, 0.05)
        rows.append({"date": f"2024-{i + 1:02d}-01", "price": p})
    return rows


def _move_rows():
    return [{"move": float(v)} for v in (-3, -1, 0, 0, 1, 2, 2, 4, 5, 9)]


class TestBootstrapCIContract(unittest.TestCase):

    def test_brackets_point_estimate(self):
        # The CI must contain the full-sample point estimate (a percentile bootstrap of a
        # smooth statistic centers on it).
        rows = _xy_rows(60)
        out = bootstrap_ci(rows, _r_stat("x", "y"))
        self.assertIsNotNone(out)
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])
        self.assertEqual(out["method"], "percentile_bootstrap")
        self.assertEqual(out["level"], 0.95)
        self.assertEqual(out["n"], 60)

    def test_deterministic_byte_identical(self):
        rows = _xy_rows(40)
        a = bootstrap_ci(rows, _r_stat("x", "y"))
        b = bootstrap_ci(rows, _r_stat("x", "y"))
        self.assertEqual(a, b)  # byte-identical: same low/high/everything.

    def test_row_key_order_does_not_perturb_seed(self):
        # Reordering a row's dict keys must not change the interval (canonical serialization).
        rows = _xy_rows(40)
        reordered = [{"y": r["y"], "x": r["x"]} for r in rows]
        self.assertEqual(bootstrap_ci(rows, _r_stat("x", "y")),
                         bootstrap_ci(reordered, _r_stat("x", "y")))

    def test_narrows_as_n_grows(self):
        # A larger sample => a tighter interval for the same underlying process.
        small = bootstrap_ci(_xy_rows(20, seed=7), _r_stat("x", "y"))
        large = bootstrap_ci(_xy_rows(400, seed=7), _r_stat("x", "y"))
        self.assertIsNotNone(small)
        self.assertIsNotNone(large)
        self.assertLess(large["high"] - large["low"], small["high"] - small["low"])

    def test_level_widens_interval(self):
        rows = _xy_rows(80)
        ci95 = bootstrap_ci(rows, _r_stat("x", "y"), level=0.95)
        ci80 = bootstrap_ci(rows, _r_stat("x", "y"), level=0.80)
        # A higher confidence level => a wider interval.
        self.assertGreater(ci95["high"] - ci95["low"], ci80["high"] - ci80["low"])
        self.assertEqual(ci80["level"], 0.80)

    def test_provenance_fields_present(self):
        out = bootstrap_ci(_xy_rows(50), _r_stat("x", "y"), iterations=500)
        self.assertEqual(out["iterations"], 500)
        self.assertLessEqual(out["n_resamples_ok"], 500)
        self.assertGreaterEqual(out["n_resamples_ok"], 250)  # majority-finite guard


class TestBootstrapCIGuards(unittest.TestCase):

    def test_none_below_three_rows(self):
        self.assertIsNone(bootstrap_ci([{"x": 1.0, "y": 2.0}], _r_stat("x", "y")))
        self.assertIsNone(bootstrap_ci(
            [{"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 4.0}], _r_stat("x", "y")))

    def test_none_when_point_undefined(self):
        # A constant y column => Pearson r is None on the full sample => no interval.
        rows = [{"x": float(i), "y": 5.0} for i in range(20)]
        self.assertIsNone(bootstrap_ci(rows, _r_stat("x", "y")))

    def test_none_on_bad_knobs(self):
        rows = _xy_rows(20)
        self.assertIsNone(bootstrap_ci(rows, _r_stat("x", "y"), iterations=0))
        self.assertIsNone(bootstrap_ci(rows, _r_stat("x", "y"), level=0.0))
        self.assertIsNone(bootstrap_ci(rows, _r_stat("x", "y"), level=1.0))

    def test_none_when_statistic_degenerates_too_often(self):
        # A statistic that is None on nearly every resample (here: always None) => no interval.
        rows = _xy_rows(20)
        self.assertIsNone(bootstrap_ci(rows, lambda rs: None))


class TestBootstrapWrapsEachCertifiedCore(unittest.TestCase):
    """The whole point: the SAME wrapper brackets the headline scalar of each primitive."""

    def test_pearson_r(self):
        out = bootstrap_ci(_xy_rows(60), _r_stat("x", "y"))
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])

    def test_regression_r2_and_beta(self):
        rows = _xy_rows(60)
        specs = [("x", "raw")]
        r2 = bootstrap_ci(rows, _r2_stat("y", specs))
        beta = bootstrap_ci(rows, _beta_stat("y", specs, "x"))
        for out in (r2, beta):
            self.assertIsNotNone(out)
            self.assertLessEqual(out["low"], out["point"])
            self.assertLessEqual(out["point"], out["high"])
        # r^2 is a share in [0,1]; its interval must respect that.
        self.assertGreaterEqual(r2["low"], 0.0)
        self.assertLessEqual(r2["high"], 1.0)

    def test_eta_squared(self):
        out = bootstrap_ci(_two_group_rows(), _eta2_stat("y", "g"))
        self.assertIsNotNone(out)
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])
        self.assertGreaterEqual(out["low"], 0.0)
        self.assertLessEqual(out["high"], 1.0)

    def test_gini(self):
        out = bootstrap_ci(_gini_rows(), _gini_stat("v"))
        self.assertIsNotNone(out)
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])
        self.assertGreaterEqual(out["low"], 0.0)

    def test_period_return(self):
        out = bootstrap_ci(_price_rows(24), _period_return_stat("price", "date"))
        self.assertIsNotNone(out)
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])

    def test_historical_percentile(self):
        # Rank a fixed observed value against the resampled distribution.
        out = bootstrap_ci(_move_rows(), _percentile_stat("move", observed=2.0))
        self.assertIsNotNone(out)
        self.assertLessEqual(out["low"], out["point"])
        self.assertLessEqual(out["point"], out["high"])
        self.assertGreaterEqual(out["low"], 0.0)
        self.assertLessEqual(out["high"], 1.0)


if __name__ == "__main__":
    unittest.main()
