#!/usr/bin/env python3
"""editorial_industry_forecaster.py — the INDUSTRY-FORECASTER honesty lint (attributed-forecasts-only).

The industry-forecaster genre's job is the INVERSE of the market-research genre's. Market-research
DESCRIBES past moves and BANS all forward-looking prose. The industry-forecaster genre EXISTS to make
forward-looking claims about where an industry, sector, technology, or market segment is heading — but
ONLY when every such claim is JUSTIFIED: backed by a registered `forward_claims` entry that names its
basis (analyst projection / company guidance / trend extrapolation / primary projection / survey) and
EITHER cites an external source OR lists grounds (ids of bundle datasets/visuals) — the data-grounded
path that lets the agent make its OWN prediction when the shipped data strongly justifies it. A naked
forecast — a prediction with no source AND no grounds — is exactly what this lint exists to catch. This
module is GENRE-SPECIFIC (wired into the industry-forecaster Genre's editorial_checks hook), distinct
from the universal numeric-integrity and claim-integrity layers.

SEVERITY POLICY (owner-decided):
  - FATAL on: missing/invalid as_of; CLEAR causal language; CLEAR investment/action advice; a
    forward construction in prose with NO forward_claims registry to back it (if-forecast-unattributed);
    and a registered forward claim carrying neither a source nor grounds (if-claim-unjustified — the
    real teeth).
  - WARN on: ambiguous advice wording; a forward construction inside a descriptive/externally-
    attributed beat — state-of-play, drivers, or signals (if-forward-misplaced); a forward thesis
    with no dissent section (if-no-dissent).

Note on advice/causal: forward-looking PREDICTION is the genre's PURPOSE, so it is NOT banned outright
(it is gated to attribution instead). But ACTION advice ("investors should buy") and CAUSAL claims
("driven by") stay banned exactly as in market-research — a forecast is not a recommendation, and a
projection of WHERE is not a claim about WHY. Those two families reuse the market-research patterns.

Checks (each a function appending via finding_factory):
  1. if-as-of                  (fatal) — payload.as_of present + valid RFC3339.
  2. if-causal-language        (fatal) — broad causation ban, reusing core.editorial_common.
  3. if-advice                 (fatal) — explicit recommendation constructions (reused MR patterns).
     if-advice-ambiguous       (warn)  — bare imperative-ish verbs that COULD be advice.
  4. if-forecast-unattributed  (fatal) — a forward construction appears in prose while forward_claims
                                         is empty/absent (the genre's defense-in-depth backstop).
  5. if-claim-unjustified      (fatal) — a registered forward_claims[i] has neither a source nor grounds.
  6. if-forward-misplaced      (warn)  — a forward construction inside a descriptive/externally-attributed
                                         beat (state-of-play, drivers, or signals).
  7. if-no-dissent             (warn)  — a thesis present but no dissent section.

Delegation contract — each check appends results via a `finding_factory(check, severity, message,
where) -> Finding` callable supplied by the caller. Severities come from the module-level IF_SEVERITY
table (the single source of policy).

Stdlib only (runs in the scheduled-agent env, no pip).
"""

import re

from core import editorial_common
# is_rfc3339 is the single source of truth (core/editorial_common), shared by the genre's
# structural payload validator and this editorial as-of lint — no duplication, no import cycle.
from core.editorial_common import is_rfc3339
# Reuse the market-research ADVICE and FORECAST compiled patterns — investment/action advice stays
# banned in this genre too, and the FORWARD-construction detector is the same surface scan. We do NOT
# duplicate the pattern lists: the market-research module is the single source of those regexes.
from agents.market_research.editorial_market_research import (
    _ADVICE_CLEAR_PATS,
    _ADVICE_AMBIGUOUS_PATS,
    _FORECAST_CLEAR_PATS,
)


# Severity per check — the one place the industry-forecaster editorial policy lives. "fatal" blocks
# submit; "warn" is advisory unless --strict promotes it.
IF_SEVERITY = {
    "if-as-of": "fatal",
    "if-causal-language": "fatal",
    "if-advice": "fatal",
    "if-advice-ambiguous": "warn",
    "if-forecast-unattributed": "fatal",
    "if-claim-unjustified": "fatal",
    "if-forward-misplaced": "warn",
    "if-no-dissent": "warn",
}


