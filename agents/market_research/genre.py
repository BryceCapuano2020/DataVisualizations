#!/usr/bin/env python3
"""genre.py — the market-research genre's self-registration into core's registry.

This is the market-research genre's SEAM: importing this module registers the
market-research Genre (its required-top-level envelope + its structural payload
validator) into the genre-neutral registry in core/genre.py. core/ never imports
this; the market-research entrypoint imports it so the genre is available to
resolve().

NAMING — the package directory is agents/market_research/ (UNDERSCORE, a valid
Python identifier), but the genre's agent_type / registry key is "market-research"
(HYPHEN). The hyphen string matches the schema enum, the Go genre key, and the
bundle's `agent_type` value. See MARKET_RESEARCH_AGENT_TYPE.

The required top-level envelope is the SAME genre-neutral 8-field story envelope as
the journalist's (slug/title/dek/topic_tags/status/published_at/datasets/visuals);
the market-research-specific narrative lives entirely in the top-level `payload`
object, validated structurally by validate_market_research_payload below. That
validator is the LOCAL belt-and-suspenders mirror of
schema/story.schema.json#/$defs/MarketResearchPayload — the authoritative validator
is still the Go POST; this catches shape errors early and returns ALL of them.

Stdlib only (runs in the scheduled-agent env, no pip).
"""

from core import genre as genre_core
from core.editorial_common import is_rfc3339
from agents.market_research import editorial_market_research


# ---------------------------------------------------------------------------
# Naming: package dir is market_research (underscore), genre key is the hyphen
# string below — it matches the schema enum, the Go genre key, and the bundle's
# agent_type value. Single named constant so the hyphen lives in exactly one place.
# ---------------------------------------------------------------------------
MARKET_RESEARCH_AGENT_TYPE = "market-research"


# The required top-level envelope. Per the plan this is the SHARED genre-neutral
# base — byte-identical to the journalist's JOURNALIST_REQUIRED_TOP_LEVEL (the 8
# story-envelope fields every genre must carry). The market-research narrative is
# NOT here; it lives in the top-level `payload` object (validated below).
MARKET_RESEARCH_REQUIRED_TOP_LEVEL = (
    "slug", "title", "dek", "topic_tags",
    "status", "published_at", "datasets", "visuals",
)


# Allowed enum sets — mirror schema/story.schema.json#/$defs/MarketResearchPayload.
# Named constants so the validator and any future caller share one source.
SECTION_KINDS = frozenset({
    "move", "macro-backdrop", "co-movement", "regime", "breadth",
    "diverging", "limits",
})
SUBJECT_KINDS = frozenset({
    "index", "sector", "etf", "single-name", "macro", "fx", "commodity", "rate",
})


def _is_nonempty_str(value) -> bool:
    """True iff value is a non-empty (after strip) string."""
    return isinstance(value, str) and value.strip() != ""


