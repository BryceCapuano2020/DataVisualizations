#!/usr/bin/env python3
"""editorial_journalist.py — the JOURNALISM-EDITORIAL layer of the agent's quality gates.

These checks are GENRE-SPECIFIC to the data-journalist: they enforce the "surprising-but-true"
genre's editorial guardrails, NOT a universal property of a number. They are SEPARATE from the
numeric-integrity layer (integrity.py — "a number you did not compute is prose": recompute,
provenance, n-consistency) and from the claim-integrity layer (claim_lint.py — prose must not
upgrade what a CERTIFIED statistic licenses). Those two are universal; this layer encodes the
journalist's editorial policy and so lives in its own module, keeping integrity.run_integrity_checks
genre-neutral.

This module owns four checks (checks 1-3 extracted in place from integrity.py — finding codes,
severities, message text, and triggering logic are PRESERVED byte-for-byte):

  1. causation-language              (fatal)  — the broad "curiosity, not causation" prose ban,
                                                scanned in dek / finding / visual captions.
  2. hypothesis-before-correlation   (warn)   — a shipped statistic with no stated prior is the
                                                genre's main p-hacking risk.
  3. robustness-nudge                (warn)   — a claimed pearson_r with no robustness note.
  4. source-claim-link               (warn)   — a certified stat attributed to a dataset other
                                                than the one its own chart plots, or to a dataset
                                                not shipped at all (ported from market-research).

Delegation contract — this module does NOT import integrity.py (avoids a circular import and keeps
the layer self-contained). Each check appends results via a `finding_factory(check, severity,
message, where) -> Finding` callable supplied by the caller, so the caller's own Finding class is
produced and external behavior is unchanged. The per-check severities are supplied by the caller as
a `severity` mapping (check-name -> "fatal"|"warn"), the single source of policy, so the severities
raised stay byte-for-byte identical to the prior in-integrity policy table.

Stdlib only (runs in the scheduled agent env, no pip).
"""

from core import editorial_common


# Severity per check — the one place the journalism-editorial policy lives (moved here from
# integrity.SEVERITY along with the checks). "fatal" blocks submit; "warn" is advisory unless
# --strict promotes it. run_editorial_checks uses this table by default.
SEVERITY = {
    "causation-language": "fatal",
    "hypothesis-before-correlation": "warn",
    "robustness-nudge": "warn",
    "source-claim-link": "warn",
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
#
# The phrase list and the scanner itself live in the genre-blind core/editorial_common.py
# (single source of truth), so a different genre can reuse the identical scan with its own
# finding code. This module delegates here, supplying the journalist's "causation-language"
# check name and the caller-supplied severity, so the emitted finding is byte-for-byte the same.
# ===========================================================================
# Re-export the canonical phrase list so callers/tests importing it from this module keep working.
CAUSAL_PHRASES = editorial_common.CAUSAL_PHRASES


def check_causation(bundle, findings, finding_factory, severity):
    """Broad causation lint over dek / finding / visual captions. FATAL by default. Delegates the
    per-phrase scan to core.editorial_common.scan_causal_phrases with the journalist's
    "causation-language" check name, so the finding shape is unchanged."""
    editorial_common.scan_causal_phrases(
        bundle.get("dek"), "dek", findings, finding_factory, severity)
    editorial_common.scan_causal_phrases(
        bundle.get("finding"), "finding", findings, finding_factory, severity)
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if isinstance(vis, dict):
            editorial_common.scan_causal_phrases(
                vis.get("caption"), f"visuals[{i}].caption",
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
# Check 4: source -> claim link. A certified badge is recomputed from
# stats.source_dataset_id; if that id is unshipped, or differs from the visual's own
# dataset_id, the number does not measure what the chart plots. WARN by default.
# Ported from market-research (mr-source-claim-link); same severity, same triggers.
# ===========================================================================

def check_source_claim_link(bundle, findings, finding_factory, severity):
    """WARN when a certified stat is attributed to a dataset other than the one its own chart
    plots, or to a dataset not shipped at all.

    The integrity gate recomputes each badge from stats.source_dataset_id, so if that id does not
    resolve to a shipped dataset, or differs from the visual's own dataset_id, the certified number
    does not measure what the chart presents. Absent source_dataset_id is left to the recompute gate
    (and keeps prose-only fixtures clean)."""
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    dataset_ids = {ds.get("id") for ds in datasets if isinstance(ds, dict)}
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if not isinstance(vis, dict):
            continue
        stats = vis.get("stats")
        if not isinstance(stats, dict):
            continue
        sdid = stats.get("source_dataset_id")
        if sdid is None:
            continue  # recompute gate owns absence; nothing to link-check
        where = f"visuals[{i}].stats.source_dataset_id"
        if sdid not in dataset_ids:
            findings.append(finding_factory(
                "source-claim-link", severity,
                f"visual {vis.get('id')!r} stats cite source_dataset_id {sdid!r}, which is not a "
                "shipped dataset. The certified stat must derive from a dataset present in this "
                "bundle.",
                where))
            continue
        vis_dsid = vis.get("dataset_id")
        if _nonempty_str(vis_dsid) and vis_dsid != sdid:
            findings.append(finding_factory(
                "source-claim-link", severity,
                f"visual {vis.get('id')!r} plots dataset {vis_dsid!r} but its certified stat is "
                f"computed from {sdid!r}. The badge and the chart must describe the same source — "
                "a stat on a different series than the one shown reads as a proxy mismatch.",
                where))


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
    check_source_claim_link(bundle, findings, finding_factory, severity["source-claim-link"])

    return findings
