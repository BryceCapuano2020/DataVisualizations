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
Pick your `slug` early and work inside `reports/<slug>/` from the start, via the
genre-neutral helper:

```python
from core.report_workspace import ReportWorkspace
ws = ReportWorkspace.create(slug="your-slug", title="Engagement title", agent_type="consulting")
```

- **Raw inputs → `reports/<slug>/raw/`**, verbatim, with provenance and a content hash —
  fetched files *and* internal/given spreadsheets:
  `ws.register_raw("/path/to/internal.xlsx", source="<client extract / URL / origin>")`.
- **Your scripts → `reports/<slug>/scripts/`**, each with a one-line purpose:
  `ws.register_script("derive_margins.py", purpose="…")`.
- The manifest (`reports/<slug>/manifest.json`) is the auditable index the helper keeps
  current. The certified bundle is copied in and the manifest finalized automatically on a
  successful submit — you do not hand-write it. If the slug changes, `ws.rename("new-slug")`
  moves the folder and keeps the manifest consistent.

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
