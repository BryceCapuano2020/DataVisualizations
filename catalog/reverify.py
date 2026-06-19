#!/usr/bin/env python3
"""reverify.py — Re-fetch a bundle's root sources and prove the bundled data
still traces to the same source bytes.

Throughline's promise is "Recomputed, not trusted": the integrity gate recomputes
every charted statistic FROM the rows bundled with a chart. Commit 3a fingerprinted
the RAW fetched source bytes at ingest; 3b threaded a LEAN `source_fingerprint`
({algorithm,digest,bytes,files?,url?,retrieved_at?}) onto each ROOT (non-derived)
dataset's provenance. This is the capstone: a `--reverify` mode that RE-FETCHES each
root source and re-hashes it with the SAME fingerprint helpers, then diffs the
recomputed digest against the bundled one — turning "recomputed" into "recomputed
AND re-fetched against source."

Per ROOT dataset carrying a `source_fingerprint`, the result is one of:
  MATCH    — the live source re-served bytes that reproduce the bundled digest.
  MISMATCH — the live source no longer serves the exact bytes the bundle was built
             from. This is what an auditor wants to know; it is NOT proof of fraud.
             Many public sources legitimately revise (FRED revisions, EDGAR
             refilings), which also produces a MISMATCH — see the message copy below.
  SKIPPED  — nothing to re-verify against, with a reason: derived dataset (no single
             upstream byte payload), no fingerprint, a multi-file fetch whose per-part
             URLs aren't available (no sidecar), or a network/fetch error.

Exit code: NON-ZERO iff ANY root fingerprinted dataset MISMATCHES. SKIPPED is not a
failure (it is clearly reported, not silently passed).

Testability: the core comparison (`reverify_bundle`) is a PURE function of the bundle,
a sidecar lookup, and a re-fetch CALLABLE. The live network call is just the DEFAULT
callable (`default_refetch`, built on catalog.fetch.http_get); tests drive the same
path with injected bytes and never touch the network.

Multi-file fetches: the bundle carries only the order-independent COMBINED digest
(no per-part URLs — those live in the catalog sidecar `<id>.meta.json`). Re-verify
reads the sidecar's `source_fingerprint.parts`, re-fetches each part URL, and
recombines via the SAME `_combine_fingerprints` rule.

Usage:
    python3 catalog/reverify.py <bundle.json> [--json] [--catalog-dir DIR]

Options:
    --json          Emit a machine-readable JSON report to stdout instead of the
                    human summary. Shape: {"ok": bool, "results": [ {...} ... ],
                    "summary": {"match": int, "mismatch": int, "skipped": int}}.
    --catalog-dir   Directory holding the catalog sidecars (<id>.meta.json) used to
                    recover per-part URLs for multi-file fetches. Defaults to
                    catalog/data next to this module.

Stdlib only.
"""

import json
import os
import sys
import urllib.error
from pathlib import Path

# Re-use EVERYTHING from the fetch module — the digest helpers, the combine rule,
# and the live HTTP getter. Do NOT reimplement hashing here.
_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch

DEFAULT_CATALOG_DIR = _HERE / "data"

# Per-dataset result vocabulary.
MATCH = "MATCH"
MISMATCH = "MISMATCH"
SKIPPED = "SKIPPED"

# The MISMATCH explanation. Deliberately ANALYTICAL/factual, never alarmist: a
# mismatch means the live source no longer serves the exact bytes the bundle was
# built from — which is exactly what an auditor wants surfaced — NOT that tampering
# or fraud is proven. Upstream drift (FRED revisions, EDGAR refilings) is expected
# and legitimately produces a mismatch too.
MISMATCH_NOTE = (
    "the live source no longer serves the exact bytes this bundle was built from. "
    "This is expected when the upstream legitimately revises its data (e.g. FRED "
    "revisions, EDGAR refilings); it is NOT by itself proof of tampering — it tells "
    "an auditor the bundle can no longer be reproduced byte-for-byte from the live "
    "source."
)


def _is_derived(ds: dict) -> bool:
    """A dataset is DERIVED iff it carries a non-empty derived_from list."""
    return bool(ds.get("derived_from"))


