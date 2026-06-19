#!/usr/bin/env python3
"""critique.py — the "red-team the surprise" critic for Story bundles.

This is the EDITORIAL layer, sibling to integrity.py's STATISTICAL layer. The
integrity gate checks *numbers* (a claimed pearson_r must be recomputable from the
shipped rows). Nothing checked *meaning* — and on live runs the agent shipped findings
that were editorially broken in ways a human editor caught by hand:

  - Overclaim on a weak stat: framing a cross-section r=+0.17 (statistically ~zero) as
    the expected link having "vanished" — implying a relationship that was never there.
  - Circular / true-by-construction finding: "the most oil-intensive economies are Gulf
    oil producers near the Strait of Hormuz" — oil producers consuming oil cheaply is
    near-tautological and the geographic tie is true by construction.
  - Textbook pattern: meat consumption × longevity, the canonical ecological-fallacy
    example ("both track wealth").

This module brings that human editor into the pipeline. It runs DETERMINISTIC "hostile editor"
checks that attack the four `agents/journalist/scoring.md` rubric axes — Novelty, Timeliness,
Non-circularity, Synthesis depth — and emits structured, severity-tagged findings that
tell the agent EXACTLY what to fix.

WIRING / ENFORCEMENT (read this so you don't overstate what blocks):
  * run_critique_checks is WIRED INTO submit.py's gate (run_critique_report) so it ALWAYS runs
    on every submit and dry-run for the journalist genre — it is no longer an opt-in CLI the
    agent had to remember to invoke.
  * In that submit gate it is a guide, NOT a hard wall: every finding (including warn-tier) is
    SURFACED loudly but treated as ADVISORY — it does not block submission. The integrity gate
    (core/integrity.py) is the thing that hard-blocks fabrication; an editorial nudge must not
    hard-fail a legitimate story.
  * This module's OWN CLI (and --strict) is the opt-in strict path: standalone, --strict promotes
    warn findings to fatal (exit 1). submit.py deliberately keeps the critic advisory regardless
    of --strict, so wiring the red-team layer in can never block a valid bundle.

Public API (mirrors integrity.py so the two feel like siblings):

    findings = run_critique_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check (str), .severity ("fatal"|"warn"|"advisory"), .message (str),
.where (str). Severities are FIXED here so the policy is auditable in one place; --strict
at the CLI promotes warnings to fatal (advisories are never promoted — they are pure
coaching).

CLI (mirrors submit.py / check_dedupe.py):

    python3 agents/journalist/critique.py [--strict] [--json] <bundle.json>

Exit codes:
    0  No fatal findings (clean, or only warnings/advisories without --strict).
    1  At least one fatal finding (only possible under --strict, which promotes warns),
       or a usage / file / JSON error.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import json
import os
import re
import sys

# Make the repo root importable so `from core import ...` resolves when this script is run as
# `python3 agents/journalist/critique.py` (which puts agents/journalist/, not the repo root, on
# sys.path).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Claim-integrity layer (genre-neutral prose-vs-statistic lints), now a sibling under core/.
from core import claim_lint

# Adversarial confound-screen core (Check 11). We REUSE the shared, certified screen (which
# itself reuses decompose_association_from_rows) rather than reimplement decomposition math, so
# the editorial nudge rests on the same numbers the integrity gate would recompute. If the import
# fails in the scheduled env, the check becomes a strict no-op (an editorial nudge must never
# block a legitimate story just because a core could not load).
try:
    from catalog.derive import screen_confounds_from_rows as _screen_confounds_from_rows
    from core.integrity import _numeric_value_columns as _numeric_value_columns
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _screen_confounds_from_rows = None
    _numeric_value_columns = None

_SCORING_MD = os.path.join(_REPO_ROOT, "agents", "journalist", "scoring.md")

# ---------------------------------------------------------------------------
# POLICY — read this block to understand the critic. Tune here.
# ---------------------------------------------------------------------------

# A pearson_r whose magnitude is below this is "weak" — statistically near-zero to a
# careful reader. Strong magnitude/reversal language over a |r| this small is the
# headline tell ("r=0.17 dressed up as 'vanished'"). 0.3 is the conventional
# small-effect threshold; tune here, in one place.
WEAK_R_THRESHOLD = 0.30

# Phrases that assert a STRONG relationship, a REVERSAL, or NO relationship. Used by the
# overclaim check: any of these in finding/dek/title/caption, paired with a weak or
# absent r, is "a weak r dressed as a strong claim". Matched case-insensitively on word
# boundaries. Grouped only for readable guidance.
STRONG_RELATIONSHIP_PHRASES = [
    # tight-coupling claims (asserting a strong positive relationship)
    "tracks", "track closely", "tracks closely", "moves in lockstep", "in lockstep",
    "mirrors", "marches in step", "tightly linked", "closely linked", "goes hand in hand",
    "hand in hand", "strongly predicts", "predicts", "perfectly", "lockstep",
    # reversal / collapse claims (asserting the relationship flipped or broke)
    "vanished", "vanishes", "disappeared", "disappears", "evaporated", "evaporates",
    "collapse", "collapsed", "collapses", "reverses", "reversed", "reversal", "flips",
    "flipped", "inverts", "inverted", "decoupled", "decouples", "decoupling",
    "broke down", "breaks down", "severed",
    # no-relationship claims (asserting independence as a finding)
    "no link", "no relationship", "no correlation", "unrelated", "nothing to do with",
    "has no bearing",
]

# A tight-coupling phrase asserts a strong POSITIVE relationship; NEGATED in context
# ("no longer tracks", "barely tracks", "doesn't track") it asserts INDEPENDENCE and is
# honest precisely when r is weak — so we do NOT flag a negated tight-coupling phrase.
# Reversal words ("vanished", "collapsed", "decoupled", ...) are inherently strong-change
# claims and are NOT negation-exempt. No-relationship phrases are honest on a weak r.
_TIGHT_COUPLING = {
    "tracks", "track closely", "tracks closely", "moves in lockstep", "in lockstep",
    "mirrors", "marches in step", "tightly linked", "closely linked",
    "goes hand in hand", "hand in hand", "strongly predicts", "predicts",
    "perfectly", "lockstep",
}
_NO_REL = {
    "no link", "no relationship", "no correlation", "unrelated",
    "nothing to do with", "has no bearing",
}
# A negator appearing just before a tight-coupling phrase (allowing up to ~2 words between,
# e.g. "no longer closely tracks") flips the phrase to an honest independence claim.
_NEGATOR_RE = re.compile(
    r"(?:\bno longer\b|\bno\b|\bnot\b|n['’]t\b|\bnever\b|\bbarely\b|\bhardly\b|"
    r"\bscarcely\b|\bdoes\s+not\b|\bfails?\s+to\b|\bstops?\b|\bstopped\b|\bceas\w*\b)"
    r"(?:\W+\w+){0,2}\W*$",
    re.IGNORECASE,
)

# Tautology / circularity heuristic. Pairs of word-stems that, when BOTH appear in the
# finding/dek/title, suggest the relationship may be true by construction (one variable
# mechanically contains or defines the other). These are CANDIDATES — the agent must
# justify or drop, since circularity can't be fully automated. Each tuple is
# (label, [stems that imply the producer/definer], [stems that imply the intensity/consumer]).
TAUTOLOGY_PAIRS = [
    ("producer-is-intensive",
     ["producer", "producing", "produce", "exporter", "exporting", "extracts", "extracting"],
     ["intensive", "intensity", "consumer", "consuming", "consumption", "reliant", "dependent"]),
    ("size-implies-total",
     ["populous", "population", "bigger", "larger", "biggest", "largest"],
     ["total", "most deaths", "more deaths", "highest number", "aggregate"]),
    ("rich-implies-rich",
     ["richest", "richer", "high-income", "wealthiest", "wealthy"],
     ["gdp per capita", "income per capita", "high income", "highest income"]),
    ("coastal-implies-ports",
     ["coastal", "coastline", "seaboard"],
     ["ports", "harbors", "harbours", "shipping"]),
]

# Collinearity thresholds + single-driver/defier phrase lists for Check 6
# (single-winner-on-collinear) now live in the CLAIM-INTEGRITY layer (core/claim_lint.py) —
# the prose-vs-statistic honesty check is genre-neutral. Re-exported here at the critique
# namespace so existing callers/tests that referenced VIF_SEVERE / SINGLE_DRIVER_PHRASES / etc.
# resolve unchanged; run_critique_checks delegates the check into claim_lint (passing this
# module's Finding + the model introspection helpers), so the findings raised are byte-for-byte
# the same.
VIF_SEVERE = claim_lint.VIF_SEVERE
VIF_MODERATE = claim_lint.VIF_MODERATE
SINGLE_DRIVER_PHRASES = claim_lint.SINGLE_DRIVER_PHRASES
DEFIER_PHRASES = claim_lint.DEFIER_PHRASES

# Wealth/income control tokens. A predictor whose name (or its dataset id) contains one of
# these is a wealth confounder being held constant — scoring.md's endorsed escape from the
# "both track wealth" ecological-fallacy trap. Matched as case-insensitive substrings.
_WEALTH_CONTROL_TOKENS = [
    "gdp-per-capita", "gdp_per_capita", "gdppc", "gdp", "income", "gni",
]

# Severity per check (the one place policy lives). "fatal" blocks under --strict only via
# warn-promotion EXCEPT we never hard-fail the editorial layer by default; "warn" is
# advisory unless --strict; "advisory" is pure coaching and is NEVER promoted to fatal.
SEVERITY = {
    "overclaim-weak-r": "warn",       # the headline tell — prominent, promotable
    "textbook-pattern": "warn",       # known-pattern from scoring.md — prominent, promotable
    "single-winner-on-collinear": "warn",  # directive-7 gate; advisory emitted explicitly per VIF band
    "single-source-no-mechanism": "warn",  # raw-correlation display: one root source + no mechanism
    "ci-straddles-zero": "warn",      # signed CI includes 0 — directional claim unlicensed (mirrors overclaim-weak-r)
    "ci-imprecise": "advisory",       # interval barely constrains the estimate — coaching only
    "robustness-sign-flips": "warn",  # dropping one point reverses the sign (mirrors ci-straddles-zero)
    "robustness-single-point": "advisory",  # one point materially moves the estimate (mirrors ci-imprecise)
    "model-overfit-risk": "advisory",     # too few obs per predictor — model may be overfit (coaching)
    "model-too-few-df": "warn",           # severe residual-df shortfall — fit barely identified (promotable)
    "sample-too-small": "advisory",       # inferential badge n below the generalization floor (coaching)
    "circularity-candidate": "advisory",
    "low-synthesis": "advisory",
    "evergreen-no-peg": "advisory",
    "available-confound": "advisory",     # a covariate already in the data dissolves the headline (coaching)
}

# ---------------------------------------------------------------------------
# Certified-CI fragility thresholds (Check 8). Each visual's stats.ci is ALREADY
# recompute-certified by the integrity gate (Check 1h) — TRUSTED here. We do NOT
# re-verify the arithmetic; we read it as an honesty signal.
#
# Relationships whose CI certifies a SIGNED scalar — one where the sign carries the
# directional claim, so an interval straddling zero (low < 0 < high) means the
# direction is not established. Keyed on the SAME badge->statistic dispatch the
# integrity gate uses (core/integrity._ci_statistic_for_badge):
#   correlation   -> pearson_r        (signed, [-1, 1])
#   period_return -> total_return     (signed: a gain (+) or a loss (-))
# Every OTHER certified CI scalar is a MAGNITUDE in [0, 1] (regression r2,
# decomposition adjusted_r, concentration gini, categorical eta², historical
# percentile_rank) where "crosses zero" is meaningless — the sign rule must never
# touch them. (For the journalist genre only `correlation` is reachable; period_return
# is listed so the rule is correct if the check is ever reused across genres.)
_SIGNED_CI_RELATIONSHIPS = {"correlation", "period_return"}

# Implausibly-wide rule: ONE principled measure for ANY badge — the CI half-width
# relative to |point|. A half-width as large as |point| itself means the interval spans
# from ~0 to ~2× the estimate: it barely constrains the value. We fire at half-width >=
# CI_IMPRECISE_RATIO·|point|. Rationale for 1.0: at that boundary the relative margin of
# error is 100% of the estimate — a textbook "too imprecise to headline" line; below it
# the estimate still says something. We GUARD with a floor on |point| so a legitimately
# PRECISE near-zero estimate (e.g. eta²≈0.01 with a tight interval) is never flagged just
# because dividing by a tiny point inflates the ratio — near-zero-with-a-tight-interval is
# an honest "no effect" finding, not an imprecise one.
CI_IMPRECISE_RATIO = 1.0
CI_POINT_FLOOR = 1e-9  # |point| at/below this is treated as exactly zero (ratio undefined → skip)

# ---------------------------------------------------------------------------
# Certified leave-one-out ROBUSTNESS fragility thresholds (Check 9). Each visual's
# stats.robustness is ALREADY recompute-certified by the integrity gate (catalog/derive
# leave_one_out_influence) — TRUSTED here. We do NOT re-run the leave-outs; we read the
# record as an honesty signal, exactly as Check 8 reads the certified CI.
#
# The MAGNITUDE-fragility rule mirrors ci-imprecise's posture: ONE principled, documented
# measure for ANY badge — how far the single most-influential leave-out moves the estimate
# (max_abs_shift) relative to |point|. A shift as large as |point| itself means dropping ONE
# observation/entity moves the estimate by ~100% of its value: the finding rests on that one
# point. We fire at max_abs_shift >= ROBUSTNESS_INFLUENCE_RATIO·|point|. Rationale for 1.0:
# at that boundary one observation accounts for a 100%-of-estimate swing — the natural
# "sensitive to a single point" line, deliberately matched to CI_IMPRECISE_RATIO so the two
# fragility lints share one defensible scale. We GUARD with a floor on |point| (reusing
# CI_POINT_FLOOR) so a legitimately stable near-zero estimate (e.g. eta²≈0 that barely moves)
# is never flagged just because dividing by a tiny point inflates the ratio.
ROBUSTNESS_INFLUENCE_RATIO = 1.0

# ---------------------------------------------------------------------------
# Sample-adequacy / degrees-of-freedom thresholds (Check 10). COMPLEMENT to the CI/robustness
# fragility lints: those judge an INTERVAL's precision or a single-point's leverage; this judges
# whether the SAMPLE is structurally rich enough to fit the model at all (overfit risk) and
# whether the badge has enough observations to generalize. We read certified fields only
# (model.predictors / model.n / stats.n — all integrity-certified) and never recompute.
#
# (a) DEGREES-OF-FREEDOM / OVERFIT (regression & multivariate model badges). A model fitting k
#     predictors on n observations has residual df = n - k - 1 (n rows, k slopes, 1 intercept).
#     Two well-worn conventions: a residual-df floor and an observations-per-predictor floor.
#     We use BOTH so a multi-predictor fit is judged on data-per-parameter, not just total n:
#       * MIN_OBS_PER_PREDICTOR = 10 — the classic "≥10 observations per predictor" rule of
#         thumb for a stable OLS coefficient (Harrell/Babyak). Below n >= 10·k the per-predictor
#         estimates are unstable → overfit risk. This is the ADVISORY tier ("may be overfit").
#       * MIN_RESIDUAL_DF = 5 — residual df below this leaves almost no signal to estimate
#         error; df this thin (n barely exceeds k+1) is a SEVERE shortfall, not mere thinness.
#         This is the WARN tier (promotable), mirroring how the fragility lints reserve WARN for
#         the qualitatively-worse failure (sign unestablished) over the ADVISORY (imprecise).
#     The integrity gate already guarantees n > k + 1 (it cannot recompute an underdetermined
#     fit), so residual df is always >= 1 here — we judge how FAR above that hard floor it sits.
MIN_OBS_PER_PREDICTOR = 10
MIN_RESIDUAL_DF = 5

# (b) MINIMUM-n FLOOR (inferential relationship badges only). A correlation/regression/within
#     badge is an INFERENCE about a population; below this many observations it cannot generalize
#     at all. Set CONSERVATIVELY to catch only genuinely tiny inferential samples — the shipped
#     examples include a legitimate n=14 cross-country correlation, so the floor sits well below
#     that. DESCRIPTIVE summaries of a fixed, fully-observed population (concentration over N
#     firms, a historical percentile over N periods, a period_return) are NOT samples meant to
#     generalize and are deliberately OUT OF SCOPE — those examples ship valid n=6 / n=9 badges.
MIN_GENERALIZE_N = 10
_GENERALIZE_RELATIONSHIPS = {"correlation", "regression", "within"}

# ---------------------------------------------------------------------------
# Adversarial-confound-screen threshold (Check 11). For a focal X–Y association whose outcome +
# focal predictor are UNAMBIGUOUSLY resolvable, we screen every OTHER numeric column in that
# badge's OWN shipped dataset as a candidate confound (catalog.derive.screen_confounds_from_rows,
# which reuses the certified decomposition core). We emit an ADVISORY when the single strongest
# available covariate accounts for MORE than this share of the focal association — i.e. controlling
# for it leaves the headline association SUBSTANTIALLY attenuated. The copy is descriptive
# anti-confirmation coaching: it names the covariate and that adjusting for it accounts for much of
# the association, NEVER that the covariate is the real cause.
#
# Rationale for 0.5: at this boundary a SINGLE already-present covariate accounts for at least HALF
# of the observed X–Y association — more than half of the headline is shared with that one variable.
# Set conservatively (a clear majority, not a mere nudge) so the nudge fires only on a genuinely
# strong, unconsidered dissolver and never false-alarms the shipped examples (whose headline
# associations survive their own data's covariates). Advisory-tier: pure coaching, never promotable.
CONFOUND_SHARE_THRESHOLD = 0.5

# Stats `relationship` kinds that make a story a RELATIONSHIP story — the scope where the
# synthesis-depth gate (single-source-no-mechanism) applies. A bundle exposing none of these
# (a plain trend/level display) is out of scope and is never tripped by that check.
_RELATIONSHIP_KINDS = {
    "correlation", "regression", "decomposition", "concentration",
    "categorical_decomposition", "period_return", "historical_percentile", "within",
}

# Relationship kinds that, on their own, constitute a MECHANISM beat — a structural cut going
# beyond a bare bivariate correlation: an association/variance decomposition, a between-group
# (eta²) decomposition, a concentration summary, or a within-entity fixed-effects fit. An
# ordinary `correlation`/`regression` is NOT a mechanism by itself; a `within` fit and a
# defiers/residuals or typology shape are also detected structurally (model.within / residual
# columns / cluster column) so a within model still counts even via its `relationship`.
_MECHANISM_KINDS = {"decomposition", "categorical_decomposition", "concentration", "within"}


class Finding:
    """A single critique result. Mirrors integrity.Finding so submit/critique reporting
    code can stay uniform. Fatality is decided at report time so --strict can promote
    warnings; advisories are never fatal."""

    __slots__ = ("check", "severity", "message", "where")

    def __init__(self, check, severity, message, where=""):
        self.check = check
        self.severity = severity
        self.message = message
        self.where = where

    def is_fatal(self, strict=False):
        if self.severity == "fatal":
            return True
        # Advisories are pure coaching — --strict never promotes them. Only warnings.
        return strict and self.severity == "warn"

    def __repr__(self):
        loc = f" @ {self.where}" if self.where else ""
        return f"[{self.severity}] {self.check}{loc}: {self.message}"


# ---------------------------------------------------------------------------
# Known-pattern list — kept in ONE place (read from scoring.md, fall back to a
# replica) so the critic and the rubric never drift. scoring.md's "Known-pattern
# penalty (force to 0)" block is the source of truth; we extract recognizable
# textbook-pattern signatures from it.
# ---------------------------------------------------------------------------

# Each entry: (label, [regex pattern strings]). A textbook-pattern fires when, within one
# scanned text, signals from a development driver AND a development outcome BOTH appear
# (the ecological-fallacy "both track wealth" shape), or an explicit named chestnut shows.
# The patterns below are derived from scoring.md's penalty list; _load_scoring_patterns()
# confirms scoring.md still names them so the list cannot silently drift out of sync.
_DEV_DRIVERS = [
    "meat", "sugar", "calorie", "calories", "cars?", "vehicles?", "electricity",
    "air[ -]?conditioning", "internet", "broadband", "smartphones?",
]
_DEV_OUTCOMES = [
    "life expectancy", "longevity", "lifespan", "live longer", "health", "literacy",
    "mortality", "infant", "child survival",
]
# Named chestnuts an informed reader recites on sight.
_NAMED_CHESTNUTS = [
    (r"\bricher countries?\b.{0,40}\bemit", "richer-emits-more"),
    (r"\bbigger countries?\b.{0,40}\b(more|total)\b.{0,20}\bdeaths?\b", "bigger-more-deaths"),
    (r"\bberkeley\b.{0,30}\badmission", "berkeley-admissions-simpsons"),
    (r"\bkidney[ -]?stone", "kidney-stone-simpsons"),
    (r"\bbatting average", "batting-average-simpsons"),
    (r"\bboth (track|rise with|reflect)\b.{0,20}\b(wealth|gdp|income|development)\b",
     "both-track-wealth"),
]


def _load_scoring_patterns():
    """Read scoring.md's known-pattern penalty block and confirm the textbook signatures
    we attack are still named there (drift guard). Returns the raw lowercased text of the
    penalty section, or "" if scoring.md is unreadable. We do not PARSE rules out of prose
    — scoring.md is human-readable — but we anchor on it so a future edit that renames the
    traps surfaces here (the replica below is intentionally kept aligned with it)."""
    try:
        with open(_SCORING_MD, "r", encoding="utf-8") as f:
            text = f.read().lower()
    except Exception:
        return ""
    # Slice from the known-pattern penalty heading to the next section, if present.
    start = text.find("known-pattern penalty")
    if start == -1:
        return text
    end = text.find("\n### ", start)
    return text[start:end] if end != -1 else text[start:]


_SCORING_PENALTY_TEXT = _load_scoring_patterns()


# ---------------------------------------------------------------------------
# Text helpers.
# ---------------------------------------------------------------------------

def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


def _word_re(phrase):
    """Word-boundary, case-insensitive pattern for a phrase (which may contain spaces)."""
    return re.compile(r"\b" + re.escape(phrase).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE)


_STRONG_PATTERNS = [(p, _word_re(p)) for p in STRONG_RELATIONSHIP_PHRASES]


def _finding_has_defier_language(bundle):
    """True if the top-level finding/dek/title uses residuals/defier language. Delegates to
    the claim-integrity layer's shared implementation. Used by BOTH the evergreen-no-peg
    structural exemption (below) and the single-winner-on-collinear check (in claim_lint)."""
    return claim_lint.finding_has_defier_language(bundle)

# r-from-prose: matches "r = -0.93", "pearson r = 0.87", "r=0.17", "r of 0.5".
_R_IN_TEXT = re.compile(
    r"\b(?:pearson\s+)?r\b\s*(?:=|of|:|is)?\s*([+-]?(?:0?\.\d+|1(?:\.0+)?))",
    re.IGNORECASE,
)


def _r_values_in_text(text):
    """Every Pearson r magnitude mentioned in prose (e.g. a caption that says 'r = 0.87').
    Returns a list of floats; empty if none. Lets the overclaim check treat strong language
    as HONEST when a strong r is stated in the same text even if no stats dict carries it."""
    if not isinstance(text, str):
        return []
    out = []
    for m in _R_IN_TEXT.finditer(text):
        try:
            out.append(float(m.group(1)))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------------------
# Collecting the bundle's claim-bearing text + the r evidence backing it.
# ---------------------------------------------------------------------------

def _bundle_pearson_rs(bundle):
    """All structured pearson_r values across the bundle's visual stats badges."""
    out = []
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for v in visuals:
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if isinstance(stats, dict):
            r = stats.get("pearson_r")
            if isinstance(r, (int, float)) and not isinstance(r, bool):
                out.append(float(r))
    return out


