#!/usr/bin/env python3
"""Tests for the stats.control_swap certification in core/integrity.py (Check 1j).

A stats.control_swap explorer is the SINGLE-ADJUSTOR confound screen behind the interactive
control-swap toggle: for EACH leftover covariate it ships the focal's adjusted association with the
outcome controlling for that ONE candidate — the precomputed value the UI swaps in when a reader
toggles a control. The gate recomputes it WITHOUT trusting the UI payload:

  * the focal/outcome basis is taken from the HEADLINE model (the decomposition/regression badge the
    gate already certifies), so a relabelled explorer is rejected (stat-linkage);
  * the candidate SET is re-derived with the SAME shared core the builder used
    (catalog.derive.control_swap_candidate_fields), so a dropped or injected candidate is fatal
    (stat-verification);
  * total_r, n, and every candidate's adjusted_r / share_accounted / vif are recomputed with
    catalog.derive.screen_confounds_from_rows over the SAME shipped rows and certified element-wise
    (numeric mismatch / None-vs-finite -> stat-verification; malformed payload -> stat-linkage).

The "good" explorer is built by ACTUALLY CALLING screen_confounds_from_rows over the badge's rows so
the happy path is genuinely reproducible; then tampered/structural cases prove the gate bites. The
clean bundle also carries a genuine decomposition badge (recomputed from the same rows) so the whole
story certifies clean — proving control_swap rides ALONGSIDE the headline model, not instead of it.

Strictly descriptive throughout — a confound-screen fact, no causal claim is made or tested.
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
from catalog.derive import (  # noqa: E402
    decompose_association_from_rows,
    screen_confounds_from_rows,
    control_swap_candidate_fields,
)


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


# Shared rows: outcome, focal, adj1 (the headline model) + two LEFTOVER covariates (cand_a/cand_b)
# that the control-swap screen ranges over.
def _rich_rows():
    base = [
        ("AAA", 10, 1, 5, 2, 9), ("BBB", 13, 2, 4, 4, 7), ("CCC", 17, 3, 6, 3, 8),
        ("DDD", 19, 4, 5, 6, 5), ("EEE", 24, 5, 7, 5, 6), ("FFF", 27, 6, 4, 8, 4),
        ("GGG", 31, 7, 8, 7, 3), ("HHH", 34, 8, 5, 9, 2), ("III", 39, 9, 9, 10, 1),
        ("JJJ", 41, 10, 6, 11, 0),
    ]
    return [{"label": k, "outcome": float(o), "focal": float(fc),
             "adj1": float(a), "cand_a": float(ca), "cand_b": float(cb)}
            for k, o, fc, a, ca, cb in base]


_RICH_COLS = [
    {"name": "label", "type": "string"},
    {"name": "outcome", "type": "number"},
    {"name": "focal", "type": "number"},
    {"name": "adj1", "type": "number"},
    {"name": "cand_a", "type": "number"},
    {"name": "cand_b", "type": "number"},
]


def _ds(rows, cols, ds_id="dc"):
    return {"id": ds_id, "columns": cols, "rows": rows,
            "source_url": "https://example.gov/d", "publisher": "p",
            "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}


def _clean_decomposition_badge(rows):
    """A genuine decomposition badge (outcome ~ focal | adj1) recomputed from the rows, so the
    headline model the control-swap rides alongside certifies clean."""
    dec = decompose_association_from_rows(rows, "outcome", ("focal", "raw"), [("adj1", "raw")])
    return {
        "relationship": "decomposition", "source_dataset_id": "dc", "n": dec["n"],
        "decomposition": {
            "outcome": "outcome",
            "focal": {"name": "focal", "transform": "raw", "vif": dec["focal"]["vif"]},
            "adjustors": [{"name": "adj1", "transform": "raw",
                           "vif": dec["adjustors"][0]["vif"]}],
            "total_r": dec["total_r"], "adjusted_r": dec["adjusted_r"],
            "share_accounted": dec["share_accounted"], "n": dec["n"],
        },
    }


def _clean_control_swap(rows, base_adjustors=("adj1",)):
    """The TRUE single-adjustor screen over the rows, so the gate's element-wise recompute matches
    by construction."""
    cands = control_swap_candidate_fields(_RICH_COLS, "outcome", "focal", list(base_adjustors))
    rec = screen_confounds_from_rows(rows, "outcome", "focal", cands, focal_transform="raw")
    swap = {
        "outcome": "outcome", "focal": {"field": "focal", "transform": "raw"},
        "total_r": rec["total_r"], "n": rec["n"],
        "candidates": [{"field": c["field"], "adjusted_r": c["adjusted_r"],
                        "share_accounted": c["share_accounted"], "vif": c["vif"]}
                       for c in rec["candidates"]],
    }
    if base_adjustors:
        swap["base_adjustors"] = list(base_adjustors)
    return swap


def _story(stats, rows, cols=None):
    cols = cols if cols is not None else _RICH_COLS
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None,
        "expectation": "Readers expect the focal not to relate to the outcome.",
        "finding": "The focal and outcome move together.",
        "datasets": [_ds(rows, cols)],
        "visuals": [{
            "id": "v1", "dataset_id": "dc", "caption": "a finding worth charting",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "focal"}, "y": {"field": "outcome"}}},
            "stats": stats,
        }],
        "articles": [],
    }


def _build(rows=None, tamper=None, drop_control_swap=False):
    """A clean decomposition story carrying a reproducible control_swap; `tamper` mutates the
    control_swap dict in place to forge an explorer the gate must reject."""
    rows = rows if rows is not None else _rich_rows()
    badge = _clean_decomposition_badge(rows)
    if not drop_control_swap:
        swap = _clean_control_swap(rows)
        if tamper:
            tamper(swap)
        badge["control_swap"] = swap
    return _story(badge, rows)


class TestControlSwapHappyPath(unittest.TestCase):

    def test_clean_passes(self):
        findings = integrity.run_integrity_checks(_build())
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_absent_control_swap_is_clean_noop(self):
        findings = integrity.run_integrity_checks(_build(drop_control_swap=True))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")


class TestControlSwapNumericTamper(unittest.TestCase):
    """Forged numbers the screen does not reproduce -> fatal stat-verification."""

    def test_tampered_candidate_adjusted_r_is_verification(self):
        b = _build(tamper=lambda s: s["candidates"][0].update(
            adjusted_r=s["candidates"][0]["adjusted_r"] + 0.2))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_candidate_share_is_verification(self):
        b = _build(tamper=lambda s: s["candidates"][0].update(
            share_accounted=(s["candidates"][0]["share_accounted"] or 0.0) + 0.3))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_candidate_vif_is_verification(self):
        b = _build(tamper=lambda s: s["candidates"][0].update(
            vif=(s["candidates"][0]["vif"] or 0.0) + 5.0))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_total_r_is_verification(self):
        b = _build(tamper=lambda s: s.update(total_r=s["total_r"] - 0.3))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_n_is_verification(self):
        b = _build(tamper=lambda s: s.update(n=s["n"] + 5))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_share_finite_forged_to_null_is_verification(self):
        # The screen recomputes a FINITE share for this candidate; forging it to null is a fatal
        # None-vs-finite mismatch (the explorer no longer traces to the rows).
        b = _build(tamper=lambda s: s["candidates"][0].update(share_accounted=None))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))


class TestControlSwapSetTamper(unittest.TestCase):
    """A candidate SET that differs from the one the screen derives over the rows -> fatal."""

    def test_dropped_candidate_is_verification(self):
        b = _build(tamper=lambda s: s["candidates"].pop())
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_injected_candidate_is_verification(self):
        # A covariate the screen never produced (here re-using cand_a's value under a fake name).
        def t(s):
            s["candidates"].append({"field": "ghost", "adjusted_r": 0.5,
                                    "share_accounted": 0.1, "vif": 1.0})
        b = _build(tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))


class TestControlSwapDuplicateField(unittest.TestCase):
    """A DUPLICATE candidate field is structurally impossible from the honest screen and is a
    transport-legal forgery: the gate's dict-by-field collapses last-wins (certifying the REAL
    later entry) while the UI find()s and displays the FORGED first entry. Must be fatal."""

    def test_forge_first_clean_second_duplicate_is_verification(self):
        # candidates = [ {field:X, adjusted_r:FORGED}, {field:X, adjusted_r:REAL}, <rest...> ]
        def t(s):
            real = s["candidates"][0]
            forged = dict(real)
            forged["adjusted_r"] = real["adjusted_r"] + 0.4  # the value the UI would show
            s["candidates"].insert(0, forged)
        b = _build(tamper=t)
        findings = integrity.run_integrity_checks(b)
        self.assertIn("stat-verification", _checks(_fatals(findings)),
                      msg=f"duplicate candidate field not rejected: {findings}")


class TestControlSwapStructural(unittest.TestCase):
    """Malformed / mislabelled / unattachable explorers -> fatal stat-linkage."""

    def test_relabelled_outcome_is_linkage(self):
        # control_swap claims a different outcome than the headline model it sits on.
        b = _build(tamper=lambda s: s.update(outcome="adj1"))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_relabelled_focal_is_linkage(self):
        b = _build(tamper=lambda s: s["focal"].update(field="adj1"))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_candidates_not_a_list_is_linkage(self):
        b = _build(tamper=lambda s: s.update(candidates="nope"))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_candidate_value_non_number_is_linkage(self):
        b = _build(tamper=lambda s: s["candidates"][0].update(adjusted_r="x"))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_control_swap_on_non_model_badge_is_linkage(self):
        # A correlation badge carries no decomposition/regression model to screen against.
        rows = _rich_rows()
        stats = {"relationship": "correlation", "pearson_r": 0.99, "source_dataset_id": "dc",
                 "n": len(rows), "value_columns": ["focal", "outcome"],
                 "control_swap": _clean_control_swap(rows)}
        b = _story(stats, rows)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_unresolved_source_dataset_is_linkage(self):
        # Point the badge at a dataset id that does not exist; the explorer cannot be recomputed.
        rows = _rich_rows()
        badge = _clean_decomposition_badge(rows)
        badge["control_swap"] = _clean_control_swap(rows)
        story = _story(badge, rows)
        story["visuals"][0]["stats"]["source_dataset_id"] = "ghost-ds"
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(story))))


class TestControlSwapCandidateFields(unittest.TestCase):
    """Unit tests for the control_swap_candidate_fields exclusion logic."""

    def test_residual_artifacts_excluded(self):
        cols = [
            {"name": "outcome", "type": "number"},
            {"name": "focal", "type": "number"},
            {"name": "adj1", "type": "number"},
            {"name": "cand_a", "type": "number"},
            {"name": "residential_broadband", "type": "number"},
            {"name": "residual_z", "type": "number"},
            {"name": "resid_focal", "type": "number"},
            {"name": "residual_outcome", "type": "number"},
        ]
        cands = control_swap_candidate_fields(cols, "outcome", "focal", ["adj1"])
        # Normal covariates qualify — including names that merely start with "resid"
        # but are NOT fit artifacts (residential_*, resident_*).
        self.assertIn("cand_a", cands)
        self.assertIn("residential_broadband", cands)
        # Residual artifacts are excluded (mechanically correlated with outcome)
        self.assertNotIn("residual_z", cands)
        self.assertNotIn("resid_focal", cands)
        self.assertNotIn("residual_outcome", cands)
        # Model fields are excluded
        self.assertNotIn("outcome", cands)
        self.assertNotIn("focal", cands)
        self.assertNotIn("adj1", cands)


if __name__ == "__main__":
    unittest.main()