def default_refetch(url: str) -> bytes:
    """Live re-fetch callable: the default network getter for reverify_bundle.

    Thin wrapper over catalog.fetch.http_get so the live call is isolated from the
    pure comparison logic — tests pass their own callable instead and never hit the
    network. Raises (URLError/HTTPError/ValueError) propagate; reverify_bundle catches
    them and records the dataset as SKIPPED(network error)."""
    return fetch.http_get(url)


def _load_sidecar_parts(ds_id: str, catalog_dir: Path) -> list | None:
    """Return the per-part fingerprint list ({url,digest,...}) for a multi-file
    dataset from its catalog sidecar `<id>.meta.json`, or None if the sidecar (or its
    parts) is unavailable. The bundle deliberately omits `parts` to stay lean, so a
    multi-file re-verify needs the sidecar to recover each part's URL."""
    meta_path = catalog_dir / f"{ds_id}.meta.json"
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    fp = meta.get("source_fingerprint")
    if not isinstance(fp, dict):
        return None
    parts = fp.get("parts")
    if not isinstance(parts, list) or not parts:
        return None
    return parts


def _result(ds_id: str, status: str, *, reason: str = None,
            expected: str = None, recomputed: str = None) -> dict:
    """Build one per-dataset result record (also the --json element shape)."""
    rec = {"dataset_id": ds_id, "status": status}
    if reason is not None:
        rec["reason"] = reason
    if expected is not None:
        rec["expected_digest"] = expected
    if recomputed is not None:
        rec["recomputed_digest"] = recomputed
    return rec


def _reverify_single(ds_id: str, fp: dict, refetch) -> dict:
    """Re-verify a single-payload fetch: re-fetch the recorded url, re-hash with the
    SAME _fingerprint_bytes helper, and diff the digest."""
    url = fp.get("url")
    if not url:
        return _result(ds_id, SKIPPED,
                       reason="no url recorded for a single-file fetch (cannot re-fetch)")
    try:
        raw = refetch(url)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError) as e:
        return _result(ds_id, SKIPPED,
                       reason=f"network error re-fetching {url}: {type(e).__name__}: {e}")
    recomputed = fetch._fingerprint_bytes(raw, url)["digest"]
    expected = fp.get("digest")
    status = MATCH if recomputed == expected else MISMATCH
    return _result(ds_id, status, expected=expected, recomputed=recomputed)


def _reverify_multifile(ds_id: str, fp: dict, parts: list, refetch) -> dict:
    """Re-verify a multi-file fetch: re-fetch each sidecar part URL, re-fingerprint it,
    recombine with the SAME _combine_fingerprints rule, and diff the COMBINED digest."""
    rebuilt = []
    for part in parts:
        url = part.get("url")
        if not url:
            return _result(ds_id, SKIPPED,
                           reason="a sidecar part is missing its url (cannot re-fetch)")
        try:
            raw = refetch(url)
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError) as e:
            return _result(ds_id, SKIPPED,
                           reason=f"network error re-fetching part {url}: "
                                  f"{type(e).__name__}: {e}")
        rebuilt.append(fetch._fingerprint_bytes(raw, url))
    recomputed = fetch._combine_fingerprints(rebuilt)["digest"]
    expected = fp.get("digest")
    status = MATCH if recomputed == expected else MISMATCH
    return _result(ds_id, status, expected=expected, recomputed=recomputed)


