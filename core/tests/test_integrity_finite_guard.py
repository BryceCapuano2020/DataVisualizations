#!/usr/bin/env python3
"""Regression: the integrity gate must FATAL on a CLAIMED NaN / Inf scalar (the finite-guard rung).

A claimed NaN defeats every `abs(actual - claimed) > tol` comparison (all comparisons with NaN are
False), so a fabricated NaN slips every ABSOLUTE tolerance. A claimed +/-Inf collapses any RELATIVE
band — `tol = TOL * max(1, |claimed|)` becomes Inf, so `|actual - Inf| > Inf` is False — so a
fabricated infinity slips the relative-band verifiers (period_return, etc.). No honest recompute of
these statistics yields a non-finite value, so a claimed value that must be finite but arrives as
NaN/Inf is illegitimate and must be a FATAL stat-verification.

Each clean bundle is built by ACTUALLY recomputing the badge from the rows (reusing the existing
per-badge test builders), then a single scalar is tampered to NaN / +Inf. Before the finite guard
these bundles passed clean (the comparison was defeated); after, each is fatal.
"""

import math
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402

# Reuse the clean-bundle builders from the per-badge tamper suites so the happy path is a
# genuinely reproducible badge (every other field recomputes from the shipped rows).
from core.tests.test_integrity_period_return import _build as _build_pr, _price_rows  # noqa: E402
from core.tests.test_integrity_robustness import (  # noqa: E402
    _build_corr, _corr_rows, _corr_stat, _with_loo)
from core.tests.test_integrity_control_swap import _build as _build_cs  # noqa: E402
from catalog.derive import leave_one_out_influence  # noqa: E402

_NONFINITE = (("nan", float("nan")), ("+inf", float("inf")), ("-inf", float("-inf")))


def _fatal_checks(bundle):
    return {f.check for f in integrity.run_integrity_checks(bundle) if f.is_fatal()}


class TestFiniteGuardPeriodReturn(unittest.TestCase):
    """period_return.total_return uses a RELATIVE band — the Inf-collapse case."""

    def test_nonfinite_total_return_is_fatal(self):
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                b = _build_pr(_price_rows(), tamper=lambda pr, v=val: pr.update(total_return=v))
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) total_return not rejected")

    def test_nonfinite_step_pct_change_is_fatal(self):
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                def bump(pr, v=val):
                    pr["returns"][0]["pct_change"] = v
                b = _build_pr(_price_rows(), tamper=bump)
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) pct_change not rejected")


class TestFiniteGuardRobustness(unittest.TestCase):
    """robustness.point uses an ABSOLUTE band — the NaN-defeats-compare case."""

    def test_nonfinite_point_is_fatal(self):
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                b = _build_corr(_corr_rows(), tamper=lambda rob, v=val: rob.update(point=v))
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) robustness.point not rejected")

    def test_nonfinite_loo_value_is_fatal(self):
        # A non-finite element of the per-dropped-unit jackknife vector (attach a TRUE vector to the
        # clean summary first, then poison element 0).
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                rows = _corr_rows()
                rob = _with_loo(dict(leave_one_out_influence(rows, _corr_stat)), rows, _corr_stat)

                def poison(r, v=val):
                    r["loo_values"][0] = v
                b = _build_corr(rows, robustness=rob, tamper=poison)
                self.assertIsInstance(
                    b["visuals"][0]["stats"]["robustness"].get("loo_values"), list,
                    "expected a loo_values vector on the tampered bundle")
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) loo_values element not rejected")


class TestFiniteGuardControlSwap(unittest.TestCase):
    """control_swap total_r and per-candidate adjusted_r — absolute bands."""

    def test_nonfinite_total_r_is_fatal(self):
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                b = _build_cs(tamper=lambda s, v=val: s.update(total_r=v))
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) control_swap.total_r not rejected")

    def test_nonfinite_candidate_adjusted_r_is_fatal(self):
        for label, val in _NONFINITE:
            with self.subTest(value=label):
                b = _build_cs(tamper=lambda s, v=val: s["candidates"][0].update(adjusted_r=v))
                self.assertIn("stat-verification", _fatal_checks(b),
                              msg=f"non-finite ({label}) candidate.adjusted_r not rejected")


class TestFiniteGuardSanity(unittest.TestCase):
    """The clean (finite) bundles still certify — the guard does not over-fire."""

    def test_clean_bundles_pass(self):
        self.assertNotIn("stat-verification", _fatal_checks(_build_pr(_price_rows())))
        self.assertNotIn("stat-verification", _fatal_checks(_build_corr(_corr_rows())))
        self.assertNotIn("stat-verification", _fatal_checks(_build_cs()))


if __name__ == "__main__":
    unittest.main()
