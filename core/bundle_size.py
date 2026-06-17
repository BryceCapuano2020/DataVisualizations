#!/usr/bin/env python3
"""bundle_size.py — Single source of truth for the Story-bundle POST-size guard.

The API server rejects a POST body over 2 MiB
(internal/api/api.go: http.MaxBytesReader(... 2<<20)) with HTTP 413. To catch an
oversized bundle BEFORE the POST — and during submit.py --dry-run self-validation —
both the builder (core/bundle_builder.py) and the submitter (agents/journalist/submit.py) need the
same constants, per-dataset sizing, serialized-size measure, and over-cap guidance.

This logic used to be copy-pasted across those two modules ("duplicated ... to avoid
an import cycle"). It now lives here. This is a STDLIB-ONLY LEAF module: it depends on
neither caller, so importing it from both introduces no import cycle.

Public API:
    MAX_BUNDLE_BYTES        — the hard server cap (2 MiB)
    SOFT_BUNDLE_BYTES       — fail just under the cap (headroom for JSON framing)
    compact_bytes(obj)      — smallest measure: compact JSON, UTF-8 bytes
    serialized_post_bytes(bundle) — bytes as submit.py POSTs it (default separators)
    largest_datasets(datasets, top=3) — per-dataset compact-JSON sizes, biggest first
    oversize_message(total_bytes, datasets) — friendly, actionable over-cap guidance
"""

import json

# The hard server cap. The API server rejects a POST body over 2 MiB
# (internal/api/api.go: http.MaxBytesReader(... 2<<20)) with HTTP 413.
MAX_BUNDLE_BYTES = 2 << 20                       # the hard server cap (2 MiB)

# Fail a touch BELOW the cap so the agent gets a friendly, actionable message naming the
# largest datasets instead of a mystery HTTP 413 at submit time. SOFT leaves headroom for
# the few bytes of JSON framing submit.py adds (it serializes with default separators, not
# compact), so our own framing still fits the server's decode at the same cap.
SOFT_BUNDLE_BYTES = int(1.9 * (1 << 20))         # fail here, just under the cap


def compact_bytes(obj):
    """Serialize `obj` the way the size guard measures it: compact JSON, UTF-8 bytes.
    This is the smallest a json.dumps of the bundle can be, so the guard is conservative
    (the server's own decode of submit.py's slightly-larger framing fails at the same cap)."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def serialized_post_bytes(bundle):
    """Byte size of the bundle as submit.py POSTs it (json.dumps default separators).
    This is what the server's MaxBytesReader measures against the 2 MiB cap."""
    return len(json.dumps(bundle).encode("utf-8"))


def largest_datasets(datasets, top=3):
    """Return up to `top` (id, row_count, approx_bytes) tuples, biggest by bytes first.

    Takes a DATASETS LIST and tolerates non-dict entries. approx_bytes is the compact-JSON
    size of that dataset object alone — the per-dataset contribution to the POST body — so
    the over-cap message can name the real culprits."""
    sized = []
    for ds in datasets or []:
        if not isinstance(ds, dict):
            continue
        rows = ds.get("rows")
        n = len(rows) if isinstance(rows, list) else 0
        sized.append((ds.get("id"), n, len(compact_bytes(ds))))
    sized.sort(key=lambda t: t[2], reverse=True)
    return sized[:top]


def oversize_message(total_bytes, datasets):
    """Friendly, actionable over-cap message: the size, the cap, the three largest
    datasets, and the single-year fix. Takes a DATASETS LIST."""
    mib = total_bytes / (1 << 20)
    lines = [
        f"bundle is {mib:.2f} MiB serialized — over the {MAX_BUNDLE_BYTES / (1 << 20):.0f} MiB "
        "API POST cap (the server returns HTTP 413).",
        "Largest datasets (by serialized bytes):",
    ]
    for ds_id, n, b in largest_datasets(datasets):
        lines.append(f"    - {ds_id!r}: {n} rows, ~{b / (1 << 20):.2f} MiB")
    lines.append(
        "Fix: ship a single-year cross-section. Pass year= to the helper "
        "(add_derived_join / add_regression / add_residual_plot / add_typology), or "
        "add_catalog_dataset(id, year=YYYY). The helpers DEFAULT to trimming scaffolding "
        "parents to your story year; pre-add a parent full (no year) ONLY for a multi-year "
        "trend beat."
    )
    return "\n".join(lines)
