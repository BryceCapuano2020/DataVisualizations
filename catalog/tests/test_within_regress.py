#!/usr/bin/env python3
"""Tests for catalog/derive.py::within_regress_from_rows — the within-entity (fixed-effects)
panel estimator the integrity gate recomputes against.

Pure-stdlib unittest, direct row dicts. The subject under test: the within transform absorbs
time-invariant entity effects (so within != pooled when the panel has between-entity
structure), the math is deterministic, and the guards return None where FE is undefined.
"""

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
    within_regress_from_rows, within_regress, regress_from_rows,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _panel(n_entities, n_t, yfn):
    """Build a panel: entity E{e}, years 2000+t, value yv=yfn(e,t), predictor xv=t."""
    rows = []
    for e in range(n_entities):
        for t in range(n_t):
            rows.append({"iso3": f"E{e}", "year": str(2000 + t),
                         "yv": float(yfn(e, t)), "xv": float(t)})
    return rows


class TestWithinVsPooled(unittest.TestCase):

    def test_within_isolates_the_over_time_slope(self):
        # Each entity: a higher intercept (between structure) but the SAME downward within
        # slope. Pooled dilutes it; within recovers the true negative relationship.
        rows = _panel(4, 8, lambda e, t: 10.0 * e + 50.0 - 2.0 * t)
        w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
        p = regress_from_rows(rows, "yv", [("xv", "raw")])
        self.assertIsNotNone(w)
        self.assertTrue(w["within"])
        self.assertEqual(w["n_entities"], 4)
        # Perfect within fit -> standardized beta is -1 and within R^2 is 1.
        self.assertAlmostEqual(w["predictors"]["xv"]["beta_std"], -1.0, places=6)
        self.assertAlmostEqual(w["r2"], 1.0, places=6)
        # Pooled is pulled toward 0 by the between-entity intercept spread.
        self.assertGreater(p["predictors"]["xv"]["beta_std"], w["predictors"]["xv"]["beta_std"])

    def test_within_vs_between_sign_flip(self):
        # Between: higher e -> higher y (positive). Within: y falls over time (negative).
        # The within beta must be negative even though the cross-section trends positive.
        rows = _panel(5, 6, lambda e, t: 20.0 * e - 3.0 * t)
        w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
        self.assertIsNotNone(w)
        self.assertLess(w["predictors"]["xv"]["beta_std"], 0.0)


class TestDeterminism(unittest.TestCase):

    def test_identical_input_identical_result(self):
        rows = _panel(4, 7, lambda e, t: 5.0 * e + math.sin(t) * 3.0 + t)
        a = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
        b = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
        self.assertEqual(a, b)


class TestLogTransform(unittest.TestCase):

    def test_log_applied_before_demean(self):
        # A strictly-positive predictor logged then demeaned; transform is re-stamped "log".
        rows = []
        for e in range(4):
            for t in range(8):
                rows.append({"iso3": f"E{e}", "year": str(2000 + t),
                             "yv": float(10 * e + t), "xv": float((t + 1) * 10)})
        w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "log")])
        self.assertIsNotNone(w)
        self.assertEqual(w["predictors"]["xv"]["transform"], "log")
        self.assertEqual(w["logged"], ["xv"])


class TestGuards(unittest.TestCase):

    def test_time_invariant_predictor_returns_none(self):
        # A predictor constant within each entity demeans to all-zeros -> singular FE design.
        rows = []
        for e in range(4):
            for t in range(8):
                rows.append({"iso3": f"E{e}", "year": str(2000 + t),
                             "yv": float(10 * e + t), "xv": float(e)})  # xv varies by entity ONLY
        self.assertIsNone(within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")]))

    def test_fewer_than_two_entities_returns_none(self):
        rows = _panel(1, 12, lambda e, t: 50.0 - 2.0 * t)
        self.assertIsNone(within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")]))

    def test_insufficient_within_df_returns_none(self):
        # 6 entities x 2 years, 1 predictor: n - n_entities = 12 - 6 = 6 <= k+1=2? No (6>2),
        # so push it: 8 entities x 2 years, n - n_entities = 8, k+1=2 -> ok. Use 2 entities x
        # 2 years with 1 predictor: n=4, n_entities=2, n-n_entities=2 <= k+1=2 -> None.
        rows = _panel(2, 2, lambda e, t: 5.0 * e - t)
        self.assertIsNone(within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")]))

    def test_missing_entity_field_returns_none(self):
        rows = _panel(4, 8, lambda e, t: 5.0 * e - t)
        self.assertIsNone(within_regress_from_rows(rows, "nope", "yv", [("xv", "raw")]))

    def test_log_of_nonpositive_returns_none(self):
        rows = _panel(4, 8, lambda e, t: 5.0 * e - t)  # xv = t includes 0 -> log undefined
        self.assertIsNone(within_regress_from_rows(rows, "iso3", "yv", [("xv", "log")]))


class TestWithinRegressCatalog(unittest.TestCase):
    """The catalog-level convenience: join a panel from CSVs and fit within + pooled."""

    def test_joins_panel_and_reports_within_and_pooled(self):
        with tempfile.TemporaryDirectory() as td:
            yrows, xrows = [], []
            for e in range(5):
                for t in range(8):
                    yrows.append([f"E{e}", str(2000 + t), 10.0 * e + 50.0 - 2.0 * t])
                    xrows.append([f"E{e}", str(2000 + t), float(t)])
            _write_csv(td, "outcome", ["iso3", "year", "yv"], yrows)
            _write_csv(td, "pred", ["iso3", "year", "xv"], xrows)
            res = within_regress("outcome", ["pred"], data_dir=td)
        self.assertIsNotNone(res)
        self.assertEqual(res["op"], "within_regress")
        self.assertEqual(res["entity_field"], "iso3")
        s = res["stats"]
        self.assertTrue(s["within"])
        self.assertEqual(s["n_entities"], 5)
        # within recovers the negative over-time slope; pooled is pulled toward zero.
        wb = s["predictors"]["pred"]["beta_std"]
        pb = s["pooled_betas"]["pred"]["beta_std"]
        self.assertLess(wb, 0.0)
        self.assertGreater(pb, wb)

    def test_non_panel_returns_none(self):
        # A cross-section (no 'year' key) is not a panel — within is undefined.
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[f"E{e}", float(e)] for e in range(6)])
            _write_csv(td, "pred", ["iso3", "xv"],
                       [[f"E{e}", float(e * 2)] for e in range(6)])
            self.assertIsNone(within_regress("outcome", ["pred"], data_dir=td))


class TestOutputShape(unittest.TestCase):

    def test_output_fields(self):
        rows = _panel(4, 8, lambda e, t: 10.0 * e + 50.0 - 2.0 * t)
        w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
        for key in ("r2", "adj_r2", "n", "k", "predictors", "logged", "within", "n_entities"):
            self.assertIn(key, w)
        self.assertEqual(w["n"], 32)
        self.assertEqual(w["k"], 1)
        self.assertIs(w["within"], True)


if __name__ == "__main__":
    unittest.main()
