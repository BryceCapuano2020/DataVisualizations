#!/usr/bin/env python3
"""claim_lint.py — the CLAIM-INTEGRITY layer of the agent's quality gates.

These checks are GENRE-NEUTRAL: they police whether prose misrepresents what a CERTIFIED
statistic actually licenses, independent of editorial genre. A statistic carries a precise,
descriptive meaning; the prose around it must not upgrade that meaning into a causal /
mechanistic / single-winner claim the math does not support. This is true for any current or
future agent type, so it lives in its own module rather than inside the numeric-integrity
(integrity.py) or journalism-editorial (critique.py) layers.

This module owns three checks (extracted in place from integrity.py / critique.py — finding
codes, severities, message text, and triggering logic are PRESERVED byte-for-byte):

  1. mediation-language            (fatal)  — banned on a descriptive decomposition story.
  2. categorical-causal-language   (fatal)  — banned on a categorical (eta^2) decomposition.
  3. single-winner-on-collinear    (warn/advisory) — crowning one predictor on collinear data.

Delegation contract — this module does NOT import integrity.py or critique.py (avoids a
circular import and keeps the layer genre-neutral). Each check appends results via a
`finding_factory(check, severity, message, where) -> Finding` callable supplied by the caller,
so the caller's own Finding class is produced and external behavior is unchanged. The
single-winner check additionally receives the model/dataset introspection helpers it needs as
parameters, since those helpers are shared with other critique checks and stay in critique.py.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import re


# ===========================================================================
# Check 1: MEDIATION/causal-mechanism lint, SCOPED to descriptive decomposition stories.
# A decomposition reports how an OBSERVED association attenuates after adjustment — it must
# never be narrated as a transmitted/causal effect. These mediation-jargon phrases are
# banned on a decomposition visual's caption and (when the story carries a decomposition) in
# its dek/finding. Matched case-insensitively on word boundaries. FATAL. Kept SEPARATE from
# the global causal lint (and only applied in the decomposition scope) so plain stories aren't
# tripped by an innocuous "channel"/"pathway" while a decomposition story can't smuggle a
# causal-mechanism claim past the gate.
# ===========================================================================
MEDIATION_CAUSAL_PHRASES = [
    "mediates",
    "mediated by",
    "mediation",
    "mediator",
    "mediating",
    "pathway",
    "channel",
    "channels",
    "operates through",
    "works through",
    "acts through",
    "transmitted through",
    "transmits",
    "indirect effect",
    "indirect path",
]

# Precompiled mediation-phrase patterns (word-boundary, case-insensitive).
_MEDIATION_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in MEDIATION_CAUSAL_PHRASES
]


def is_decomposition_visual(vis):
    """True iff a visual carries a descriptive decomposition badge."""
    if not isinstance(vis, dict):
        return False
    stats = vis.get("stats")
    if not isinstance(stats, dict):
        return False
    return isinstance(stats.get("decomposition"), dict) \
        or stats.get("relationship") == "decomposition"


def _scan_mediation(text, where, findings, finding_factory, severity):
    if not isinstance(text, str) or not text:
        return
    for phrase, pat in _MEDIATION_PATTERNS:
        if pat.search(text):
            findings.append(finding_factory(
                "mediation-language", severity,
                f"banned mediation/causal-mechanism phrase {phrase!r} in a decomposition "
                "story. A decomposition is DESCRIPTIVE — it reports how an observed "
                "association attenuates after adjusting for the adjustor set, NOT that "
                "anything is mediated, transmitted, or causally channelled. Reword "
                "descriptively, e.g. 'the X–Y association attenuates from r=.. to r=.. after "
                "adjusting for Z' / 'the share of the X–Y association accounted for by Z'.",
                where,
            ))


def check_mediation_language(bundle, findings, finding_factory, severity):
    """Mediation/causal-mechanism lint, SCOPED to decomposition stories. Fires on any
    decomposition visual's caption, and — when the bundle contains a decomposition visual —
    on the dek and finding. A plain (non-decomposition) story is untouched, so innocuous uses
    elsewhere are never tripped; a decomposition story cannot narrate a causal mechanism."""
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    decomposition_indices = [i for i, v in enumerate(visuals) if is_decomposition_visual(v)]
    if not decomposition_indices:
        return  # no decomposition in this story -> this scoped lint does not apply.
    _scan_mediation(bundle.get("dek"), "dek", findings, finding_factory, severity)
    _scan_mediation(bundle.get("finding"), "finding", findings, finding_factory, severity)
    for i in decomposition_indices:
        _scan_mediation(visuals[i].get("caption"), f"visuals[{i}].caption",
                        findings, finding_factory, severity)


# ===========================================================================
# Check 2: CATEGORICAL-CAUSAL lint, SCOPED to categorical-decomposition (eta^2) stories. A
# between-group variance decomposition reports the SHARE of a continuous outcome's variance
# ACCOUNTED FOR by a categorical grouping — a descriptive fact. It must never be narrated as the
# grouping CAUSING / DRIVING / DETERMINING the outcome. The global causal lint already bans
# "because"/"causes"/"driven by"; this scoped set adds the ACTIVE determination verbs that would
# otherwise slip past it, and is applied ONLY on a categorical-decomposition story so a plain
# story's innocuous "drives the point home" is never tripped. The DESCRIPTIVE form ("the grouping
# accounts for / explains X% of the variance in Y") carries none of these and passes. Matched
# case-insensitively on word boundaries. FATAL.
# ===========================================================================
CATEGORICAL_CAUSAL_PHRASES = [
    "drives",
    "drive",
    "drove",
    "determines",
    "determine",
    "determined by",
    "driver of",
    "responsible for",
    "dictates",
    "dictate",
]

# Precompiled categorical-causal patterns (word-boundary, case-insensitive).
_CATEGORICAL_CAUSAL_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in CATEGORICAL_CAUSAL_PHRASES
]


def is_categorical_decomposition_visual(vis):
    """True iff a visual carries a descriptive categorical (between-group) decomposition badge."""
    if not isinstance(vis, dict):
        return False
    stats = vis.get("stats")
    if not isinstance(stats, dict):
        return False
    return isinstance(stats.get("categorical_decomposition"), dict) \
        or stats.get("relationship") == "categorical_decomposition"


def _scan_categorical_causal(text, where, findings, finding_factory, severity):
    if not isinstance(text, str) or not text:
        return
    for phrase, pat in _CATEGORICAL_CAUSAL_PATTERNS:
        if pat.search(text):
            findings.append(finding_factory(
                "categorical-causal-language", severity,
                f"banned causal-determination phrase {phrase!r} in a categorical-decomposition "
                "story. A between-group variance decomposition is DESCRIPTIVE — it reports the "
                "SHARE of the outcome's variance ACCOUNTED FOR by the grouping (eta^2), NOT that "
                "the grouping causes, drives, or determines the outcome. Reword descriptively, "
                "e.g. 'the grouping accounts for X% of the variance in Y'.",
                where,
            ))


def check_categorical_causal_language(bundle, findings, finding_factory, severity):
    """Causal-determination lint, SCOPED to categorical-decomposition (eta^2) stories. Fires on
    any categorical-decomposition visual's caption, and — when the bundle contains one — on the
    dek and finding. A plain (non-categorical-decomposition) story is untouched, so an innocuous
    "drives the point home" elsewhere is never tripped; a categorical-decomposition story cannot
    narrate the grouping as a cause."""
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    indices = [i for i, v in enumerate(visuals) if is_categorical_decomposition_visual(v)]
    if not indices:
        return  # no categorical decomposition in this story -> this scoped lint does not apply.
    _scan_categorical_causal(bundle.get("dek"), "dek", findings, finding_factory, severity)
    _scan_categorical_causal(bundle.get("finding"), "finding", findings, finding_factory, severity)
    for i in indices:
        _scan_categorical_causal(visuals[i].get("caption"), f"visuals[{i}].caption",
                                 findings, finding_factory, severity)


# ===========================================================================
# Check 3: single-winner-on-collinear (attacks SYNTHESIS / honesty — directive 7).
#
# The load-bearing gate. Prime directive 7 (and scoring.md's collinearity-honesty note) make it
# a HARD rule: when the multivariate predictors move together (high VIF), a single predictor's
# standardized beta is NOT separately interpretable, so headlining it as "the driver" is
# misleading, not merely shallow. This check fires when a story crowns ONE predictor's
# coefficient as the cause while its lead predictor's VIF says the model is collinear.
#
# PRECISION RATIONALE — why this does NOT false-positive on the honest structure-first shapes.
# The honest pivots (defiers via add_residual_plot; a typology via add_typology) have NO
# single-driver framing by construction: a defiers finding says "these countries defy the model
# that fits everyone else" and a typology finding says "the population splits into N profiles" —
# neither contains SINGLE_DRIVER_PHRASES, so neither fires. We therefore REQUIRE single-driver
# attribution language as the trigger. As a defensive belt-and-braces guard, even if a stray
# attribution word ("predicts") appears in a defiers story, we suppress the finding for any model
# whose source dataset ships the residual columns (predicted/residual/residual_z) AND whose
# finding speaks of defiers (DEFIER_PHRASES) — that story is reporting residuals-as-subject,
# exactly the endorsed move.
#
# FIRE: a regression model's lead predictor (largest |beta_std|) has a numeric vif and the
#   top-level finding/dek/title (or the model's own visual caption) contains single-driver
#   attribution language, AND the model is not a guarded defiers story:
#     vif >= VIF_SEVERE             -> severity "warn" (promotable under --strict)
#     VIF_MODERATE <= vif < SEVERE  -> severity "advisory" (coaching, never promoted)
# SUPPRESS / NO-FIRE: lead vif is None or < VIF_MODERATE; or no attribution language; or the
#   model's source dataset is a residuals dataset and the finding uses defier language.
#
# Collinearity thresholds mirror PROMPT.md Prime directive 7 / scoring.md's collinearity-honesty
# note: multi_regress/screen.py flag VIF>5 moderate, VIF>10 severe.
# ===========================================================================
VIF_SEVERE = 10.0
VIF_MODERATE = 5.0

# Single-driver ATTRIBUTION language — phrases that crown ONE predictor as the cause/driver.
# Directive 7 forbids this framing when the model is collinear (the fit cannot tell the
# predictors apart, so a single beta is not separately interpretable). Matched
# case-insensitively on word boundaries. A defiers finding ("these countries defy the model")
# or a typology finding ("splits into three profiles") contains NONE of these, which is what
# keeps the structure-first shapes from tripping this check.
SINGLE_DRIVER_PHRASES = [
    "driver", "driven by", "the strongest predictor", "strongest predictor",
    "strongest driver", "main driver", "key driver", "the key factor", "key factor",
    "what matters most", "matters most", "best predictor", "predicts", "explains most",
    "accounts for", "the biggest factor", "biggest factor", "chief", "primary driver",
]

# Defier language — a residuals/defiers finding talks about entities BREAKING a model, not
# about one driver. Used as a defensive guard: if a model's source dataset ships residual
# columns AND the finding speaks of defiers, this check is suppressed for that model even if a
# stray attribution word slipped in. Matched case-insensitively on word boundaries.
DEFIER_PHRASES = [
    "defy", "defies", "defied", "defying", "break", "breaks", "broke", "breaking",
    "off the line", "over-perform", "over-performs", "overperform", "overperforms",
    "under-perform", "under-performs", "underperform", "underperforms",
    "more than predicted", "less than predicted", "more than the model predicts",
    "less than the model predicts",
]


def _word_re(phrase):
    """Word-boundary, case-insensitive pattern for a phrase (which may contain spaces)."""
    return re.compile(r"\b" + re.escape(phrase).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE)


_SINGLE_DRIVER_PATTERNS = [(p, _word_re(p)) for p in SINGLE_DRIVER_PHRASES]
_DEFIER_PATTERNS = [(p, _word_re(p)) for p in DEFIER_PHRASES]


def _matches_any(text, patterns):
    """First phrase whose word-boundary pattern matches `text`, or None."""
    if not isinstance(text, str):
        return None
    for phrase, pat in patterns:
        if pat.search(text):
            return phrase
    return None


def _single_driver_language(bundle, model_caption):
    """First single-driver attribution phrase found in the top-level finding/dek/title or
    the model's own visual caption, or None. (Word-boundary, case-insensitive.)"""
    for field in ("finding", "dek", "title"):
        hit = _matches_any(bundle.get(field), _SINGLE_DRIVER_PATTERNS)
        if hit:
            return hit
    return _matches_any(model_caption, _SINGLE_DRIVER_PATTERNS)


