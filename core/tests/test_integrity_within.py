#!/usr/bin/env python3
"""Tests for the within-entity (fixed-effects) model-badge certification in
agent/integrity.py.

A model badge carrying `within: true` is the within/FE panel fit. The gate infers the
entity-key column from the source dataset, demeans every column by its entity mean, and
recomputes the fit via catalog.derive.within_regress_from_rows — so a clean within badge
matches by construction, a tampered one fails, and a badge that ships the POOLED betas under
within:true fails (the gate recomputes WITHIN, which differs).

Stdlib only (mirrors the agent env).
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
from catalog.derive import within_regress_from_rows, regress_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


def _panel_rows():
    # 4 entities, 8 years: between structure (intercept by entity) + within downward slope,
    # so the within beta (-) differs sharply from the pooled beta.
    rows = []
    for e in range(4):
        for t in range(8):
            rows.append({"iso3": f"E{e}", "year": str(2000 + t),
                         "yv": float(10 * e + 50 - 2 * t), "xv": float(t)})
    return rows


def _build_within_bundle(tamper=None, drop_entity_col=False, use_pooled_betas=False,
                         carry_pooled_contrast=False, force_within=True):
    rows = _panel_rows()
    w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
    assert w is not None
    p = regress_from_rows(rows, "yv", [("xv", "raw")])

    src = p if use_pooled_betas else w  # the WRONG-core test ships pooled numbers
    predictors = [{
        "name": "xv",
        "beta_std": round(src["predictors"]["xv"]["beta_std"], 6),
        "transform": "raw",
        "partial_r": round(src["predictors"]["xv"]["partial_r"], 6),
    }]
    # The within-vs-pooled contrast: the POOLED standardized beta on the SAME rows.
    if carry_pooled_contrast:
        predictors[0]["pooled_beta_std"] = round(p["predictors"]["xv"]["beta_std"], 6)
    model = {"outcome": "yv", "predictors": predictors,
             "r2": round(src["r2"], 6), "n": len(rows),
             "n_entities": w["n_entities"]}
    if force_within:
        model["within"] = True
    if tamper:
        tamper(model)

    cols = [_column("year", "string"), _column("yv"), _column("xv")]
    if not drop_entity_col:
        cols = [_column("iso3", "string")] + cols

    stats = {"relationship": "regression", "model": model,
             "source_dataset_id": "panel", "n": len(rows)}

    def _ds(ds_id, derived=False):
        d = {"id": ds_id, "columns": cols, "rows": rows,
             "source_url": "https://example.org/" + ds_id, "publisher": "Example",
             "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z"}
        if derived:
            d["derived_from"] = ["panel-src"]
            d["methodology_note"] = "within-entity fixed-effects fit"
        return d

    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "Readers expect the cross-section trend to hold over time.",
        "finding": "Within each entity the relationship reverses.",
        "datasets": [_ds("panel", derived=True), _ds("panel-src")],
        "visuals": [{
            "id": "v1", "dataset_id": "panel", "caption": "within fit",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "xv"}, "y": {"field": "yv"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestWithinBadge(unittest.TestCase):

    def test_genuine_within_badge_passes(self):
        findings = integrity.run_integrity_checks(_build_within_bundle())
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_r2_fails(self):
        b = _build_within_bundle(tamper=lambda m: m.update(r2=0.42))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_beta_fails(self):
        def t(m):
            m["predictors"][0]["beta_std"] = 0.1
        self.assertIn("stat-verification",
                      _checks(_fatals(integrity.run_integrity_checks(_build_within_bundle(tamper=t)))))

    def test_pooled_betas_under_within_flag_fail(self):
        # Shipping the POOLED betas but flagging within:true must fail — the gate recomputes
        # the WITHIN estimate, which differs from the pooled one on this panel.
        b = _build_within_bundle(use_pooled_betas=True)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_within_without_entity_key_is_linkage_failure(self):
        b = _build_within_bundle(drop_entity_col=True)
        fatals = _fatals(integrity.run_integrity_checks(b))
        self.assertIn("stat-linkage", _checks(fatals))

    def test_model_core_source_reports_within(self):
        self.assertIn("within_regress_from_rows", integrity.model_core_source())

    # --- within-vs-pooled contrast (pooled_beta_std) ---

    def test_clean_pooled_contrast_passes(self):
        # A within badge that ALSO carries the (correctly recomputed) pooled beta per
        # predictor must pass: the gate refits the pooled OLS via regress_from_rows and
        # the shipped value matches by construction.
        b = _build_within_bundle(carry_pooled_contrast=True)
        findings = integrity.run_integrity_checks(b)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_pooled_contrast_fails(self):
        # Corrupting pooled_beta_std beyond MODEL_TOLERANCE is a fatal stat-verification.
        def t(m):
            base = m["predictors"][0]["pooled_beta_std"]
            m["predictors"][0]["pooled_beta_std"] = base + 0.5
        b = _build_within_bundle(carry_pooled_contrast=True, tamper=t)
        fatals = _fatals(integrity.run_integrity_checks(b))
        self.assertIn("stat-verification", _checks(fatals))

    def test_pooled_contrast_on_non_within_model_is_linkage_failure(self):
        # pooled_beta_std is only meaningful on a within model. Carrying it on an ordinary
        # (within absent/false) model must be a fatal stat-linkage finding. Source the
        # ordinary badge's beta_std from the pooled fit so only the contrast field is at issue.
        b = _build_within_bundle(carry_pooled_contrast=True, use_pooled_betas=True,
                                 force_within=False)
        fatals = _fatals(integrity.run_integrity_checks(b))
        self.assertIn("stat-linkage", _checks(fatals))


if __name__ == "__main__":
    unittest.main()