def _max_abs_r(rs):
    return max((abs(r) for r in rs), default=None)


# ---------------------------------------------------------------------------
# Reading multivariate `model` badges and structure-first dataset shapes.
# ---------------------------------------------------------------------------

_RESIDUAL_COLS = ("predicted", "residual", "residual_z")


def _visuals(bundle):
    v = bundle.get("visuals")
    return v if isinstance(v, list) else []


def _datasets(bundle):
    d = bundle.get("datasets")
    return d if isinstance(d, list) else []


def _bundle_models(bundle):
    """Every certified regression `model` badge in the bundle. Yields (visual, model)
    pairs where model is the stats.model dict (relationship 'regression' carries one)."""
    for v in _visuals(bundle):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        model = stats.get("model")
        if isinstance(model, dict) and isinstance(model.get("predictors"), list):
            yield v, model


def _bundle_relationships(bundle):
    """Every structured `relationship` kind declared across the bundle's visual stats badges.
    A bundle that declares at least one is a RELATIONSHIP story (scope for the synthesis gate);
    a within-fit regression also surfaces 'within' so it registers as a mechanism."""
    kinds = set()
    for v in _visuals(bundle):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        rel = stats.get("relationship")
        if isinstance(rel, str):
            kinds.add(rel)
        model = stats.get("model")
        if isinstance(model, dict) and model.get("within") is True:
            kinds.add("within")
    return kinds