def finding_has_defier_language(bundle):
    """True if the top-level finding/dek/title uses residuals/defier language (word-boundary,
    case-insensitive). Shared: the single-winner check uses it as the defiers-exemption guard,
    and critique.py's evergreen-no-peg structural exemption reuses it."""
    for field in ("finding", "dek", "title"):
        if _matches_any(bundle.get(field), _DEFIER_PATTERNS):
            return True
    return False


def check_single_winner_on_collinear(bundle, findings, finding_factory,
                                     bundle_models, lead_predictor, is_residual_dataset):
    """single-winner-on-collinear lint. Delegated from critique.run_critique_checks: the
    model/dataset introspection helpers (bundle_models, lead_predictor, is_residual_dataset)
    are passed in because they are shared with other critique checks and stay in critique.py.
    Findings are produced via finding_factory so the caller's native Finding class is used."""
    defier_language = finding_has_defier_language(bundle)
    for v, model in bundle_models(bundle):
        lead = lead_predictor(model)
        if lead is None:
            continue
        vif = lead.get("vif")
        if not isinstance(vif, (int, float)) or isinstance(vif, bool):
            continue  # no VIF -> cannot judge collinearity -> do not fire.
        if vif < VIF_MODERATE:
            continue  # low collinearity -> single-driver framing is allowed (directive 7).

        # Defensive guard: a residuals/defiers story (source dataset ships residual columns
        # AND the finding talks about defiers) is the endorsed structure-first move — suppress.
        src = model.get("source_dataset_id") or v.get("dataset_id")
        if defier_language and is_residual_dataset(bundle, src):
            continue

        attribution = _single_driver_language(bundle, v.get("caption"))
        if not attribution:
            continue  # no crowning language -> not the dishonest single-winner frame.

        name = lead.get("name", "the lead predictor")
        if vif >= VIF_SEVERE:
            severity = "warn"
            band = f"VIF={vif:.1f} (>= {VIF_SEVERE}, SEVERE collinearity)"
        else:
            severity = "advisory"
            band = f"VIF={vif:.1f} (in [{VIF_MODERATE}, {VIF_SEVERE}), MODERATE collinearity)"

        findings.append(finding_factory(
            "single-winner-on-collinear", severity,
            f"the story crowns a single predictor as the cause (attribution language "
            f"{attribution!r}) but the joint model's lead predictor {name!r} has {band}. Per "
            f"Prime directive 7 / agent/scoring.md's collinearity-honesty note, on collinear "
            f"data the fit CANNOT tell the predictors apart, so {name!r}'s beta is NOT "
            f"separately interpretable — headlining it as 'the driver' is misleading, not "
            f"merely shallow. Pivot to a structure-first device: the joint model's DEFIERS "
            f"(--defiers / BundleBuilder.add_residual_plot — 'who breaks the rule?'), or a "
            f"TYPOLOGY (--typology / BundleBuilder.add_typology — 'the population falls into N "
            f"profiles'). Those earn Synthesis 3; the single beta does not.",
            v.get("id") or model.get("source_dataset_id") or "(visual)",
        ))
