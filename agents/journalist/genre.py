#!/usr/bin/env python3
"""genre.py — the data-journalist's self-registration into core's genre registry.

This is the journalist genre's SEAM: importing this module registers the journalist
Genre (its required-top-level envelope + its editorial-checks hook) into the
genre-neutral registry in core/genre.py. core/ never imports this; submit.py (and
any other journalist entrypoint) imports it so the genre is available to resolve().

SINGLE SOURCE OF TRUTH — the journalist's required top-level fields live HERE, in
JOURNALIST_REQUIRED_TOP_LEVEL, and nowhere else. submit.py references them via the
resolved Genre (and keeps a backward-compatible alias). Defining the list in this
lower-level module and importing it downward avoids a circular import with submit.py
(submit.py imports genre.py, not the reverse).

The editorial-checks hook adapts editorial_journalist.run_editorial_checks — which
takes a (bundle, finding_factory) and returns integrity.Finding instances — into the
genre-neutral hook shape (bundle -> list[str]) is NOT what submit needs: submit
composes Finding objects directly. So the hook here returns the editorial layer's
Finding list using the SAME finding_factory submit passes for the numeric layer,
preserving byte-identical gate behavior. See `journalist_editorial_checks`.

Stdlib only (runs in the scheduled-agent env, no pip).
"""

from core import genre as genre_core
from agents.journalist import editorial_journalist


# ---------------------------------------------------------------------------
# The journalist's required top-level envelope — the SINGLE SOURCE OF TRUTH.
# These are the genre-NEUTRAL story envelope fields a journalist bundle must carry.
# `articles` is intentionally NOT here: it is the journalism-specific narrative
# field and is OPTIONAL (a non-journalist bundle may omit it); its data-shape rules
# stay strict in submit.structural_validate when it IS present.
# ---------------------------------------------------------------------------
JOURNALIST_REQUIRED_TOP_LEVEL = (
    "slug", "title", "dek", "topic_tags",
    "status", "published_at", "datasets", "visuals",
)


def journalist_editorial_checks(bundle, finding_factory):
    """Editorial-checks hook for the journalist genre.

    Adapts editorial_journalist.run_editorial_checks into the seam submit.py drives:
    given the bundle and the SAME finding_factory submit uses for the numeric layer,
    return the journalism-editorial Finding list (causation-language,
    hypothesis-before-correlation, robustness-nudge). Severities come from
    editorial_journalist's own SEVERITY table (the policy owner), so the findings are
    byte-for-byte identical to the prior direct call in run_integrity_report.
    """
    return editorial_journalist.run_editorial_checks(bundle, finding_factory)


# The journalist Genre descriptor. No payload_validator (the journalist's payload
# shape is unconstrained beyond the structural checks in submit.py for now).
JOURNALIST_GENRE = genre_core.Genre(
    agent_type=genre_core.DEFAULT_AGENT_TYPE,  # "journalist" — also the registry default
    required_top_level=JOURNALIST_REQUIRED_TOP_LEVEL,
    payload_validator=None,
    editorial_checks=journalist_editorial_checks,
)


# Self-register at import time. Idempotent (last-writer-wins in core.genre.register),
# so repeated imports across tests are safe.
genre_core.register(JOURNALIST_GENRE)