def _dataset_by_id(bundle, dataset_id):
    for ds in _datasets(bundle):
        if isinstance(ds, dict) and ds.get("id") == dataset_id:
            return ds
    return None


def _root_datasets(bundle, dataset_id, _seen=None):
    """Resolve a dataset to the root (non-derived) datasets feeding it, walking `derived_from`
    lineage. A dataset with no derived_from is its own root. Cycles/dangling ids are tolerated
    (a missing parent id resolves to itself). Returns a set of root dataset ids."""
    if _seen is None:
        _seen = set()
    if dataset_id in _seen:
        return set()
    _seen.add(dataset_id)
    ds = _dataset_by_id(bundle, dataset_id)
    parents = ds.get("derived_from") if isinstance(ds, dict) else None
    if not isinstance(parents, list) or not parents:
        return {dataset_id}  # a leaf in the lineage (or unknown id) is a root
    roots = set()
    for p in parents:
        if isinstance(p, str):
            roots |= _root_datasets(bundle, p, _seen)
    return roots or {dataset_id}


def _source_identity(bundle, dataset_id):
    """Identity of a dataset's original source for distinct-source counting: its
    (publisher, source_url), falling back to the dataset id when neither is declared. Two
    datasets with the SAME publisher AND url are the same original source (e.g. two slices of
    one OWID export). A DERIVED dataset that folds a second source in carries that source's
    own publisher/url, so its identity counts independently of its roots'."""
    ds = _dataset_by_id(bundle, dataset_id)
    if not isinstance(ds, dict):
        return (dataset_id,)
    pub = ds.get("publisher") if isinstance(ds.get("publisher"), str) else ""
    url = ds.get("source_url") if isinstance(ds.get("source_url"), str) else ""
    pub, url = pub.strip().lower(), url.strip().lower()
    return (pub, url) if (pub or url) else (dataset_id,)


