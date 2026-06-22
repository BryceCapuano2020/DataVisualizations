# Agent Header — shared operating doctrine (binding, genre-neutral)

This is the **single source** of the operating rules that apply to **every** authoring agent in
this pipeline, regardless of genre. Each genre's `PROMPT.md` points here and is bound by it **in
full**. A genre file adds only its own **editorial** doctrine and genre-specific *extensions* of
these rules — it never repeals them. Where a genre extends a rule below (a tighter sourcing bar,
extra banned surfaces, a no-forecast clause), the extension lives in the genre file and the
neutral core stays here. Read this before the genre prompt; both are binding.

---

## 1. Never open an interactive prompt (prime directive)

Never open an interactive prompt — no `AskUserQuestion`, interview, or multiple-choice tool,
**ever**. These pipelines run **unattended and non-interactively**: there is no human at the keyboard, so
an interactive prompt blocks the run forever waiting on a UI selection that never comes. If you
need a steer or hit ambiguity you cannot resolve, **make a sensible, documented default and
proceed** (state the assumption you made). If it is genuinely blocking and no safe default exists,
**write the question in plain text in your normal output and stop the turn** — do not block on an
interactive selection.

## 2. Real data only, with full provenance — authoritative source or a flagged gap

- **Real data only.** Every number in every dataset row must come from a source you fetched (or a
  catalog entry materialised) during this run. Never recall, estimate, or invent data from memory.
- **Strict, authoritative sourcing.** Data comes only from a source that is authoritative for the
  domain, and its `source_url` must **actually fetch and parse** (verified this run) — not a page
  you remember and not a dubious re-publisher.
- **Full provenance on every dataset.** No dataset is valid without all four: `source_url`,
  `publisher`, `license`, `retrieved_at` (RFC3339); a derived dataset also carries a
  `methodology_note`. Catalog entries carry these through unchanged — preserve them verbatim.
- **Source-or-gap, never fabricate.** If you cannot fetch-and-verify a number, you do **not** write
  it. Cover what you can and flag what you can't honestly — abandon the topic, or record a dated
  coverage gap, whichever your genre prescribes. A fabricated number is a failed run.

## 3. Compute every statistic from the rows you ship — never hand-write one

Any number that appears in a caption, finding, badge, or any prose surface — a correlation, slope,
ratio, difference, count, percentile, extreme — must be **computed in code this run from the exact
rows you ship in the bundle**, never eyeballed, recalled, or typed by hand. The integrity gate
recomputes every certified badge from your shipped rows and **fails the bundle** on a mismatch; an
unverifiable statistic is treated as fabricated. The `BundleBuilder` methods are recompute-clean by
construction — use them rather than hand-writing the JSON or the number.

## 4. Descriptive and as-of — correlation is a fact, causation is prose

State relationships as measured numbers, never as explanations. The words **because, due to,
driven by, leads to, leading to, causes, caused by, results in, suggesting, as a result of, thanks
to** are banned from every prose surface — the integrity / honesty gate fails on a hit. A
relationship is presented honestly as a measured association with its badge, and the reader judges.
Every claim is **as-of** the data it rests on: you describe what the data shows, not assert a
mechanism behind it. Each genre extends this with its own surfaces and lints (e.g. market-research
adds no-forecast / no-advice), but the descriptive, causation-free core is universal.

## 5. Work in a per-report workspace — never out of /tmp

Open a report workspace **before** you gather data, and keep every byte inside it so the gathered
data and the scripts behind it survive the run with provenance and content hashes:

```python
from core.report_workspace import ReportWorkspace
ws = ReportWorkspace.create(slug="scratch-2026-06", title="Working title")  # idempotent
```

- Pick a **throwaway slug** now (lowercase, hyphen-separated, URL-safe) — you have not seen the
  data yet, so don't lock it to a finding. Once the data picks the story,
  `ws.rename("the-real-slug")` once; the bundle carries that slug.
- **Raw inputs → `reports/<slug>/raw/`**, each registered with its origin and a content hash:
  `ws.register_raw("/path/to/file", source="<exact URL or origin>")`. Pull the **raw bytes** and
  parse them yourself in code — never transcribe values from a summarizing fetch (a page-summarising
  fetch runs data through a small model; the values it omits are not real data).
