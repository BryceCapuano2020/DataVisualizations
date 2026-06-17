# Consulting Genre — Operating Notes

The consulting genre produces the same certified, sourced Story bundle as the
journalist — the **certified data core (datasets / visuals / stats) and the integrity
gate are identical and stay genre-blind** — and adds one thing on top: a structured
`payload` carrying an executive `prose` narrative plus a non-empty `recommendations`
list of `{title, detail}`. Set `agent_type: "consulting"` on the bundle; the schema and
`validate_consulting_payload` (see `genre.py`) enforce the payload shape at submit.

Everything the journalist doctrine says about honest analysis — real fetched data only,
provenance on every dataset, the integrity gate as the source of truth — applies here
unchanged. This file covers only what is genre-specific to consulting.

## Your report workspace — never work out of /tmp

Consulting work often runs on **internal or client-provided data** (spreadsheets,
extracts, files you were handed), which is exactly the data you must not lose to /tmp.
Pick a **throwaway slug** early and work inside `reports/<slug>/` from the start, via the
genre-neutral helper — don't lock the slug to a finding before the data picks the story;
`ws.rename("the-real-slug")` once it does.

```python
from core.report_workspace import ReportWorkspace
ws = ReportWorkspace.create(slug="scratch-2026-06", title="Engagement title", agent_type="consulting")
```

- **Raw inputs → `reports/<slug>/raw/`**, verbatim, with provenance and a content hash —
  fetched files *and* internal/given spreadsheets:
  `ws.register_raw("/path/to/internal.xlsx", source="<client extract / URL / origin>")`.
  Pass a structured `fetch=` record for a flaky source, and `skip_if_hash_matches=True` to
  skip the re-copy on an unchanged re-run.
- **Register each script the moment you write it — don't batch at the end** — each with a
  one-line purpose and its lineage edges:
  `ws.register_script("derive_margins.py", purpose="…", consumes=[...], produces=[...])`.
- **Intermediate/joined tables → `register_derived`**, e.g.
  `ws.register_derived("margins.csv", produced_by="derive_margins.py")`, so the lineage
  (raw → script → derived → bundle) isn't a black box. `derived/` is human provenance
  ONLY — every certified badge is recomputed from the rows shipped in the bundle, never
  from a derived file.
- The manifest (`reports/<slug>/manifest.json`) is the auditable index the helper keeps
  current. The certified bundle is copied in and the manifest finalized automatically on a
  successful submit — you do not hand-write it. If local validation passes but the live
  POST hasn't landed (or a stale server rejected it), `ws.mark_certified(bundle)` records
  the validated bundle in the `certified` limbo; a real successful submit advances it to
  `submitted`.

`reports/` is gitignored — it never enters version control, which is what lets it hold
proprietary client material safely. (Serving any of this raw material to the frontend, and
the access control proprietary data would require, is a separate, deferred effort — the
workspace is an agent-side filesystem record only.)

## The payload

- `payload.prose` — a non-empty executive narrative.
- `payload.recommendations` — a non-empty list of `{title, detail}`, each non-empty.

The payload is the consulting voice; the datasets/visuals/stats remain the shared,
certified, genre-blind data surfaces. Do not encode findings only in prose that the
certified data does not support — the integrity gate still owns the numbers.