def _throughline_dataset_ids(bundle):
    """Datasets that carry the throughline: every dataset a visual binds (dataset_id) plus the
    source_dataset_id any stats badge recomputes from. Falls back to all datasets when no visual
    binding is declared, so the source count is never spuriously narrow."""
    ids = set()
    for v in _visuals(bundle):
        if not isinstance(v, dict):
            continue
        if isinstance(v.get("dataset_id"), str):
            ids.add(v["dataset_id"])
        stats = v.get("stats")
        if isinstance(stats, dict) and isinstance(stats.get("source_dataset_id"), str):
            ids.add(stats["source_dataset_id"])
    if not ids:
        ids = {ds["id"] for ds in _datasets(bundle) if isinstance(ds, dict) and isinstance(ds.get("id"), str)}
    return ids


def _distinct_root_sources(bundle):
    """The set of DISTINCT original sources feeding the throughline. We trace each throughline
    dataset's `derived_from` lineage to its roots AND keep the throughline datasets themselves
    — a derived join folds a second source into its OWN publisher/url, so counting the derived
    node alongside its roots credits the join even when the joined-in data isn't a separate
    root dataset (the canonical 'GDP joined onto mortality' shape)."""
    nodes = set()
    for did in _throughline_dataset_ids(bundle):
        nodes.add(did)
        nodes |= _root_datasets(bundle, did)
    return {_source_identity(bundle, n) for n in nodes}


def _has_mechanism_beat(bundle):
    """True if the bundle ships at least one MECHANISM beat — a structural cut beyond a bare
    bivariate correlation. Any of: a decomposition / categorical-decomposition / concentration /
    within relationship badge, a within-fit regression model, a defiers/residuals dataset, or a
    typology (cluster) dataset."""
    if _bundle_relationships(bundle) & _MECHANISM_KINDS:
        return True
    if any(m.get("within") is True for _, m in _bundle_models(bundle)):
        return True
    return _bundle_has_residual_dataset(bundle) or _bundle_has_typology(bundle)


def _lead_predictor(model):
    """The predictor with the largest |beta_std| in a model badge, or None. Predictors
    without a numeric beta_std are skipped (cannot be the headlined lead)."""
    best = None
    best_mag = -1.0
    for p in model.get("predictors", []):
        if not isinstance(p, dict):
            continue
        b = p.get("beta_std")
        if not isinstance(b, (int, float)) or isinstance(b, bool):
            continue
        mag = abs(float(b))
        if mag > best_mag:
            best_mag = mag
            best = p
    return best


def _dataset_columns(bundle, dataset_id):
    """Declared column names of a dataset by id (lowercased), or empty set."""
    for ds in _datasets(bundle):
        if isinstance(ds, dict) and ds.get("id") == dataset_id:
            cols = ds.get("columns") if isinstance(ds.get("columns"), list) else []
            return {c.get("name", "").lower() for c in cols if isinstance(c, dict)}
    return set()


def _is_residual_dataset(bundle, dataset_id):
    """True if the named dataset declares all three residual columns (predicted/residual/
    residual_z) — the signature add_residual_plot ships for a defiers story."""
    cols = _dataset_columns(bundle, dataset_id)
    return all(c in cols for c in _RESIDUAL_COLS)


def _bundle_has_residual_dataset(bundle):
    return any(
        all(
            c in {col.get("name", "").lower() for col in
                  (ds.get("columns") if isinstance(ds.get("columns"), list) else [])
                  if isinstance(col, dict)}
            for c in _RESIDUAL_COLS
        )
        for ds in _datasets(bundle) if isinstance(ds, dict)
    )


def _bundle_has_typology(bundle):
    """True if any DERIVED dataset declares a `cluster` label column — the signature
    add_typology ships for a structure-first typology story ('the population falls into N
    profiles'). Mirrors _bundle_has_residual_dataset but keys on the cluster label that
    distinguishes a typology from an ordinary join."""
    for ds in _datasets(bundle):
        if not isinstance(ds, dict) or not ds.get("derived_from"):
            continue
        cols = {col.get("name", "").lower() for col in
                (ds.get("columns") if isinstance(ds.get("columns"), list) else [])
                if isinstance(col, dict)}
        if "cluster" in cols:
            return True
    return False


def _matches_any(text, patterns):
    """First phrase whose word-boundary pattern matches `text`, or None."""
    if not isinstance(text, str):
        return None
    for phrase, pat in patterns:
        if pat.search(text):
            return phrase
    return None


def _bundle_evidence_rs(bundle):
    """Every Pearson r the bundle exposes as evidence: structured stats badges AND any r
    stated in prose (captions, dek, finding). Top-level claims summarize the WHOLE story,
    so they are honest if a strong r appears anywhere in it — even in a caption rather than
    a stats dict (the comparison/map examples state r in the caption text)."""
    rs = list(_bundle_pearson_rs(bundle))
    for field in ("dek", "finding", "title"):
        rs.extend(_r_values_in_text(bundle.get(field)))
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for v in visuals:
        if isinstance(v, dict):
            rs.extend(_r_values_in_text(v.get("caption")))
    return rs


# ---------------------------------------------------------------------------
# Check 1: Overclaim vs. evidence (attacks NOVELTY / honesty).
#
# Strong magnitude/reversal/no-link language in claim text paired with a weak or absent
# pearson_r is the "weak r dressed as a strong claim" tell — the r=0.17-called-'vanished'
# failure. We treat the r that BACKS a given text as the strongest of: the r stated in
# that text's prose, OR (for top-level finding/dek/title) the strongest structured r in
# the bundle (those claims summarize the whole story's evidence). A caption is judged
# against the r in ITS OWN text or its own visual's stats badge.
# ---------------------------------------------------------------------------

def _check_overclaim(bundle, findings):
    bundle_max_abs = _max_abs_r(_bundle_evidence_rs(bundle))

    # Top-level claim fields summarize the whole finding -> judged against the whole
    # bundle's strongest evidence (structured r anywhere, or an r stated in the field).
    for field in ("finding", "dek", "title"):
        text = bundle.get(field)
        if not _nonempty_str(text):
            continue
        prose_rs = _r_values_in_text(text)
        backing = _max_abs_r(prose_rs + ([bundle_max_abs] if bundle_max_abs is not None else []))
        _flag_overclaim_if_weak(text, backing, field, findings)

    # Per-caption: judged against r stated in the caption OR that visual's own stats badge.
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, v in enumerate(visuals):
        if not isinstance(v, dict):
            continue
        cap = v.get("caption")
        if not _nonempty_str(cap):
            continue
        prose_rs = _r_values_in_text(cap)
        own_r = None
        stats = v.get("stats")
        if isinstance(stats, dict) and isinstance(stats.get("pearson_r"), (int, float)) \
                and not isinstance(stats.get("pearson_r"), bool):
            own_r = abs(float(stats["pearson_r"]))
        backing = _max_abs_r(prose_rs + ([own_r] if own_r is not None else []))
        _flag_overclaim_if_weak(cap, backing, f"visuals[{i}].caption", findings)


def _is_negated(text, start):
    """True if a negator immediately precedes position `start` (within ~2 words), turning a
    tight-coupling phrase into an honest independence statement ("no longer tracks",
    "barely tracks", "doesn't track")."""
    window = text[max(0, start - 40):start]
    return bool(_NEGATOR_RE.search(window))


def _flag_overclaim_if_weak(text, backing_abs_r, where, findings):
    """If `text` asserts a strong/reversal relationship but the r backing it is weak
    (|r| < WEAK_R_THRESHOLD) or entirely absent, flag it. A no-relationship assertion
    ("no link", "unrelated") and a NEGATED tight-coupling phrase ("no longer tracks") both
    assert independence — honest precisely when r is weak — so neither is an overclaim."""
    asserts_strong = []
    for phrase, pat in _STRONG_PATTERNS:
        p = phrase.lower()
        if p in _NO_REL:
            continue  # asserting independence is honest precisely when r is weak
        claim_here = False
        for m in pat.finditer(text):
            if p in _TIGHT_COUPLING and _is_negated(text, m.start()):
                continue  # "no longer tracks" / "barely tracks" — honest no-relationship
            claim_here = True
            break
        if claim_here:
            asserts_strong.append(phrase)
    if not asserts_strong:
        return

    if backing_abs_r is not None and backing_abs_r >= WEAK_R_THRESHOLD:
        return  # strong language backed by a strong r — honest, no finding.

    shown = ", ".join(repr(h) for h in sorted(set(asserts_strong)))
    if backing_abs_r is None:
        evidence = "no pearson_r backs this claim (none in the text or a stats badge)"
        guide = (
            "Either ship the correlation that justifies the strong language (a stats badge "
            "with source_dataset_id + value_columns the integrity gate can recompute), or "
            "soften the wording to what the data supports."
        )
    else:
        evidence = f"the strongest r backing it is only |r|={backing_abs_r:.2f} (< {WEAK_R_THRESHOLD})"
        guide = (
            f"An r of ~{backing_abs_r:.2f} is statistically near-zero — rephrase the claim to "
            f"MATCH it: state there is essentially NO relationship; do NOT imply a strong link "
            f"or that one 'vanished'/'collapsed'/'reversed' (you cannot lose a link that was "
            f"never established). A weak r dressed as a strong claim is the failure this check "
            f"exists to catch."
        )
    findings.append(Finding(
        "overclaim-weak-r", SEVERITY["overclaim-weak-r"],
        f"strong/relational language ({shown}) but {evidence}. {guide}",
        where,
    ))


