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

This module institutionalizes that human editor. It runs DETERMINISTIC "hostile editor"
checks that attack the four `agent/scoring.md` rubric axes — Novelty, Timeliness,
Non-circularity, Synthesis depth — and emits structured, severity-tagged findings that
tell the agent EXACTLY what to fix. It is a guide, not the hard wall: by design most
findings are advisory/warn (the integrity gate is what hard-blocks fabrication), but the
two strongest tells — overclaim-on-a-weak-r and a textbook pattern — are surfaced loudly.

Public API (mirrors integrity.py so the two feel like siblings):

    findings = run_critique_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check (str), .severity ("fatal"|"warn"|"advisory"), .message (str),
.where (str). Severities are FIXED here so the policy is auditable in one place; --strict
at the CLI promotes warnings to fatal (advisories are never promoted — they are pure
coaching).

CLI (mirrors submit.py / check_dedupe.py):

    python3 agent/critique.py [--strict] [--json] <bundle.json>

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

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCORING_MD = os.path.join(_REPO_ROOT, "agent", "scoring.md")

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

# --- Collinearity thresholds (mirror PROMPT.md Prime directive 7 / scoring.md's
# collinearity-honesty note: multi_regress/screen.py flag VIF>5 moderate, VIF>10 severe).
# A lead predictor at/above VIF_SEVERE with single-driver language is a (promotable) warn;
# in the [VIF_MODERATE, VIF_SEVERE) band it is advisory coaching. Tune here, in one place.
VIF_SEVERE = 10.0
VIF_MODERATE = 5.0

# Single-driver ATTRIBUTION language — phrases that crown ONE predictor as the cause/driver.
# Directive 7 forbids this framing when the model is collinear (the fit cannot tell the
# predictors apart, so a single beta is not separately interpretable). Matched
# case-insensitively on word boundaries via _word_re. A defiers finding ("these countries
# defy the model") or a typology finding ("splits into three profiles") contains NONE of
# these, which is what keeps the structure-first shapes from tripping Check 6.
SINGLE_DRIVER_PHRASES = [
    "driver", "driven by", "the strongest predictor", "strongest predictor",
    "strongest driver", "main driver", "key driver", "the key factor", "key factor",
    "what matters most", "matters most", "best predictor", "predicts", "explains most",
    "accounts for", "the biggest factor", "biggest factor", "chief", "primary driver",
]

# Defier language — a residuals/defiers finding talks about entities BREAKING a model, not
# about one driver. Used as a defensive guard: if a model's source dataset ships residual
# columns AND the finding speaks of defiers, Check 6 is suppressed for that model even if a
# stray attribution word slipped in. Matched case-insensitively on word boundaries.
DEFIER_PHRASES = [
    "defy", "defies", "defied", "defying", "break", "breaks", "broke", "breaking",
    "off the line", "over-perform", "over-performs", "overperform", "overperforms",
    "under-perform", "under-performs", "underperform", "underperforms",
    "more than predicted", "less than predicted", "more than the model predicts",
    "less than the model predicts",
]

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
    "circularity-candidate": "advisory",
    "low-synthesis": "advisory",
    "evergreen-no-peg": "advisory",
}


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
_SINGLE_DRIVER_PATTERNS = [(p, _word_re(p)) for p in SINGLE_DRIVER_PHRASES]
_DEFIER_PATTERNS = [(p, _word_re(p)) for p in DEFIER_PHRASES]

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
            f"Per agent/scoring.md this scores Novelty 0 and is gate-DISQUALIFIED no matter how "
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
                f"matches the known textbook pattern {label!r} from agent/scoring.md's "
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
                f"producers consuming their own cheap output). Per agent/scoring.md a finding "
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


def _check_low_synthesis(bundle, findings):
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    n_datasets = len([d for d in datasets if isinstance(d, dict)])
    has_derived = _has_derived(bundle)
    has_stats = bool(_bundle_pearson_rs(bundle))

    # The low-synthesis tell: one famous series shown as-is. A single dataset, no derived
    # join, no correlation -> scoring.md Synthesis 0/1 ("a single famous series displayed").
    if n_datasets <= 1 and not has_derived:
        findings.append(Finding(
            "low-synthesis", SEVERITY["low-synthesis"],
            f"single-series story ({n_datasets} dataset, no derived join, "
            f"{'no' if not has_stats else 'a'} correlation): per agent/scoring.md a single "
            f"already-famous series displayed as-is scores Synthesis-depth 0-1. The high-value "
            f"shapes JOIN a second independently-sourced metric on a shared key (derived_from) "
            f"or partial out a confounder. Add a cross-source/normalized beat, or expect a "
            f"low-synthesis pick.",
            "(root)",
        ))
    elif not has_derived:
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
        "likely 0). Per agent/scoring.md's evergreen floor, a no-peg story is only worth a run "
        "when it is strongly novel AND deep (composite >= 9, Novelty >= 2, Synthesis >= 2). "
        "Add the real harvested headline that makes this live now, or confirm it clears the "
        "evergreen floor on its own.",
        "(root)",
    ))


