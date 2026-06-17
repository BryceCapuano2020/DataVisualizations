#!/usr/bin/env python3
"""Tests for the DESCRIPTIVE categorical (between-group) variance-decomposition certification
in agent/integrity.py.

A categorical_decomposition badge reports eta^2 — the share of a continuous outcome's variance
accounted for by a categorical grouping (= one-way ANOVA R^2). The gate recomputes eta^2 and the
group count k from the shipped rows via catalog.derive.eta_squared_from_rows (outcome coerced;
group kept RAW) and FAILS on a mismatch (stat-verification), on a missing/absent column or
unverifiable shape (stat-linkage), or on an n that does not equal the clean count (stat-linkage).
Built by CALLING the core so the happy path is genuine; then tampered/structural cases prove the
gate bites. Strictly descriptive throughout — no causal claim is made or tested here.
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
from catalog.derive import eta_squared_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# Two groups with clear separation (string labels), so eta^2 is well-defined and non-trivial.
def _grouped_rows():
    rows = []
    for v in (1.0, 2.0, 3.0, 2.5):
        rows.append({"country": f"A{v}", "score": v, "regime": "Has quota"})
    for v in (7.0, 8.0, 9.0, 8.5):
        rows.append({"country": f"B{v}", "score": v, "regime": "No quota"})
    return rows


def _build(rows, tamper=None, drop_source=False, outcome="score", group="regime"):
    core = eta_squared_from_rows(rows, "score", "regime")
    assert core is not None
    cd = {
        "outcome": outcome,
        "group": group,
        "eta_squared": round(core["eta_squared"], 6),
        "k": core["k"],
        "n": core["n"],
    }
    if tamper:
        tamper(cd)
    stats = {"relationship": "categorical_decomposition", "n": cd["n"],
             "categorical_decomposition": cd}
    if not drop_source:
        stats["source_dataset_id"] = "d"

    cols = [_column("country", "string"), _column("score"), _column("regime", "string")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect the regime not to line up with the score at all.",
        "finding": "The regime grouping accounts for much of the spread in the score.",
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "d",
            "caption": "the regime grouping accounts for most of the spread in the score",
            "vega_lite": {"mark": "point", "encoding": {"x": {"field": "regime"},
                                                        "y": {"field": "score"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestCategoricalDecompositionBadge(unittest.TestCase):

    def test_genuine_decomposition_passes(self):
        findings = integrity.run_integrity_checks(_build(_grouped_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_eta_squared_fails(self):
        b = _build(_grouped_rows(), tamper=lambda c: c.update(eta_squared=0.05))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_k_fails(self):
        b = _build(_grouped_rows(), tamper=lambda c: c.update(k=5))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_outcome_column_is_linkage(self):
        b = _build(_grouped_rows(), outcome="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_group_column_is_linkage(self):
        b = _build(_grouped_rows(), group="nope")
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_n_mismatch_is_linkage(self):
        b = _build(_grouped_rows(), tamper=lambda c: c.update(n=99))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_missing_source_is_linkage(self):
        b = _build(_grouped_rows(), drop_source=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_small_eta_is_not_degenerate(self):
        # Unlike a near-zero correlation decomposition, a SMALL share of variance accounted for
        # is an honest descriptive finding, not an artifact — it must PASS (no degenerate guard).
        rows = []
        for i in range(20):
            # The grouping barely separates the outcome (overlapping ranges) -> small eta^2.
            rows.append({"country": f"A{i}", "score": float(i % 7), "regime": "Has quota"})
            rows.append({"country": f"B{i}", "score": float(i % 7) + 0.2, "regime": "No quota"})
        core = eta_squared_from_rows(rows, "score", "regime")
        self.assertIsNotNone(core)
        self.assertLess(core["eta_squared"], 0.1)  # genuinely small
        b = _build(rows)
        self.assertEqual(_fatals(integrity.run_integrity_checks(b)), [])

    def test_single_group_is_linkage(self):
        # A dataset whose group column has only one value cannot form a between-group contrast.
        rows = [{"country": f"C{i}", "score": float(i), "regime": "Has quota"}
                for i in range(6)]
        # Build a badge by hand (the core would return None), then assert the gate rejects it.
        cd = {"outcome": "score", "group": "regime", "eta_squared": 0.5, "k": 1, "n": 6}
        cols = [_column("country", "string"), _column("score"), _column("regime", "string")]
        ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
              "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
        bundle = {
            "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
            "published_at": None, "datasets": [ds],
            "visuals": [{"id": "v1", "dataset_id": "d", "caption": "c",
                         "vega_lite": {"mark": "point",
                                       "encoding": {"x": {"field": "regime"},
                                                    "y": {"field": "score"}}},
                         "stats": {"relationship": "categorical_decomposition", "n": 6,
                                   "source_dataset_id": "d",
                                   "categorical_decomposition": cd}}],
            "articles": [],
        }
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(bundle))))


if __name__ == "__main__":
    unittest.main()