# ---------------------------------------------------------------------------
# Check 2: Textbook / known-pattern (attacks NOVELTY — scoring.md gate).
# ---------------------------------------------------------------------------

def _claim_text(bundle):
    """Concatenated top-level claim text (title + dek + finding + expectation), lowercased,
    for pattern scanning. Captions are scanned separately where location matters."""
    parts = []
    for field in ("title", "dek", "finding", "expectation"):
        v = bundle.get(field)
        if isinstance(v, str):
            parts.append(v)
    return " \n ".join(parts).lower()


def _predictor_name_is_wealth(name):
    if not isinstance(name, str):
        return False
    n = name.lower()
    return any(tok in n for tok in _WEALTH_CONTROL_TOKENS)


def _controls_for_wealth(bundle):
    """True if the bundle holds a wealth/income confounder constant — scoring.md's endorsed
    escape from the 'both track wealth' trap ("partial out GDP per capita … that residual IS
    the novel finding"). We count it as controlled when any regression model's predictors
    include a wealth/income term (by predictor `name`), OR the bundle ships a residuals
    dataset whose backing model includes such a control. Substring match (case-insensitive)
    on gdp / gdp-per-capita / gdppc / income / gni so both `gdp_per_capita` and `gni` count."""
    for v, model in _bundle_models(bundle):
        preds = model.get("predictors", [])
        if any(_predictor_name_is_wealth(p.get("name")) for p in preds if isinstance(p, dict)):
            return True
    return False


def _check_textbook_pattern(bundle, findings):
    text = _claim_text(bundle)
    if not text.strip():
        return

    # scoring.md endorses partialling out GDP per capita as the way OUT of the
    # ecological-fallacy trap — "that residual IS the novel finding". So a defiers/regression
    # story that explicitly holds wealth constant must NOT be flagged as the chestnut. We
    # suppress ONLY the both-track-wealth (ecological-fallacy) branch; named chestnuts below
    # still fire (a known Simpson's-paradox chestnut is a chestnut regardless of controls).
    controls_wealth = _controls_for_wealth(bundle)

    drivers = [d for d in _DEV_DRIVERS if re.search(r"\b" + d + r"\b", text)]
    outcomes = [o for o in _DEV_OUTCOMES if re.search(r"\b" + re.escape(o) + r"\b", text)]
    if drivers and outcomes and not controls_wealth:
        findings.append(Finding(
            "textbook-pattern", SEVERITY["textbook-pattern"],
            f"this reads as an ecological-fallacy 'both track wealth' chestnut: it pairs a "
            f"development driver ({drivers[0]!r}) with a development outcome ({outcomes[0]!r}). "
            f"Per agents/journalist/scoring.md this scores Novelty 0 and is gate-DISQUALIFIED no matter how "
            f"high r is (the archetype is meat×life-expectancy). An informed reader already "
            f"recites it. Either partial out GDP per capita and report whether the link SURVIVES "
            f"(that residual IS the novel finding), or pick a pair where the informed prior is "
            f"genuinely wrong.",
            "(root)",
        ))

    for pat, label in _NAMED_CHESTNUTS:
        if re.search(pat, text):
            findings.append(Finding(
                "textbook-pattern", SEVERITY["textbook-pattern"],
                f"matches the known textbook pattern {label!r} from agents/journalist/scoring.md's "
                f"known-pattern penalty list — Novelty 0, gate-disqualified. An informed reader "
                f"recites this on sight; a high r does not rescue it. Reframe to a question whose "
                f"answer an informed reader would get wrong, or drop the topic.",
                "(root)",
            ))


# ---------------------------------------------------------------------------
# Check 3: Circularity / tautology heuristic (attacks NON-CIRCULARITY — gate).
# ---------------------------------------------------------------------------

def _check_circularity(bundle, findings):
    text = _claim_text(bundle)
    if not text.strip():
        return
    for label, definers, intensities in TAUTOLOGY_PAIRS:
        def_hit = next((d for d in definers if d in text), None)
        int_hit = next((s for s in intensities if s in text), None)
        if def_hit and int_hit:
            findings.append(Finding(
                "circularity-candidate", SEVERITY["circularity-candidate"],
                f"possible true-by-construction finding ({label}): the claim relates "
                f"{def_hit!r} and {int_hit!r}, which may be definitionally linked (e.g. 'the "
                f"most oil-intensive economies are oil producers' is near-tautological — "
                f"producers consuming their own cheap output). Per agents/journalist/scoring.md a finding "
                f"you can derive from the variables' DEFINITIONS without data scores "
                f"Non-circularity 0 and is gate-disqualified. Justify why this relationship "
                f"could plausibly have come out otherwise, or drop it.",
                "(root)",
            ))


# ---------------------------------------------------------------------------
# Check 4: Synthesis depth / single-series (attacks SYNTHESIS DEPTH).
# ---------------------------------------------------------------------------

def _has_derived(bundle):
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    return any(isinstance(ds, dict) and ds.get("derived_from") for ds in datasets)


def _has_documented_synthesis(bundle):
    """True if the bundle did real in-bundle synthesis: a derived_from (inner-join) dataset,
    OR a non-derived dataset carrying a non-empty methodology_note — a fresh join shipped as a
    single table via core/bundle_builder.add_fresh_dataset. Mirrors submit.advisory_notes'
    `has_documented_synthesis` clause so the low-synthesis advisory and the submit derived_from
    nudge agree on what counts as synthesis (and neither cries wolf on a legit fresh join)."""
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    return _has_derived(bundle) or any(
        isinstance(ds, dict) and isinstance(ds.get("methodology_note"), str)
        and ds.get("methodology_note").strip()
        for ds in datasets
    )


def _check_low_synthesis(bundle, findings):
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    n_datasets = len([d for d in datasets if isinstance(d, dict)])
    has_synthesis = _has_documented_synthesis(bundle)
    has_stats = bool(_bundle_pearson_rs(bundle))

    # The low-synthesis tell: one famous series shown as-is. A single dataset, no documented
    # synthesis (no derived join or methodology_note), no correlation -> scoring.md Synthesis
    # 0/1 ("a single famous series displayed").
    if n_datasets <= 1 and not has_synthesis:
        findings.append(Finding(
            "low-synthesis", SEVERITY["low-synthesis"],
            f"single-series story ({n_datasets} dataset, no derived join, "
            f"{'no' if not has_stats else 'a'} correlation): per agents/journalist/scoring.md a single "
            f"already-famous series displayed as-is scores Synthesis-depth 0-1. The high-value "
            f"shapes JOIN a second independently-sourced metric on a shared key (derived_from) "
            f"or partial out a confounder. Add a cross-source/normalized beat, or expect a "
            f"low-synthesis pick.",
            "(root)",
        ))
    elif not has_synthesis:
        findings.append(Finding(
            "low-synthesis", SEVERITY["low-synthesis"],
            f"{n_datasets} datasets but none is derived (no derived_from inner-join). The "
            f"synthesis that lifts a story above 'famous series displayed' is the cross-source "
            f"JOIN or a confounder-controlled cut. Relate two metrics on a shared key and ship "
            f"the derived dataset, or confirm the depth lives elsewhere.",
            "(root)",
        ))


# ---------------------------------------------------------------------------
# Check 5: Evergreen-without-peg (attacks TIMELINESS).
#
# We cannot see the Stage-1 news harvest from the bundle, so we use `articles` as the
# proxy for a timeliness peg (the prompt routes a harvested headline into an article).
# No articles + no derived synthesis = an evergreen story with neither a peg nor depth,
# which scoring.md's evergreen floor says is not worth a run.
#
# EXEMPT — the rebalanced evergreen floor (scoring.md axis 2 + Evergreen floor) makes
# timeliness a weighted BONUS, not a gate: a structure-first finding that clears the floor on
# DEPTH needs no peg, and bolting on a fake one is forbidden. So when the bundle ships a
# strong structural core — a defiers/residuals story (residual dataset + defier language) OR a
# typology (a derived `cluster` dataset) — the structural depth IS the evergreen-floor
# justification; we return early without the advisory. The advisory still fires for the
# genuinely thin no-peg case (a single famous series with no structural synthesis).
# ---------------------------------------------------------------------------

def _check_evergreen_no_peg(bundle, findings):
    articles = bundle.get("articles") if isinstance(bundle.get("articles"), list) else []
    real_articles = [a for a in articles if isinstance(a, dict) and _nonempty_str(a.get("url"))]
    if real_articles:
        return  # has at least one article peg — timeliness evidence present.
    # No peg — but a strong structure-first core clears the (depth-not-news) evergreen floor on
    # its own, so it is exempt: a defiers/residuals story or a typology needs no headline.
    if _bundle_has_typology(bundle):
        return
    if _finding_has_defier_language(bundle) and _bundle_has_residual_dataset(bundle):
        return
    # No peg and no structural depth. scoring.md's evergreen floor requires high Novelty +
    # Synthesis to justify a no-peg run; flag so the agent confirms the depth is really there.
    findings.append(Finding(
        "evergreen-no-peg", SEVERITY["evergreen-no-peg"],
        "no `articles` entry, so the bundle carries no visible timeliness peg (Timeliness "
        "likely 0). Per agents/journalist/scoring.md's evergreen floor, a no-peg story is only worth a run "
        "when it is strongly novel AND deep (composite >= 9, Novelty >= 2, Synthesis >= 2). "
        "Add the real harvested headline that makes this live now, or confirm it clears the "
        "evergreen floor on its own.",
        "(root)",
    ))


