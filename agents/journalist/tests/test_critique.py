#!/usr/bin/env python3
"""Tests for agents/journalist/critique.py — the red-team "hostile editor" critic.

Run from the repo root with either:

    python3 -m unittest discover -s agents/journalist/tests
    python3 -m unittest agents.journalist.tests.test_critique

Covers the editorial failure modes the critic exists to catch:
  - overclaim-on-a-weak-r (the real r=0.17 + "vanished" case) flagged;
  - a clean strong-r honest story NOT flagged for overclaim;
  - textbook meat×longevity flagged (ecological-fallacy chestnut);
  - circularity candidate (producer / oil-intensive) flagged;
  - single-series low-synthesis flagged;
  - evergreen-without-peg flagged;
  - severities + --strict exit-code discipline via the CLI;
  - the four schema/examples do not false-alarm (no warn/fatal; advisories allowed).

Stdlib only (mirrors the scheduled-agent env — no pip), no network.
"""

import json
import math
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

EXAMPLES_DIR = os.path.join(_REPO_ROOT, "schema", "examples")
EXAMPLE_FILES = [
    "example-story.json",
    "example-story-annotated.json",
    "map-comparison-story.json",
]


# ---------------------------------------------------------------------------
# Bundle fixture builders.
# ---------------------------------------------------------------------------

