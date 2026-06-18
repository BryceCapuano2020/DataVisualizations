#!/usr/bin/env python3
"""editorial_market_research.py — the MARKET-RESEARCH-EDITORIAL layer (the genre's honesty lint).

The market-research genre's job is to DESCRIBE past market moves: "the index sold off", "buyers
stepped in", "fell 3% over the week". That descriptive remit is exactly what makes its editorial
guardrails the inverse of a forecaster's: forward-looking PREDICTIONS and explicit ADVICE are
banned, while descriptive/past-tense prose must pass clean. This module owns that policy and is
GENRE-SPECIFIC (it is wired into the market-research Genre's editorial_checks hook), distinct from
the numeric-integrity and claim-integrity layers (which are universal).

SEVERITY POLICY (owner-decided, non-negotiable): FATAL on CLEAR forecast/advice/causal language;
WARN on AMBIGUOUS language that MIGHT be forward-looking or a call to action. The lint must NOT cry
wolf on legitimately descriptive market prose — descriptive past-tense language ("sold off",
"buyers", "fell", "rose to a record") must pass clean. Only unambiguous predictions and explicit
recommendations are FATAL; soft hedges are WARN.

Checks (each a function appending via finding_factory):
  1. mr-as-of               (fatal) — payload.as_of present + valid RFC3339 (editorial gate).
  2. mr-causal-language     (fatal) — broad causation ban, reusing core.editorial_common.
  3. mr-forecast            (fatal) — CLEAR forward-looking constructions.
     mr-forecast-ambiguous  (warn)  — AMBIGUOUS soft forward-looking words.
  4. mr-advice              (fatal) — explicit recommendation constructions.
     mr-advice-ambiguous    (warn)  — bare imperative-ish verbs that COULD be advice.
  5. mr-macro-tether        (warn)  — a lone descriptive move with zero macro context is thin.

OVERLAP-EXCLUSION RULE (forecast + advice two-tier families): for each scanned text surface, first
collect the (start, end) spans of every CLEAR-tier match, then run the AMBIGUOUS-tier patterns over
the same text but EMIT an ambiguous finding only if its match span does not overlap any clear-match
span. This is deterministic and keeps a bare "expect"/"buy" from warn-firing on a span where "we
expect"/"a buy" already fatal-fired. Forecast clear spans gate forecast ambiguous; advice clear
spans gate advice ambiguous (the families are exclusion-scoped independently).

Delegation contract — each check appends results via a `finding_factory(check, severity, message,
where) -> Finding` callable supplied by the caller (the caller's own Finding class is produced).
Severities come from the module-level MR_SEVERITY table (the single source of policy).

Stdlib only (runs in the scheduled-agent env, no pip).
"""

import re

from core import editorial_common
# is_rfc3339 is the single source of truth (core/editorial_common), shared by the genre's
# structural payload validator and this editorial as-of lint — no duplication, no import cycle.
from core.editorial_common import is_rfc3339


# Severity per check — the one place the market-research editorial policy lives. "fatal" blocks
# submit; "warn" is advisory unless --strict promotes it.
MR_SEVERITY = {
    "mr-as-of": "fatal",
    "mr-causal-language": "fatal",
    "mr-forecast": "fatal",
    "mr-forecast-ambiguous": "warn",
    "mr-advice": "fatal",
    "mr-advice-ambiguous": "warn",
    "mr-macro-tether": "warn",
}


# ===========================================================================
# Forecast patterns — CLEAR (fatal) vs AMBIGUOUS (warn). Word-boundary,
# case-insensitive. CLEAR set is precise forward-looking constructions (low
# false-positive); AMBIGUOUS set is soft words that MIGHT be forward-looking.
# ===========================================================================
_FORECAST_CLEAR = [
    r"\bforecast(?:s|ing)?\b",
    r"\bproject(?:ed|ion)\b",
    r"\bwe\s+expect\b",
    r"\bexpected\s+to\b",
    r"\bwill\s+(?:rise|fall|climb|drop|increase|decrease|gain|lose|reach|hit|continue|surge|plunge|rally|decline)\b",
    r"\bshould\s+reach\b",
    r"\bshould\s+hit\b",
    r"\bprice\s+target\b",
    r"\btarget\s+price\b",
    r"\bwe\s+anticipate\b",
    r"\bis\s+poised\s+to\b",
    r"\bis\s+set\s+to\b",
    r"\bgoing\s+forward\b",
]
_FORECAST_AMBIGUOUS = [
    r"\boutlook\b",
    r"\bcould\s+rise\b",
    r"\bcould\s+fall\b",
    r"\bmay\s+rise\b",
    r"\bmay\s+fall\b",
    r"\blikely\s+to\b",
    r"\bexpect\b",  # bare expect — "we expect"/"expected to" are caught by the clear tier + excluded
    r"\bnext\s+quarter\b",
    r"\bnext\s+year\b",
]