# ---------------------------------------------------------------------------
# Check 6: single-source-no-mechanism (attacks SYNTHESIS DEPTH — the enforced floor under
# the low-synthesis advisory).
#
# low-synthesis (Check 4) is an ADVISORY that catches the thinnest shape (one famous series).
# This is its WARN-tier teeth for RELATIONSHIP stories: a story that shows a relationship must
# (a) draw on more than ONE original root source, and (b) carry at least one MECHANISM beat
# (decomposition / within-entity / categorical eta² / defiers-residual), not just a bare
# bivariate correlation. A single-source raw-correlation display fails both and is the exact
# shape this check exists to stop quietly passing. WARN, not fatal: promotable via --strict,
# advisory in submit — matching the editorial-lint convention (the integrity gate hard-blocks
# fabrication; editorial depth nudges must not wall off a legitimate story).
#
# SCOPE-GUARD: fires ONLY when the bundle declares a relationship stats badge (it is a
# relationship story). A trend/level/map display with no relationship badge is out of scope and
# untouched — same discipline the decomposition-only lints use.
# ---------------------------------------------------------------------------

def _check_single_source_no_mechanism(bundle, findings):
    if not (_bundle_relationships(bundle) & _RELATIONSHIP_KINDS):
        return  # not a relationship story — out of scope.

    n_sources = len(_distinct_root_sources(bundle))
    single_source = n_sources <= 1
    no_mechanism = not _has_mechanism_beat(bundle)
    if not (single_source or no_mechanism):
        return  # multi-source AND a mechanism beat — real synthesis, clean.

    # A genuine cross-source join (multiple distinct roots) IS the synthesis that lifts a story
    # above a raw display: we only fault a missing mechanism when the throughline is ALSO
    # single-source. So fire only when single-source (with or without a mechanism). This keeps
    # legitimate multi-source correlation stories clean while stopping the lone-source scatter.
    if not single_source:
        return

    if no_mechanism:
        detail = (
            f"its whole throughline traces to ONE root source and it carries no mechanism beat "
            f"(no decomposition / within-entity / categorical eta² / defiers-residual cut) — a "
            f"raw bivariate correlation off a single source."
        )
    else:
        detail = (
            f"its whole throughline traces to ONE root source — there is no second, "
            f"independently-sourced metric joined in."
        )
    findings.append(Finding(
        "single-source-no-mechanism", SEVERITY["single-source-no-mechanism"],
        f"thin synthesis: {detail} Per agents/journalist/scoring.md, a high-value relationship "
        f"story JOINS a second independently-sourced metric on a shared key (derived_from) AND "
        f"earns a mechanism beat — partial out a confounder (decomposition), absorb entity "
        f"differences (within), split between-group variance (categorical eta²), or surface the "
        f"defiers (residuals). Add the second source and/or the mechanism cut, or expect a "
        f"low-synthesis pick.",
        "(root)",
    ))


# ---------------------------------------------------------------------------
# Check 7: single-winner-on-collinear (attacks SYNTHESIS / honesty — directive 7).
#
# This is a CLAIM-INTEGRITY check — it polices whether the prose crowns one predictor as
# "the cause" when the certified model's collinearity (VIF) says a single beta is not
# separately interpretable. That honesty rule is genre-neutral, so the constants + check
# logic (VIF bands, single-driver/defier phrase lists, the residuals/defier exemption) now
# live in core/claim_lint.py. run_critique_checks delegates into it below, passing this
# module's Finding plus the model/dataset introspection helpers (_bundle_models,
# _lead_predictor, _is_residual_dataset) that are shared with other critique checks and stay
# here — so the findings raised are byte-for-byte unchanged.
# ---------------------------------------------------------------------------

def _check_single_winner_on_collinear(bundle, findings):
    """Delegates to claim_lint.check_single_winner_on_collinear, supplying this module's
    Finding and the model-introspection helpers it needs."""
    claim_lint.check_single_winner_on_collinear(
        bundle, findings, Finding,
        _bundle_models, _lead_predictor, _is_residual_dataset)


# ---------------------------------------------------------------------------
# Check 8: statistically-fragile finding (reads the certified stats.ci as an honesty
# signal — attacks NOVELTY / honesty, the same axis as overclaim-weak-r).
#
# The integrity gate already recompute-certified each stats.ci (Check 1h), so by the time
# we run the interval is TRUSTED reproducible. We do NOT re-verify its arithmetic and do NOT
# mutate the bundle — we only JUDGE what a trusted interval implies about the claim:
#
#   * ci-straddles-zero (WARN, mirrors overclaim-weak-r): for a SIGNED-scalar badge
#     (correlation pearson_r / period_return total_return) whose CI includes zero
#     (low < 0 < high), the sign — and thus the DIRECTION the prose asserts — is not
#     established at the shipped n. Same severity as the other unlicensed-direction lint.
#   * ci-imprecise (ADVISORY): for ANY badge, if the CI half-width is as large as |point|
#     itself (>= CI_IMPRECISE_RATIO·|point|, guarded by CI_POINT_FLOOR), the interval barely
#     constrains the estimate — the finding is imprecise at this n. Pure coaching.
#
# STRICT NO-OP when stats.ci is absent: many legitimate badges omit it (small-n / degenerate
# bootstrap), and an absent CI must never block — we simply skip the visual.
# ---------------------------------------------------------------------------

def _ci_bounds(ci):
    """(point, low, high) as floats from a stats.ci dict, or None if any is non-numeric.
    The integrity gate already certified these are present + numeric on a shipped CI; we
    re-read defensively so a hand-built/partial ci never raises here."""
    if not isinstance(ci, dict):
        return None
    out = []
    for key in ("point", "low", "high"):
        v = ci.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            return None
        out.append(float(v))
    return tuple(out)


def _check_ci_fragility(bundle, findings):
    for i, v in enumerate(_visuals(bundle)):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        ci = stats.get("ci")
        if not isinstance(ci, dict):
            continue  # STRICT no-op: absent CI never blocks.
        bounds = _ci_bounds(ci)
        if bounds is None:
            continue  # malformed ci — integrity owns its arithmetic; we don't pile on.
        point, low, high = bounds
        where = f"visuals[{i}].stats.ci"
        rel = stats.get("relationship")

        # --- sign-ambiguity (signed-scalar badges only) ---
        if rel in _SIGNED_CI_RELATIONSHIPS and low < 0.0 < high:
            findings.append(Finding(
                "ci-straddles-zero", SEVERITY["ci-straddles-zero"],
                f"the certified {ci.get('level', '')} confidence interval [{low:.3g}, {high:.3g}] "
                f"around the {rel} estimate ({point:.3g}) INCLUDES zero — so even the SIGN of the "
                f"effect is not established at n={stats.get('n', '?')}. A directional claim (the "
                f"relationship is positive/negative, the return is a gain/loss) is not licensed by "
                f"an interval that straddles zero. State the effect as direction-ambiguous, or drop "
                f"the directional framing.",
                where,
            ))

        # --- imprecision (any badge): half-width as large as the point estimate itself ---
        half_width = (high - low) / 2.0
        if abs(point) > CI_POINT_FLOOR and half_width >= CI_IMPRECISE_RATIO * abs(point):
            findings.append(Finding(
                "ci-imprecise", SEVERITY["ci-imprecise"],
                f"the certified interval [{low:.3g}, {high:.3g}] is very wide relative to the "
                f"estimate ({point:.3g}): its half-width ({half_width:.3g}) is at least "
                f"{CI_IMPRECISE_RATIO:g}× |point|, so the finding is imprecise at n="
                f"{stats.get('n', '?')} — the data barely pins the value down. Treat the magnitude "
                f"as a rough signal, not a sharp headline, or strengthen n.",
                where,
            ))


# ---------------------------------------------------------------------------
# Check 9: single-point-driven (fragile) finding (reads the certified stats.robustness
# leave-one-out record as an honesty signal — attacks NOVELTY / honesty, same axis as
# overclaim-weak-r and ci-fragility).
#
# The integrity gate already recompute-certified each stats.robustness via
# catalog/derive.leave_one_out_influence, so by the time we run the record is TRUSTED. We do
# NOT re-run the leave-outs and do NOT mutate the bundle — we only JUDGE what a trusted
# leave-one-out record implies about the claim:
#
#   * robustness-sign-flips (WARN, mirrors ci-straddles-zero): for a SIGNED finding
#     (sign_meaningful True — a negative value was actually in play) whose direction does NOT
#     survive dropping one observation/entity (sign_stable False), the most-influential point
#     is doing the work — removing it reverses the sign, so the directional claim rests on a
#     single observation. Gated on sign_meaningful so MAGNITUDE statistics (gini/eta²/r2, always
#     ≥0, sign_meaningful False) never trip it.
#   * robustness-single-point (ADVISORY): for ANY badge, if max_abs_shift is as large as |point|
#     itself (>= ROBUSTNESS_INFLUENCE_RATIO·|point|, guarded by CI_POINT_FLOOR), one observation
#     materially moves the estimate — the finding is sensitive to a single point. Pure coaching.
#
# STRICT NO-OP when stats.robustness is absent: it is legitimately omitted for small-n /
# degenerate fits, and an absent record must never block — we simply skip the visual.
# ---------------------------------------------------------------------------