def _derived_ds():
    return {
        "id": "joined", "derived_from": ["a", "b"], "methodology_note": "inner join on iso3",
        "columns": [{"name": "iso3", "type": "string"},
                    {"name": "x", "type": "number"}, {"name": "y", "type": "number"}],
        "rows": [{"iso3": "A", "x": 1, "y": 2}],
        "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }


def _bundle(finding="", dek="", title="A title", *, r=None, caption="A scatter of x vs y.",
            n_datasets=2, derived=True, with_article=True, expectation="Readers expect nothing."):
    """A relational bundle whose single visual optionally carries a pearson_r badge."""
    datasets = []
    if derived:
        datasets.append(_derived_ds())
    # Pad to n_datasets with plain raw datasets.
    while len(datasets) < n_datasets:
        i = len(datasets)
        datasets.append({
            "id": f"raw{i}",
            "columns": [{"name": "iso3", "type": "string"}, {"name": "v", "type": "number"}],
            "rows": [{"iso3": "A", "v": 1}],
            "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
            "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
        })
    stats = None
    if r is not None:
        stats = {"relationship": "correlation", "pearson_r": r, "n": 90,
                 "source_dataset_id": "joined", "value_columns": ["x", "y"],
                 "robustness": "drop-extreme ok"}
    vis = {"id": "v1", "dataset_id": datasets[0]["id"], "caption": caption,
           "vega_lite": {"mark": "point",
                         "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}}}
    if stats:
        vis["stats"] = stats
    return {
        "slug": "t", "title": title, "dek": dek, "finding": finding,
        "expectation": expectation, "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "datasets": datasets, "visuals": [vis],
        "articles": ([{"title": "Peg", "url": "https://example.org/a",
                       "publisher": "Reuters", "published_at": "2026-06-10T00:00:00Z"}]
                     if with_article else []),
    }


def _checks(findings):
    return {f.check for f in findings}


def _by_check(findings, check):
    return [f for f in findings if f.check == check]


def _ci_bundle(relationship="correlation", *, point, low, high, n=90):
    """A minimal relational bundle whose single visual carries a certified stats.ci on the
    given relationship. The CI is treated as ALREADY integrity-certified (the critique layer
    trusts it), so the rows/source need not actually recompute it — Check 8 only judges the
    interval, never re-derives it."""
    stats = {"relationship": relationship, "n": n,
             "ci": {"point": point, "low": low, "high": high,
                    "level": 0.95, "iterations": 2000}}
    b = _bundle(finding="A finding.", r=None, caption="x vs y.")
    b["visuals"][0]["stats"] = stats
    return b


def _robustness_bundle(relationship="correlation", *, point, max_abs_shift,
                       sign_stable, sign_meaningful, n=90,
                       most_influential_index=0, loo_min=None, loo_max=None):
    """A minimal relational bundle whose single visual carries a certified stats.robustness
    leave-one-out record on the given relationship. The record is treated as ALREADY
    integrity-certified (the critique layer trusts it), so the rows need not actually
    reproduce it — Check 9 only judges the record, never re-runs the leave-outs."""
    stats = {"relationship": relationship, "n": n,
             "robustness": {"point": point, "n": n, "max_abs_shift": max_abs_shift,
                            "most_influential_index": most_influential_index,
                            "loo_min": point if loo_min is None else loo_min,
                            "loo_max": point if loo_max is None else loo_max,
                            "sign_stable": sign_stable, "sign_meaningful": sign_meaningful,
                            "method": "leave_one_out"}}
    b = _bundle(finding="A finding.", r=None, caption="x vs y.")
    b["visuals"][0]["stats"] = stats
    return b


def _model_bundle(*, n_predictors, model_n, source_n=None):
    """A minimal relational bundle whose single visual carries a certified regression `model`
    badge with `n_predictors` predictors fit on `model_n` observations. The badge is treated as
    ALREADY integrity-certified (the critique layer trusts model.predictors / model.n / stats.n),
    so the rows need not actually recompute the fit — Check 10 only reads the certified counts.
    `source_n` defaults to model_n (the top-level stats.n the min-n floor reads)."""
    preds = [{"name": f"x{j}", "beta_std": 0.2} for j in range(n_predictors)]
    stats = {"relationship": "regression",
             "n": model_n if source_n is None else source_n,
             "source_dataset_id": "joined", "value_columns": ["y"] + [p["name"] for p in preds],
             "model": {"outcome": "y", "predictors": preds, "r2": 0.5, "n": model_n}}
    b = _bundle(finding="A finding.", r=None, caption="multivariate fit.")
    b["visuals"][0]["stats"] = stats
    return b


def _corr_n_bundle(relationship="correlation", *, n):
    """A minimal relational bundle whose single visual carries a relationship badge with the
    given n — for exercising the min-n generalization floor (Check 10b)."""
    stats = {"relationship": relationship, "n": n,
             "source_dataset_id": "joined", "value_columns": ["x", "y"]}
    b = _bundle(finding="A finding.", r=None, caption="x vs y.")
    b["visuals"][0]["stats"] = stats
    return b


# ---------------------------------------------------------------------------
# Check 1: overclaim on a weak r.
# ---------------------------------------------------------------------------

class TestOverclaimWeakR(unittest.TestCase):
    def test_real_vanished_r017_case_is_flagged(self):
        # The exact live-run failure: a cross-section r=0.17 framed as "vanished".
        b = _bundle(
            finding="The expected tie between oil intensity and growth has vanished.",
            dek="Across 90 economies the link has collapsed.",
            r=0.17,
            caption="Oil intensity vs growth across 90 economies (Pearson r = 0.17, n = 90).",
        )
        findings = critique.run_critique_checks(b)
        oc = _by_check(findings, "overclaim-weak-r")
        self.assertTrue(oc, msg="r=0.17 + 'vanished'/'collapsed' must flag overclaim")
        wheres = {f.where for f in oc}
        self.assertIn("finding", wheres)
        self.assertIn("dek", wheres)
        # It is a warning (promotable), not an advisory.
        self.assertTrue(all(f.severity == "warn" for f in oc))

    def test_strong_honest_story_not_flagged(self):
        # r=0.87 + "tracks closely" is HONEST — must not flag overclaim.
        b = _bundle(
            finding="Heat days and home air conditioning track closely.",
            dek="Across 51 states the two move together.",
            r=0.87,
            caption="Added 90F-plus days vs AC share (Pearson r = 0.87, n = 51).",
        )
        findings = critique.run_critique_checks(b)
        self.assertNotIn("overclaim-weak-r", _checks(findings),
                         msg=[repr(f) for f in findings])

    def test_strong_language_with_no_r_anywhere_is_flagged(self):
        b = _bundle(finding="Inequality and turnout move in lockstep.", r=None,
                    caption="Two series shown together.")
        self.assertIn("overclaim-weak-r", _checks(critique.run_critique_checks(b)))

    def test_no_relationship_claim_honest_on_weak_r_not_flagged(self):
        # "no link" is HONEST when r is weak — not an overclaim.
        b = _bundle(finding="There is no link between the two.", r=0.05,
                    caption="x vs y (r = 0.05, n = 90).")
        self.assertNotIn("overclaim-weak-r", _checks(critique.run_critique_checks(b)))

    def test_top_level_claim_backed_by_caption_r_not_flagged(self):
        # dek says "tracks" with no stats badge, but a caption states r=0.9 -> honest.
        b = _bundle(dek="The two metrics track each other.", r=None,
                    caption="x vs y (Pearson r = 0.90, n = 40).")
        self.assertNotIn("overclaim-weak-r", _checks(critique.run_critique_checks(b)))

    def test_negated_tight_coupling_on_weak_r_not_flagged(self):
        # A NEGATED tight-coupling phrase asserts independence, honest on a weak r — the
        # real oil dek case ("oil dependence no longer tracks national wealth").
        for claim in ("Oil dependence no longer tracks national wealth.",
                      "Across countries oil intensity barely tracks income.",
                      "Wealth does not track footballing strength."):
            b = _bundle(dek=claim, r=0.17, caption="x vs y (r = 0.17, n = 79).")
            self.assertNotIn("overclaim-weak-r", _checks(critique.run_critique_checks(b)),
                             msg=claim)

    def test_unnegated_tight_coupling_on_weak_r_still_flagged(self):
        # A bare (un-negated) tight-coupling claim on a weak r is still an overclaim.
        b = _bundle(finding="GDP tracks happiness across 90 nations.", r=0.17,
                    caption="x vs y (r = 0.17, n = 90).")
        self.assertIn("overclaim-weak-r", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 2: textbook / known pattern.
# ---------------------------------------------------------------------------

class TestTextbookPattern(unittest.TestCase):
    def test_meat_longevity_flagged(self):
        b = _bundle(
            title="Countries that eat more meat live longer",
            finding="Higher meat consumption is associated with higher life expectancy.",
            r=0.67,
        )
        findings = critique.run_critique_checks(b)
        self.assertIn("textbook-pattern", _checks(findings))

    def test_richer_emits_more_named_chestnut_flagged(self):
        b = _bundle(finding="Richer countries emit more CO2 per year.", r=0.8)
        self.assertIn("textbook-pattern", _checks(critique.run_critique_checks(b)))

    def test_unrelated_pair_not_flagged_as_textbook(self):
        b = _bundle(finding="Coffee imports and chess ratings move together.", r=0.5)
        self.assertNotIn("textbook-pattern", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 3: circularity / tautology.
# ---------------------------------------------------------------------------

class TestCircularity(unittest.TestCase):
    def test_producer_intensive_tautology_flagged(self):
        b = _bundle(
            finding="The most oil-intensive economies are the big oil producers.",
            r=0.5,
        )
        c = _by_check(critique.run_critique_checks(b), "circularity-candidate")
        self.assertTrue(c)
        self.assertEqual(c[0].severity, "advisory")  # candidate, not a hard block

    def test_non_circular_finding_not_flagged(self):
        b = _bundle(finding="Solar share and wholesale prices move together.", r=0.5)
        self.assertNotIn("circularity-candidate", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 4: low-synthesis single-series.
# ---------------------------------------------------------------------------

class TestLowSynthesis(unittest.TestCase):
    def test_single_dataset_no_join_flagged(self):
        b = _bundle(finding="The rate fell 62 percent.", n_datasets=1, derived=False, r=None)
        findings = critique.run_critique_checks(b)
        self.assertIn("low-synthesis", _checks(findings))
        self.assertEqual(_by_check(findings, "low-synthesis")[0].severity, "advisory")

    def test_derived_join_not_flagged(self):
        b = _bundle(finding="x and y relate.", derived=True, n_datasets=3, r=0.5)
        self.assertNotIn("low-synthesis", _checks(critique.run_critique_checks(b)))

    def test_fresh_dataset_with_methodology_note_not_flagged(self):
        # A fresh join shipped as a single table (add_fresh_dataset) has no derived_from
        # but DOES carry a non-empty methodology_note documenting the synthesis. Mirrors
        # submit.advisory_notes: documented synthesis must NOT trip low-synthesis.
        b = _bundle(finding="x and y relate.", n_datasets=1, derived=False, r=0.5)
        b["datasets"][0]["methodology_note"] = "Joined OWID GDP onto WB population on iso3."
        self.assertNotIn("low-synthesis", _checks(critique.run_critique_checks(b)),
                         msg="a documented fresh-dataset synthesis must not flag low-synthesis")

    def test_single_dataset_blank_methodology_note_still_flagged(self):
        # A whitespace-only methodology_note is NOT documented synthesis -> still flags.
        b = _bundle(finding="The rate fell 62 percent.", n_datasets=1, derived=False, r=None)
        b["datasets"][0]["methodology_note"] = "   "
        self.assertIn("low-synthesis", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 5: evergreen without a peg.
# ---------------------------------------------------------------------------

class TestEvergreenNoPeg(unittest.TestCase):
    def test_no_articles_flagged(self):
        b = _bundle(finding="x and y relate.", r=0.5, with_article=False)
        self.assertIn("evergreen-no-peg", _checks(critique.run_critique_checks(b)))

    def test_with_article_not_flagged(self):
        b = _bundle(finding="x and y relate.", r=0.5, with_article=True)
        self.assertNotIn("evergreen-no-peg", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 6: single-source-no-mechanism (synthesis-depth floor — WARN-tier teeth under the
# low-synthesis advisory). A relationship story must draw on >1 root source AND carry a
# mechanism beat; a single-source raw-correlation display trips it.
# ---------------------------------------------------------------------------

def _src_ds(id, publisher, url, *, derived=None, columns=None):
    d = {
        "id": id, "publisher": publisher, "source_url": url, "license": "CC BY 4.0",
        "retrieved_at": "2026-06-14T00:00:00Z",
        "columns": [{"name": c, "type": "number"} for c in (columns or ["x", "y"])],
        "rows": [{"x": 1, "y": 2}],
    }
    if derived:
        d["derived_from"] = derived
    return d


def _rel_bundle(datasets, *, relationship="correlation", model=None, src="d0"):
    """A relationship bundle: one visual binding `src` with a stats badge of `relationship`."""
    stats = {"relationship": relationship, "pearson_r": 0.5, "n": 90,
             "source_dataset_id": src, "value_columns": ["x", "y"]}
    if model is not None:
        stats["model"] = model
    vis = {"id": "v1", "dataset_id": src, "caption": "x vs y", "stats": stats,
           "vega_lite": {"mark": "point", "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}}}
    return {
        "slug": "t", "title": "T", "dek": "", "finding": "x and y relate.",
        "expectation": "Readers expect nothing.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "datasets": datasets, "visuals": [vis],
        "articles": [{"title": "Peg", "url": "https://example.org/a", "publisher": "Reuters",
                      "published_at": "2026-06-10T00:00:00Z"}],
    }


class TestSingleSourceNoMechanism(unittest.TestCase):
    def test_single_source_raw_correlation_trips(self):
        # (a) one root source, a bare bivariate correlation, no mechanism beat -> WARN.
        b = _rel_bundle([_src_ds("d0", "SoleCo", "https://sole/data")])
        findings = critique.run_critique_checks(b)
        ssm = _by_check(findings, "single-source-no-mechanism")
        self.assertTrue(ssm, msg="single-source raw correlation must trip the synthesis floor")
        self.assertEqual(ssm[0].severity, "warn")  # promotable via --strict, not advisory

    def test_multi_source_with_mechanism_passes_clean(self):
        # (b) two distinct root sources joined (derived_from) + a decomposition mechanism beat.
        b = _rel_bundle(
            [_src_ds("r1", "OWID", "https://owid/x"),
             _src_ds("r2", "World Bank", "https://wb/y"),
             _src_ds("d0", "DataViz pipeline", "https://owid/x", derived=["r1", "r2"])],
            relationship="decomposition",
        )
        self.assertNotIn("single-source-no-mechanism",
                         _checks(critique.run_critique_checks(b)),
                         msg="a multi-source join with a mechanism beat must pass clean")

    def test_multi_source_join_credits_folded_in_source(self):
        # A derived join whose joined-in second source lives only in the derived dataset's OWN
        # publisher/url (the canonical 'GDP joined onto mortality' shape) counts as >1 source.
        b = _rel_bundle(
            [_src_ds("r1", "OWID", "https://owid/mortality"),
             _src_ds("d0", "World Bank", "https://wb/gdp", derived=["r1"])],
        )
        self.assertNotIn("single-source-no-mechanism",
                         _checks(critique.run_critique_checks(b)))

    def test_within_mechanism_alone_does_not_rescue_single_source(self):
        # A within-entity fit is a mechanism, but a SINGLE root source still fails the floor.
        b = _rel_bundle(
            [_src_ds("d0", "SoleCo", "https://sole/data")],
            relationship="regression",
            model={"predictors": [{"name": "x", "beta_std": 0.5}], "within": True},
        )
        self.assertIn("single-source-no-mechanism", _checks(critique.run_critique_checks(b)))

    def test_non_relationship_story_is_out_of_scope(self):
        # (c) scope-guard: a trend/level display with NO relationship stats badge is untouched
        # even though it is a lone single-source dataset.
        b = {
            "slug": "t", "title": "T", "dek": "", "finding": "The rate fell 62 percent.",
            "topic_tags": ["t"], "status": "draft", "published_at": None,
            "datasets": [_src_ds("d0", "SoleCo", "https://sole/data")],
            "visuals": [{"id": "v1", "dataset_id": "d0", "caption": "a trend",
                         "vega_lite": {"mark": "line", "encoding": {"x": {"field": "x"}}}}],
            "articles": [{"title": "Peg", "url": "https://example.org/a",
                          "publisher": "Reuters", "published_at": "2026-06-10T00:00:00Z"}],
        }
        self.assertNotIn("single-source-no-mechanism",
                         _checks(critique.run_critique_checks(b)))

    def test_warn_promotes_to_fatal_under_strict_only(self):
        b = _rel_bundle([_src_ds("d0", "SoleCo", "https://sole/data")])
        ssm = _by_check(critique.run_critique_checks(b), "single-source-no-mechanism")[0]
        self.assertFalse(ssm.is_fatal(strict=False))
        self.assertTrue(ssm.is_fatal(strict=True))


# ---------------------------------------------------------------------------
# CLI exit-code discipline.
# ---------------------------------------------------------------------------

class TestCLI(unittest.TestCase):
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

    def test_warnings_exit_zero_without_strict(self):
        # The oil case warns but must NOT block by default (the critic guides).
        b = _bundle(finding="The link has vanished.", r=0.17,
                    caption="x vs y (r = 0.17, n = 90).")
        proc = self._run(b)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout)

    def test_warnings_exit_nonzero_under_strict(self):
        b = _bundle(finding="The link has vanished.", r=0.17,
                    caption="x vs y (r = 0.17, n = 90).")
        proc = self._run(b, "--strict")
        self.assertEqual(proc.returncode, 1, msg=proc.stdout)

    def test_advisory_only_exits_zero_even_strict(self):
        # A single-dataset story trips only the advisory low-synthesis -> never fatal.
        b = _bundle(finding="The rate fell 62 percent.", n_datasets=1, derived=False,
                    r=None, with_article=True)
        # remove the strong-language so only advisory fires
        proc = self._run(b, "--strict")
        self.assertEqual(proc.returncode, 0, msg=proc.stdout)

    def test_json_mode_emits_findings_array(self):
        b = _bundle(finding="The link has vanished.", r=0.17)
        proc = self._run(b, "--json")
        payload = json.loads(proc.stdout)
        self.assertIn("findings", payload)
        self.assertTrue(any(f["check"] == "overclaim-weak-r" for f in payload["findings"]))


# ---------------------------------------------------------------------------
# The four shipped examples must not false-alarm (no warn/fatal; advisories OK).
# ---------------------------------------------------------------------------

class TestExamplesNoFalseAlarm(unittest.TestCase):
    def test_examples_have_no_warn_or_fatal(self):
        for name in EXAMPLE_FILES:
            with self.subTest(example=name):
                with open(os.path.join(EXAMPLES_DIR, name), encoding="utf-8") as fh:
                    bundle = json.load(fh)
                findings = critique.run_critique_checks(bundle)
                bad = [f for f in findings if f.severity in ("warn", "fatal")]
                self.assertEqual(
                    bad, [],
                    msg=f"{name} false-alarmed: {[repr(f) for f in bad]}",
                )

    def test_examples_cli_exit_zero_even_strict(self):
        for name in EXAMPLE_FILES:
            with self.subTest(example=name):
                path = os.path.join(EXAMPLES_DIR, name)
                proc = subprocess.run(
                    [sys.executable, os.path.join(_JOURNALIST_DIR, "critique.py"), "--strict", path],
                    capture_output=True, text=True,
                )
                self.assertEqual(proc.returncode, 0, msg=f"{name}:\n{proc.stdout}")


# ---------------------------------------------------------------------------
# Check 8: certified-CI fragility (sign-ambiguity warn + imprecision advisory).
# ---------------------------------------------------------------------------

class TestCIFragility(unittest.TestCase):
    def test_signed_badge_straddling_zero_blocks(self):
        # A correlation CI that includes zero -> direction not established -> WARN.
        b = _ci_bundle("correlation", point=0.05, low=-0.20, high=0.30)
        flagged = _by_check(critique.run_critique_checks(b), "ci-straddles-zero")
        self.assertTrue(flagged, msg="zero-straddling pearson_r CI must flag")
        self.assertTrue(all(f.severity == "warn" for f in flagged))

    def test_signed_badge_clean_same_sign_ci_not_flagged(self):
        # Same correlation badge but the interval is entirely positive -> no sign finding.
        b = _ci_bundle("correlation", point=0.60, low=0.45, high=0.75)
        self.assertNotIn("ci-straddles-zero", _checks(critique.run_critique_checks(b)))

    def test_magnitude_badge_never_triggers_sign_rule(self):
        # gini/eta² live in [0,1]; "crosses zero" is meaningless -> sign rule must not fire,
        # even when low is exactly 0 (a magnitude can legitimately bottom out at zero).
        for rel, pt, lo, hi in (
            ("concentration", 0.10, 0.0, 0.22),
            ("categorical_decomposition", 0.04, 0.0, 0.09),
        ):
            b = _ci_bundle(rel, point=pt, low=lo, high=hi)
            self.assertNotIn("ci-straddles-zero", _checks(critique.run_critique_checks(b)),
                             msg=rel)

    def test_absurdly_wide_ci_triggers_advisory(self):
        # half-width >> |point| -> imprecision advisory (a magnitude badge so no sign noise).
        b = _ci_bundle("concentration", point=0.20, low=0.01, high=0.95)
        flagged = _by_check(critique.run_critique_checks(b), "ci-imprecise")
        self.assertTrue(flagged, msg="a CI far wider than |point| must flag imprecision")
        self.assertTrue(all(f.severity == "advisory" for f in flagged))

    def test_absent_ci_is_clean_noop(self):
        # No ci key at all -> neither CI finding fires (and no crash).
        b = _bundle(finding="A plain finding.", r=0.6, caption="x vs y (r = 0.6, n = 90).")
        checks = _checks(critique.run_critique_checks(b))
        self.assertNotIn("ci-straddles-zero", checks)
        self.assertNotIn("ci-imprecise", checks)

    def test_sign_rule_fires_exactly_at_the_boundary(self):
        # low < 0 < high is a STRICT straddle. A bound resting exactly on zero is NOT a
        # straddle (the sign is pinned at zero, not ambiguous on both sides).
        on_zero = _ci_bundle("correlation", point=0.10, low=0.0, high=0.20)
        self.assertNotIn("ci-straddles-zero", _checks(critique.run_critique_checks(on_zero)))
        # The smallest step to either side of zero IS a straddle.
        straddle = _ci_bundle("correlation", point=0.10, low=-1e-12, high=0.20)
        self.assertIn("ci-straddles-zero", _checks(critique.run_critique_checks(straddle)))

    def test_width_rule_fires_exactly_at_the_documented_boundary(self):
        # Boundary: half_width == CI_IMPRECISE_RATIO * |point| fires (>=). With point=0.20 and
        # ratio 1.0, half_width must be 0.20 -> width 0.40 -> [0.0, 0.40].
        at = _ci_bundle("concentration", point=0.20, low=0.0, high=0.40)
        self.assertIn("ci-imprecise", _checks(critique.run_critique_checks(at)))
        # Just inside the boundary (half_width slightly under |point|) does NOT fire.
        under = _ci_bundle("concentration", point=0.20, low=0.01, high=0.39)
        self.assertNotIn("ci-imprecise", _checks(critique.run_critique_checks(under)))

    def test_precise_near_zero_magnitude_not_flagged_imprecise(self):
        # eta²≈0.01 with a TIGHT interval is an honest "no effect", not imprecision: the
        # CI_POINT_FLOOR/ratio guard must keep it clean even though |point| is tiny.
        b = _ci_bundle("categorical_decomposition", point=0.01, low=0.008, high=0.012)
        self.assertNotIn("ci-imprecise", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 9: single-point-driven (fragile) finding from the certified leave-one-out record.
# ---------------------------------------------------------------------------

class TestRobustnessFragility(unittest.TestCase):
    def test_signed_finding_whose_sign_flips_blocks(self):
        # A signed correlation whose direction does NOT survive one leave-out -> WARN.
        b = _robustness_bundle("correlation", point=0.30, max_abs_shift=0.05,
                               sign_stable=False, sign_meaningful=True,
                               loo_min=-0.10, loo_max=0.30)
        flagged = _by_check(critique.run_critique_checks(b), "robustness-sign-flips")
        self.assertTrue(flagged, msg="a sign that flips on one leave-out must flag")
        self.assertTrue(all(f.severity == "warn" for f in flagged))

    def test_signed_finding_sign_stable_not_flagged(self):
        # Same signed badge but the sign survives every leave-out -> no sign finding.
        b = _robustness_bundle("correlation", point=0.60, max_abs_shift=0.05,
                               sign_stable=True, sign_meaningful=True,
                               loo_min=0.55, loo_max=0.66)
        self.assertNotIn("robustness-sign-flips", _checks(critique.run_critique_checks(b)))

    def test_magnitude_badge_never_triggers_sign_rule(self):
        # gini/eta² are ≥0 magnitudes -> sign_meaningful False; the sign rule must not fire
        # even when sign_stable is reported False.
        for rel in ("concentration", "categorical_decomposition"):
            b = _robustness_bundle(rel, point=0.20, max_abs_shift=0.01,
                                   sign_stable=False, sign_meaningful=False,
                                   loo_min=0.19, loo_max=0.21)
            self.assertNotIn("robustness-sign-flips",
                             _checks(critique.run_critique_checks(b)), msg=rel)

    def test_single_point_dominates_magnitude_triggers_advisory(self):
        # max_abs_shift far larger than |point| -> imprecision/single-point advisory
        # (a magnitude badge, so no sign noise).
        b = _robustness_bundle("concentration", point=0.20, max_abs_shift=0.50,
                               sign_stable=True, sign_meaningful=False,
                               loo_min=0.20, loo_max=0.70)
        flagged = _by_check(critique.run_critique_checks(b), "robustness-single-point")
        self.assertTrue(flagged, msg="a shift far larger than |point| must flag single-point")
        self.assertTrue(all(f.severity == "advisory" for f in flagged))

    def test_absent_robustness_is_clean_noop(self):
        # No robustness key at all -> neither robustness finding fires (and no crash).
        b = _bundle(finding="A plain finding.", r=0.6, caption="x vs y (r = 0.6, n = 90).")
        checks = _checks(critique.run_critique_checks(b))
        self.assertNotIn("robustness-sign-flips", checks)
        self.assertNotIn("robustness-single-point", checks)

    def test_influence_rule_fires_exactly_at_the_documented_boundary(self):
        # Boundary: max_abs_shift == ROBUSTNESS_INFLUENCE_RATIO * |point| fires (>=). With
        # point=0.20 and ratio 1.0, shift must be 0.20.
        at = _robustness_bundle("concentration", point=0.20, max_abs_shift=0.20,
                                sign_stable=True, sign_meaningful=False)
        self.assertIn("robustness-single-point", _checks(critique.run_critique_checks(at)))
        # Just inside the boundary (shift slightly under |point|) does NOT fire.
        under = _robustness_bundle("concentration", point=0.20, max_abs_shift=0.199,
                                   sign_stable=True, sign_meaningful=False)
        self.assertNotIn("robustness-single-point", _checks(critique.run_critique_checks(under)))

    def test_stable_near_zero_magnitude_not_flagged_single_point(self):
        # eta²≈0 with a tiny shift is an honest "no effect", not single-point fragility: the
        # CI_POINT_FLOOR/ratio guard must keep it clean even though |point| is tiny.
        b = _robustness_bundle("categorical_decomposition", point=1e-12, max_abs_shift=1e-13,
                               sign_stable=True, sign_meaningful=False)
        self.assertNotIn("robustness-single-point", _checks(critique.run_critique_checks(b)))


# ---------------------------------------------------------------------------
# Check 10: sample-adequacy / degrees-of-freedom.
# ---------------------------------------------------------------------------

class TestSampleAdequacy(unittest.TestCase):
    def test_many_predictors_few_rows_flags_df(self):
        # k=8 predictors on n=12 -> residual df = 12-8-1 = 3 (< MIN_RESIDUAL_DF=5) -> WARN.
        b = _model_bundle(n_predictors=8, model_n=12)
        flagged = _by_check(critique.run_critique_checks(b), "model-too-few-df")
        self.assertTrue(flagged, msg="a severe residual-df shortfall must flag (warn)")
        self.assertTrue(all(f.severity == "warn" for f in flagged))

    def test_overfit_risk_advisory_when_df_ok_but_thin_per_predictor(self):
        # k=3 on n=20 -> residual df = 16 (ample) but 20 < 10*3=30 -> overfit ADVISORY, no warn.
        b = _model_bundle(n_predictors=3, model_n=20)
        checks = _checks(critique.run_critique_checks(b))
        self.assertIn("model-overfit-risk", checks)
        self.assertNotIn("model-too-few-df", checks)
        flagged = _by_check(critique.run_critique_checks(b), "model-overfit-risk")
        self.assertTrue(all(f.severity == "advisory" for f in flagged))

    def test_ample_n_per_predictor_not_flagged(self):
        # k=3 on n=60 -> df=56, 60 >= 30 -> neither model finding fires.
        b = _model_bundle(n_predictors=3, model_n=60)
        checks = _checks(critique.run_critique_checks(b))
        self.assertNotIn("model-too-few-df", checks)
        self.assertNotIn("model-overfit-risk", checks)

    def test_only_one_df_finding_per_model(self):
        # A severe df shortfall must NOT ALSO emit the overfit advisory (warn supersedes).
        b = _model_bundle(n_predictors=8, model_n=12)
        checks = _checks(critique.run_critique_checks(b))
        self.assertIn("model-too-few-df", checks)
        self.assertNotIn("model-overfit-risk", checks)

    def test_small_correlation_n_flags_sample_too_small(self):
        # An inferential correlation with n below the floor -> ADVISORY.
        b = _corr_n_bundle("correlation", n=7)
        flagged = _by_check(critique.run_critique_checks(b), "sample-too-small")
        self.assertTrue(flagged, msg="a tiny inferential sample must flag")
        self.assertTrue(all(f.severity == "advisory" for f in flagged))

    def test_healthy_correlation_n_not_flagged(self):
        b = _corr_n_bundle("correlation", n=40)
        self.assertNotIn("sample-too-small", _checks(critique.run_critique_checks(b)))

    def test_descriptive_small_n_badges_out_of_scope(self):
        # concentration/percentile/period_return are fixed-population summaries — a small n is
        # legitimate and must NOT trip the generalization floor.
        for rel in ("concentration", "historical_percentile", "period_return"):
            b = _corr_n_bundle(rel, n=6)
            self.assertNotIn("sample-too-small",
                             _checks(critique.run_critique_checks(b)), msg=rel)

    def test_absent_fields_are_clean_noop(self):
        # A badge with no n and no model -> neither rule fires (and no crash).
        b = _bundle(finding="A plain finding.", r=0.6, caption="x vs y (r = 0.6, n = 90).")
        b["visuals"][0]["stats"].pop("n", None)
        checks = _checks(critique.run_critique_checks(b))
        for c in ("model-too-few-df", "model-overfit-risk", "sample-too-small"):
            self.assertNotIn(c, checks)

    def test_df_rule_fires_exactly_at_the_documented_boundary(self):
        # residual df = n - k - 1. With k=3, df == MIN_RESIDUAL_DF (5) at n = 9 -> NO warn
        # (>= floor). df == 4 (< 5) at n = 8 -> warn.
        ok = _model_bundle(n_predictors=3, model_n=9)   # df = 5, at floor -> no warn
        self.assertNotIn("model-too-few-df", _checks(critique.run_critique_checks(ok)))
        warn = _model_bundle(n_predictors=3, model_n=8)  # df = 4, below floor -> warn
        self.assertIn("model-too-few-df", _checks(critique.run_critique_checks(warn)))

    def test_overfit_rule_fires_exactly_at_the_documented_boundary(self):
        # Fires when n < 10*k. With k=2, boundary at n = 20: n=20 clean, n=19 fires.
        # (df is ample at both, isolating the per-predictor rule.)
        at = _model_bundle(n_predictors=2, model_n=20)
        self.assertNotIn("model-overfit-risk", _checks(critique.run_critique_checks(at)))
        under = _model_bundle(n_predictors=2, model_n=19)
        self.assertIn("model-overfit-risk", _checks(critique.run_critique_checks(under)))

    def test_min_n_rule_fires_exactly_at_the_documented_boundary(self):
        # Fires when n < MIN_GENERALIZE_N (10). n=10 clean, n=9 fires.
        at = _corr_n_bundle("correlation", n=10)
        self.assertNotIn("sample-too-small", _checks(critique.run_critique_checks(at)))
        under = _corr_n_bundle("correlation", n=9)
        self.assertIn("sample-too-small", _checks(critique.run_critique_checks(under)))


# ---------------------------------------------------------------------------
# Check 11: available-confound screen.
# ---------------------------------------------------------------------------

def _confound_bundle(rows, *, focal="x", outcome="y", extra_cols=("z",),
                     model_predictor=None):
    """A relational bundle whose single visual carries a bivariate-ish focal association and a
    source dataset (`scr`) that ALSO ships the `extra_cols` as candidate confounds. The screen
    reads the real shipped rows, so `rows` must be genuine numeric rows. When `model_predictor`
    is given the badge is a single-predictor regression (outcome ~ that predictor) instead of a
    plain correlation, exercising the regression-eligibility branch."""
    cols = [{"name": "iso3", "type": "string"},
            {"name": focal, "type": "number"}, {"name": outcome, "type": "number"}]
    for c in extra_cols:
        cols.append({"name": c, "type": "number"})
    ds = {
        "id": "scr", "derived_from": ["a", "b"], "methodology_note": "join",
        "columns": cols, "rows": rows,
        "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }
    b = _bundle(finding="A finding.", r=None, caption="x vs y.")
    b["datasets"] = [ds, b["datasets"][-1]]  # keep a 2nd source so synthesis lints stay quiet
    if model_predictor is not None:
        stats = {"relationship": "regression", "n": len(rows), "source_dataset_id": "scr",
                 "value_columns": [outcome, model_predictor],
                 "model": {"outcome": outcome,
                           "predictors": [{"name": model_predictor, "transform": "raw",
                                           "beta_std": 0.5}],
                           "r2": 0.3, "n": len(rows)}}
    else:
        stats = {"relationship": "correlation", "pearson_r": 0.8, "n": len(rows),
                 "source_dataset_id": "scr", "value_columns": [focal, outcome]}
    vis = {"id": "v1", "dataset_id": "scr", "caption": "x vs y.",
           "stats": stats,
           "vega_lite": {"mark": "point",
                         "encoding": {"x": {"field": focal}, "y": {"field": outcome}}}}
    b["visuals"] = [vis]
    return b


def _planted_rows(n=120, strong=True):
    """Rows with a planted confound z driving both x and y (strong) plus an independent w."""
    rows = []
    for i in range(n):
        z = i / 20.0
        coupling = 1.0 if strong else 0.05
        x = coupling * z + math.sin(i * 1.7) * 0.15 + i * 0.0
        y = coupling * z + math.cos(i * 1.1) * 0.15
        w = math.sin(i * 0.31) * 5.0  # independent of x, y, z
        rows.append({"iso3": f"E{i}", "x": x, "y": y, "z": z, "w": w})
    return rows


class TestConfoundScreen(unittest.TestCase):
    def test_strong_available_confound_flags_advisory_naming_it(self):
        b = _confound_bundle(_planted_rows(strong=True), extra_cols=("z", "w"))
        flagged = _by_check(critique.run_critique_checks(b), "available-confound")
        self.assertTrue(flagged, msg="a strong available confound must flag")
        self.assertTrue(all(f.severity == "advisory" for f in flagged))
        self.assertIn("'z'", flagged[0].message)  # names the strongest dissolver
        # Descriptive / anti-causal voice: it must explicitly DISCLAIM causation, not assert it.
        msg = flagged[0].message.lower()
        self.assertIn("not evidence", msg)
        self.assertIn("descriptive", msg)

    def test_only_independent_covariates_no_finding(self):
        # x–y are directly coupled (no shared driver); only w (independent) is a candidate.
        rows = []
        for i in range(120):
            x = i / 20.0
            y = x + math.sin(i * 2.1) * 0.2
            w = math.cos(i * 0.7) * 3.0
            rows.append({"iso3": f"E{i}", "x": x, "y": y, "w": w})
        b = _confound_bundle(rows, extra_cols=("w",))
        self.assertNotIn("available-confound", _checks(critique.run_critique_checks(b)))

    def test_no_candidate_columns_clean_noop(self):
        # Source has only x and y (no other numeric column) -> nothing to screen.
        rows = [{"iso3": f"E{i}", "x": i / 10.0, "y": i / 10.0 + math.sin(i) * 0.1}
                for i in range(60)]
        b = _confound_bundle(rows, extra_cols=())
        self.assertNotIn("available-confound", _checks(critique.run_critique_checks(b)))

    def test_ambiguous_encoding_clean_noop(self):
        # Correlation badge whose encoding does not orient the two value_columns -> no-op.
        b = _confound_bundle(_planted_rows(strong=True), extra_cols=("z",))
        b["visuals"][0]["vega_lite"]["encoding"] = {"x": {"field": "iso3"},
                                                    "y": {"field": "y"}}
        self.assertNotIn("available-confound", _checks(critique.run_critique_checks(b)))

    def test_multivariate_model_out_of_scope(self):
        # A 2-predictor model is already adjusted -> Check 11 must not fire (VIF owns it).
        b = _confound_bundle(_planted_rows(strong=True), extra_cols=("z", "w"))
        b["visuals"][0]["stats"] = {
            "relationship": "regression", "n": 120, "source_dataset_id": "scr",
            "value_columns": ["y", "x", "z"],
            "model": {"outcome": "y",
                      "predictors": [{"name": "x", "transform": "raw", "beta_std": 0.5},
                                     {"name": "z", "transform": "raw", "beta_std": 0.4}],
                      "r2": 0.6, "n": 120}}
        self.assertNotIn("available-confound", _checks(critique.run_critique_checks(b)))

    def test_single_predictor_regression_eligible(self):
        # A single-predictor regression (outcome ~ x) is in scope; z dissolves it.
        b = _confound_bundle(_planted_rows(strong=True), focal="x", outcome="y",
                             extra_cols=("z", "w"), model_predictor="x")
        self.assertIn("available-confound", _checks(critique.run_critique_checks(b)))

    def test_threshold_fires_exactly_at_boundary(self):
        # Construct rows where the strongest candidate's share lands just above / below the
        # documented CONFOUND_SHARE_THRESHOLD, and confirm the check tracks the boundary.
        from catalog.derive import screen_confounds_from_rows
        thr = critique.CONFOUND_SHARE_THRESHOLD
        # A coupling that yields a share clearly ABOVE threshold fires; an independent-only
        # candidate set (share ~0, below threshold) does not. Verify both against the core so
        # the boundary semantics (strictly greater than threshold) hold.
        above_rows = _planted_rows(strong=True)
        res = screen_confounds_from_rows(above_rows, "y", "x", ["z", "w"])
        self.assertGreater(res["strongest"]["share_accounted"], thr)
        self.assertIn("available-confound",
                      _checks(critique.run_critique_checks(
                          _confound_bundle(above_rows, extra_cols=("z", "w")))))
        # Below: x–y directly coupled, the only candidate (w) independent -> share well under thr.
        below_rows = []
        for i in range(120):
            x = i / 20.0
            y = x + math.sin(i * 2.1) * 0.2
            w = math.cos(i * 0.7) * 3.0
            below_rows.append({"iso3": f"E{i}", "x": x, "y": y, "w": w})
        res2 = screen_confounds_from_rows(below_rows, "y", "x", ["w"])
        self.assertLessEqual(res2["strongest"]["share_accounted"], thr)
        self.assertNotIn("available-confound",
                         _checks(critique.run_critique_checks(
                             _confound_bundle(below_rows, extra_cols=("w",)))))


if __name__ == "__main__":
    unittest.main()
