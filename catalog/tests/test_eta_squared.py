#!/usr/bin/env python3
"""Tests for catalog/derive.py::eta_squared_from_rows + categorical_decompose — the
DESCRIPTIVE between-group variance decomposition (correlation-ratio eta^2) the integrity
gate recomputes against.

eta^2 = between-group SS / total SS = the share of a continuous outcome's variance accounted
for by a categorical grouping (equivalently the R^2 of a one-way ANOVA). Strictly descriptive:
these tests assert the arithmetic, the drop-missing discipline, determinism, and the catalog
join — never a causal claim. Pure-stdlib unittest; CSV fixtures via data_dir=.
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import eta_squared_from_rows, categorical_decompose, regress_from_rows


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


# Hand-computable fixture: group A = [1,2,3] (mean 2), B = [5,6,7] (mean 6).
# grand mean = 4; between = 3*(2-4)^2 + 3*(6-4)^2 = 24; within = 4; total = 28; eta^2 = 24/28.
def _two_group_rows():
    rows = []
    for v in (1, 2, 3):
        rows.append({"iso3": f"A{v}", "y": float(v), "g": "A"})
    for v in (5, 6, 7):
        rows.append({"iso3": f"B{v}", "y": float(v), "g": "B"})
    return rows


class TestEtaSquaredCore(unittest.TestCase):

    def test_hand_computed_arithmetic(self):
        core = eta_squared_from_rows(_two_group_rows(), "y", "g")
        self.assertIsNotNone(core)
        self.assertEqual(core["n"], 6)
        self.assertEqual(core["k"], 2)
        self.assertAlmostEqual(core["grand_mean"], 4.0, places=12)
        self.assertAlmostEqual(core["between_ss"], 24.0, places=9)
        self.assertAlmostEqual(core["within_ss"], 4.0, places=9)
        self.assertAlmostEqual(core["total_ss"], 28.0, places=9)
        self.assertAlmostEqual(core["eta_squared"], 24.0 / 28.0, places=12)

    def test_ss_identity(self):
        core = eta_squared_from_rows(_two_group_rows(), "y", "g")
        self.assertAlmostEqual(core["between_ss"] + core["within_ss"],
                               core["total_ss"], places=9)

    def test_equals_one_way_anova_r2(self):
        # eta^2 is the R^2 of regressing the outcome on a group indicator. With 2 groups a
        # single 0/1 dummy reproduces it exactly via the shared OLS core.
        rows = _two_group_rows()
        for r in rows:
            r["dummy"] = 1.0 if r["g"] == "B" else 0.0
        core = eta_squared_from_rows(rows, "y", "g")
        fit = regress_from_rows(rows, "y", [("dummy", "raw")])
        self.assertAlmostEqual(core["eta_squared"], fit["r2"], places=9)

    def test_group_means_reported_sorted(self):
        core = eta_squared_from_rows(_two_group_rows(), "y", "g")
        self.assertEqual([g["group"] for g in core["groups"]], ["A", "B"])
        self.assertEqual([g["n"] for g in core["groups"]], [3, 3])
        self.assertAlmostEqual(core["groups"][0]["mean"], 2.0, places=12)
        self.assertAlmostEqual(core["groups"][1]["mean"], 6.0, places=12)

    def test_numeric_flag_group(self):
        # A 0/1 numeric flag groups identically to its string form.
        rows = [{"y": float(v), "flag": 0} for v in (1, 2, 3)] + \
               [{"y": float(v), "flag": 1} for v in (5, 6, 7)]
        core = eta_squared_from_rows(rows, "y", "flag")
        self.assertAlmostEqual(core["eta_squared"], 24.0 / 28.0, places=12)
        self.assertEqual(core["k"], 2)

    def test_order_independent(self):
        rows = _two_group_rows()
        shuffled = list(reversed(rows))
        a = eta_squared_from_rows(rows, "y", "g")
        b = eta_squared_from_rows(shuffled, "y", "g")
        self.assertAlmostEqual(a["eta_squared"], b["eta_squared"], places=12)
        self.assertEqual(a["k"], b["k"])

    def test_deterministic(self):
        rows = _two_group_rows()
        self.assertEqual(eta_squared_from_rows(rows, "y", "g"),
                         eta_squared_from_rows(rows, "y", "g"))

    def test_drop_missing_outcome_and_group(self):
        rows = _two_group_rows()
        rows.append({"iso3": "X", "y": "n/a", "g": "A"})   # non-numeric outcome -> dropped
        rows.append({"iso3": "Y", "y": 9.0, "g": None})     # missing group -> dropped
        rows.append({"iso3": "Z", "y": 9.0, "g": "  "})     # blank group -> dropped
        core = eta_squared_from_rows(rows, "y", "g")
        self.assertEqual(core["n"], 6)  # the 3 junk rows are not counted
        self.assertAlmostEqual(core["eta_squared"], 24.0 / 28.0, places=12)


class TestEtaSquaredGuards(unittest.TestCase):

    def test_single_group_returns_none(self):
        rows = [{"y": float(v), "g": "A"} for v in range(5)]
        self.assertIsNone(eta_squared_from_rows(rows, "y", "g"))

    def test_constant_outcome_returns_none(self):
        rows = [{"y": 3.0, "g": "A"}, {"y": 3.0, "g": "B"}, {"y": 3.0, "g": "A"}]
        self.assertIsNone(eta_squared_from_rows(rows, "y", "g"))

    def test_too_few_rows_returns_none(self):
        rows = [{"y": 1.0, "g": "A"}]
        self.assertIsNone(eta_squared_from_rows(rows, "y", "g"))


class TestCategoricalDecomposeCatalog(unittest.TestCase):

    def test_joins_and_decomposes_string_group(self):
        rows = _two_group_rows()
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "score"],
                       [[r["iso3"], r["y"]] for r in rows])
            _write_csv(td, "grp", ["iso3", "regime"],
                       [[r["iso3"], r["g"]] for r in rows])
            res = categorical_decompose("outcome", "grp", data_dir=td)
        self.assertIsNotNone(res)
        self.assertEqual(res["op"], "categorical_decompose")
        self.assertEqual(res["outcome_field"], "score")
        self.assertEqual(res["group_field"], "regime")
        self.assertAlmostEqual(res["stats"]["eta_squared"], 24.0 / 28.0, places=12)
        # The shipped rows carry the RAW (string) group verbatim so the gate recomputes.
        self.assertEqual({r["regime"] for r in res["rows"]}, {"A", "B"})

    def test_same_value_column_name_disambiguated(self):
        rows = _two_group_rows()
        with tempfile.TemporaryDirectory() as td:
            # Both datasets name their value column "value" -> the group is renamed.
            _write_csv(td, "outcome", ["iso3", "value"],
                       [[r["iso3"], r["y"]] for r in rows])
            _write_csv(td, "grp", ["iso3", "value"],
                       [[r["iso3"], r["g"]] for r in rows])
            res = categorical_decompose("outcome", "grp", data_dir=td)
        self.assertEqual(res["outcome_field"], "value")
        self.assertEqual(res["group_field"], "value_group")
        self.assertAlmostEqual(res["stats"]["eta_squared"], 24.0 / 28.0, places=12)

    def test_dup_group_key_raises(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "score"],
                       [["A", 1.0], ["B", 2.0], ["C", 3.0]])
            _write_csv(td, "grp", ["iso3", "regime"],
                       [["A", "x"], ["A", "y"], ["B", "x"], ["C", "y"]])  # A duplicated
            with self.assertRaises(ValueError):
                categorical_decompose("outcome", "grp", data_dir=td)

    def test_year_cross_section(self):
        # A 2-year panel: --year auto slices to one cross-section (no pooling across years).
        rows = []
        for yr in ("2000", "2010"):
            for v in (1, 2, 3):
                rows.append([f"A{v}", yr, float(v), "A"])
            for v in (5, 6, 7):
                rows.append([f"B{v}", yr, float(v), "B"])
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "year", "score"],
                       [[r[0], r[1], r[2]] for r in rows])
            _write_csv(td, "grp", ["iso3", "year", "regime"],
                       [[r[0], r[1], r[3]] for r in rows])
            res = categorical_decompose("outcome", "grp", year="auto", data_dir=td)
        self.assertIsNotNone(res)
        self.assertEqual(res["stats"]["n"], 6)  # one year only, not pooled to 12
        self.assertIn(res["year"], ("2000", "2010"))

    def test_constant_outcome_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "score"],
                       [["A", 5.0], ["B", 5.0], ["C", 5.0]])
            _write_csv(td, "grp", ["iso3", "regime"],
                       [["A", "x"], ["B", "y"], ["C", "x"]])
            self.assertIsNone(categorical_decompose("outcome", "grp", data_dir=td))


if __name__ == "__main__":
    unittest.main()
