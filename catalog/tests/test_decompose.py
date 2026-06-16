#!/usr/bin/env python3
"""Tests for catalog/derive.py::decompose_association_from_rows + decompose_association —
the DESCRIPTIVE association-decomposition primitive the integrity gate recomputes against.

It decomposes an OBSERVED association under adjustment (total_r -> adjusted_r, and the share
accounted for by the adjustor set). Strictly descriptive: these tests assert the arithmetic
and determinism, never a causal claim. Pure-stdlib unittest; CSV fixtures via data_dir=.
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
    decompose_association_from_rows, decompose_association, regress_from_rows,
)
from catalog.join import _pearson


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _confounded_rows(n=120):
    """A moderate, realistic confound: latent z; x = 0.5z + noise (so x,z are correlated but
    NOT severely collinear); y = 0.6z + 0.5x + noise. The x–y association attenuates — but
    does not vanish — after adjusting for z. Deterministic 'noise' so the test is stable."""
    rows = []
    for i in range(n):
        z = i / 20.0
        x = 0.5 * z + (math.sin(i * 1.7) + math.cos(i * 0.9)) * 0.6
        y = 0.6 * z + 0.5 * x + (math.sin(i * 2.3) + math.cos(i * 1.1)) * 0.6
        rows.append({"iso3": f"E{i}", "y": y, "x": x, "z": z})
    return rows


class TestDecomposeCore(unittest.TestCase):

    def test_total_adjusted_share_arithmetic(self):
        rows = _confounded_rows()
        core = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
        self.assertIsNotNone(core)
        # total_r is the plain Pearson(x, y); adjusted_r is the focal's partial from the fit.
        self.assertAlmostEqual(
            core["total_r"], _pearson([r["x"] for r in rows], [r["y"] for r in rows]),
            places=9)
        fit = regress_from_rows(rows, "y", [("x", "raw"), ("z", "raw")])
        self.assertAlmostEqual(core["adjusted_r"], fit["predictors"]["x"]["partial_r"],
                               places=9)
        # share = (|total| - |adjusted|) / |total|.
        self.assertAlmostEqual(
            core["share_accounted"],
            (abs(core["total_r"]) - abs(core["adjusted_r"])) / abs(core["total_r"]),
            places=9)
        # The association genuinely attenuates here (z accounts for a real share).
        self.assertGreater(abs(core["total_r"]), abs(core["adjusted_r"]))
        self.assertGreater(core["share_accounted"], 0.2)

    def test_deterministic(self):
        rows = _confounded_rows()
        a = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
        b = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
        self.assertEqual(a, b)

    def test_carries_vifs(self):
        rows = _confounded_rows()
        core = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
        self.assertIsNotNone(core["focal"]["vif"])
        self.assertEqual(core["focal"]["field"], "x")
        self.assertEqual([a["field"] for a in core["adjustors"]], ["z"])

    def test_log_focal_uses_same_scale_for_both(self):
        # A strictly-positive focal logged: total_r must be Pearson(log x, y), not raw x.
        rows = [{"iso3": f"E{i}", "y": math.log(i + 2) + (i % 3) * 0.1,
                 "x": float((i + 1) * 10), "z": float(i)} for i in range(40)]
        core = decompose_association_from_rows(rows, "y", ("x", "log"), [("z", "raw")])
        self.assertIsNotNone(core)
        self.assertAlmostEqual(
            core["total_r"],
            _pearson([math.log(r["x"]) for r in rows], [r["y"] for r in rows]), places=9)


class TestDecomposeGuards(unittest.TestCase):

    def test_constant_focal_returns_none(self):
        rows = [{"iso3": f"E{i}", "y": float(i), "x": 5.0, "z": float(i % 4)}
                for i in range(20)]
        self.assertIsNone(
            decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")]))

    def test_log_nonpositive_returns_none(self):
        rows = [{"iso3": f"E{i}", "y": float(i), "x": float(i - 5), "z": float(i)}
                for i in range(20)]  # x crosses 0 -> log undefined
        self.assertIsNone(
            decompose_association_from_rows(rows, "y", ("x", "log"), [("z", "raw")]))

    def test_underdetermined_returns_none(self):
        rows = [{"iso3": "A", "y": 1.0, "x": 2.0, "z": 3.0},
                {"iso3": "B", "y": 2.0, "x": 1.0, "z": 1.0}]  # n=2 <= k+1=3
        self.assertIsNone(
            decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")]))


class TestDecomposeCatalog(unittest.TestCase):

    def test_joins_and_decomposes(self):
        rows = _confounded_rows()
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "yv"], [[r["iso3"], r["y"]] for r in rows])
            _write_csv(td, "focal", ["iso3", "xv"], [[r["iso3"], r["x"]] for r in rows])
            _write_csv(td, "adj", ["iso3", "zv"], [[r["iso3"], r["z"]] for r in rows])
            res = decompose_association("outcome", "focal", ["adj"], data_dir=td)
        self.assertIsNotNone(res)
        self.assertEqual(res["op"], "decompose_association")
        s = res["stats"]
        self.assertGreater(abs(s["total_r"]), abs(s["adjusted_r"]))
        self.assertGreater(s["share_accounted"], 0.2)

    def test_collinear_adjustor_warns(self):
        # Make the focal nearly equal to the adjustor -> severe collinearity warning.
        rows = []
        for i in range(60):
            z = i / 5.0
            rows.append({"iso3": f"E{i}", "y": z + (i % 3) * 0.1,
                         "x": z + 0.001 * (i % 2), "z": z})
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "yv"], [[r["iso3"], r["y"]] for r in rows])
            _write_csv(td, "focal", ["iso3", "xv"], [[r["iso3"], r["x"]] for r in rows])
            _write_csv(td, "adj", ["iso3", "zv"], [[r["iso3"], r["z"]] for r in rows])
            res = decompose_association("outcome", "focal", ["adj"], data_dir=td)
        self.assertIsNotNone(res)
        self.assertTrue(any("collinear" in w.lower() for w in res["stats"]["warnings"]))


if __name__ == "__main__":
    unittest.main()