def _iter_text_surfaces(bundle):
    """Yield (text, where) for every author-written prose surface to scan. Guards every access;
    only non-empty strings are yielded. payload may be absent (then the structural validator already
    errors and these surfaces simply do not appear). UNLIKE market-research, the thesis IS a scanned
    surface here (it is the forward throughline and must stay non-causal / non-advice)."""
    if not isinstance(bundle, dict):
        return
    dek = bundle.get("dek")
    if isinstance(dek, str) and dek:
        yield dek, "dek"

    payload = bundle.get("payload")
    if isinstance(payload, dict):
        thesis = payload.get("thesis")
        if isinstance(thesis, str) and thesis:
            yield thesis, "payload.thesis"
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
                "A forecast is not a recommendation; this genre projects WHERE an industry is "
                "heading, it must not tell anyone to act.",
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
                "Often descriptive, but reads as a call to action — rephrase or confirm it is not "
                "advice.",
                where,
            ))


# ===========================================================================
# Check 1: as-of required (fatal). The editorial gate (distinct from the
# structural payload_validator) that a forecast be stamped with a valid as_of —
# a forward call is only legible against the moment it was made.
# ===========================================================================
def check_as_of(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        # Missing payload — the structural validator already errors; no-op here.
        return
    if not is_rfc3339(payload.get("as_of")):
        findings.append(finding_factory(
            "if-as-of", severity,
            "payload.as_of is missing or not a valid RFC3339 timestamp. An industry forecast must "
            "be stamped with the as-of moment it was made.",
            "payload.as_of",
        ))


# ===========================================================================
# Check 2: no-causal (fatal). Reuse the shared scanner over every text surface.
# A projection of WHERE is not a claim about WHY — no "because"/"driven by".
# ===========================================================================
def check_no_causal(bundle, findings, finding_factory, severity):
    for text, where in _iter_text_surfaces(bundle):
        editorial_common.scan_causal_phrases(
            text, where, findings, finding_factory, severity,
            check="if-causal-language")


# ===========================================================================
# Check 3: no-advice (fatal clear / warn ambiguous). Investment/action advice
# stays banned even though forecasting itself is the genre's purpose.
# ===========================================================================
def check_no_advice(bundle, findings, finding_factory, severity):
    for text, where in _iter_text_surfaces(bundle):
        _scan_two_tier(
            text, where, findings, finding_factory,
            _ADVICE_CLEAR_PATS, "if-advice", severity["if-advice"],
            _ADVICE_AMBIGUOUS_PATS, "if-advice-ambiguous", severity["if-advice-ambiguous"],
        )


def _has_forward_claims(bundle) -> bool:
    """True iff payload.forward_claims is a non-empty list — the registry that PERMITS forward
    prose. (Schema already requires minItems 1; this backstops a hand-built bundle.)"""
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return False
    fc = payload.get("forward_claims")
    return isinstance(fc, list) and len(fc) > 0


# ===========================================================================
# Check 4: forecast-unattributed (FATAL — the genre's defining check). A forward
# construction in prose is permitted ONLY when forward_claims is a non-empty
# list. If forward language is found anywhere AND forward_claims is empty/absent,
# fire a fatal per matched span. Defense-in-depth (schema requires minItems 1).
# ===========================================================================
def check_forecast_attributed(bundle, findings, finding_factory, severity):
    if _has_forward_claims(bundle):
        return  # forward prose is backed by a registry — permitted
    for text, where in _iter_text_surfaces(bundle):
        for pat in _FORECAST_CLEAR_PATS:
            for m in pat.finditer(text):
                findings.append(finding_factory(
                    "if-forecast-unattributed", severity,
                    f"forward-looking construction {m.group(0)!r} appears in prose but the bundle "
                    "carries no forward_claims. Every forecast must be a registered, attributed "
                    "forward_claims entry naming its basis and source.",
                    where,
                ))


# ===========================================================================
# Check 5: claim-unjustified (FATAL — the real teeth). For each forward_claims[i],
# if it carries NEITHER a non-empty source NOR a non-empty grounds list, fire a
# fatal naming the index + claim. A registered forecast may justify itself by an
# external source OR by grounds (ids of bundle datasets/visuals — the data-grounded
# path for the agent's own prediction); with neither it is a naked forecast. This
# lint only checks justification PRESENCE — the validator owns grounds-id resolution
# (belt-and-suspenders, mirroring how the source-presence check worked before).
# ===========================================================================
def check_claims_justified(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return
    forward_claims = payload.get("forward_claims")
    if not isinstance(forward_claims, list):
        return
    for i, fc in enumerate(forward_claims):
        if not isinstance(fc, dict):
            continue
        source = fc.get("source")
        has_source = isinstance(source, str) and source.strip() != ""
        grounds = fc.get("grounds")
        has_grounds = (
            isinstance(grounds, list)
            and any(isinstance(g, str) and g.strip() != "" for g in grounds)
        )
        if not has_source and not has_grounds:
            claim_txt = fc.get("claim") if isinstance(fc.get("claim"), str) else ""
            findings.append(finding_factory(
                "if-claim-unjustified", severity,
                f"forward_claims[{i}] (claim {claim_txt!r}) carries no source AND no grounds. A "
                "forward claim with no source AND no grounds is a naked forecast — cite an external "
                "source OR list the bundle datasets/visuals that justify it.",
                f"payload.forward_claims[{i}]",
            ))


# ===========================================================================
# Check 6: forward-misplaced (warn). The state-of-play, drivers, and signals beats
# are the descriptive / externally-attributed baseline — they describe where the
# industry IS and what is acting on it, not where it is heading. The agent's own
# forward prediction belongs in the FORWARD beats; forward language in these three
# descriptive beats reads as misplaced. Forward language stays allowed (no warn) in
# trajectory / scenarios / dissent / limits.
# ===========================================================================
_DESCRIPTIVE_BEATS = ("state-of-play", "drivers", "signals")


def check_forward_in_descriptive_beats(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return
    sections = payload.get("sections")
    if not isinstance(sections, list):
        return
    for i, section in enumerate(sections):
        if not isinstance(section, dict) or section.get("kind") not in _DESCRIPTIVE_BEATS:
            continue
        kind = section.get("kind")
        for field in ("heading", "prose"):
            text = section.get(field)
            if not (isinstance(text, str) and text):
                continue
            for pat in _FORECAST_CLEAR_PATS:
                for m in pat.finditer(text):
                    findings.append(finding_factory(
                        "if-forward-misplaced", severity,
                        f"forward-looking construction {m.group(0)!r} appears in a {kind!r} "
                        "section. state-of-play, drivers, and signals are the descriptive / "
                        "externally-attributed beats (where the industry IS and what acts on it) — "
                        "move forward language to a trajectory/scenarios section.",
                        f"payload.sections[{i}].{field}",
                    ))


# ===========================================================================
# Check 7: no-dissent (warn). A forward thesis should carry a counter-case. If a
# non-empty thesis is present but NO section has kind == "dissent", nudge.
# ===========================================================================
def check_has_dissent(bundle, findings, finding_factory, severity):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return
    thesis = payload.get("thesis")
    if not (isinstance(thesis, str) and thesis.strip()):
        return  # no thesis — the structural validator owns that; nothing to counter-balance
    sections = payload.get("sections")
    has_dissent = isinstance(sections, list) and any(
        isinstance(s, dict) and s.get("kind") == "dissent" for s in sections)
    if not has_dissent:
        findings.append(finding_factory(
            "if-no-dissent", severity,
            "the explainer states a forward thesis but carries no dissent section. A forecast "
            "should carry its counter-case — add a dissent beat naming what would make the thesis "
            "wrong.",
            "payload",
        ))


# ===========================================================================
# Entry point — mirrors the market-research orchestration.
# ===========================================================================
def run_editorial_checks(bundle, finding_factory, severity=None):
    """Run the industry-forecaster editorial (honesty) checks over a (already structurally-valid)
    bundle. Appends to and returns a list of findings produced via `finding_factory`. `severity` is
    a check-name -> "fatal"|"warn" mapping; when omitted it defaults to IF_SEVERITY (the policy
    owner). Safe to call on bundles missing optional surfaces — a clean no-op for them. A non-dict
    bundle / missing payload returns [] cleanly."""
    if severity is None:
        severity = IF_SEVERITY
    findings = []
    if not isinstance(bundle, dict):
        return findings

    check_as_of(bundle, findings, finding_factory, severity["if-as-of"])
    check_no_causal(bundle, findings, finding_factory, severity["if-causal-language"])
    check_no_advice(bundle, findings, finding_factory, severity)
    check_forecast_attributed(bundle, findings, finding_factory, severity["if-forecast-unattributed"])
    check_claims_justified(bundle, findings, finding_factory, severity["if-claim-unjustified"])
    check_forward_in_descriptive_beats(bundle, findings, finding_factory, severity["if-forward-misplaced"])
    check_has_dissent(bundle, findings, finding_factory, severity["if-no-dissent"])

    return findings
