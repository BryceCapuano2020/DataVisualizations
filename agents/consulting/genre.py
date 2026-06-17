#!/usr/bin/env python3
"""genre.py — the consulting genre's self-registration into core's genre registry.

This is the consulting genre's SEAM: importing this module registers the consulting
Genre (its required-top-level envelope + its payload-validator hook) into the
genre-neutral registry in core/genre.py. core/ never imports this; a consulting
entrypoint imports it so the genre is available to resolve().

WHAT MAKES CONSULTING A REAL SECOND GENRE — unlike the journalist (whose payload is
unconstrained), consulting carries a STRUCTURED payload: an executive `prose`
narrative plus a non-empty `recommendations` list of {title, detail}. The JSON Schema
enforces this shape (#/$defs/ConsultingPayload + the consulting allOf block, which also
makes payload required for consulting); the Python `validate_consulting_payload` hook
below is the AUTHORING/submit-side mirror of that check — the same role
editorial_checks plays for the journalist. The certified data core (datasets/visuals/
stats) and the integrity gate are untouched and stay genre-blind: consulting reuses the
shared data surfaces verbatim and adds only the payload.

SINGLE SOURCE OF TRUTH — the genre-neutral story envelope (the 8 base fields every
genre shares) is defined once here as CONSULTING_REQUIRED_TOP_LEVEL. It is the same
8-field base envelope the journalist declares; the Go genre table factors the identical
slice (baseRequiredTopLevel) so the two sides agree.

Stdlib only (runs in the scheduled-agent env, no pip).
"""

from core import genre as genre_core


# ---------------------------------------------------------------------------
# The consulting genre's required top-level envelope. These are the genre-NEUTRAL
# story envelope fields a consulting bundle must carry — identical to the
# journalist's base envelope (a consulting bundle is a normal sourced story plus a
# structured payload). `payload` is NOT listed here: its presence is enforced by
# the schema's consulting allOf block and by validate_consulting_payload below.
# ---------------------------------------------------------------------------
CONSULTING_REQUIRED_TOP_LEVEL = (
    "slug", "title", "dek", "topic_tags",
    "status", "published_at", "datasets", "visuals",
)


def validate_consulting_payload(bundle) -> list[str]:
    """Payload-validator hook for the consulting genre.

    The authoring/submit-side mirror of the schema's ConsultingPayload check: given a
    bundle, verify it carries a well-formed consulting payload and return a list of
    human-readable error strings (empty == clean). Checks:

      * `payload` is present and is a dict;
      * `payload.prose` is a non-empty string;
      * `payload.recommendations` is a non-empty list;
      * each recommendation is a dict with non-empty string `title` and `detail`.

    This asserts NOTHING about datasets/visuals/stats — those are the certified data
    surfaces the genre-blind integrity gate owns; this hook only validates the
    genre-specific payload.
    """
    errors: list[str] = []

    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if not isinstance(payload, dict):
        return ["consulting payload is missing or not an object"]

    prose = payload.get("prose")
    if not isinstance(prose, str) or not prose.strip():
        errors.append("consulting payload.prose must be a non-empty string")

    recs = payload.get("recommendations")
    if not isinstance(recs, list) or len(recs) == 0:
        errors.append("consulting payload.recommendations must be a non-empty list")
    else:
        for i, rec in enumerate(recs):
            if not isinstance(rec, dict):
                errors.append(f"consulting payload.recommendations[{i}] must be an object")
                continue
            title = rec.get("title")
            detail = rec.get("detail")
            if not isinstance(title, str) or not title.strip():
                errors.append(
                    f"consulting payload.recommendations[{i}].title must be a non-empty string"
                )
            if not isinstance(detail, str) or not detail.strip():
                errors.append(
                    f"consulting payload.recommendations[{i}].detail must be a non-empty string"
                )

    return errors


# The consulting Genre descriptor. It declares the shared base envelope and a
# payload_validator (its structured-payload hook); no editorial_checks (consulting
# has no journalism-editorial policy — its genre voice lives entirely in the payload).
CONSULTING_GENRE = genre_core.Genre(
    agent_type="consulting",
    required_top_level=CONSULTING_REQUIRED_TOP_LEVEL,
    payload_validator=validate_consulting_payload,
    editorial_checks=None,
)


# Self-register at import time. Idempotent (last-writer-wins in core.genre.register),
# so repeated imports across tests are safe.
genre_core.register(CONSULTING_GENRE)