# ===========================================================================
# Advice patterns — CLEAR (fatal) vs AMBIGUOUS (warn). Descriptive past-tense
# forms ("sold off", "selling pressure", "buyers", "bought") use DIFFERENT word
# forms and must NOT match the bare \bbuy\b / \bsell\b / \bhold\b ambiguous set.
# ===========================================================================
_ADVICE_CLEAR = [
    r"\bwe\s+recommend\b",
    r"\binvestors\s+should\b",
    r"\badd\s+to\s+position\b",
    r"\btrim\s+the\s+position\b",
    r"\boverweight\b",
    r"\bunderweight\b",
    r"\baccumulate\b",
    r"\bbuy\s+rating\b",
    r"\bsell\s+rating\b",
    r"\b(?:a|strong)\s+(?:buy|sell)\b",
    r"\b(?:should|to)\s+(?:buy|sell|accumulate|trim)\b",
    r"\btake\s+profits\b",
    r"\bwe\s+are\s+buyers\b",
    r"\bwe\s+are\s+sellers\b",
]
_ADVICE_AMBIGUOUS = [
    r"\bbuy\b",
    r"\bsell\b",
    r"\bhold\b",
]

_FORECAST_CLEAR_PATS = [re.compile(p, re.IGNORECASE) for p in _FORECAST_CLEAR]
_FORECAST_AMBIGUOUS_PATS = [re.compile(p, re.IGNORECASE) for p in _FORECAST_AMBIGUOUS]
_ADVICE_CLEAR_PATS = [re.compile(p, re.IGNORECASE) for p in _ADVICE_CLEAR]
_ADVICE_AMBIGUOUS_PATS = [re.compile(p, re.IGNORECASE) for p in _ADVICE_AMBIGUOUS]


def _iter_text_surfaces(bundle):
    """Yield (text, where) for every author-written prose surface to scan. Guards every access;
    only non-empty strings are yielded. payload may be absent (then the structural validator already
    errors and these surfaces simply do not appear)."""
    if not isinstance(bundle, dict):
        return
    dek = bundle.get("dek")
    if isinstance(dek, str) and dek:
        yield dek, "dek"

    payload = bundle.get("payload")
    if isinstance(payload, dict):
        sections = payload.get("sections")
        if isinstance(sections, list):
            for i, section in enumerate(sections):
                if not isinstance(section, dict):
                    continue
                heading = section.get("heading")
                if isinstance(heading, str) and heading:
                    yield heading, f"payload.sections[{i}].heading"
                prose = section.get("prose")
                if isinstance(prose, str) and prose:
                    yield prose, f"payload.sections[{i}].prose"
        limits = payload.get("limits")
        if isinstance(limits, str) and limits:
            yield limits, "payload.limits"
        watch_items = payload.get("watch_items")
        if isinstance(watch_items, list):
            for i, item in enumerate(watch_items):
                if isinstance(item, str) and item:
                    yield item, f"payload.watch_items[{i}]"

    visuals = bundle.get("visuals")
    if isinstance(visuals, list):
        for i, vis in enumerate(visuals):
            if not isinstance(vis, dict):
                continue
            caption = vis.get("caption")
            if isinstance(caption, str) and caption:
                yield caption, f"visuals[{i}].caption"


def _scan_two_tier(text, where, findings, finding_factory,
                   clear_pats, clear_check, clear_sev,
                   ambiguous_pats, ambiguous_check, ambiguous_sev):
    """Scan one text surface with a CLEAR (fatal) tier and an AMBIGUOUS (warn) tier sharing the
    overlap-exclusion rule. Emits one finding per matched clear pattern; for the ambiguous tier,
    emits a finding only when its match span does not overlap any clear-match span in this text."""
    clear_spans = []
    for pat in clear_pats:
        for m in pat.finditer(text):
            clear_spans.append((m.start(), m.end()))
            findings.append(finding_factory(
                clear_check, clear_sev,
                f"clear {clear_check.split('-', 1)[1]} construction {m.group(0)!r} found. "
                "This genre describes PAST moves only; it must not predict or recommend.",
                where,
            ))

    def _overlaps_clear(s, e):
        return any(not (e <= cs or s >= ce) for cs, ce in clear_spans)

    for pat in ambiguous_pats:
        for m in pat.finditer(text):
            if _overlaps_clear(m.start(), m.end()):
                continue
            findings.append(finding_factory(
                ambiguous_check, ambiguous_sev,
                f"ambiguous {ambiguous_check.split('-', 1)[1]} wording {m.group(0)!r} found. "
                "Often descriptive, but reads as forward-looking/advisory — rephrase or confirm "
                "it describes a past move.",
                where,
            ))


