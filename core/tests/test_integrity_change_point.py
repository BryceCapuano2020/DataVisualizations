#!/usr/bin/env python3
"""Tests for the change-point integrity certification in agent/integrity.py:

  * Change-point — a derived dataset shipping a deterministic `segment` label and a `fitted`
    value per row. The gate recomputes the segmentation (catalog.derive.segment_series_from_
    rows) from the shipped (year, value) columns and FAILS unless the shipped segments are
    the SAME PARTITION (same_partition; label names are arbitrary) AND each shipped `fitted`
    matches the recomputed piecewise-OLS prediction.

The happy path is built by actually CALLING the segmentation core (match-by-construction),
then a value is tampered to prove the gate bites. Stdlib only (mirrors the agent env).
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
from catalog.derive import segment_series_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# A series with one obvious break: 8 flat years at 0, then 8 years rising from a jump.
def _series_rows():
    rows = []
    for i in range(8):
        rows.append({"year": str(2000 + i), "gdp": 0.0})
    for j in range(8):
        rows.append({"year": str(2008 + j), "gdp": 50.0 + j * 5.0})
    return rows


def _build_change_point_bundle(tamper=None, include_fitted=True, derived=True):
    """Build a bundle with a (by default derived) dataset whose `segment`/`fitted` columns
    are the segmentation segment_series_from_rows produces from (year, gdp).
    `tamper(rows, cols)` may mutate the shipped rows/columns to test the gate."""
    rows = _series_rows()
    rec = segment_series_from_rows(rows, "year", "gdp")
    assert rec is not None
    # rec labels/fitted are in time-sorted order; our rows are already sorted, and order is
    # the identity here, but map through `order` to be exact.
    order = rec["order"]
    seg_by_input = [None] * len(rows)
    fit_by_input = [None] * len(rows)
    for j, idx in enumerate(order):
        seg_by_input[idx] = rec["labels"][j]
        fit_by_input[idx] = rec["fitted"][j]

    drows = []
    for i, r in enumerate(rows):
        nr = {"year": r["year"], "gdp": float(r["gdp"]), "segment": str(seg_by_input[i])}
        if include_fitted:
            nr["fitted"] = fit_by_input[i]
        drows.append(nr)

    cols = [_column("year", "string"), _column("gdp"), _column("segment", "string")]
    if include_fitted:
        cols.append(_column("fitted"))

    if tamper:
        tamper(drows, cols)

    ds = {"id": "segmented", "columns": cols, "rows": drows,
          "source_url": "https://example.org/segmented", "publisher": "Example",
          "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z"}
    if derived:
        ds["derived_from"] = ["gdp-raw"]
        ds["methodology_note"] = "deterministic change-point segmentation"

    parent = {"id": "gdp-raw", "columns": [_column("year", "string"), _column("gdp")],
              "rows": [{"year": r["year"], "gdp": float(r["gdp"])} for r in rows],
              "source_url": "https://example.org/gdp-raw", "publisher": "Example",
              "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z"}

    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "Readers expect a steady trend.",
        "finding": "The trend breaks sharply.",
        "datasets": [ds, parent],
        "visuals": [{
            "id": "v1", "dataset_id": "segmented", "caption": "a break",
            "vega_lite": {"mark": "line",
                          "encoding": {"x": {"field": "year"},
                                       "y": {"field": "gdp"},
                                       "color": {"field": "segment"}}},
        }],
        "articles": [],
    }


class TestChangePoint(unittest.TestCase):

    def test_genuine_segmentation_passes(self):
        bundle = _build_change_point_bundle()
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_relabeled_equivalent_segments_pass(self):
        # Segment label NAMES are arbitrary; remapping them is the same partition.
        def relabel(rows, cols):
            for r in rows:
                r["segment"] = {"0": "early", "1": "late"}.get(r["segment"], r["segment"])
        bundle = _build_change_point_bundle(tamper=relabel)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_moved_breakpoint_fails(self):
        # Move one row across the break -> no longer the deterministic partition.
        def corrupt(rows, cols):
            # Find the first 'late'/'1' row and relabel it to the early segment.
            for r in rows:
                if r["segment"] == "1":
                    r["segment"] = "0"
                    break
        bundle = _build_change_point_bundle(tamper=corrupt)
        findings = integrity.run_integrity_checks(bundle)
        fatals = _fatals(findings)
        self.assertTrue(fatals, "moving a breakpoint should be fatal")
        self.assertIn("stat-verification", _checks(fatals))

    def test_tampered_fitted_fails(self):
        def bump(rows, cols):
            rows[0]["fitted"] = rows[0]["fitted"] + 99.0
        bundle = _build_change_point_bundle(tamper=bump)
        findings = integrity.run_integrity_checks(bundle)
        fatals = _fatals(findings)
        self.assertTrue(fatals, "an edited fitted value should be fatal")
        self.assertIn("stat-verification", _checks(fatals))

    def test_non_numeric_fitted_fails(self):
        def wreck(rows, cols):
            rows[2]["fitted"] = "n/a"
        bundle = _build_change_point_bundle(tamper=wreck)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-verification", _checks(_fatals(findings)))

    def test_segmentation_certifies_without_fitted(self):
        # A change-point dataset may ship segments only (no fitted column) — still certified.
        bundle = _build_change_point_bundle(include_fitted=False)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_moved_breakpoint_fails_without_fitted(self):
        def corrupt(rows, cols):
            for r in rows:
                if r["segment"] == "1":
                    r["segment"] = "0"
                    break
        bundle = _build_change_point_bundle(tamper=corrupt, include_fitted=False)
        self.assertIn("stat-verification", _checks(_fatals(
            integrity.run_integrity_checks(bundle))))

    def test_non_derived_not_flagged(self):
        # A non-derived dataset is ignored even with segment/year/fitted columns.
        bundle = _build_change_point_bundle(derived=False)
        findings = integrity.run_integrity_checks(bundle)
        # No change-point finding at all (clean no-op for a non-derived dataset).
        self.assertEqual(
            [f for f in findings if "segment" in f.message.lower()
             or "change-point" in f.message.lower()], [])

    def test_structure_core_source_reports_segmentation(self):
        self.assertIn("segment_series_from_rows", integrity.structure_core_source())


if __name__ == "__main__":
    unittest.main()