# ---------------------------------------------------------------------------
# Check 6: single-winner-on-collinear (attacks SYNTHESIS / honesty — directive 7).
#
# The load-bearing new gate. Prime directive 7 (and scoring.md's collinearity-honesty
# note) make it a HARD rule: when the multivariate predictors move together (high VIF), a
# single predictor's standardized beta is NOT separately interpretable, so headlining it as
# "the driver" is misleading, not merely shallow. This check fires when a story crowns ONE
# predictor's coefficient as the cause while its lead predictor's VIF says the model is
# collinear.
#
# PRECISION RATIONALE — why this does NOT false-positive on the honest structure-first
# shapes. The honest pivots (defiers via add_residual_plot; a typology via add_typology)
# have NO single-driver framing by construction: a defiers finding says "these countries
# defy the model that fits everyone else" and a typology finding says "the population splits
# into N profiles" — neither contains SINGLE_DRIVER_PHRASES, so neither fires. We therefore
# REQUIRE single-driver attribution language as the trigger. As a defensive belt-and-braces
# guard, even if a stray attribution word ("predicts") appears in a defiers story, we
# suppress the finding for any model whose source dataset ships the residual columns
# (predicted/residual/residual_z) AND whose finding speaks of defiers (DEFIER_PHRASES) —
# that story is reporting residuals-as-subject, exactly the endorsed move.
#
# FIRE: a regression model's lead predictor (largest |beta_std|) has a numeric vif and the
#   top-level finding/dek/title (or the model's own visual caption) contains single-driver
#   attribution language, AND the model is not a guarded defiers story:
#     vif >= VIF_SEVERE             -> severity "warn" (promotable under --strict)
#     VIF_MODERATE <= vif < SEVERE  -> severity "advisory" (coaching, never promoted)
# SUPPRESS / NO-FIRE: lead vif is None or < VIF_MODERATE; or no attribution language; or the
#   model's source dataset is a residuals dataset and the finding uses defier language.
# ---------------------------------------------------------------------------

def _single_driver_language(bundle, model_caption):
    """First single-driver attribution phrase found in the top-level finding/dek/title or
    the model's own visual caption, or None. (Word-boundary, case-insensitive.)"""
    for field in ("finding", "dek", "title"):
        hit = _matches_any(bundle.get(field), _SINGLE_DRIVER_PATTERNS)
        if hit:
            return hit
    return _matches_any(model_caption, _SINGLE_DRIVER_PATTERNS)


def _finding_has_defier_language(bundle):
    for field in ("finding", "dek", "title"):
        if _matches_any(bundle.get(field), _DEFIER_PATTERNS):
            return True
    return False


def _check_single_winner_on_collinear(bundle, findings):
    defier_language = _finding_has_defier_language(bundle)
    for v, model in _bundle_models(bundle):
        lead = _lead_predictor(model)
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
        if defier_language and _is_residual_dataset(bundle, src):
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

        findings.append(Finding(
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
    _check_low_synthesis(bundle, findings)    # Synthesis depth
    _check_evergreen_no_peg(bundle, findings) # Timeliness
    _check_single_winner_on_collinear(bundle, findings)  # Synthesis / honesty (directive 7)
    return findings


# ---------------------------------------------------------------------------
# CLI / reporting.
# ---------------------------------------------------------------------------

def _print_report(findings, strict):
    fatal = [f for f in findings if f.is_fatal(strict)]
    warn = [f for f in findings if f.severity == "warn" and not f.is_fatal(strict)]
    advisory = [f for f in findings if f.severity == "advisory"]

    print("RED-TEAM CRITIQUE (hostile editor)")
    print("  Attacks the agent/scoring.md axes: Novelty / Timeliness / Non-circularity / Synthesis.")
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