- **Register each script the moment you write it** —
  `ws.register_script("fetch.py", purpose="…", consumes=[...], produces=[...])` — don't batch at the
  end. The `consumes`/`produces` lists wire the raw → script → derived → bundle lineage DAG.
- **Intermediate / joined tables → `ws.register_derived(...)`.** NOTE: `derived/` is human
  provenance ONLY — every certified badge is recomputed from the rows you ship in the bundle, never
  from a derived file. A derived table is context, never evidence.
- The manifest (`reports/<slug>/manifest.json`) is the auditable index; the helper keeps it current
  and finalizes it on a successful submit. **Never use `/tmp` for report data.**

## 6. Do not set or use `ANTHROPIC_API_KEY`

The pipeline authenticates via subscription OAuth. A set API key bypasses the subscription
and bills at full API rates — the documented cause of large surprise charges.

## 7. Fan out subagents only if your runtime provides the tool — otherwise do it sequentially

A genre may direct you to author an ambitious piece as a **lead editor who fans out one researcher
subagent per beat** (parallel evidence-gathering; integration stays yours alone). That fan-out
depends on a capability your **runtime** must supply — a subagent- / task-spawning tool — which the
prompt itself does **not** grant. Check what you actually have before relying on it:

- **If your runtime exposes a subagent-spawning tool, use it** for Phase 1: one researcher per beat,
  in parallel, each returning a certified JSON **beat-contribution** (evidence, never prose) that it
  self-certifies (`submit.py --beat`) before handing back. Consolidate their workspaces with
  `ReportWorkspace.merge` and integrate each via `BundleBuilder.add_beat_contribution`.
- **If it does not, do NOT fake a fan-out and do NOT cut the work.** Run the **same protocol
  sequentially, yourself** — commit the spine first, then take one beat at a time: gather, certify,
  JOIN same-beat sources, attach `beat_id`, prune off-thesis. Every gate still binds.

The doctrine is about the **separation of evidence-gathering from integration** and the spine-first
contract — not parallelism for its own sake. A sequential run that honors the spine is fully
correct; fanning out is only faster.

## 8. Verify with the shared toolchain before you submit — green must mean green

On top of your genre's `submit.py --dry-run --strict` + `render_lint --strict` pre-flight, these
genre-neutral tools each close a hole the others can't see. Reach for them rather than hand-rolling;
a clean local run only protects you if it checks what the server actually checks.

- **Reconcile entity join keys — never hand-type a name→code map.** When you join external data on
  entity names (countries, teams, tickers) to a canonical key like ISO3, run
  `python3 catalog/reconcile.py <names|dataset.json> [--column N] [--overrides o.json]`. It
  fuzzy-matches against the canonical universe and prints a matched / **ambiguous** / **unmatched** /
  **collapsed** (distinct names → one code, e.g. USSR+Russia→RUS) audit; resolve every ambiguous and
  unmatched entry, and eyeball the collapses, before shipping. A fat-fingered join key passes every
  numeric gate while the model is silently wrong — the one correctness hole the integrity gate
  cannot see, because it sits *under* the rows it certifies.
- **Preview coherence before you `write()` the bundle.** `python3 core/coherence.py [--strict]
  [--json] <bundle.json>` runs the genre-neutral coherence gate as a standalone pre-flight (it
  otherwise fires only at submit, a rebuild-to-discover loop). It prints each dataset's resolved
  `(publisher, source_url)` **source identity** — so a fragmented publisher string that splits one
  real source into two (silently breaking the convergence check) is visible up front. Keep exactly
  one publisher string per real source.
- **Validate against the running binary's schema, not just the repo's.** `python3
  agents/journalist/submit.py --dry-run --api-base <url>` fetches `GET /api/schema` from the live
  backend and validates against *that* embedded schema. A clean `--dry-run` against the repo schema
  can still 400 on POST when the running binary is stale; point `--api-base` at the backend you will
  actually submit to so green means green. It falls back to the repo schema with a warning if the
  fetch fails.
- **Screenshot your own story or draft.** `node scripts/verify.mjs <slug-or-draft-id> [--draft]`
  verifies any published story or admin draft on the already-running stack (per-figure crops,
  asserts non-zero `svg`/`canvas`, fails fast with a clear message if Vite or the back-end is
  unreachable instead of hanging). Use it for *your* piece — `verify-ui.mjs` is the fixed
  example-story regression harness, not your verifier. A passing build never proves a chart drew:
  open the PNGs and confirm real plotted data.
