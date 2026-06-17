#!/usr/bin/env python3
"""Tests for critique.py's structure-first gating — Check 6 (single-winner-on-collinear)
and the Check 2 (textbook-pattern) wealth-control suppression.

Per Prime directive 7 / scoring.md's collinearity-honesty note, crowning ONE predictor's
beta as "the driver" when the joint model is collinear (high VIF) is dishonest; the honest
move is structure-first (defiers / typology). These tests pin down the FIRE / SUPPRESS
contract:

  - collinear single-driver bundle (lead vif=15 + "strongest driver") -> warn (fatal strict);
  - moderate VIF (7) + single-driver language -> advisory (never fatal);
  - defiers bundle (residual cols + defier finding) -> NOT flagged even at vif=15;
  - typology bundle (cluster dataset, no model badge) -> NOT flagged;
  - low VIF single-driver (vif=1.5) -> NOT flagged;
  - textbook diet x longevity WITH a gdp-per-capita control -> ecological-fallacy suppressed,
    WITHOUT it -> still fires; a named chestnut still fires even with the control;
  - structure stories do not trip overclaim / low-synthesis.

Stdlib only (mirrors the scheduled-agent env — no pip), no network.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import critique  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture builders for multivariate / structure-first bundles.
# ---------------------------------------------------------------------------

def _model_badge(source_dataset_id, predictors, *, outcome="life_expectancy", r2=0.6, n=80):
    """A certified-shaped `model` stats badge. `predictors` is a list of dicts with at least
    name/beta_std/vif."""
    return {
        "relationship": "regression",
        "source_dataset_id": source_dataset_id,
        "n": n,
        "model": {
            "outcome": outcome,
            "predictors": predictors,
            "r2": r2,
            "n": n,
            "pooled": False,
        },
    }


def _regression_bundle(finding="", dek="", title="A title", *, predictors,
                       source_dataset_id="joined", caption="Joint model scatter.",
                       residual_dataset=False, with_article=True):
    """A regression bundle whose single visual carries a `model` badge. If
    residual_dataset, the source dataset declares predicted/residual/residual_z columns."""
    cols = [{"name": "iso3", "type": "string"},
            {"name": "life_expectancy", "type": "number"}]
    for p in predictors:
        cols.append({"name": p["name"], "type": "number"})
    if residual_dataset:
        cols += [{"name": "predicted", "type": "number"},
                 {"name": "residual", "type": "number"},
                 {"name": "residual_z", "type": "number"}]
    ds = {
        "id": source_dataset_id, "derived_from": ["outcome", "preds"],
        "methodology_note": "joint OLS fit", "columns": cols,
        "rows": [{"iso3": "A", "life_expectancy": 80}],
        "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }
    vis = {"id": "v1", "dataset_id": source_dataset_id, "caption": caption,
           "vega_lite": {"mark": "point", "encoding": {}},
           "stats": _model_badge(source_dataset_id, predictors)}
    return {
        "slug": "t", "title": title, "dek": dek, "finding": finding,
        "expectation": "Readers expect a smooth curve.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "datasets": [ds], "visuals": [vis],
        "articles": ([{"title": "Peg", "url": "https://example.org/a",
                       "publisher": "Reuters", "published_at": "2026-06-10T00:00:00Z"}]
                     if with_article else []),
    }


def _typology_bundle(finding="The population splits into three distinct profiles."):
    ds = {
        "id": "typology-x-y", "derived_from": ["x", "y"],
        "methodology_note": "deterministic clustering",
        "columns": [{"name": "iso3", "type": "string"},
                    {"name": "fat", "type": "number"},
                    {"name": "carb", "type": "number"},
                    {"name": "cluster", "type": "string"}],
        "rows": [{"iso3": "A", "fat": 1, "carb": 2, "cluster": "0"}],
        "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }
    vis = {"id": "v1", "dataset_id": "typology-x-y", "caption": "Three profiles.",
           "vega_lite": {"mark": "point", "encoding": {}}}  # NO stats badge
    return {
        "slug": "t", "title": "Three profiles", "dek": "", "finding": finding,
        "expectation": "Readers expect one smooth curve.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "datasets": [ds], "visuals": [vis],
        "articles": [{"title": "Peg", "url": "https://example.org/a",
                      "publisher": "Reuters", "published_at": "2026-06-10T00:00:00Z"}],
    }


def _checks(findings):
    return {f.check for f in findings}


def _by_check(findings, check):
    return [f for f in findings if f.check == check]


# ---------------------------------------------------------------------------
# Check 6: single-winner-on-collinear.
# ---------------------------------------------------------------------------

class TestSingleWinnerOnCollinear(unittest.TestCase):
    def test_severe_vif_single_driver_warns(self):
        b = _regression_bundle(
            finding="Fat intake is the strongest driver of life expectancy.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0},
                        {"name": "carb", "beta_std": -0.5, "vif": 14.0}],
        )
        findings = critique.run_critique_checks(b)
        sw = _by_check(findings, "single-winner-on-collinear")
        self.assertTrue(sw, msg=[repr(f) for f in findings])
        self.assertEqual(sw[0].severity, "warn")
        self.assertTrue(sw[0].is_fatal(strict=True))
        self.assertFalse(sw[0].is_fatal(strict=False))

    def test_moderate_vif_single_driver_advisory(self):
        b = _regression_bundle(
            finding="GDP is the strongest driver of life expectancy.",
            predictors=[{"name": "gdp", "beta_std": 0.7, "vif": 7.0},
                        {"name": "fat", "beta_std": 0.3, "vif": 6.0}],
        )
        sw = _by_check(critique.run_critique_checks(b), "single-winner-on-collinear")
        self.assertTrue(sw)
        self.assertEqual(sw[0].severity, "advisory")
        self.assertFalse(sw[0].is_fatal(strict=True))  # advisories never promote

    def test_low_vif_single_driver_not_flagged(self):
        b = _regression_bundle(
            finding="Schooling is the strongest driver of life expectancy.",
            predictors=[{"name": "schooling", "beta_std": 0.6, "vif": 1.5},
                        {"name": "sanitation", "beta_std": 0.4, "vif": 1.4}],
        )
        self.assertNotIn("single-winner-on-collinear",
                         _checks(critique.run_critique_checks(b)))

    def test_no_attribution_language_not_flagged(self):
        # Same collinear model, but the finding makes no single-driver claim.
        b = _regression_bundle(
            finding="The joint model explains most variation across countries.".replace(
                "explains most", "fits"),  # strip attribution language
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0}],
        )
        self.assertNotIn("single-winner-on-collinear",
                         _checks(critique.run_critique_checks(b)))

    def test_no_vif_not_flagged(self):
        b = _regression_bundle(
            finding="Fat is the strongest driver of life expectancy.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": None}],
        )
        self.assertNotIn("single-winner-on-collinear",
                         _checks(critique.run_critique_checks(b)))

    def test_defiers_bundle_not_flagged(self):
        # Same collinear model, but source ships residual cols + finding headlines defiers.
        b = _regression_bundle(
            finding="These five countries defy the model that fits everyone else.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0},
                        {"name": "carb", "beta_std": -0.5, "vif": 14.0}],
            residual_dataset=True,
        )
        self.assertNotIn("single-winner-on-collinear",
                         _checks(critique.run_critique_checks(b)),
                         msg=[repr(f) for f in critique.run_critique_checks(b)])

    def test_typology_bundle_not_flagged(self):
        b = _typology_bundle()
        self.assertNotIn("single-winner-on-collinear",
                         _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 2 refinement: wealth-control suppresses the ecological-fallacy branch.
# ---------------------------------------------------------------------------

class TestTextbookWealthControl(unittest.TestCase):
    def test_diet_longevity_with_gdp_control_suppressed(self):
        # A calories x longevity finding, but the model controls for gdp-per-capita ->
        # ecological-fallacy "both track wealth" finding is suppressed (the endorsed escape).
        b = _regression_bundle(
            finding="After controlling for wealth, calories still relate to life expectancy.",
            title="Calories and longevity, wealth held constant",
            predictors=[{"name": "calories", "beta_std": 0.4, "vif": 2.0},
                        {"name": "gdp_per_capita", "beta_std": 0.5, "vif": 2.1}],
        )
        self.assertNotIn("textbook-pattern",
                         _checks(critique.run_critique_checks(b)),
                         msg=[repr(f) for f in critique.run_critique_checks(b)])

    def test_diet_longevity_without_wealth_control_still_fires(self):
        # Same diet x longevity pairing, NO wealth control predictor -> still the chestnut.
        b = _regression_bundle(
            finding="Higher calories relate to higher life expectancy.",
            title="Calories and longevity",
            predictors=[{"name": "calories", "beta_std": 0.4, "vif": 2.0},
                        {"name": "schooling", "beta_std": 0.3, "vif": 2.1}],
        )
        self.assertIn("textbook-pattern", _checks(critique.run_critique_checks(b)))

    def test_named_chestnut_still_fires_with_wealth_control(self):
        # Berkeley admissions is a named chestnut regardless of any control.
        b = _regression_bundle(
            finding="Berkeley admissions show a Simpson's paradox by department.",
            title="Berkeley admissions",
            predictors=[{"name": "gdp_per_capita", "beta_std": 0.5, "vif": 2.0},
                        {"name": "schooling", "beta_std": 0.3, "vif": 2.1}],
        )
        self.assertIn("textbook-pattern", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Structure stories don't trip the OTHER checks.
# ---------------------------------------------------------------------------

class TestStructureStoriesCleanElsewhere(unittest.TestCase):
    def test_defiers_no_overclaim_no_low_synthesis(self):
        b = _regression_bundle(
            finding="These five countries defy the model that fits everyone else.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0}],
            residual_dataset=True,
        )
        checks = _checks(critique.run_critique_checks(b))
        self.assertNotIn("overclaim-weak-r", checks)
        self.assertNotIn("low-synthesis", checks)  # derived dataset present

    def test_typology_no_overclaim_no_low_synthesis(self):
        b = _typology_bundle()
        checks = _checks(critique.run_critique_checks(b))
        self.assertNotIn("overclaim-weak-r", checks)
        self.assertNotIn("low-synthesis", checks)


# ---------------------------------------------------------------------------
# Check 5 refinement: a strong structure-first core is exempt from the
# evergreen-no-peg advisory (timeliness is a weighted bonus, not a gate — the
# structural depth IS the evergreen-floor justification).
# ---------------------------------------------------------------------------

class TestEvergreenStructureExempt(unittest.TestCase):
    def test_defiers_bundle_without_peg_not_flagged(self):
        # A defiers/residuals story with NO articles: the depth clears the floor; no peg needed.
        b = _regression_bundle(
            finding="These five countries defy the model that fits everyone else.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0},
                        {"name": "carb", "beta_std": -0.5, "vif": 14.0}],
            residual_dataset=True,
            with_article=False,
        )
        self.assertNotIn("evergreen-no-peg", _checks(critique.run_critique_checks(b)),
                         msg=[repr(f) for f in critique.run_critique_checks(b)])

    def test_typology_bundle_without_peg_not_flagged(self):
        b = _typology_bundle()
        b["articles"] = []  # strip the peg — a typology stands on its structural depth.
        self.assertNotIn("evergreen-no-peg", _checks(critique.run_critique_checks(b)),
                         msg=[repr(f) for f in critique.run_critique_checks(b)])

    def test_thin_single_series_without_peg_still_flagged(self):
        # No structural core (no residual cols, no cluster column) + no peg -> still flagged.
        b = _regression_bundle(
            finding="Fat intake relates to life expectancy.",
            predictors=[{"name": "fat", "beta_std": 0.4, "vif": 2.0}],
            residual_dataset=False,
            with_article=False,
        )
        self.assertIn("evergreen-no-peg", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# CLI exit-code discipline for the new check.
# ---------------------------------------------------------------------------

class TestSingleWinnerCLI(unittest.TestCase):
    def _run(self, bundle, *flags):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(bundle, f)
            path = f.name
        try:
            return subprocess.run(
                [sys.executable, os.path.join(_JOURNALIST_DIR, "critique.py"), *flags, path],
                capture_output=True, text=True,
            )
        finally:
            os.unlink(path)

    def test_severe_warns_exit_zero_default_one_strict(self):
        b = _regression_bundle(
            finding="Fat is the strongest driver of life expectancy.",
            predictors=[{"name": "fat", "beta_std": 0.8, "vif": 15.0}],
        )
        self.assertEqual(self._run(b).returncode, 0)
        self.assertEqual(self._run(b, "--strict").returncode, 1)

    def test_moderate_advisory_exit_zero_even_strict(self):
        b = _regression_bundle(
            finding="GDP is the strongest driver of life expectancy.",
            predictors=[{"name": "gdp", "beta_std": 0.7, "vif": 7.0}],
        )
        self.assertEqual(self._run(b, "--strict").returncode, 0)


if __name__ == "__main__":
    unittest.main()
