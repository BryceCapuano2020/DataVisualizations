#!/usr/bin/env python3
"""Tests for the DESCRIPTIVE concentration/inequality certification in agent/integrity.py.

A concentration badge reports the Gini coefficient of one non-negative column (and an optional
top-k share). The gate recomputes both from the shipped value column via
catalog.derive.gini_from_rows / topk_share_from_rows and FAILS on a mismatch
(stat-verification), on a missing/absent column or unverifiable shape (stat-linkage), or on an
n that does not equal the clean count (stat-linkage). Built by CALLING the cores so the happy
path is genuine; then tampered/structural cases prove the gate bites.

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
from catalog.derive import gini_from_rows, topk_share_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# A skewed value column over 12 rows (no negatives), so the Gini is well-defined and non-zero.
def _skewed_rows(n=12):
    return [{"country": f"C{i}", "v": float(i * i)} for i in range(1, n + 1)]


def _build(rows, tamper=None, drop_source=False, value_column="v"):
    gini = gini_from_rows(rows, "v")
    assert gini is not None
    share = topk_share_from_rows(rows, "v", 3)
    assert share is not None
    n = sum(1 for r in rows if integrity._coerce_number(r.get("v")) is not None)
    conc = {
        "value_column": value_column,
        "gini": round(gini, 6),
        "n": n,
        "top_k": 3,
        "top_k_share": round(share, 6),
    }
    if tamper:
        tamper(conc)
    stats = {"relationship": "concentration", "n": n, "concentration": conc}
    if not drop_source:
        stats["source_dataset_id"] = "d"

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


class TestConcentrationBadge(unittest.TestCase):

    def test_genuine_concentration_passes(self):
        findings = integrity.run_integrity_checks(_build(_skewed_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_gini_fails(self):
        b = _build(_skewed_rows(), tamper=lambda c: c.update(gini=0.05))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_top_k_share_fails(self):
        b = _build(_skewed_rows(), tamper=lambda c: c.update(top_k_share=0.05))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_column_is_linkage(self):
        # A value_column the dataset never declares -> cannot recompute -> stat-linkage.
        b = _build(_skewed_rows(), value_column="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_n_mismatch_is_linkage(self):
        b = _build(_skewed_rows(), tamper=lambda c: c.update(n=99))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_missing_source_is_linkage(self):
        b = _build(_skewed_rows(), drop_source=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))


if __name__ == "__main__":
    unittest.main()
