#!/usr/bin/env python3
"""Tests for catalog/derive.py::residuals_from_rows — the residuals-as-subject core the
integrity gate recomputes against. Pure-stdlib unittest, no network; direct row dicts
(and a tempdir CSV cross-check via multi_regress where it sharpens the contract)."""

import csv
import math
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import (
    residuals_from_rows, regress_from_rows, _ols_multi, _zscore,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _pop_sd(xs):
    """Population sd (÷n) — the convention residuals_from_rows standardizes by."""
    n = len(xs)
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / n)


class TestHandComputable(unittest.TestCase):
    """n=6, one predictor: predicted/residual/residual_z checked against an independent
    closed-form simple-OLS line fit in the test (no reuse of the production math)."""

    def setUp(self):
        # y is a clean line (y = 1 + 2x) PLUS a known wobble so residuals are non-trivial.
        self.x = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
        self.wobble = [0.5, -0.5, 0.5, -0.5, 0.5, -0.5]
        self.y = [1.0 + 2.0 * xi + w for xi, w in zip(self.x, self.wobble)]
        self.rows = [{"y": yi, "x": xi} for xi, yi in zip(self.x, self.y)]

    def _independent_simple_ols(self, xs, ys):
        n = len(xs)
        mx = sum(xs) / n
        my = sum(ys) / n
        sxx = sum((v - mx) ** 2 for v in xs)
        sxy = sum((v - mx) * (w - my) for v, w in zip(xs, ys))
        slope = sxy / sxx
        intercept = my - slope * mx
        return slope, intercept

    def test_predicted_residual_residual_z(self):
        out = residuals_from_rows(self.rows, "y", [("x", "raw")])
        self.assertIsNotNone(out)
        slope, intercept = self._independent_simple_ols(self.x, self.y)
        exp_pred = [intercept + slope * xi for xi in self.x]
        exp_resid = [yi - p for yi, p in zip(self.y, exp_pred)]
        sd = _pop_sd(exp_resid)
        exp_z = [e / sd for e in exp_resid]
        for i, r in enumerate(out["residuals"]):
            self.assertAlmostEqual(r["predicted"], exp_pred[i], places=10)
            self.assertAlmostEqual(r["residual"], exp_resid[i], places=10)
            self.assertAlmostEqual(r["residual_z"], exp_z[i], places=10)
        # Residuals align to input row order and there are exactly n of them.
        self.assertEqual(len(out["residuals"]), len(self.rows))

    def test_model_submatch_equals_regress_from_rows(self):
        specs = [("x", "raw")]
        out = residuals_from_rows(self.rows, "y", specs)
        self.assertEqual(out["model"], regress_from_rows(self.rows, "y", specs))


class TestTwoPredictor(unittest.TestCase):
    """A two-predictor case cross-checked against an independent _ols_multi predicted."""

    def _rows(self):
        X = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (2, 3), (4, 2), (3, 5)]
        # y = 2 + 3*x1 - x2 + small per-row noise so residuals are non-zero.
        noise = [0.3, -0.2, 0.1, -0.1, 0.4, -0.3, 0.2, -0.4]
        rows = []
        for (a, b), nz in zip(X, noise):
            rows.append({"y": 2 + 3 * a - b + nz, "x1": float(a), "x2": float(b)})
        return rows

    def test_predicted_matches_independent_ols(self):
        rows = self._rows()
        specs = [("x1", "raw"), ("x2", "raw")]
        out = residuals_from_rows(rows, "y", specs)
        # Independent design + fit.
        X = [[r["x1"], r["x2"]] for r in rows]
        ys = [r["y"] for r in rows]
        fit = _ols_multi(X, ys)
        c = fit["coef"]
        for i, r in enumerate(rows):
            exp = c[0] + c[1] * r["x1"] + c[2] * r["x2"]
            self.assertAlmostEqual(out["residuals"][i]["predicted"], exp, places=10)
            self.assertAlmostEqual(out["residuals"][i]["residual"],
                                   ys[i] - exp, places=10)


