#!/usr/bin/env python3
"""Tests for the DESCRIPTIVE association-decomposition certification in agent/integrity.py.

A decomposition badge reports how an observed focal–outcome association attenuates after
adjusting for an adjustor set (total_r -> adjusted_r, and the share accounted for). The gate
recomputes all three from the shipped rows via catalog.derive.decompose_association_from_rows
and FAILS on a mismatch, on a near-zero unadjusted association (decomposition-degenerate), or
on a severely collinear adjustor set (decomposition-collinear). Built by CALLING the core, so
the happy path is genuine; then tampered/degenerate/collinear cases prove the gate bites.

Strictly descriptive throughout — no causal claim is made or tested here.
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
from catalog.derive import decompose_association_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


def _confounded_rows(n=120):
    rows = []
    for i in range(n):
        z = i / 20.0
        x = 0.5 * z + (math.sin(i * 1.7) + math.cos(i * 0.9)) * 0.6
        y = 0.6 * z + 0.5 * x + (math.sin(i * 2.3) + math.cos(i * 1.1)) * 0.6
        rows.append({"iso3": f"E{i}", "y": y, "x": x, "z": z})
    return rows


def _build(rows, tamper=None, drop_source=False):
    core = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
    assert core is not None
    dec = {
        "outcome": "y",
        "focal": {"name": "x", "transform": "raw"},
        "adjustors": [{"name": "z", "transform": "raw", "vif": round(core["adjustors"][0]["vif"], 6)}],
        "total_r": round(core["total_r"], 6),
        "adjusted_r": round(core["adjusted_r"], 6),
        "share_accounted": round(core["share_accounted"], 6),
        "n": len(rows),
    }
    if tamper:
        tamper(dec)
    stats = {"relationship": "decomposition", "n": len(rows), "decomposition": dec}
    if not drop_source:
        stats["source_dataset_id"] = "d"

    cols = [_column("iso3", "string"), _column("y"), _column("x"), _column("z")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z",
          "derived_from": ["raw"], "methodology_note": "association decomposition"}
    parent = {"id": "raw", "columns": cols, "rows": rows, "source_url": "u",
              "publisher": "p", "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect the association to hold after adjustment.",
        "finding": "The association attenuates after adjusting for z.",
        "datasets": [ds, parent],
        "visuals": [{
            "id": "v1", "dataset_id": "d",
            "caption": "the x–y association attenuates after adjusting for z",
            "vega_lite": {"mark": "point", "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestDecompositionBadge(unittest.TestCase):

    def test_genuine_decomposition_passes(self):
        findings = integrity.run_integrity_checks(_build(_confounded_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_total_fails(self):
        b = _build(_confounded_rows(), tamper=lambda d: d.update(total_r=0.05))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_adjusted_fails(self):
        b = _build(_confounded_rows(), tamper=lambda d: d.update(adjusted_r=0.99))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_share_fails(self):
        b = _build(_confounded_rows(), tamper=lambda d: d.update(share_accounted=0.99))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_n_fails(self):
        b = _build(_confounded_rows(), tamper=lambda d: d.update(n=50))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_missing_source_is_linkage(self):
        b = _build(_confounded_rows(), drop_source=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_near_zero_association_is_degenerate(self):
        # x independent of y -> tiny total_r -> nothing to decompose (fatal, even if the
        # claimed numbers are internally honest).
        rows = [{"iso3": f"E{i}", "y": float((i * 13) % 7),
                 "x": float((i * 5) % 11), "z": float(i)} for i in range(120)]
        # Recompute-honest badge (so only the degeneracy guard can fire).
        b = _build(rows)
        self.assertIn("decomposition-degenerate",
                      _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_severe_collinearity_is_fatal(self):
        # focal ~ adjustor -> severe VIF -> the adjusted association is an artifact.
        rows = []
        for i in range(80):
            z = i / 5.0
            rows.append({"iso3": f"E{i}", "y": z + (i % 3) * 0.1,
                         "x": z + 0.001 * (i % 2), "z": z})
        b = _build(rows)
        self.assertIn("decomposition-collinear",
                      _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_model_core_source_reports_decomposition(self):
        self.assertIn("decompose_association_from_rows", integrity.model_core_source())


if __name__ == "__main__":
    unittest.main()
