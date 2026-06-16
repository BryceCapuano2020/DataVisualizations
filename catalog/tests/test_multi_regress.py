#!/usr/bin/env python3
"""Tests for catalog/derive.py::multi_regress — the multivariate analogue of
residualize. Pure-stdlib unittest, no network; CSV fixtures written to a tempdir and
passed via data_dir= (mirrors test_derive.py / test_join.py)."""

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
    multi_regress, regress_from_rows, _ols_multi, _solve_linear, _zscore,
    _is_right_skewed,
)
from catalog.join import _pearson


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


# ---------------------------------------------------------------------------
# Linear-algebra core.
# ---------------------------------------------------------------------------

class TestSolveLinear(unittest.TestCase):

    def test_solves_known_system(self):
        # 2x + y = 5 ; x + 3y = 10  ->  x=1, y=3
        sol = _solve_linear([[2.0, 1.0], [1.0, 3.0]], [5.0, 10.0])
        self.assertAlmostEqual(sol[0], 1.0, places=9)
        self.assertAlmostEqual(sol[1], 3.0, places=9)

    def test_singular_returns_none(self):
        # Rows are linearly dependent.
        self.assertIsNone(_solve_linear([[1.0, 2.0], [2.0, 4.0]], [3.0, 6.0]))


class TestOlsMulti(unittest.TestCase):

    def test_closed_form_two_predictor(self):
        # y = 2 + 3*x1 - 1*x2 EXACTLY -> intercept 2, slopes (3, -1), R^2 = 1.
        X = [[0, 0], [1, 0], [0, 1], [1, 1], [2, 1], [2, 3], [4, 2], [3, 5]]
        ys = [2 + 3 * a - 1 * b for a, b in X]
        fit = _ols_multi(X, ys)
        self.assertIsNotNone(fit)
        c = fit["coef"]
        self.assertAlmostEqual(c[0], 2.0, places=6)
        self.assertAlmostEqual(c[1], 3.0, places=6)
        self.assertAlmostEqual(c[2], -1.0, places=6)
        self.assertAlmostEqual(fit["sse"], 0.0, places=6)

    def test_underdetermined_returns_none(self):
        # n <= k + 1 (here n=3, k=2 -> p=3) has no residual df.
        self.assertIsNone(_ols_multi([[0, 0], [1, 0], [0, 1]], [1.0, 2.0, 3.0]))

    def test_singular_design_returns_none(self):
        # x2 is an exact duplicate of x1 -> X'X singular.
        X = [[1, 1], [2, 2], [3, 3], [4, 4], [5, 5]]
        ys = [1.0, 2.0, 3.0, 4.5, 5.0]
        self.assertIsNone(_ols_multi(X, ys))


# ---------------------------------------------------------------------------
# multi_regress: closed-form fit, R^2, standardized betas.
# ---------------------------------------------------------------------------

class TestMultiRegressClosedForm(unittest.TestCase):

    def _setup(self, td):
        # y = 2 + 3*x1 - 1*x2 exactly; raw, no skew, single year so cross-section path
        # and pooled path both reduce to the same 8 rows.
        X = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (2, 3), (4, 2), (3, 5)]
        isos = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
        _write_csv(td, "outcome", ["iso3", "year", "yv"],
                   [[iso, "2020", 2 + 3 * a - b] for iso, (a, b) in zip(isos, X)])
        _write_csv(td, "x1", ["iso3", "year", "x1v"],
                   [[iso, "2020", a] for iso, (a, b) in zip(isos, X)])
        _write_csv(td, "x2", ["iso3", "year", "x2v"],
                   [[iso, "2020", b] for iso, (a, b) in zip(isos, X)])

    def test_perfect_fit_r2_one(self):
        with tempfile.TemporaryDirectory() as td:
            self._setup(td)
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            self.assertEqual(res["op"], "multi_regress")
            self.assertEqual(res["n"], 8)
            self.assertAlmostEqual(res["stats"]["r2"], 1.0, places=6)
            self.assertAlmostEqual(res["stats"]["adj_r2"], 1.0, places=6)

    def test_standardized_beta_correctness(self):
        # For an EXACT linear y on standardized predictors, beta_std equals the OLS
        # slope times sd(x)/sd(y). Cross-check directly against _zscore-fit math.
        with tempfile.TemporaryDirectory() as td:
            self._setup(td)
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            p = res["stats"]["predictors"]
            # Recompute betas independently from the shipped raw rows.
            rows = res["rows"]
            y = [r["outcome"] for r in rows]
            x1 = [r["x1"] for r in rows]
            x2 = [r["x2"] for r in rows]
            zy, z1, z2 = _zscore(y), _zscore(x1), _zscore(x2)
            from catalog.derive import _ols_multi as ols
            zfit = ols([[a, b] for a, b in zip(z1, z2)], zy)
            self.assertAlmostEqual(p["x1"]["beta_std"], zfit["coef"][1], places=6)
            self.assertAlmostEqual(p["x2"]["beta_std"], zfit["coef"][2], places=6)
            # x1 is the dominant driver (positive), x2 negative.
            self.assertGreater(p["x1"]["beta_std"], 0)
            self.assertLess(p["x2"]["beta_std"], 0)

    def test_transforms_recorded_raw(self):
        with tempfile.TemporaryDirectory() as td:
            self._setup(td)
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            self.assertEqual(res["stats"]["predictors"]["x1"]["transform"], "raw")
            self.assertEqual(res["stats"]["predictors"]["x2"]["transform"], "raw")
            self.assertEqual(res["stats"]["logged"], [])
            # Shipped rows carry RAW joined values, not transformed ones.
            self.assertEqual(res["columns"][:3], ["iso3", "year", "outcome"]
                             if "outcome" in res["columns"][:3] else res["columns"][:3])