class TestStandardization(unittest.TestCase):

    def test_residual_mean_zero_and_z_pop_sd_one(self):
        rows = [{"y": 1.0 + 2.0 * i + ((i % 3) - 1) * 0.7, "x": float(i)}
                for i in range(15)]
        out = residuals_from_rows(rows, "y", [("x", "raw")])
        resid = [r["residual"] for r in out["residuals"]]
        zs = [r["residual_z"] for r in out["residuals"]]
        # OLS residuals sum (and so mean) to ~0.
        self.assertAlmostEqual(sum(resid) / len(resid), 0.0, places=10)
        # z-scores have population sd ~1 (non-degenerate residuals).
        self.assertAlmostEqual(_pop_sd(zs), 1.0, places=10)

    def test_perfect_fit_residual_z_all_zero(self):
        # y = 1 + 2x EXACTLY -> zero residuals -> residual_z all 0.0 (no div-by-zero).
        rows = [{"y": 1.0 + 2.0 * i, "x": float(i)} for i in range(8)]
        out = residuals_from_rows(rows, "y", [("x", "raw")])
        for r in out["residuals"]:
            self.assertAlmostEqual(r["residual"], 0.0, places=9)
            self.assertEqual(r["residual_z"], 0.0)


class TestDeterminism(unittest.TestCase):

    def test_identical_output_across_calls(self):
        rows = [{"y": math.sin(i) + 0.3 * i, "x1": float(i), "x2": float((i * 5) % 7)}
                for i in range(20)]
        specs = [("x1", "raw"), ("x2", "raw")]
        a = residuals_from_rows(rows, "y", specs)
        b = residuals_from_rows(rows, "y", specs)
        self.assertEqual(a, b)  # byte-for-byte equal dicts (full float precision).


class TestLogTransform(unittest.TestCase):

    def test_log_predictor_predicted_uses_natural_log(self):
        # Predictor enters as ln(value): independently fit on ln(x) and confirm predicted.
        rows = [{"y": 0.5 + 1.5 * math.log(float(i + 1)) + ((i % 2) - 0.5),
                 "x": float(i + 1)} for i in range(12)]
        specs = [("x", "log")]
        out = residuals_from_rows(rows, "y", specs)
        self.assertIsNotNone(out)
        # Independent fit on the natural-logged predictor.
        lx = [[math.log(r["x"])] for r in rows]
        ys = [r["y"] for r in rows]
        fit = _ols_multi(lx, ys)
        c = fit["coef"]
        for i, r in enumerate(rows):
            exp = c[0] + c[1] * math.log(r["x"])
            self.assertAlmostEqual(out["residuals"][i]["predicted"], exp, places=10)
        # Model sub-dict records the log transform.
        self.assertEqual(out["model"]["predictors"]["x"]["transform"], "log")
        self.assertIn("x", out["model"]["logged"])


class TestGuards(unittest.TestCase):

    def test_underdetermined_returns_none(self):
        # n=3, k=2 -> n <= k+1 -> None (mirrors regress_from_rows).
        rows = [{"y": 1.0, "a": 1.0, "b": 2.0},
                {"y": 2.0, "a": 2.0, "b": 1.0},
                {"y": 3.0, "a": 3.0, "b": 5.0}]
        self.assertIsNone(
            residuals_from_rows(rows, "y", [("a", "raw"), ("b", "raw")]))

    def test_log_nonpositive_returns_none(self):
        rows = [{"y": float(i), "a": float(i - 2)} for i in range(8)]  # a has <=0 values
        self.assertIsNone(residuals_from_rows(rows, "y", [("a", "log")]))

    def test_singular_design_returns_none(self):
        # x2 an exact duplicate of x1 -> singular X'X -> None.
        rows = [{"y": float(i) + (i % 2), "x1": float(i), "x2": float(i)}
                for i in range(10)]
        self.assertIsNone(
            residuals_from_rows(rows, "y", [("x1", "raw"), ("x2", "raw")]))


class TestModelDriftFree(unittest.TestCase):
    """The "model" sub-dict must equal regress_from_rows on the same input, including the
    log path, so residuals and the certified model can never disagree."""

    def test_model_equals_regress_from_rows_log_path(self):
        rows = [{"y": 0.5 + 1.5 * math.log(float(i + 1)) + ((i % 3) - 1) * 0.2,
                 "x1": float(i + 1), "x2": float((i * 3) % 5 + 1)} for i in range(18)]
        specs = [("x1", "log"), ("x2", "raw")]
        out = residuals_from_rows(rows, "y", specs)
        self.assertEqual(out["model"], regress_from_rows(rows, "y", specs))


if __name__ == "__main__":
    unittest.main()