# ===========================================================================
# Check 1: as-of required (fatal). The editorial gate (distinct from the
# structural payload_validator) that an explainer be stamped with a valid as_of.
# ===========================================================================
def check_as_of(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        # Missing payload — the structural validator already errors; no-op here.
        return
    if not is_rfc3339(payload.get("as_of")):
        findings.append(finding_factory(
            "mr-as-of", severity,
            "payload.as_of is missing or not a valid RFC3339 timestamp. A market-research "
            "explainer must be stamped with the as-of moment it describes.",
            "payload.as_of",
        ))


# ===========================================================================
# Check 2: no-causal (fatal). Reuse the shared scanner over every text surface.
# A descriptive explainer never needs "because"/"driven by"/"leads to".
# ===========================================================================
def check_no_causal(bundle, findings, finding_factory, severity):
    for text, where in _iter_text_surfaces(bundle):
        editorial_common.scan_causal_phrases(
            text, where, findings, finding_factory, severity,
            check="mr-causal-language")


# ===========================================================================
# Check 3: no-forecast (fatal clear / warn ambiguous).
# ===========================================================================
def check_no_forecast(bundle, findings, finding_factory, severity):
    for text, where in _iter_text_surfaces(bundle):
        _scan_two_tier(
            text, where, findings, finding_factory,
            _FORECAST_CLEAR_PATS, "mr-forecast", severity["mr-forecast"],
            _FORECAST_AMBIGUOUS_PATS, "mr-forecast-ambiguous", severity["mr-forecast-ambiguous"],
        )


# ===========================================================================
# Check 4: no-advice (fatal clear / warn ambiguous).
# ===========================================================================
def check_no_advice(bundle, findings, finding_factory, severity):
    for text, where in _iter_text_surfaces(bundle):
        _scan_two_tier(
            text, where, findings, finding_factory,
            _ADVICE_CLEAR_PATS, "mr-advice", severity["mr-advice"],
            _ADVICE_AMBIGUOUS_PATS, "mr-advice-ambiguous", severity["mr-advice-ambiguous"],
        )


# ===========================================================================
# Check 5: macro-tether (warn). An explainer should tether the move to macro
# context. WARN once if NEITHER a macro-backdrop/co-movement section NOR a
# correlation/regression visual is present. A nudge, not a block.
# ===========================================================================
_MACRO_SECTION_KINDS = frozenset({"macro-backdrop", "co-movement"})
_MACRO_RELATIONSHIPS = frozenset({"correlation", "regression"})


def check_macro_tether(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return
    sections = payload.get("sections")
    has_macro_section = isinstance(sections, list) and any(
        isinstance(s, dict) and s.get("kind") in _MACRO_SECTION_KINDS for s in sections)

    visuals = bundle.get("visuals") if isinstance(bundle, dict) else None
    has_macro_visual = isinstance(visuals, list) and any(
        isinstance(v, dict) and isinstance(v.get("stats"), dict)
        and v["stats"].get("relationship") in _MACRO_RELATIONSHIPS
        for v in visuals)

    if not has_macro_section and not has_macro_visual:
        findings.append(finding_factory(
            "mr-macro-tether", severity,
            "no macro tether: this explainer has neither a macro-backdrop/co-movement section nor "
            "a correlation/regression visual. A lone descriptive move with zero macro context is "
            "thin — consider tethering it to a macro driver or co-moving series.",
            "payload",
        ))


# ===========================================================================
# Entry point — mirrors the journalist's orchestration.
# ===========================================================================
def run_editorial_checks(bundle, finding_factory, severity=None):
    """Run the market-research editorial (honesty) checks over a (already structurally-valid)
    bundle. Appends to and returns a list of findings produced via `finding_factory`. `severity` is
    a check-name -> "fatal"|"warn" mapping; when omitted it defaults to MR_SEVERITY (the policy
    owner). Safe to call on bundles missing optional surfaces — a clean no-op for them."""
    if severity is None:
        severity = MR_SEVERITY
    findings = []
    if not isinstance(bundle, dict):
        return findings

    check_as_of(bundle, findings, finding_factory, severity["mr-as-of"])
    check_no_causal(bundle, findings, finding_factory, severity["mr-causal-language"])
    check_no_forecast(bundle, findings, finding_factory, severity)
    check_no_advice(bundle, findings, finding_factory, severity)
    check_macro_tether(bundle, findings, finding_factory, severity["mr-macro-tether"])

    return findings