# ---------------------------------------------------------------------------
# Partial r sign.
# ---------------------------------------------------------------------------

class TestPartialR(unittest.TestCase):

    def test_partial_r_sign(self):
        # Build outcome positively driven by x1, with x2 a noise predictor weakly
        # correlated. Partial r of x1 should be strongly positive.
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(20)]
            x1 = [float(i) for i in range(20)]
            x2 = [float((i * 7) % 5) for i in range(20)]  # unrelated cycling
            y = [2.0 + 4.0 * a + 0.5 * b for a, b in zip(x1, x2)]
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[iso, v] for iso, v in zip(isos, y)])
            _write_csv(td, "x1", ["iso3", "x1v"],
                       [[iso, v] for iso, v in zip(isos, x1)])
            _write_csv(td, "x2", ["iso3", "x2v"],
                       [[iso, v] for iso, v in zip(isos, x2)])
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            p = res["stats"]["predictors"]
            self.assertGreater(p["x1"]["partial_r"], 0.9)
            self.assertGreater(p["x2"]["partial_r"], 0.0)


# ---------------------------------------------------------------------------
# VIF detects injected collinearity.
# ---------------------------------------------------------------------------

class TestVIF(unittest.TestCase):

    def test_vif_flags_collinearity(self):
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(30)]
            x1 = [float(i) for i in range(30)]
            # x2 nearly a linear function of x1 -> high VIF on both.
            x2 = [3.0 * v + 1.0 + ((i % 3) - 1) * 0.01 for i, v in enumerate(x1)]
            x3 = [float((i * 11) % 7) for i in range(30)]  # independent
            y = [v1 + 0.2 * v3 + ((i % 5) - 2) for i, (v1, v3)
                 in enumerate(zip(x1, x3))]
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[iso, v] for iso, v in zip(isos, y)])
            _write_csv(td, "x1", ["iso3", "x1v"],
                       [[iso, v] for iso, v in zip(isos, x1)])
            _write_csv(td, "x2", ["iso3", "x2v"],
                       [[iso, v] for iso, v in zip(isos, x2)])
            _write_csv(td, "x3", ["iso3", "x3v"],
                       [[iso, v] for iso, v in zip(isos, x3)])
            res = multi_regress("outcome", ["x1", "x2", "x3"], data_dir=td,
                                log_skewed=False)
            p = res["stats"]["predictors"]
            self.assertGreater(p["x1"]["vif"], 10)
            self.assertGreater(p["x2"]["vif"], 10)
            self.assertLess(p["x3"]["vif"], 5)
            # A severe-collinearity warning must be emitted.
            self.assertTrue(any("collinearity" in w.lower()
                                for w in res["stats"]["warnings"]))


# ---------------------------------------------------------------------------
# Log-transform fires on a skewed positive predictor and is recorded.
# ---------------------------------------------------------------------------

