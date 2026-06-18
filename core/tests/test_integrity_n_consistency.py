#!/usr/bin/env python3
"""Regression tests for the n-consistency heuristic's explicit-linkage exemption.

The n-consistency check (core/integrity._check_stats_per_visual, Check 5) is the LEGACY
heuristic for bivariate correlation badges that carry NO explicit linkage: it infers the
joined dataset by matching stats.n to a derived dataset's row count. A badge that names its
source explicitly (source_dataset_id) is EXEMPT — its n is verified against that named
dataset by the relationship's dedicated verifier, and the source may be a fresh (not derived)
dataset whose row count this heuristic never considers. Running it there produced false
n-consistency warnings (e.g. a period_return badge with n=periods on a fresh price series,
which --strict then promoted to fatal).

These tests pin BOTH halves: the legacy heuristic still fires for a no-source_dataset_id badge
whose n matches no derived dataset, and an explicit-source badge is exempt.
"""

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


def _bundle_with_derived_9rows():
    """A bundle whose only DERIVED dataset has 9 rows (derived_from set)."""
    return {
        "datasets": [
            {
                "id": "joined-9",
                "derived_from": ["a", "b"],
                "columns": [{"name": "x", "type": "number"}, {"name": "y", "type": "number"}],
                "rows": [{"x": i, "y": i} for i in range(9)],
            },
        ],
        "visuals": [],
    }


def _n_consistency(findings):
    return [f for f in findings if f.check == "n-consistency"]


class TestNConsistencyExemption(unittest.TestCase):
    def test_legacy_correlation_badge_without_source_still_warns(self):
        """A bivariate badge with NO source_dataset_id whose n matches no derived dataset
        still trips the legacy n-consistency heuristic (back-compat preserved)."""
        bundle = _bundle_with_derived_9rows()
        vis = {"stats": {"relationship": "correlation", "pearson_r": 0.5, "n": 10}}
        findings = []
        integrity._check_stats_per_visual(bundle, vis, "visuals[0].stats", findings)
        self.assertEqual(
            len(_n_consistency(findings)), 1,
            "a no-source correlation badge with n matching no derived dataset must warn",
        )

    def test_explicit_source_badge_is_exempt(self):
        """A badge naming its source_dataset_id is exempt — even when its n (e.g. a
        period_return's period count on a fresh series) matches no derived dataset."""
        bundle = _bundle_with_derived_9rows()
        # n=10 matches no derived dataset (the only derived one has 9 rows), but the badge
        # names its source explicitly, so the legacy heuristic must NOT fire.
        vis = {"stats": {"relationship": "period_return", "source_dataset_id": "sp500", "n": 10}}
        findings = []
        integrity._check_stats_per_visual(bundle, vis, "visuals[0].stats", findings)
        self.assertEqual(
            _n_consistency(findings), [],
            "an explicit-source badge must be exempt from the legacy n-consistency heuristic",
        )


if __name__ == "__main__":
    unittest.main()
