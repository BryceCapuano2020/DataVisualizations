#!/usr/bin/env python3
"""editorial_journalist.py — the JOURNALISM-EDITORIAL layer of the agent's quality gates.

These checks are GENRE-SPECIFIC to the data-journalist: they enforce the "surprising-but-true"
genre's editorial guardrails, NOT a universal property of a number. They are SEPARATE from the
numeric-integrity layer (integrity.py — "a number you did not compute is prose": recompute,
provenance, n-consistency) and from the claim-integrity layer (claim_lint.py — prose must not
upgrade what a CERTIFIED statistic licenses). Those two are universal; this layer encodes the
journalist's editorial policy and so lives in its own module, keeping integrity.run_integrity_checks
genre-neutral.

This module owns three checks (extracted in place from integrity.py — finding codes, severities,
message text, and triggering logic are PRESERVED byte-for-byte):

  1. causation-language              (fatal)  — the broad "curiosity, not causation" prose ban,
                                                scanned in dek / finding / visual captions.
  2. hypothesis-before-correlation   (warn)   — a shipped statistic with no stated prior is the
                                                genre's main p-hacking risk.
  3. robustness-nudge                (warn)   — a claimed pearson_r with no robustness note.

Delegation contract — this module does NOT import integrity.py (avoids a circular import and keeps
the layer self-contained). Each check appends results via a `finding_factory(check, severity,
message, where) -> Finding` callable supplied by the caller, so the caller's own Finding class is
produced and external behavior is unchanged. The per-check severities are supplied by the caller as
a `severity` mapping (check-name -> "fatal"|"warn"), the single source of policy, so the severities
raised stay byte-for-byte identical to the prior in-integrity policy table.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import re


# Severity per check — the one place the journalism-editorial policy lives (moved here from
# integrity.SEVERITY along with the checks). "fatal" blocks submit; "warn" is advisory unless
# --strict promotes it. run_editorial_checks uses this table by default.
SEVERITY = {
    "causation-language": "fatal",
    "hypothesis-before-correlation": "warn",
    "robustness-nudge": "warn",
}


# ===========================================================================
# Check 1: causation language lint. A correlation is a fact; an explanation is prose.
# These phrases, matched case-insensitively on word boundaries, are BANNED in
# dek / finding / visual captions. FATAL by default (preserves the site's
# no-causation guardrail). Edit this list to change what is banned.
#
# NOTE — this is the BROAD genre ban. It is distinct from the badge-scoped
# mediation-language / categorical-causal-language bans (claim_lint.py), which police
# whether prose overclaims a CERTIFIED decomposition statistic and are genre-neutral.
# ===========================================================================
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
_CAUSAL_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in CAUSAL_PHRASES
]


def _scan_causal(text, where, findings, finding_factory, severity):
    if not isinstance(text, str) or not text:
        return
    for phrase, pat in _CAUSAL_PATTERNS:
        if pat.search(text):
            findings.append(finding_factory(
                "causation-language", severity,
                f"banned causal phrase {phrase!r} found. A correlation is a fact; an "
                "explanation is prose. State what the data shows, not why.",
                where,
            ))


def check_causation(bundle, findings, finding_factory, severity):
    """Broad causation lint over dek / finding / visual captions. FATAL by default."""
    _scan_causal(bundle.get("dek"), "dek", findings, finding_factory, severity)
    _scan_causal(bundle.get("finding"), "finding", findings, finding_factory, severity)
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if isinstance(vis, dict):
            _scan_causal(vis.get("caption"), f"visuals[{i}].caption",
                         findings, finding_factory, severity)


# ===========================================================================
# Check 2: hypothesis before correlation (anti p-hacking).
# ===========================================================================

def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


def check_hypothesis_before_correlation(bundle, findings, finding_factory, severity):
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    ships_stats = any(isinstance(v, dict) and isinstance(v.get("stats"), dict) for v in visuals)
    if not ships_stats:
        return
    has_expectation = _nonempty_str(bundle.get("expectation"))
    has_finding = _nonempty_str(bundle.get("finding"))
    if not has_expectation:
        extra = "" if has_finding else " (and no 'finding' either)"
        findings.append(finding_factory(
            "hypothesis-before-correlation", severity,
            "A statistic (Visual.stats) is shipped but the story states no 'expectation' "
            f"— the prior the structure/finding was tested against{extra}. This is the "
            "genre's main integrity risk (p-hacking): state the prior BEFORE the result. A "
            "flat/structure prior is fine (e.g. 'we expected no clear groups' or 'no "
            "relationship'); it need not be a single bivariate reversal — but some stated "
            "prior must exist, or the result reads as a fishing expedition.",
            "(root)",
        ))


# ===========================================================================
# Check 3: robustness nudge (r present, no robustness note). Scoped per-visual to any
# stats badge carrying a pearson_r. Loose correlations need a robustness check stated.
# ===========================================================================

def check_robustness_nudge(bundle, findings, finding_factory, severity):
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if not isinstance(vis, dict):
            continue
        stats = vis.get("stats")
        if not isinstance(stats, dict):
            continue
        claimed_r = stats.get("pearson_r")
        where = f"visuals[{i}].stats"
        if claimed_r is not None and not _nonempty_str(stats.get("robustness")):
            findings.append(finding_factory(
                "robustness-nudge", severity,
                "stats.pearson_r is present without a 'robustness' note. Loose correlations "
                "need one — report a drop-top-outlier and/or log check (see catalog/join.py's "
                "pearson_r_drop_extreme / pearson_r_log).",
                where,
            ))


# ===========================================================================
# Entry point — the journalist composition calls this alongside integrity (now
# genre-neutral) and critique so the UNION of findings is unchanged.
# ===========================================================================

def run_editorial_checks(bundle, finding_factory, severity=None):
    """Run the journalism-editorial checks over a (already structurally-valid) bundle.

    Appends to and returns a list of findings produced via `finding_factory`. `severity` is a
    mapping (check-name -> "fatal"|"warn"); when omitted it defaults to this module's SEVERITY
    table (the policy owner), so the severities raised match the prior in-integrity policy table
    byte-for-byte. Safe to call on legacy bundles that lack the optional fields — a clean no-op for
    them.
    """
    if severity is None:
        severity = SEVERITY
    findings = []
    if not isinstance(bundle, dict):
        return findings

    check_causation(bundle, findings, finding_factory, severity["causation-language"])
    check_hypothesis_before_correlation(
        bundle, findings, finding_factory, severity["hypothesis-before-correlation"])
    check_robustness_nudge(bundle, findings, finding_factory, severity["robustness-nudge"])

    return findings