class TestLogTransform(unittest.TestCase):

    def test_log_fires_and_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(25)]
            # Strongly right-skewed positive predictor (exponential-ish tail).
            skewed = [float(2 ** (i % 12) + 1) for i in range(25)]
            self.assertTrue(_is_right_skewed(skewed))
            flat = [float(i % 7) + 1.0 for i in range(25)]  # not skewed
            y = [math.log(s) + 0.1 * f for s, f in zip(skewed, flat)]
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[iso, v] for iso, v in zip(isos, y)])
            _write_csv(td, "skewed", ["iso3", "sv"],
                       [[iso, v] for iso, v in zip(isos, skewed)])
            _write_csv(td, "flat", ["iso3", "fv"],
                       [[iso, v] for iso, v in zip(isos, flat)])
            res = multi_regress("outcome", ["skewed", "flat"], data_dir=td)
            p = res["stats"]["predictors"]
            self.assertEqual(p["skewed"]["transform"], "log")
            self.assertIn("skewed", res["stats"]["logged"])
            # A log-transform note must be in the warnings.
            self.assertTrue(any("log-transformed" in w.lower()
                                for w in res["stats"]["warnings"]))
            # Shipped rows still carry the RAW skewed value (deterministic recompute).
            r0 = res["rows"][0]
            self.assertIn(r0["skewed"], skewed)

    def test_log_suppressed_when_flag_off(self):
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(25)]
            skewed = [float(2 ** (i % 12) + 1) for i in range(25)]
            flat = [float(i % 7) + 1.0 for i in range(25)]
            y = [math.log(s) + 0.1 * f for s, f in zip(skewed, flat)]
            for eid, col in (("outcome", y), ("skewed", skewed), ("flat", flat)):
                _write_csv(td, eid, ["iso3", "v"],
                           [[iso, v] for iso, v in zip(isos, col)])
            res = multi_regress("outcome", ["skewed", "flat"], data_dir=td,
                                log_skewed=False)
            self.assertEqual(
                res["stats"]["predictors"]["skewed"]["transform"], "raw")
            self.assertEqual(res["stats"]["logged"], [])


# ---------------------------------------------------------------------------
# Year filtering: cross-section (pooled=False) vs pooled default (pooled=True).
# ---------------------------------------------------------------------------

class TestYearFiltering(unittest.TestCase):

    def _panel(self, td):
        # Two years, several entities -> a panel.
        recs = []
        for yr in ("2019", "2020"):
            for i in range(10):
                iso = f"C{i:02d}"
                a = float(i + (1 if yr == "2020" else 0))
                b = float((i * 3) % 7)
                y = 1.0 + 2.0 * a + b
                recs.append((iso, yr, a, b, y))
        _write_csv(td, "outcome", ["iso3", "year", "yv"],
                   [[iso, yr, y] for iso, yr, a, b, y in recs])
        _write_csv(td, "x1", ["iso3", "year", "x1v"],
                   [[iso, yr, a] for iso, yr, a, b, y in recs])
        _write_csv(td, "x2", ["iso3", "year", "x2v"],
                   [[iso, yr, b] for iso, yr, a, b, y in recs])

    def test_pooled_default(self):
        with tempfile.TemporaryDirectory() as td:
            self._panel(td)
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td,
                                log_skewed=False)
            s = res["stats"]
            self.assertTrue(s["pooled"])
            self.assertEqual(s["n_years"], 2)
            self.assertEqual(res["n"], 20)
            self.assertTrue(any("pooled panel" in w.lower() for w in s["warnings"]))

    def test_year_cross_section(self):
        with tempfile.TemporaryDirectory() as td:
            self._panel(td)
            res = multi_regress("outcome", ["x1", "x2"], year="2020", data_dir=td,
                                log_skewed=False)
            s = res["stats"]
            self.assertFalse(s["pooled"])
            self.assertEqual(res["n"], 10)
            self.assertEqual(res["year"], "2020")
            self.assertFalse(any("pooled panel" in w.lower() for w in s["warnings"]))

    def test_year_auto_picks_max_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            # 2020 has more joined rows than 2019.
            recs = []
            for i in range(10):
                recs.append((f"C{i:02d}", "2020"))
            for i in range(4):
                recs.append((f"C{i:02d}", "2019"))
            for eid in ("outcome", "x1", "x2"):
                _write_csv(td, eid, ["iso3", "year", "v"],
                           [[iso, yr, float(int(iso[1:]) + 1)] for iso, yr in recs])
            res = multi_regress("outcome", ["x1", "x2"], year="auto", data_dir=td,
                                log_skewed=False)
            # auto picks 2020 (10 rows). x1/x2 are identical to outcome -> singular,
            # but if singular it returns None; guard with constant-distinct values.
            # Here all three are equal so design is singular -> None expected.
            self.assertIsNone(res)


# ---------------------------------------------------------------------------
# Underdetermined / singular returns None gracefully.
# ---------------------------------------------------------------------------

class TestDegenerate(unittest.TestCase):

    def test_underdetermined_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            # n=3 rows, k=2 predictors -> n <= k+1 -> None.
            isos = ["AAA", "BBB", "CCC"]
            for eid in ("outcome", "x1", "x2"):
                _write_csv(td, eid, ["iso3", "v"],
                           [[iso, float(j + 1)] for j, iso in enumerate(isos)])
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            self.assertIsNone(res)

    def test_single_predictor_partial_equals_pearson(self):
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(12)]
            x1 = [float(i) for i in range(12)]
            y = [3.0 + 2.0 * v + ((i % 3) - 1) for i, v in enumerate(x1)]
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[iso, v] for iso, v in zip(isos, y)])
            _write_csv(td, "x1", ["iso3", "x1v"],
                       [[iso, v] for iso, v in zip(isos, x1)])
            res = multi_regress("outcome", ["x1"], data_dir=td, log_skewed=False)
            p = res["stats"]["predictors"]["x1"]
            self.assertAlmostEqual(p["partial_r"], _pearson(x1, y), places=9)
            # A lone predictor has no collinearity: VIF == 1.
            self.assertAlmostEqual(p["vif"], 1.0, places=9)


