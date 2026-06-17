#!/usr/bin/env python3
"""Tests for the DESCRIPTIVE historical-percentile certification in core/integrity.py.

A historical_percentile badge reports where an observed value sits within the historical
distribution of one numeric column — the midrank percentile rank. The gate recomputes the rank
of the badge's CLAIMED observed value from the shipped column via
catalog.derive.historical_percentile_from_rows and FAILS on a rank mismatch (stat-verification),
on a tampered observed that no longer matches the claimed rank (stat-verification), on a
missing/absent column or unverifiable shape (stat-linkage), on an n that does not equal the
recomputed count (stat-linkage), or on a missing source link (stat-linkage). Built by CALLING the
core so the happy path is genuine; then tampered/structural cases prove the gate bites.

Strictly descriptive throughout — no causal claim is made or tested here.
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
from catalog.derive import historical_percentile_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# Distribution [1,2,3,4,5]; observed=4 -> rank (3 + 0.5)/5 = 0.7.
def _move_rows():
    return [{"move": v} for v in (1.0, 2.0, 3.0, 4.0, 5.0)]


def _build(rows, observed=4.0, tamper=None, drop_source=False, move_field="move"):
    rec = historical_percentile_from_rows(rows, "move", observed=observed)
    assert rec is not None
    hp = {
        "move_field": move_field,
        "observed": round(rec["observed"], 6),
        "percentile_rank": round(rec["percentile_rank"], 6),
        "n": rec["n"],
        "min": round(rec["min"], 6),
        "max": round(rec["max"], 6),
    }
    if tamper:
        tamper(hp)
    stats = {"relationship": "historical_percentile", "n": rec["n"], "historical_percentile": hp}
    if not drop_source:
        stats["source_dataset_id"] = "d"

    cols = [_column("move")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect today's move to be unremarkable in history.",
        "finding": "Today's move sits at the 70th percentile of history.",
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "d",
            "caption": "move: observed 4.00 sits at the 70% percentile of 5 historical values",
            "vega_lite": {"mark": "tick", "encoding": {"x": {"field": "move"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestHistoricalPercentileBadge(unittest.TestCase):

    def test_genuine_historical_percentile_passes(self):
        findings = integrity.run_integrity_checks(_build(_move_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_explicit_observed_passes(self):
        # observed=5 -> rank (4 + 0.5)/5 = 0.9; certifies clean.
        findings = integrity.run_integrity_checks(_build(_move_rows(), observed=5.0))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_percentile_rank_fails(self):
        b = _build(_move_rows(), tamper=lambda hp: hp.update(percentile_rank=0.10))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_observed_fails(self):
        # Change observed so the claimed rank no longer matches the rank of the claimed observed.
        b = _build(_move_rows(), tamper=lambda hp: hp.update(observed=1.0))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_move_column_is_linkage(self):
        b = _build(_move_rows(), move_field="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_n_mismatch_is_linkage(self):
        b = _build(_move_rows(), tamper=lambda hp: hp.update(n=99))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_missing_source_is_linkage(self):
        b = _build(_move_rows(), drop_source=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))


if __name__ == "__main__":
    unittest.main()