def reverify_bundle(bundle: dict, *, refetch=default_refetch,
                    sidecar_parts=None) -> dict:
    """PURE re-verify core: diff each root dataset's bundled fingerprint against a
    freshly re-fetched + re-hashed digest. Network is fully injectable.

    Args:
      bundle:        the parsed Story bundle.
      refetch:       callable(url) -> bytes. Defaults to the live network getter;
                     tests pass an in-memory map. The ONLY seam through which bytes
                     enter, so the comparison logic is exercised without any network.
      sidecar_parts: callable(ds_id) -> list[part] | None for multi-file datasets.
                     Defaults to reading the catalog sidecar in DEFAULT_CATALOG_DIR;
                     tests inject the parts directly.

    Returns a report dict:
      {"ok": bool,                       # False iff any MISMATCH
       "results": [per-dataset record],  # one per dataset, in bundle order
       "summary": {"match", "mismatch", "skipped"}}.

    A dataset is SKIPPED (not failed) when it is derived, carries no fingerprint, is a
    multi-file fetch with no recoverable per-part URLs, or a re-fetch errors. Only a
    digest MISMATCH makes ok False."""
    if sidecar_parts is None:
        sidecar_parts = lambda ds_id: _load_sidecar_parts(ds_id, DEFAULT_CATALOG_DIR)

    results = []
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    for ds in datasets:
        if not isinstance(ds, dict):
            continue
        ds_id = ds.get("id") or "(unnamed)"

        if _is_derived(ds):
            results.append(_result(ds_id, SKIPPED,
                                   reason="derived dataset (re-verified via its root "
                                          "sources, not re-fetched)"))
            continue

        fp = ds.get("source_fingerprint")
        if not isinstance(fp, dict) or not fp.get("digest"):
            results.append(_result(ds_id, SKIPPED,
                                   reason="no source_fingerprint on this root dataset"))
            continue

        # files>1 (or a present `files` with no url) marks a multi-file fetch whose
        # per-part urls live in the sidecar, not the lean bundle record.
        is_multifile = isinstance(fp.get("files"), int) and not fp.get("url")
        if is_multifile:
            parts = sidecar_parts(ds_id)
            if not parts:
                results.append(_result(
                    ds_id, SKIPPED,
                    reason="multi-file fetch but no catalog sidecar parts available to "
                           "recover per-part URLs (the lean bundle omits them by design)"))
                continue
            results.append(_reverify_multifile(ds_id, fp, parts, refetch))
        else:
            results.append(_reverify_single(ds_id, fp, refetch))

    summary = {
        "match": sum(1 for r in results if r["status"] == MATCH),
        "mismatch": sum(1 for r in results if r["status"] == MISMATCH),
        "skipped": sum(1 for r in results if r["status"] == SKIPPED),
    }
    return {"ok": summary["mismatch"] == 0, "results": results, "summary": summary}


def format_report(report: dict) -> str:
    """Render the reverify report as a human-readable summary."""
    lines = []
    lines.append("REVERIFY — re-fetch each root source and diff against the bundle")
    lines.append(f"  digest helper: catalog.fetch._fingerprint_bytes ({fetch.FINGERPRINT_ALGO})")
    lines.append("")
    for r in report["results"]:
        ds_id = r["dataset_id"]
        status = r["status"]
        if status == MATCH:
            lines.append(f"  ✓ {MATCH}    {ds_id}")
        elif status == MISMATCH:
            lines.append(f"  ✗ {MISMATCH} {ds_id} — {MISMATCH_NOTE}")
            lines.append(f"        bundled:    {r.get('expected_digest')}")
            lines.append(f"        re-fetched: {r.get('recomputed_digest')}")
        else:
            lines.append(f"  · {SKIPPED}  {ds_id} — {r.get('reason')}")
    s = report["summary"]
    lines.append("")
    lines.append(f"  summary: {s['match']} match, {s['mismatch']} mismatch, "
                 f"{s['skipped']} skipped")
    if report["ok"]:
        lines.append("  OK — every re-fetchable root source reproduces its bundled digest.")
    else:
        lines.append("  MISMATCH(es) found — the live source(s) no longer reproduce the "
                     "bundled bytes (see notes above).")
    return "\n".join(lines)


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]

    catalog_dir = None
    if "--catalog-dir" in args:
        i = args.index("--catalog-dir")
        try:
            catalog_dir = Path(args[i + 1])
        except IndexError:
            print("ERROR: --catalog-dir requires a directory argument", file=sys.stderr)
            sys.exit(2)
        del args[i:i + 2]

    if not args:
        print(__doc__)
        sys.exit(2)

    bundle_path = args[0]
    try:
        with open(bundle_path, "r", encoding="utf-8") as f:
            bundle = json.load(f)
    except FileNotFoundError:
        print(f"ERROR: bundle file not found: {bundle_path}", file=sys.stderr)
        sys.exit(2)
    except json.JSONDecodeError as e:
        print(f"ERROR: invalid JSON in {bundle_path}: {e}", file=sys.stderr)
        sys.exit(2)

    parts_dir = catalog_dir if catalog_dir is not None else DEFAULT_CATALOG_DIR
    report = reverify_bundle(
        bundle,
        sidecar_parts=lambda ds_id: _load_sidecar_parts(ds_id, parts_dir),
    )

    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))

    # Exit non-zero iff any root fingerprinted dataset MISMATCHED. SKIPPED never fails.
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
