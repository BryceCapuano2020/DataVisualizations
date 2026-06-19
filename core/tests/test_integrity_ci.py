#!/usr/bin/env python3
"""Tests for the stats.ci bootstrap-CI certification in core/integrity.py (Check 1h).

A stats.ci badge is a DETERMINISTIC percentile-bootstrap confidence interval around the HEADLINE
scalar of whatever certified statistic the visual carries. The gate determines that statistic via
the badge->statistic dispatch, rebuilds the SAME callable over the shipped rows, and recomputes the
interval with catalog.derive.bootstrap_ci at the badge's own level/iterations. Because the bootstrap
is deterministic (seeded by a SHA-256 of the shipped rows + knobs), a clean badge matches to float
precision; the gate FAILS on a tampered bound (stat-verification), on a CI attached to a badge with
no recomputable statistic (stat-linkage), and is a clean NO-OP when ci is absent.

The "good" interval is built by ACTUALLY CALLING bootstrap_ci over the gini headline so the happy
path is genuinely reproducible; then tampered/structural cases prove the gate bites.

Strictly descriptive throughout — a sampling-variability fact, no causal claim is made or tested.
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
from catalog.derive import bootstrap_ci, gini_from_rows, topk_share_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# A skewed value column over 12 rows (no negatives), so the Gini is well-defined and non-zero and
# the bootstrap has a real distribution to resample.
def _skewed_rows(n=12):
    return [{"country": f"C{i}", "v": float(i * i)} for i in range(1, n + 1)]


def _good_ci(rows):
    """The DETERMINISTIC bootstrap CI of the gini headline over `rows` — recomputable by construction."""
    ci = bootstrap_ci(rows, lambda rs: gini_from_rows(rs, "v"))
    assert ci is not None
    return ci


def _build(rows, ci=None, tamper=None, drop_source=False, drop_ci=False,
           omit_concentration=False):
    """A concentration-badge story (gini headline) carrying a stats.ci unless dropped."""
    gini = gini_from_rows(rows, "v")
    assert gini is not None
    share = topk_share_from_rows(rows, "v", 3)
    n = sum(1 for r in rows if integrity._coerce_number(r.get("v")) is not None)
    stats = {"relationship": "concentration", "n": n}
    if not omit_concentration:
        stats["concentration"] = {
            "value_column": "v", "gini": round(gini, 6), "n": n,
            "top_k": 3, "top_k_share": round(share, 6),
        }
    if not drop_source:
        stats["source_dataset_id"] = "d"
    if not drop_ci:
        ci = dict(ci if ci is not None else _good_ci(rows))
        if tamper:
            tamper(ci)
        stats["ci"] = ci

    cols = [_column("country", "string"), _column("v")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect the column to be spread evenly, not concentrated.",
        "finding": "The column is concentrated in a few rows.",
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "d",
            "caption": "v is concentrated in a few rows",
            "vega_lite": {"mark": "bar", "encoding": {"x": {"field": "country"},
                                                      "y": {"field": "v"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestCiBadge(unittest.TestCase):

    def test_matching_ci_passes(self):
        # A CI built by actually calling bootstrap_ci recomputes byte-identically -> clean.
        findings = integrity.run_integrity_checks(_build(_skewed_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_low_fails(self):
        rows = _skewed_rows()
        b = _build(rows, tamper=lambda c: c.update(low=c["low"] - 0.1))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_high_fails(self):
        rows = _skewed_rows()
        b = _build(rows, tamper=lambda c: c.update(high=c["high"] + 0.1))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_point_fails(self):
        rows = _skewed_rows()
        b = _build(rows, tamper=lambda c: c.update(point=c["point"] + 0.1))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_ci_is_clean_noop(self):
        # No ci at all -> Check 1h must never fire (backward-compatible).
        findings = integrity.run_integrity_checks(_build(_skewed_rows(), drop_ci=True))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_ci_on_no_recomputable_statistic_is_linkage(self):
        # A ci present but no certified statistic (no concentration object, no pearson_r, etc.)
        # -> nothing to attach the interval to -> fatal stat-linkage.
        rows = _skewed_rows()
        # Build a self-consistent CI shape, then strip the statistic it could attach to.
        b = _build(rows, ci=_good_ci(rows), omit_concentration=True)
        # Also drop the relationship so no per-relationship dispatch resolves a statistic.
        b["visuals"][0]["stats"].pop("relationship", None)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_recomputed_at_claimed_level_iterations(self):
        # A CI computed at a NON-default level/iterations must still recompute (the gate uses the
        # badge's own knobs, not the module defaults) — proves the level/iterations are honored.
        rows = _skewed_rows()
        ci = bootstrap_ci(rows, lambda rs: gini_from_rows(rs, "v"), level=0.90, iterations=500)
        self.assertIsNotNone(ci)
        findings = integrity.run_integrity_checks(_build(rows, ci=ci))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")


if __name__ == "__main__":
    unittest.main()
