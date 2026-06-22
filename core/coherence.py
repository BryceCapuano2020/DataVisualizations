#!/usr/bin/env python3
"""coherence.py — narrative-spine integrity gate for Story bundles.

This is the STRUCTURAL layer, sibling to integrity.py (numbers) and critique.py
(editorial meaning). Where integrity asks "is this number real?" and critique asks
"is this finding worth telling?", coherence asks "do the parts hang together on one
narrative spine?" — every chart attaches to a beat, every beat earns a chart, every
cited source does work, and a story that cites many sources actually JOINS them.

It is genre-NEUTRAL and a strict NO-OP unless the bundle declares a top-level `spine`,
so existing stories and genres are untouched: run_coherence_checks returns [] the moment
`spine` is absent.

The spine contract (authored elsewhere; we only read dict keys):
    bundle["spine"] = {"thesis": str,
                       "beats": [{"id": str, "question": str, "claim"?: str}, ...]}
    each visual MAY carry visual["beat_id"] referencing a beat id.

Public API (mirrors integrity.py / critique.py so the layers feel like siblings):

    findings = run_coherence_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check, .severity ("fatal"|"warn"), .message, .where. Severities are
FIXED in the SEVERITY table so the policy is auditable in one place; --strict at the
submit.py layer promotes warnings to fatal uniformly.

CLI (build-time PREVIEW — mirrors render_lint.py / critique.py):

    python3 core/coherence.py [--strict] [--json] <bundle.json>

so a journalist can preview coherence at BUILD time instead of discovering failures
only at submit. The CLI also prints a source-IDENTITY diagnostic — each dataset id ->
its resolved (publisher, source_url) tuple — making the convergence / thin-synthesis
identity model visible: a fragmented publisher (e.g. "OWID ; World Bank") shows up as a
DISTINCT identity from a clean "OWID", which is exactly what breaks those two checks.

Exit codes (same convention as render_lint.py):
    0  No blocking finding (clean, or only warnings/advisories without --strict).
    1  At least one blocking finding (a fatal, or a warn under --strict), or a
       usage/file/JSON error.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import json
import sys


class Finding:
    """A single coherence result. Structurally IDENTICAL to integrity.Finding /
    render_lint.Finding (same slots, same is_fatal semantics) so the three checkers
    report uniformly and submit's fatal/warn partition stays consistent. Defined
    locally — not imported from core.integrity — so the module runs both as a package
    import AND as a bare `python3 core/coherence.py` script (where `core` is not on the
    path), mirroring render_lint.py."""

    __slots__ = ("check", "severity", "message", "where")

    def __init__(self, check, severity, message, where=""):
        self.check = check
        self.severity = severity
        self.message = message
        self.where = where

    def is_fatal(self, strict=False):
        if self.severity == "fatal":
            return True
        return strict and self.severity == "warn"

    def __repr__(self):
        loc = f" @ {self.where}" if self.where else ""
        return f"[{self.severity}] {self.check}{loc}: {self.message}"

# ---------------------------------------------------------------------------
# POLICY — severity per check (the one place policy lives). "fatal" hard-blocks
# submit; "warn" is advisory unless --strict promotes it. Construct every finding
# through this table so the strict-promotion stays uniform.
# ---------------------------------------------------------------------------
SEVERITY = {
    "coherence-dangling-beat": "fatal",   # a visual points at a beat that does not exist
    "coherence-orphan-visual": "warn",    # a chart with no beat — not on the spine
    "coherence-empty-beat": "warn",       # a beat no chart answers
    "coherence-orphan-source": "warn",    # a cited root source doing no work
    "coherence-thin-synthesis": "warn",   # many sources cited, none joined
    "coherence-shallow-beat": "warn",     # a non-first beat is a lone bare display chart
    "coherence-no-convergence": "warn",   # a 4+ beat spine never reconnects its threads
}

# A bundle citing at least this many distinct root sources, while joining none, is
# breadth-without-synthesis (charting sources side by side instead of joining them).
THIN_SYNTHESIS_MIN_SOURCES = 5

# Only spines this large are expected to converge; a focused 2-3 beat story never is.
CONVERGENCE_MIN_BEATS = 4


# ---------------------------------------------------------------------------
# Bundle accessors (defensive — any field may be missing/malformed).
# ---------------------------------------------------------------------------

def _visuals(bundle):
    v = bundle.get("visuals")
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _datasets(bundle):
    d = bundle.get("datasets")
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def _beat_ids(spine):
    beats = spine.get("beats") if isinstance(spine.get("beats"), list) else []
    return {b["id"] for b in beats if isinstance(b, dict) and isinstance(b.get("id"), str)}


def _dataset_by_id(bundle, dataset_id):
    for ds in _datasets(bundle):
        if ds.get("id") == dataset_id:
            return ds
    return None


# ---------------------------------------------------------------------------
# Source-identity lineage. MIRRORS agents/journalist/critique.py
# (_source_identity / _root_datasets / _distinct_root_sources) so source-counting
# is consistent across gates. Re-implemented locally rather than imported because
# critique.py lives under agents/ and core must NOT depend on a genre module.
# ---------------------------------------------------------------------------

def _root_datasets(bundle, dataset_id, _seen=None):
    """Resolve a dataset to the root (non-derived) datasets feeding it, walking
    `derived_from`. A dataset with no derived_from is its own root; cycles/dangling
    ids are tolerated (an unknown id resolves to itself)."""
    if _seen is None:
        _seen = set()
    if dataset_id in _seen:
        return set()
    _seen.add(dataset_id)
    ds = _dataset_by_id(bundle, dataset_id)
    parents = ds.get("derived_from") if isinstance(ds, dict) else None
    if not isinstance(parents, list) or not parents:
        return {dataset_id}
    roots = set()
    for p in parents:
        if isinstance(p, str):
            roots |= _root_datasets(bundle, p, _seen)
    return roots or {dataset_id}


def _source_identity(bundle, dataset_id):
    """Identity of a dataset's original source: (publisher, source_url) lowercased,
    falling back to the dataset id when neither is declared. Two datasets sharing
    publisher AND url are the same original source."""
    ds = _dataset_by_id(bundle, dataset_id)
    if not isinstance(ds, dict):
        return (dataset_id,)
    pub = ds.get("publisher") if isinstance(ds.get("publisher"), str) else ""
    url = ds.get("source_url") if isinstance(ds.get("source_url"), str) else ""
    pub, url = pub.strip().lower(), url.strip().lower()
    return (pub, url) if (pub or url) else (dataset_id,)


# ---------------------------------------------------------------------------
# Spine wiring: beat_id ↔ visual ↔ source coverage.
# ---------------------------------------------------------------------------

def _check_beat_wiring(bundle, spine, findings):
    """coherence-dangling-beat (fatal): a visual's beat_id matches no beat.
    coherence-orphan-visual (warn): a visual carries no beat_id at all.
    coherence-empty-beat (warn): a beat no visual references."""
    beat_ids = _beat_ids(spine)
    referenced = set()
    for v in _visuals(bundle):
        where = v.get("id") if isinstance(v.get("id"), str) else ""
        beat_id = v.get("beat_id")
        if not isinstance(beat_id, str) or not beat_id:
            findings.append(Finding(
                "coherence-orphan-visual", SEVERITY["coherence-orphan-visual"],
                "visual carries no beat_id — every chart should attach to a spine beat so "
                "the reader knows which question it answers. Add visual.beat_id.",
                where,
            ))
            continue
        referenced.add(beat_id)
        if beat_id not in beat_ids:
            findings.append(Finding(
                "coherence-dangling-beat", SEVERITY["coherence-dangling-beat"],
                f"visual.beat_id {beat_id!r} does not match any spine beat — the chart points "
                f"at a beat that does not exist. Fix the id or add the beat to spine.beats.",
                where,
            ))

    for beat_id in sorted(beat_ids - referenced):
        findings.append(Finding(
            "coherence-empty-beat", SEVERITY["coherence-empty-beat"],
            f"spine beat {beat_id!r} is answered by no visual — every beat should earn a chart. "
            f"Attach a visual to it (visual.beat_id) or drop the beat.",
            beat_id,
        ))


def _check_orphan_sources(bundle, findings):
    """coherence-orphan-source (warn): a ROOT dataset (not in any other dataset's
    derived_from) whose id is no visual's dataset_id and which feeds no visual
    transitively (no visual's dataset derives from it). A cited source doing no work."""
    datasets = _datasets(bundle)
    ids = [ds["id"] for ds in datasets if isinstance(ds.get("id"), str)]

    # Roots = datasets nobody derives from.
    derived_parents = set()
    for ds in datasets:
        parents = ds.get("derived_from")
        if isinstance(parents, list):
            derived_parents.update(p for p in parents if isinstance(p, str))
    roots = [did for did in ids if did not in derived_parents]

    # Every dataset ANY visual binds, plus the roots it traces back to via lineage.
    working = set()
    for v in _visuals(bundle):
        did = v.get("dataset_id")
        if isinstance(did, str):
            working.add(did)
            working |= _root_datasets(bundle, did)

    for did in roots:
        if did not in working:
            findings.append(Finding(
                "coherence-orphan-source", SEVERITY["coherence-orphan-source"],
                f"root dataset {did!r} is cited but does no work — no visual binds it and "
                f"nothing derives from it. Wire it into a visual/derived join, or drop the "
                f"source so the spine doesn't cite data it never uses.",
                did,
            ))


def _check_thin_synthesis(bundle, findings):
    """coherence-thin-synthesis (warn, once): the bundle cites many distinct root
    sources (>= THIN_SYNTHESIS_MIN_SOURCES) but no visual draws on a genuinely
    multi-source joined dataset (none whose derived_from resolves to >= 2 distinct
    root sources). Breadth without synthesis — charting sources, not joining them."""
    datasets = _datasets(bundle)
    distinct_sources = {
        _source_identity(bundle, ds["id"])
        for ds in datasets if isinstance(ds.get("id"), str)
    }
    if len(distinct_sources) < THIN_SYNTHESIS_MIN_SOURCES:
        return

    for v in _visuals(bundle):
        did = v.get("dataset_id")
        if not isinstance(did, str):
            continue
        roots = _root_datasets(bundle, did)
        if len({_source_identity(bundle, r) for r in roots}) >= 2:
            return  # at least one visual joins multiple sources — real synthesis.

    findings.append(Finding(
        "coherence-thin-synthesis", SEVERITY["coherence-thin-synthesis"],
        f"the bundle cites {len(distinct_sources)} distinct sources but joins none — every "
        f"visual draws on a single source. Breadth is not synthesis: JOIN sources into shared "
        f"panels (derived_from on a common key) so the spine relates them, instead of charting "
        f"each source separately.",
    ))


def _check_shallow_beats(bundle, spine, findings):
    """coherence-shallow-beat (warn): a non-FIRST beat carried by exactly one visual
    that is a bare display chart — no stats badge (no certified analytical cut) and a
    dataset bound DIRECTLY to a raw root (no derivation). A derived dataset (join, cluster
    typology, change-point/segmented series) is itself an analytical cut and is NOT shallow;
    only a raw-root display with no badge is. Vertical depth: every beat past the
    establishing one should earn a second lens, an analytical cut, or a derived device.
    The first beat is the deliberate context/establishing beat and is always exempt. Fires
    at most once per shallow beat; a no-op without `beats` (no first-beat exemption)."""
    beats = spine.get("beats") if isinstance(spine.get("beats"), list) else []
    beat_ids = [b["id"] for b in beats
                if isinstance(b, dict) and isinstance(b.get("id"), str)]
    if len(beat_ids) < 2:
        return  # nothing past the exempt first beat.

    # Map each beat to the visuals referencing it.
    by_beat = {}
    for v in _visuals(bundle):
        bid = v.get("beat_id")
        if isinstance(bid, str):
            by_beat.setdefault(bid, []).append(v)

    for beat_id in beat_ids[1:]:  # first beat is always exempt.
        vis = by_beat.get(beat_id, [])
        if len(vis) != 1:
            continue  # 0 visuals = empty-beat's concern; 2+ = deep by construction.
        v = vis[0]
        stats = v.get("stats")
        if isinstance(stats, dict) and stats.get("relationship"):
            continue  # a certified analytical cut — not shallow.
        ds = _dataset_by_id(bundle, v.get("dataset_id"))
        derived = ds.get("derived_from") if isinstance(ds, dict) else None
        if isinstance(derived, list) and derived:
            continue  # a derived device (join/typology/change-point) — not shallow.
        findings.append(Finding(
            "coherence-shallow-beat", SEVERITY["coherence-shallow-beat"],
            f"spine beat {beat_id!r} is a lone display chart with no second lens, "
            f"analytical cut, or join — past the establishing beat, deepen it with a "
            f"second visual (another lens on the same question), a certified stats cut, "
            f"or a cross-source join.",
            beat_id,
        ))


def _check_convergence(bundle, spine, findings):
    """coherence-no-convergence (warn, once): an ambitious spine (>= CONVERGENCE_MIN_BEATS
    beats) where NO beat reconnects the threads. A beat "converges" when its source-identity
    set shares >= 1 source identity with at least 2 OTHER beats — a hub touching multiple
    threads (a payoff/synthesis beat). Source IDENTITY (not raw dataset id) is used so a join
    deriving from another beat's source counts as sharing, mirroring _check_thin_synthesis.
    A no-op below threshold; fires at most once for the whole bundle."""
    beats = spine.get("beats") if isinstance(spine.get("beats"), list) else []
    beat_ids = [b["id"] for b in beats
                if isinstance(b, dict) and isinstance(b.get("id"), str)]
    if len(beat_ids) < CONVERGENCE_MIN_BEATS:
        return  # a focused 2-3 beat story is never expected to converge.

    # Source-identity set per beat: union over its visuals' root-dataset identities.
    by_beat = {}
    for v in _visuals(bundle):
        bid = v.get("beat_id")
        did = v.get("dataset_id")
        if isinstance(bid, str) and isinstance(did, str):
            ids = {_source_identity(bundle, r) for r in _root_datasets(bundle, did)}
            by_beat.setdefault(bid, set()).update(ids)

    # A beat converges if it shares >= 1 source identity with >= 2 other beats.
    for bid in beat_ids:
        srcs = by_beat.get(bid)
        if not srcs:
            continue  # no visuals/sources — cannot be a hub.
        shared = sum(1 for other in beat_ids
                     if other != bid and srcs & by_beat.get(other, set()))
        if shared >= 2:
            return  # a converging hub exists — the threads reconnect.

    findings.append(Finding(
        "coherence-no-convergence", SEVERITY["coherence-no-convergence"],
        f"the spine's {len(beat_ids)} beats stay parallel — no beat draws on the data of 2+ "
        f"other beats, so the threads never reconnect into one joined claim. Add a "
        f"convergence/payoff beat that JOINS entities from earlier beats (or confirm the "
        f"throughline is genuinely a single focused population).",
    ))


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def run_coherence_checks(bundle):
    """Run the narrative-spine integrity checks. Returns list[Finding]. A strict
    NO-OP (returns []) unless the bundle declares a top-level `spine`, so genres
    without a spine are untouched. Severity comes from the SEVERITY table; callers
    decide blocking via Finding.is_fatal(strict)."""
    if not isinstance(bundle, dict):
        return []
    spine = bundle.get("spine")
    if not spine or not isinstance(spine, dict):
        return []

    findings = []
    _check_beat_wiring(bundle, spine, findings)
    _check_orphan_sources(bundle, findings)
    _check_thin_synthesis(bundle, findings)
    _check_shallow_beats(bundle, spine, findings)
    _check_convergence(bundle, spine, findings)
    return findings


# ---------------------------------------------------------------------------
# Source-identity diagnostic — makes the convergence / thin-synthesis identity
# model VISIBLE. Two datasets are the same source iff BOTH publisher AND url match
# (_source_identity), so a fragmented publisher silently becomes a DISTINCT identity
# and breaks both checks. This surfaces every dataset's resolved tuple so that's
# discoverable at build time instead of by reading the source.
# ---------------------------------------------------------------------------

def source_identity_report(bundle):
    """List of (dataset_id, identity_tuple) for every dataset, in declared order.
    `identity_tuple` is exactly what _source_identity resolves: a (publisher, url)
    pair (lowercased) or a (dataset_id,) fallback when neither is declared. Two
    datasets sharing an identity tuple are ONE source for convergence/thin-synthesis;
    distinct tuples are distinct sources. Importable so callers/tests can read the
    resolved model directly."""
    out = []
    for ds in _datasets(bundle):
        did = ds.get("id")
        if isinstance(did, str):
            out.append((did, _source_identity(bundle, did)))
    return out


# ---------------------------------------------------------------------------
# CLI / reporting (mirrors render_lint.py — same severity semantics & exit codes).
# ---------------------------------------------------------------------------

def _print_identity_diagnostic(bundle):
    """Print each dataset id -> its resolved source identity, plus the distinct count.
    Compact, so a fragmented publisher is visibly a separate identity."""
    report = source_identity_report(bundle)
    if not report:
        return
    distinct = {ident for _, ident in report}
    print(f"\n  SOURCE IDENTITY ({len(distinct)} distinct of {len(report)} dataset(s)) "
          f"— two datasets are ONE source iff publisher AND url match:")
    for did, ident in report:
        print(f"    {did} -> {ident}")


def _print_report(findings, strict):
    fatal = [f for f in findings if f.is_fatal(strict)]
    warn = [f for f in findings if f.severity == "warn" and not f.is_fatal(strict)]

    print("COHERENCE PREVIEW (narrative-spine integrity)")
    print("  Every chart on a beat, every beat earns a chart, every source does work, "
          "many sources JOIN.")
    if not findings:
        print("  Clean — the parts hang together on one spine (or no spine declared: no-op).")
        return

    if fatal:
        print(f"\n  {len(fatal)} blocking finding(s):\n")
        for f in fatal:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    x [{f.check}]{loc}: {f.message}")
    if warn:
        print(f"\n  {len(warn)} warning(s) (use --strict to promote to fatal):\n")
        for f in warn:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ! [{f.check}]{loc}: {f.message}")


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

    findings = run_coherence_checks(bundle)

    if as_json:
        payload = {
            "bundle": bundle_path,
            "findings": [
                {"check": f.check, "severity": f.severity, "message": f.message,
                 "where": f.where, "fatal": f.is_fatal(strict)}
                for f in findings
            ],
            "source_identity": [
                {"dataset_id": did, "identity": list(ident)}
                for did, ident in source_identity_report(bundle)
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"Coherence preview: {bundle_path}\n")
        _print_report(findings, strict)
        # Always show the identity model — it explains convergence/thin-synthesis and is
        # cheap context even on a clean run.
        _print_identity_diagnostic(bundle)

    fatal = [f for f in findings if f.is_fatal(strict)]
    if fatal:
        if not as_json:
            print(f"\nCOHERENCE: {len(fatal)} blocking finding(s) — fix before submit.")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