def _check_robustness_fragility(bundle, findings):
    for i, v in enumerate(_visuals(bundle)):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        rob = stats.get("robustness")
        if not isinstance(rob, dict):
            continue  # STRICT no-op: absent robustness record never blocks.
        point = rob.get("point")
        if not isinstance(point, (int, float)) or isinstance(point, bool):
            continue  # malformed record — integrity owns its arithmetic; we don't pile on.
        point = float(point)
        where = f"visuals[{i}].stats.robustness"
        rel = stats.get("relationship")
        n = rob.get("n", stats.get("n", "?"))
        influential = rob.get("most_influential_index", "?")

        # --- sign-flip (signed findings only) ---
        # sign_stable is informative ONLY when sign_meaningful is True (a negative value was
        # reachable); for a ≥0 magnitude it is trivially True and must never trip the rule.
        if rob.get("sign_meaningful") is True and rob.get("sign_stable") is False:
            findings.append(Finding(
                "robustness-sign-flips", SEVERITY["robustness-sign-flips"],
                f"the certified leave-one-out check shows the SIGN of the {rel or 'estimate'} "
                f"({point:.3g}) does NOT survive dropping a single observation (sign_stable=False, "
                f"most influential unit {influential!r}, loo range "
                f"[{rob.get('loo_min', '?')}, {rob.get('loo_max', '?')}]) — removing that one "
                f"point reverses the direction. A directional claim that rests on a single "
                f"observation is not licensed. State the effect as direction-fragile, or drop the "
                f"directional framing.",
                where,
            ))

        # --- single-point influence (any badge): shift as large as the point estimate ---
        shift = rob.get("max_abs_shift")
        if isinstance(shift, (int, float)) and not isinstance(shift, bool):
            shift = float(shift)
            if abs(point) > CI_POINT_FLOOR and shift >= ROBUSTNESS_INFLUENCE_RATIO * abs(point):
                findings.append(Finding(
                    "robustness-single-point", SEVERITY["robustness-single-point"],
                    f"the certified leave-one-out check shows ONE observation materially moves the "
                    f"{rel or 'estimate'} ({point:.3g}): dropping the single most-influential unit "
                    f"({influential!r}) shifts it by {shift:.3g} — at least "
                    f"{ROBUSTNESS_INFLUENCE_RATIO:g}× |point| (n={n}). The finding is sensitive to a "
                    f"single point; treat the magnitude as a rough signal, not a sharp headline, or "
                    f"strengthen n.",
                    where,
                ))


# ---------------------------------------------------------------------------
# Check 10: sample-adequacy / degrees-of-freedom (reads certified model.predictors / model.n /
# stats.n — attacks NOVELTY / honesty, same axis as the CI/robustness fragility lints, but a
# DISTINCT signal: not interval precision (Check 8) or single-point leverage (Check 9) but
# whether the SAMPLE is structurally rich enough to support the model at all.
#
#   * model-overfit-risk (ADVISORY) / model-too-few-df (WARN): a regression/multivariate model
#     fitting k predictors on n observations. Residual df = n - k - 1. We fire the WARN when df
#     is severely thin (< MIN_RESIDUAL_DF — the fit is barely identified), else the ADVISORY when
#     there are too few observations per predictor (n < MIN_OBS_PER_PREDICTOR·k — coefficients
#     unstable / overfit). At most ONE of the two fires per model (the WARN supersedes).
#   * sample-too-small (ADVISORY): an INFERENTIAL relationship badge (correlation/regression/
#     within) whose n is below MIN_GENERALIZE_N cannot generalize. Descriptive population
#     summaries (concentration/percentile/period_return) are out of scope. This does NOT overlap
#     the df rule: the df rule is about data-per-parameter on a multi-predictor model; this is a
#     hard floor on total n for inference, and a bivariate correlation (no model badge) trips
#     ONLY this one.
#
# STRICT NO-OP when the needed fields are absent: a badge with no n, or a non-regression badge
# for the df rule, is simply skipped. We never recompute and never mutate the bundle.
# ---------------------------------------------------------------------------

def _check_sample_adequacy(bundle, findings):
    for i, v in enumerate(_visuals(bundle)):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        where = f"visuals[{i}].stats"
        rel = stats.get("relationship")

        # --- (a) degrees-of-freedom / overfit (regression model badges only) ---
        model = stats.get("model")
        if isinstance(model, dict) and isinstance(model.get("predictors"), list):
            preds = [p for p in model["predictors"] if isinstance(p, dict)]
            k = len(preds)
            n = model.get("n")
            # Need a usable predictor count AND a numeric n; absent either -> strict no-op.
            if k >= 1 and isinstance(n, int) and not isinstance(n, bool):
                resid_df = n - k - 1
                if resid_df < MIN_RESIDUAL_DF:
                    findings.append(Finding(
                        "model-too-few-df", SEVERITY["model-too-few-df"],
                        f"the regression fits k={k} predictor(s) on n={n} observations, leaving "
                        f"only {resid_df} residual degree(s) of freedom (n - k - 1) — below the "
                        f"floor of {MIN_RESIDUAL_DF}. The fit is barely identified: n hardly "
                        f"exceeds the parameter count, so the coefficients (and r2) are an "
                        f"artifact of fitting noise, not a trustworthy estimate. Drop predictors "
                        f"to the few the data can carry, or substantially grow n.",
                        where,
                    ))
                elif n < MIN_OBS_PER_PREDICTOR * k:
                    findings.append(Finding(
                        "model-overfit-risk", SEVERITY["model-overfit-risk"],
                        f"the regression fits k={k} predictor(s) on n={n} observations — fewer "
                        f"than {MIN_OBS_PER_PREDICTOR} observations per predictor "
                        f"({MIN_OBS_PER_PREDICTOR}·k = {MIN_OBS_PER_PREDICTOR * k}). With this "
                        f"little data per parameter the per-predictor estimates are unstable and "
                        f"the model may be overfit. Treat the individual coefficients as tentative, "
                        f"prune predictors, or grow n before headlining any one driver.",
                        where,
                    ))

        # --- (b) minimum-n floor (inferential relationship badges only) ---
        # Scope to INFERENTIAL kinds so descriptive population summaries (concentration over N
        # firms, a percentile/period_return over N periods) — legitimately small and not samples
        # meant to generalize — are never flagged. Read n off the badge.
        if rel in _GENERALIZE_RELATIONSHIPS:
            n = stats.get("n")
            if isinstance(n, int) and not isinstance(n, bool) and n < MIN_GENERALIZE_N:
                findings.append(Finding(
                    "sample-too-small", SEVERITY["sample-too-small"],
                    f"the {rel} badge generalizes from only n={n} observations — below the "
                    f"floor of {MIN_GENERALIZE_N} for inferring a population relationship. A "
                    f"sample this small cannot support a generalizing claim; the estimate may "
                    f"swing wildly with a few more points. Treat it as suggestive at best, or "
                    f"gather more observations before stating the relationship as a finding.",
                    where,
                ))


# ---------------------------------------------------------------------------
# Check 11: available-confound screen (the ANTI-CONFIRMATION mandate made structural —
# attacks NON-CIRCULARITY / honesty, distinct from every existing lint).
#
# For a focal X–Y association whose outcome + focal predictor are UNAMBIGUOUSLY resolvable from
# the badge, this screens every OTHER numeric column ALREADY PRESENT in that badge's own shipped
# dataset as a candidate confound (catalog.derive.screen_confounds_from_rows, reusing the
# certified decomposition core — no new math, no new data). If a SINGLE available covariate
# accounts for more than CONFOUND_SHARE_THRESHOLD of the focal association, we emit an ADVISORY
# naming it: controlling for that covariate substantially attenuates the headline association, so
# the author should CONSIDER it. STRICTLY DESCRIPTIVE — it says "this covariate statistically
# accounts for much of the association", NEVER "X is the real cause".
#
# DISTINCT from the existing confound/collinearity lints:
#   * core/claim_lint single-winner-on-collinear (VIF) judges whether ONE beta is separately
#     interpretable WITHIN an already-multivariate model — correlated predictors inside one fit.
#   * core/claim_lint mediation/categorical-causal lints police causal PROSE on a decomposition.
#   This check is the opposite direction: it takes a (deliberately bivariate-ish) headline and
#   tests whether a THIRD variable the author did NOT put in the model dissolves it — surfacing an
#   UNCONSIDERED covariate. It runs ONLY on a bivariate-ish focal (correlation, or a single-predictor
#   regression); a multivariate model is OUT OF SCOPE (the author already adjusted — VIF owns that).
#
# ELIGIBILITY (conservative — NO-OP unless unambiguous):
#   * correlation badge: relationship 'correlation' with exactly two value_columns -> the focal is
#     the encoding's x field, the outcome its y field (read off the visual's vega_lite encoding so
#     the direction matches what the chart headlines); both must be among the two value_columns.
#   * single-predictor regression badge: model.outcome + exactly one model predictor.
#   The badge's source dataset must resolve and ship rows. Candidates = the source dataset's OTHER
#   numeric columns, excluding the outcome, the focal, and any column already in the model.
# STRICT NO-OP otherwise: ambiguous fields, a multivariate model, no eligible candidates, an
# unresolvable dataset, too few rows, or the screen core unavailable. Never mutates the bundle.
# ---------------------------------------------------------------------------

