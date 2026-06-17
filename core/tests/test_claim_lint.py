#!/usr/bin/env python3
"""Direct tests for the claim-integrity layer (agent/claim_lint.py).

These exercise the three genre-neutral prose-vs-statistic checks DIRECTLY at the module
boundary — driving the claim_lint.* functions with a minimal Finding stub and synthetic
bundles — rather than through integrity/critique. The integration paths (the same findings
surfacing via integrity.run_integrity_checks / critique.run_critique_checks) are covered by
test_mediation_lint.py, test_categorical_causal_lint.py, and test_critique_structure.py.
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

from core import claim_lint  # noqa: E402


class _Finding:
    """Minimal Finding stub mirroring integrity.Finding / critique.Finding's signature, used
    as the finding_factory so the checks can be exercised independent of either caller."""

    def __init__(self, check, severity, message, where=""):
        self.check = check
        self.severity = severity
        self.message = message
        self.where = where


def _run_mediation(bundle, severity="fatal"):
    findings = []
    claim_lint.check_mediation_language(bundle, findings, _Finding, severity)
    return findings


def _run_categorical(bundle, severity="fatal"):
    findings = []
    claim_lint.check_categorical_causal_language(bundle, findings, _Finding, severity)
    return findings


# --- minimal bundle factories -------------------------------------------------

def _decomp_bundle(caption="a caption", dek="a dek", finding="a finding"):
    return {
        "dek": dek, "finding": finding,
        "visuals": [{"id": "v1", "caption": caption,
                     "stats": {"relationship": "decomposition"}}],
    }


def _categorical_bundle(caption="a caption", dek="a dek", finding="a finding"):
    return {
        "dek": dek, "finding": finding,
        "visuals": [{"id": "v1", "caption": caption,
                     "stats": {"relationship": "categorical_decomposition"}}],
    }


# =============================================================================
# Check 1: mediation-language
# =============================================================================
class TestMediationLanguage(unittest.TestCase):

    def test_fires_on_decomposition_caption(self):
        out = _run_mediation(_decomp_bundle(caption="x mediates y through the channel"))
        self.assertEqual([f.check for f in out][:1], ["mediation-language"])
        self.assertEqual(out[0].severity, "fatal")
        self.assertEqual(out[0].where, "visuals[0].caption")

    def test_fires_in_dek_and_finding(self):
        self.assertTrue(_run_mediation(_decomp_bundle(dek="GDP is the channel that mediates")))
        self.assertTrue(_run_mediation(_decomp_bundle(finding="the effect operates through Z")))

    def test_each_banned_phrase_fires(self):
        for phrase in claim_lint.MEDIATION_CAUSAL_PHRASES:
            out = _run_mediation(_decomp_bundle(caption=f"after adjusting, it {phrase} here"))
            self.assertTrue(any(f.check == "mediation-language" for f in out),
                            msg=f"phrase {phrase!r} should fire mediation-language")

    def test_descriptive_wording_passes(self):
        cap = "the x–y association attenuates from r=.85 to r=.45 after adjusting for z"
        self.assertEqual(_run_mediation(_decomp_bundle(caption=cap)), [])

    def test_scope_gate_no_decomposition_visual(self):
        # No decomposition badge anywhere -> scoped lint does not apply even with banned words.
        bundle = {"dek": "ships per channel", "finding": "a pathway lights up",
                  "visuals": [{"id": "v1", "caption": "the channel mediates", "stats": {}}]}
        self.assertEqual(_run_mediation(bundle), [])

    def test_severity_is_passthrough(self):
        # The factory severity supplied by the caller is what lands on the finding.
        out = _run_mediation(_decomp_bundle(caption="z mediates the link"), severity="warn")
        self.assertEqual(out[0].severity, "warn")


# =============================================================================
# Check 2: categorical-causal-language
# =============================================================================
class TestCategoricalCausalLanguage(unittest.TestCase):

    def test_fires_on_categorical_caption(self):
        out = _run_categorical(_categorical_bundle(caption="the regime drives the score"))
        self.assertEqual(out[0].check, "categorical-causal-language")
        self.assertEqual(out[0].severity, "fatal")
        self.assertEqual(out[0].where, "visuals[0].caption")

    def test_fires_in_dek_and_finding(self):
        self.assertTrue(_run_categorical(_categorical_bundle(dek="the quota drives women in")))
        self.assertTrue(_run_categorical(_categorical_bundle(finding="the regime determines it")))

    def test_each_banned_phrase_fires(self):
        for phrase in claim_lint.CATEGORICAL_CAUSAL_PHRASES:
            out = _run_categorical(_categorical_bundle(caption=f"the regime {phrase} the score"))
            self.assertTrue(any(f.check == "categorical-causal-language" for f in out),
                            msg=f"phrase {phrase!r} should fire categorical-causal-language")

    def test_descriptive_wording_passes(self):
        cap = "the grouping accounts for 86% of the variance in the score"
        self.assertEqual(_run_categorical(_categorical_bundle(caption=cap)), [])

    def test_scope_gate_no_categorical_visual(self):
        bundle = {"dek": "what drives ferry traffic", "finding": "distance determines it",
                  "visuals": [{"id": "v1", "caption": "what drives the count", "stats": {}}]}
        self.assertEqual(_run_categorical(bundle), [])


# =============================================================================
# Check 3: single-winner-on-collinear
# =============================================================================
# Drives the check directly with stub model-introspection helpers so the VIF bands and the
# residuals/defier exemption are exercised without a full bundle.
def _model_visual(beta_std, vif, caption, src="ds"):
    model = {"source_dataset_id": src,
             "predictors": [{"name": "wealth", "beta_std": beta_std, "vif": vif}]}
    visual = {"id": "vx", "dataset_id": src, "caption": caption,
              "stats": {"model": model}}
    return visual, model


def _stub_helpers(visual, model, residual=False):
    def bundle_models(_b):
        return [(visual, model)]

    def lead_predictor(m):
        return m["predictors"][0]

    def is_residual_dataset(_b, _src):
        return residual

    return bundle_models, lead_predictor, is_residual_dataset


def _run_single_winner(bundle, visual, model, residual=False):
    findings = []
    bm, lp, ird = _stub_helpers(visual, model, residual=residual)
    claim_lint.check_single_winner_on_collinear(
        bundle, findings, _Finding, bm, lp, ird)
    return findings


class TestSingleWinnerOnCollinear(unittest.TestCase):

    def test_severe_vif_with_attribution_is_warn(self):
        v, m = _model_visual(0.8, 12.0, "wealth is the main driver")
        out = _run_single_winner({"finding": "wealth is the main driver"}, v, m)
        self.assertEqual(out[0].check, "single-winner-on-collinear")
        self.assertEqual(out[0].severity, "warn")
        self.assertIn("SEVERE collinearity", out[0].message)

    def test_moderate_vif_with_attribution_is_advisory(self):
        v, m = _model_visual(0.8, 7.0, "wealth predicts the outcome")
        out = _run_single_winner({"finding": "wealth predicts the outcome"}, v, m)
        self.assertEqual(out[0].severity, "advisory")
        self.assertIn("MODERATE collinearity", out[0].message)

    def test_low_vif_does_not_fire(self):
        v, m = _model_visual(0.8, 3.0, "wealth is the main driver")
        self.assertEqual(_run_single_winner({"finding": "wealth is the main driver"}, v, m), [])

    def test_no_attribution_language_does_not_fire(self):
        v, m = _model_visual(0.8, 12.0, "a neutral caption")
        self.assertEqual(_run_single_winner({"finding": "these countries vary"}, v, m), [])

    def test_missing_vif_does_not_fire(self):
        v, m = _model_visual(0.8, None, "wealth is the main driver")
        self.assertEqual(_run_single_winner({"finding": "wealth is the main driver"}, v, m), [])

    def test_residuals_defier_exemption_suppresses(self):
        # High VIF + attribution word, BUT a defiers finding on a residual dataset is exempt.
        v, m = _model_visual(0.8, 12.0, "wealth predicts the outcome")
        bundle = {"finding": "these countries defy the model that fits everyone else"}
        self.assertEqual(_run_single_winner(bundle, v, m, residual=True), [])

    def test_defier_language_without_residual_dataset_still_fires(self):
        # Defier words alone do NOT exempt — the dataset must also be a residual dataset.
        v, m = _model_visual(0.8, 12.0, "wealth predicts the outcome")
        bundle = {"finding": "these countries defy the model; wealth predicts the rest"}
        out = _run_single_winner(bundle, v, m, residual=False)
        self.assertTrue(any(f.check == "single-winner-on-collinear" for f in out))


class TestSharedDefierHelper(unittest.TestCase):

    def test_finding_has_defier_language(self):
        self.assertTrue(claim_lint.finding_has_defier_language(
            {"finding": "these countries defy the model"}))
        self.assertFalse(claim_lint.finding_has_defier_language(
            {"finding": "wealth is the main driver"}))


if __name__ == "__main__":
    unittest.main()
