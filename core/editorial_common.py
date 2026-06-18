#!/usr/bin/env python3
"""editorial_common.py — the SHARED editorial causal-phrase scanner.

This module owns the single source of truth for the BROAD "curiosity, not causation" prose
ban: the canonical list of banned causal phrases and the scanner that flags each one. It is
GENRE-BLIND — it encodes no genre policy of its own (the check name and severity are supplied
by the caller), so any genre's editorial layer can reuse the exact same word-boundary,
case-insensitive, per-phrase scan with its own finding code. The journalist's editorial layer
(agents/journalist/editorial_journalist.py) delegates its causation-language check here; a
market-research genre's honesty lint reuses the same scanner with its own check name.

This is DISTINCT from core/claim_lint.py's bans: those are badge-scoped (mediation /
categorical-causal language, fired only inside a decomposition story) and police whether prose
overclaims a CERTIFIED statistic. This module's ban is the broad editorial sweep over free prose
(dek / finding / captions), independent of any badge.

Delegation contract — the scanner appends results via a `finding_factory(check, severity,
message, where) -> Finding` callable supplied by the caller, so the caller's own Finding class is
produced and external behavior is unchanged. Lives in core/ and so imports NOTHING from agents/*.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import re
from datetime import datetime


def is_rfc3339(value) -> bool:
    """True iff value is a parseable RFC3339 datetime string — the single source of
    truth for the as_of / timestamp check shared by a genre's structural payload
    validator and its editorial as-of lint.

    Accepts a trailing 'Z' (UTC) by normalizing it to '+00:00' before handing the
    string to datetime.fromisoformat (which, on older stdlib, does not accept 'Z').
    Any parse failure (wrong type, garbage text) returns False rather than raising.
    """
    if not isinstance(value, str) or value.strip() == "":
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except (ValueError, TypeError):
        return False


# Canonical banned causal phrases — the single source of truth. A correlation is a fact; an
# explanation is prose. Matched case-insensitively on word boundaries by the scanner below.
CAUSAL_PHRASES = [
    "because",
    "due to",
    "driven by",
    "leads to",
    "leading to",
    "causes",
    "caused by",
    "results in",
    "suggesting",
    "as a result of",
    "thanks to",
]

# Precompiled word-boundary patterns for each banned phrase (case-insensitive).
CAUSAL_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in CAUSAL_PHRASES
]


def scan_causal_phrases(text, where, findings, finding_factory, severity,
                        check="causation-language"):
    """Scan `text` for banned causal phrases, appending one finding per matched phrase.

    The check name and severity are parameters so any genre's editorial layer can reuse this
    scan with its own finding code; `check` defaults to "causation-language" to reproduce the
    journalist's exact finding. Matching is word-boundary and case-insensitive. Non-string or
    empty `text` is a clean no-op. Findings are produced via `finding_factory(check, severity,
    message, where) -> Finding` so the caller's native Finding class is used.
    """
    if not isinstance(text, str) or not text:
        return
    for phrase, pat in CAUSAL_PATTERNS:
        if pat.search(text):
            findings.append(finding_factory(
                check, severity,
                f"banned causal phrase {phrase!r} found. A correlation is a fact; an "
                "explanation is prose. State what the data shows, not why.",
                where,
            ))