def validate_market_research_payload(bundle) -> list[str]:
    """Structural validator for a market-research bundle's payload.

    Returns a list of human-readable error strings (empty == clean). This is the
    LOCAL pre-POST guard mirroring the MarketResearchPayload schema; it collects ALL
    errors found (not just the first) and is deterministic. The Go POST remains the
    authoritative validator.
    """
    errors: list[str] = []

    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return ["market-research bundle must carry a top-level payload object"]

    # as_of — present + valid RFC3339.
    as_of = payload.get("as_of")
    if as_of is None:
        errors.append("payload.as_of is required (RFC3339 timestamp)")
    elif not is_rfc3339(as_of):
        errors.append(f"payload.as_of is not a valid RFC3339 datetime: {as_of!r}")

    # subject — dict with non-empty name + source and an allowed kind.
    subject = payload.get("subject")
    if not isinstance(subject, dict):
        errors.append("payload.subject is required and must be an object")
    else:
        if not _is_nonempty_str(subject.get("name")):
            errors.append("payload.subject.name is required and must be a non-empty string")
        if not _is_nonempty_str(subject.get("source")):
            errors.append("payload.subject.source is required and must be a non-empty string")
        kind = subject.get("kind")
        if kind not in SUBJECT_KINDS:
            errors.append(
                f"payload.subject.kind {kind!r} is not one of {sorted(SUBJECT_KINDS)}"
            )

    # coverage — dict with covered (list) + gaps (list of well-formed gap dicts).
    coverage = payload.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("payload.coverage is required and must be an object")
    else:
        if not isinstance(coverage.get("covered"), list):
            errors.append("payload.coverage.covered is required and must be a list")
        gaps = coverage.get("gaps")
        if not isinstance(gaps, list):
            errors.append("payload.coverage.gaps is required and must be a list")
        else:
            for i, gap in enumerate(gaps):
                if not isinstance(gap, dict):
                    errors.append(f"payload.coverage.gaps[{i}] must be an object")
                    continue
                if not _is_nonempty_str(gap.get("what")):
                    errors.append(
                        f"payload.coverage.gaps[{i}].what is required and must be a non-empty string"
                    )
                if not _is_nonempty_str(gap.get("reason")):
                    errors.append(
                        f"payload.coverage.gaps[{i}].reason is required and must be a non-empty string"
                    )
                gap_as_of = gap.get("as_of")
                if gap_as_of is None:
                    errors.append(f"payload.coverage.gaps[{i}].as_of is required (RFC3339 timestamp)")
                elif not is_rfc3339(gap_as_of):
                    errors.append(
                        f"payload.coverage.gaps[{i}].as_of is not a valid RFC3339 datetime: {gap_as_of!r}"
                    )

    # sections — non-empty list of well-formed section dicts; visual_ids must resolve.
    known_visual_ids = {
        v.get("id")
        for v in (bundle.get("visuals") or [])
        if isinstance(v, dict)
    }
    sections = payload.get("sections")
    if not isinstance(sections, list) or not sections:
        errors.append("payload.sections is required and must be a non-empty list")
    else:
        for i, section in enumerate(sections):
            if not isinstance(section, dict):
                errors.append(f"payload.sections[{i}] must be an object")
                continue
            label = section.get("heading") if _is_nonempty_str(section.get("heading")) else f"[{i}]"
            if not _is_nonempty_str(section.get("kind")):
                errors.append(f"payload.sections[{i}].kind is required and must be a non-empty string")
            elif section.get("kind") not in SECTION_KINDS:
                errors.append(
                    f"payload.sections[{i}].kind {section.get('kind')!r} is not one of {sorted(SECTION_KINDS)}"
                )
            if not _is_nonempty_str(section.get("heading")):
                errors.append(f"payload.sections[{i}].heading is required and must be a non-empty string")
            if not _is_nonempty_str(section.get("prose")):
                errors.append(f"payload.sections[{i}].prose is required and must be a non-empty string")
            visual_ids = section.get("visual_ids")
            if visual_ids is not None:
                if not isinstance(visual_ids, list):
                    errors.append(f"payload.sections[{i}].visual_ids must be a list")
                else:
                    for vid in visual_ids:
                        if vid not in known_visual_ids:
                            errors.append(
                                f"payload section {label!r} references unknown visual id {vid!r} "
                                "(not in top-level visuals[])"
                            )

    # limits — present + non-empty string.
    limits = payload.get("limits")
    if not _is_nonempty_str(limits):
        errors.append("payload.limits is required and must be a non-empty string")

    return errors


def market_research_editorial_checks(bundle, finding_factory):
    """Editorial-checks hook for the market-research genre.

    Adapts editorial_market_research.run_editorial_checks into the seam submit.py drives: given the
    bundle and the SAME finding_factory submit uses for the numeric layer, return the
    market-research honesty-lint Finding list (mr-as-of, mr-causal-language, mr-forecast[-ambiguous],
    mr-advice[-ambiguous], mr-macro-tether). Severities come from editorial_market_research's own
    MR_SEVERITY table (the policy owner).
    """
    return editorial_market_research.run_editorial_checks(bundle, finding_factory)


# The market-research Genre descriptor. required_top_level is the shared base
# envelope; the genre-specific shape is enforced by the structural payload
# validator above. editorial_checks was wired in D2 (the honesty lint).
MARKET_RESEARCH_GENRE = genre_core.Genre(
    agent_type=MARKET_RESEARCH_AGENT_TYPE,
    required_top_level=MARKET_RESEARCH_REQUIRED_TOP_LEVEL,
    payload_validator=validate_market_research_payload,
    editorial_checks=market_research_editorial_checks,
)


# Self-register at import time. Idempotent (last-writer-wins in core.genre.register),
# so repeated imports across tests are safe.
genre_core.register(MARKET_RESEARCH_GENRE)
