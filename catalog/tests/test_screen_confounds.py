#!/usr/bin/env python3
"""Tests for catalog/derive.py::screen_confounds_from_rows — the ADVERSARIAL CONFOUND SCREEN.

For a headline focal X–Y association it reuses decompose_association_from_rows on EACH candidate
covariate (one at a time) to report the share of the X–Y association that controlling for that
covariate statistically accounts for, ranks them, and names the single strongest dissolver.
Strictly descriptive: these tests assert the arithmetic, ranking/determinism, and the None/empty
contract — never a causal claim. Pure-stdlib unittest.
"""

import math
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import (
    screen_confounds_from_rows, decompose_association_from_rows,
)


def _planted_confound_rows(n=120):
    """A PLANTED confound z that drives BOTH x and y, so adjusting for z dissolves most of the
    x–y association. Also an INDEPENDENT covariate w that has nothing to do with x or y, so it
    accounts for ~none. Deterministic 'noise' so the screen is stable."""
    rows = []
    for i in range(n):
        z = i / 20.0
        # x and y both driven mostly by z -> their association is largely a shadow of z.
        x = z + (math.sin(i * 1.7)) * 0.15
        y = z + (math.cos(i * 1.1)) * 0.15
        w = math.sin(i * 0.31) * 5.0  # independent of x, y, and z
        rows.append({"iso3": f"E{i}", "y": y, "x": x, "z": z, "w": w})
    return rows


class TestStrongestDissolver(unittest.TestCase):

    def test_planted_confound_is_strongest(self):
        rows = _planted_confound_rows()
        res = screen_confounds_from_rows(rows, "y", "x", ["z", "w"])
        self.assertIsNotNone(res)
        self.assertEqual(res["strongest"]["field"], "z")
        # z accounts for most of the association; w for almost none.
        by = {c["field"]: c for c in res["candidates"]}
        self.assertGreater(by["z"]["share_accounted"], 0.5)
        self.assertLess(by["w"]["share_accounted"], 0.15)

    def test_independent_candidate_accounts_for_near_none(self):
        rows = _planted_confound_rows()
        res = screen_confounds_from_rows(rows, "y", "x", ["w"])
        self.assertIsNotNone(res)
        self.assertLess(abs(res["candidates"][0]["share_accounted"]), 0.15)

    def test_matches_decompose_core_per_candidate(self):
        # The screen must be a thin wrapper over decompose_association_from_rows — each
        # candidate's share must equal the single-adjustor decomposition's share exactly.
        rows = _planted_confound_rows()
        res = screen_confounds_from_rows(rows, "y", "x", ["z", "w"])
        for c in res["candidates"]:
            core = decompose_association_from_rows(rows, "y", ("x", "raw"), [(c["field"], "raw")])
            self.assertAlmostEqual(c["share_accounted"], core["share_accounted"], places=12)
            self.assertAlmostEqual(c["adjusted_r"], core["adjusted_r"], places=12)
            self.assertAlmostEqual(res["total_r"], core["total_r"], places=12)


class TestRankingDeterminism(unittest.TestCase):

    def test_ranked_share_descending(self):
        rows = _planted_confound_rows()
        res = screen_confounds_from_rows(rows, "y", "x", ["w", "z"])
        shares = [c["share_accounted"] for c in res["candidates"]]
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertEqual(res["candidates"][0]["field"], "z")

    def test_order_independent(self):
        rows = _planted_confound_rows()
        a = screen_confounds_from_rows(rows, "y", "x", ["z", "w"])
        b = screen_confounds_from_rows(rows, "y", "x", ["w", "z"])
        self.assertEqual(a, b)

    def test_tie_breaks_on_field_name(self):
        # Two IDENTICAL candidate columns (zz1, zz2) tie on share -> field-name ascending order.
        rows = _planted_confound_rows()
        for r in rows:
            r["zz1"] = r["z"]
            r["zz2"] = r["z"]
        res = screen_confounds_from_rows(rows, "y", "x", ["zz2", "zz1"])
        names = [c["field"] for c in res["candidates"]]
        self.assertEqual(names, ["zz1", "zz2"])


class TestSkipAndGuards(unittest.TestCase):

    def test_skips_focal_and_outcome_candidates(self):
        rows = _planted_confound_rows()
        # x (focal) and y (outcome) as candidates are skipped; only z is screened.
        res = screen_confounds_from_rows(rows, "y", "x", ["x", "y", "z"])
        self.assertEqual([c["field"] for c in res["candidates"]], ["z"])

    def test_no_candidates_returns_none(self):
        rows = _planted_confound_rows()
        self.assertIsNone(screen_confounds_from_rows(rows, "y", "x", []))

    def test_all_candidates_self_returns_none(self):
        rows = _planted_confound_rows()
        # Only the focal/outcome offered as candidates -> nothing screenable.
        self.assertIsNone(screen_confounds_from_rows(rows, "y", "x", ["x", "y"]))

    def test_underdetermined_returns_none(self):
        # n=2 <= k+1=3 for every candidate -> the core returns None for all -> screen None.
        rows = [{"y": 1.0, "x": 2.0, "z": 3.0}, {"y": 2.0, "x": 1.0, "z": 1.0}]
        self.assertIsNone(screen_confounds_from_rows(rows, "y", "x", ["z"]))

    def test_constant_focal_returns_none(self):
        rows = [{"y": float(i), "x": 5.0, "z": float(i % 4)} for i in range(20)]
        self.assertIsNone(screen_confounds_from_rows(rows, "y", "x", ["z"]))

    def test_degenerate_candidate_dropped_others_survive(self):
        # A constant candidate makes its adjusted fit singular -> core None -> dropped, while a
        # real candidate still screens. The screen returns the surviving one.
        rows = _planted_confound_rows()
        for r in rows:
            r["const"] = 1.0
        res = screen_confounds_from_rows(rows, "y", "x", ["const", "z"])
        self.assertEqual([c["field"] for c in res["candidates"]], ["z"])


class TestLogFocal(unittest.TestCase):

    def test_log_focal_screens(self):
        # A strictly-positive focal logged: the screen passes the transform through to the core.
        rows = [{"y": math.log(i + 2) + (i % 3) * 0.1, "x": float((i + 1) * 10),
                 "z": float(i)} for i in range(40)]
        res = screen_confounds_from_rows(rows, "y", "x", ["z"], focal_transform="log")
        self.assertIsNotNone(res)
        self.assertEqual(res["focal_transform"], "log")
        core = decompose_association_from_rows(rows, "y", ("x", "log"), [("z", "raw")])
        self.assertAlmostEqual(res["total_r"], core["total_r"], places=12)


if __name__ == "__main__":
    unittest.main()