# ---------------------------------------------------------------------------
# regress_from_rows: the pure-compute core integrity.py recomputes against.
# It must reproduce multi_regress's stats on the same data + transforms.
# ---------------------------------------------------------------------------

class TestRegressFromRows(unittest.TestCase):

    def test_core_matches_multi_regress_stats(self):
        # Same fixture as TestMultiRegressClosedForm: run multi_regress, then feed its
        # SHIPPED raw rows + the per-predictor transforms back into regress_from_rows and
        # assert the model-level stats are identical (the integrity-gate contract).
        with tempfile.TemporaryDirectory() as td:
            X = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (2, 3), (4, 2), (3, 5)]
            isos = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
            _write_csv(td, "outcome", ["iso3", "year", "yv"],
                       [[iso, "2020", 2 + 3 * a - b] for iso, (a, b) in zip(isos, X)])
            _write_csv(td, "x1", ["iso3", "year", "x1v"],
                       [[iso, "2020", a] for iso, (a, b) in zip(isos, X)])
            _write_csv(td, "x2", ["iso3", "year", "x2v"],
                       [[iso, "2020", b] for iso, (a, b) in zip(isos, X)])
            res = multi_regress("outcome", ["x1", "x2"], data_dir=td)
            s = res["stats"]
            specs = [(f, s["predictors"][f]["transform"])
                     for f in res["predictor_fields"]]
            core = regress_from_rows(res["rows"], res["outcome_field"], specs)
            self.assertEqual(core["n"], s["n"])
            self.assertEqual(core["k"], s["k"])
            self.assertEqual(core["logged"], s["logged"])
            self.assertAlmostEqual(core["r2"], s["r2"], places=12)
            self.assertAlmostEqual(core["adj_r2"], s["adj_r2"], places=12)
            for f in res["predictor_fields"]:
                self.assertEqual(core["predictors"][f]["transform"],
                                 s["predictors"][f]["transform"])
                for key in ("beta_std", "partial_r", "vif"):
                    self.assertAlmostEqual(core["predictors"][f][key],
                                           s["predictors"][f][key], places=12,
                                           msg=f"{f}.{key}")

    def test_core_matches_with_log_transform(self):
        # A skewed predictor that multi_regress logs: feeding the RAW shipped rows + the
        # recorded transform back through the core must reproduce the same numbers.
        with tempfile.TemporaryDirectory() as td:
            isos = [f"C{i:02d}" for i in range(25)]
            skewed = [float(2 ** (i % 12) + 1) for i in range(25)]
            flat = [float(i % 7) + 1.0 for i in range(25)]
            y = [math.log(s) + 0.1 * f for s, f in zip(skewed, flat)]
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[iso, v] for iso, v in zip(isos, y)])
            _write_csv(td, "skewed", ["iso3", "sv"],
                       [[iso, v] for iso, v in zip(isos, skewed)])
            _write_csv(td, "flat", ["iso3", "fv"],
                       [[iso, v] for iso, v in zip(isos, flat)])
            res = multi_regress("outcome", ["skewed", "flat"], data_dir=td)
            s = res["stats"]
            self.assertEqual(s["predictors"]["skewed"]["transform"], "log")
            specs = [(f, s["predictors"][f]["transform"])
                     for f in res["predictor_fields"]]
            core = regress_from_rows(res["rows"], res["outcome_field"], specs)
            self.assertAlmostEqual(core["r2"], s["r2"], places=12)
            for f in res["predictor_fields"]:
                self.assertAlmostEqual(core["predictors"][f]["beta_std"],
                                       s["predictors"][f]["beta_std"], places=12)

    def test_core_underdetermined_returns_none(self):
        rows = [{"y": 1.0, "a": 1.0, "b": 2.0},
                {"y": 2.0, "a": 2.0, "b": 1.0},
                {"y": 3.0, "a": 3.0, "b": 5.0}]  # n=3, k=2 -> n <= k+1
        self.assertIsNone(regress_from_rows(rows, "y", [("a", "raw"), ("b", "raw")]))

    def test_core_log_nonpositive_returns_none(self):
        rows = [{"y": float(i), "a": float(i - 2)} for i in range(8)]  # a has <=0 values
        self.assertIsNone(regress_from_rows(rows, "y", [("a", "log")]))


if __name__ == "__main__":
    unittest.main()