def _xy_fields_from_encoding(vis):
    """The (x_field, y_field) a visual's vega_lite encoding plots, or (None, None). Used to
    orient a correlation badge's focal (x) vs outcome (y) the way the CHART headlines them."""
    if not isinstance(vis, dict):
        return None, None
    spec = vis.get("vega_lite")
    enc = spec.get("encoding") if isinstance(spec, dict) else None
    if not isinstance(enc, dict):
        return None, None
    def _field(channel):
        ch = enc.get(channel)
        return ch.get("field") if isinstance(ch, dict) and isinstance(ch.get("field"), str) else None
    return _field("x"), _field("y")


def _resolve_focal_association(vis, stats):
    """Resolve a bivariate-ish focal association from a visual + its stats badge, CONSERVATIVELY.
    Returns (outcome_field, focal_field, focal_transform, in_model_fields) when unambiguous, else
    None. `in_model_fields` are columns already in the model (excluded as candidates).

      * correlation: relationship 'correlation' + exactly two value_columns; the focal is the
        encoding's x field and the outcome its y field, both of which must be the two
        value_columns (in either order). Ambiguous orientation (missing/mismatched encoding) ->
        None.
      * single-predictor regression: model.outcome + exactly one predictor with a raw/log
        transform. A MULTIVARIATE model (>1 predictor) is out of scope (already adjusted).
    """
    rel = stats.get("relationship")

    # --- correlation: orient via the chart's x (focal) / y (outcome) encoding. ---
    if rel == "correlation" or isinstance(stats.get("pearson_r"), (int, float)) \
            and not isinstance(stats.get("pearson_r"), bool):
        cols = stats.get("value_columns")
        if not isinstance(cols, list) or len(cols) != 2:
            return None
        if not all(isinstance(c, str) for c in cols):
            return None
        xf, yf = _xy_fields_from_encoding(vis)
        if xf is None or yf is None or {xf, yf} != set(cols):
            return None  # encoding does not unambiguously orient the two value_columns.
        return yf, xf, "raw", {xf, yf}

    # --- single-predictor regression: outcome + exactly one predictor. ---
    model = stats.get("model")
    if isinstance(model, dict):
        outcome = model.get("outcome")
        preds = model.get("predictors")
        if not isinstance(outcome, str) or not isinstance(preds, list) or len(preds) != 1:
            return None  # multivariate (or malformed) -> out of scope.
        p = preds[0]
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) \
                or p.get("transform") not in ("raw", "log"):
            return None
        return outcome, p["name"], p["transform"], {outcome, p["name"]}

    return None


def _check_confound_screen(bundle, findings):
    if _screen_confounds_from_rows is None or _numeric_value_columns is None:
        return  # core unavailable -> strict no-op (an editorial nudge must never block).
    for i, v in enumerate(_visuals(bundle)):
        if not isinstance(v, dict):
            continue
        stats = v.get("stats")
        if not isinstance(stats, dict):
            continue
        resolved = _resolve_focal_association(v, stats)
        if resolved is None:
            continue  # not an unambiguous bivariate-ish focal -> skip.
        outcome_field, focal_field, focal_transform, in_model = resolved

        src_id = stats.get("source_dataset_id")
        ds = _dataset_by_id(bundle, src_id) if isinstance(src_id, str) and src_id else None
        if not isinstance(ds, dict) or not isinstance(ds.get("rows"), list):
            continue  # no resolvable source rows -> skip.

        # Candidate confounds: the source dataset's OTHER numeric columns, minus the outcome,
        # the focal, and anything already in the model. These are ALREADY in the shipped data —
        # no new fetch.
        numeric = _numeric_value_columns(ds)
        candidates = [c for c in numeric if c not in in_model]
        if not candidates:
            continue  # nothing unconsidered to screen.

        res = _screen_confounds_from_rows(ds["rows"], outcome_field, focal_field,
                                          candidates, focal_transform=focal_transform)
        if not isinstance(res, dict):
            continue  # degenerate / too few rows -> strict no-op.
        strongest = res.get("strongest")
        if not isinstance(strongest, dict):
            continue
        share = strongest.get("share_accounted")
        if not isinstance(share, (int, float)) or isinstance(share, bool):
            continue
        if share <= CONFOUND_SHARE_THRESHOLD:
            continue  # no available covariate substantially attenuates the headline.

        cov = strongest.get("field")
        total_r = res.get("total_r")
        adjusted_r = strongest.get("adjusted_r")
        findings.append(Finding(
            "available-confound", SEVERITY["available-confound"],
            f"an available covariate, {cov!r} — ALREADY a column in this badge's own dataset — "
            f"statistically accounts for {share * 100:.0f}% of the {focal_field}–{outcome_field} "
            f"association (its Pearson r attenuates from {total_r:.2f} to {adjusted_r:.2f} after "
            f"adjusting for {cov!r} alone). This is a DESCRIPTIVE attenuation, NOT evidence that "
            f"{cov!r} is the cause — but a covariate already in the data that dissolves this much "
            f"of the headline is an unconsidered confound a reader will raise. Consider adjusting "
            f"for {cov!r} (a decomposition beat) and reporting whether the {focal_field}–"
            f"{outcome_field} link SURVIVES, or explain why holding it constant is not warranted.",
            f"visuals[{i}].stats",
        ))


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def run_critique_checks(bundle):
    """Run all hostile-editor checks over a bundle. Returns list[Finding]. Severity is
    assigned per the SEVERITY table; callers decide blocking via Finding.is_fatal(strict).
    Safe to call on any structurally-valid bundle — a clean honest story yields nothing."""
    findings = []
    if not isinstance(bundle, dict):
        return findings
    _check_overclaim(bundle, findings)        # Novelty / honesty
    _check_textbook_pattern(bundle, findings) # Novelty (gate)
    _check_circularity(bundle, findings)      # Non-circularity (gate)
    _check_low_synthesis(bundle, findings)    # Synthesis depth (advisory)
    _check_single_source_no_mechanism(bundle, findings)  # Synthesis depth (warn-tier floor)
    _check_evergreen_no_peg(bundle, findings) # Timeliness
    _check_single_winner_on_collinear(bundle, findings)  # Synthesis / honesty (directive 7)
    _check_ci_fragility(bundle, findings)     # Novelty / honesty (certified-CI fragility)
    _check_robustness_fragility(bundle, findings)  # Novelty / honesty (certified leave-one-out fragility)
    _check_sample_adequacy(bundle, findings)  # Novelty / honesty (degrees-of-freedom / min-n adequacy)
    _check_confound_screen(bundle, findings)  # Non-circularity / honesty (available-confound screen)
    return findings


# ---------------------------------------------------------------------------
# CLI / reporting.
# ---------------------------------------------------------------------------

def _print_report(findings, strict):
    fatal = [f for f in findings if f.is_fatal(strict)]
    warn = [f for f in findings if f.severity == "warn" and not f.is_fatal(strict)]
    advisory = [f for f in findings if f.severity == "advisory"]

    print("RED-TEAM CRITIQUE (hostile editor)")
    print("  Attacks the agents/journalist/scoring.md axes: Novelty / Timeliness / Non-circularity / Synthesis.")
    if not findings:
        print("  Clean — the finding survived the red-team pass. No editorial findings.")
        return

    if fatal:
        print(f"\n  {len(fatal)} fatal finding(s) (--strict promoted warnings):\n")
        for f in fatal:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    x [{f.check}]{loc}: {f.message}")
    remaining_warn = warn if not strict else []
    if remaining_warn:
        label = "warning(s) (use --strict to promote to fatal)"
        print(f"\n  {len(remaining_warn)} {label}:\n")
        for f in remaining_warn:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ! [{f.check}]{loc}: {f.message}")
    if advisory:
        print(f"\n  {len(advisory)} advisory note(s) (coaching; never block):\n")
        for f in advisory:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ~ [{f.check}]{loc}: {f.message}")


def main():
    args = sys.argv[1:]
    strict = "--strict" in args
    as_json = "--json" in args
    args = [a for a in args if a not in ("--strict", "--json")]

    if not args:
        print(__doc__)
        sys.exit(1)

    bundle_path = args[0]
    try:
        with open(bundle_path, "r", encoding="utf-8") as f:
            bundle = json.load(f)
    except FileNotFoundError:
        print(f"ERROR: bundle file not found: {bundle_path}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: invalid JSON in {bundle_path}: {e}", file=sys.stderr)
        sys.exit(1)

    findings = run_critique_checks(bundle)

    if as_json:
        payload = {
            "bundle": bundle_path,
            "findings": [
                {"check": f.check, "severity": f.severity, "message": f.message,
                 "where": f.where, "fatal": f.is_fatal(strict)}
                for f in findings
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"Critiquing: {bundle_path}\n")
        _print_report(findings, strict)

    fatal = [f for f in findings if f.is_fatal(strict)]
    if fatal:
        if not as_json:
            print(f"\nCRITIQUE: {len(fatal)} fatal finding(s) — revise until the finding survives.")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
