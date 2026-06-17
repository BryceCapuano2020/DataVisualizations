#!/usr/bin/env python3
"""Tests for the DESCRIPTIVE period-return certification in core/integrity.py.

A period_return badge reports the ordered %-change series of a price/level column over an
ordering column plus the total period return. The gate recomputes both from the shipped
columns via catalog.derive.period_return_from_rows and FAILS on a mismatch (stat-verification),
on a missing/absent column or unverifiable shape (stat-linkage), on an n that does not equal the
recomputed period count (stat-linkage), or on a missing source link (stat-linkage). Built by
CALLING the core so the happy path is genuine; then tampered/structural cases prove the gate
bites.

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
from catalog.derive import period_return_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# Prices 100 -> 110 -> 121 over three dates: pct_changes [0.10, 0.10], total 0.21.
def _price_rows():
    return [
        {"date": "2024-01-01", "price": 100.0},
        {"date": "2024-02-01", "price": 110.0},
        {"date": "2024-03-01", "price": 121.0},
    ]


def _build(rows, tamper=None, drop_source=False, price_field="price", period_field="date"):
    rec = period_return_from_rows(rows, "price", "date")
    assert rec is not None
    pr = {
        "price_field": price_field,
        "period_field": period_field,
        "n": rec["n"],
        "first_period": rec["first_period"],
        "last_period": rec["last_period"],
        "first_price": rec["first_price"],
        "last_price": rec["last_price"],
        "total_return": round(rec["total_return"], 6),
        "returns": [
            {"date": s["date"], "pct_change": round(s["pct_change"], 6)}
            for s in rec["returns"]
        ],
    }
    if tamper:
        tamper(pr)
    stats = {"relationship": "period_return", "n": rec["n"], "period_return": pr}
    if not drop_source:
        stats["source_dataset_id"] = "d"

    cols = [_column("date", "string"), _column("price")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect the level to be flat over the window.",
        "finding": "The level rose 21% over the window.",
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "d",
            "caption": "price over date: total return +21.0%",
            "vega_lite": {"mark": "line", "encoding": {"x": {"field": "date"},
                                                       "y": {"field": "price"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestPeriodReturnBadge(unittest.TestCase):

    def test_genuine_period_return_passes(self):
        findings = integrity.run_integrity_checks(_build(_price_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_total_return_fails(self):
        b = _build(_price_rows(), tamper=lambda pr: pr.update(total_return=0.99))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_step_pct_change_fails(self):
        def bump(pr):
            pr["returns"][0]["pct_change"] = 0.50
        b = _build(_price_rows(), tamper=bump)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_price_column_is_linkage(self):
        b = _build(_price_rows(), price_field="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_period_column_is_linkage(self):
        b = _build(_price_rows(), period_field="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_n_mismatch_is_linkage(self):
        b = _build(_price_rows(), tamper=lambda pr: pr.update(n=99))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_missing_source_is_linkage(self):
        b = _build(_price_rows(), drop_source=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))


if __name__ == "__main__":
    unittest.main()
