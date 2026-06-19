# DataViz Pipeline Agent

This directory contains the scheduled agent pipeline. Each run **starts by observing the
live news** (harvesting real headlines), extracts candidate themes from what is actually
there, finds a true-but-surprising data finding about one of them, builds a sourced Story
bundle, and submits it to the DataViz API as a draft for human review. Observation precedes
hypothesis — the agent never picks an angle from memory and then searches to confirm it.

---

## Files

| File | Purpose |
|---|---|
| `PROMPT.md` | The operating prompt given to the scheduled Claude agent on each run. Encodes the 8 pipeline stages, source constraints, billing hygiene, and hard validation checklist. |
| `scoring.md` | The candidate **scoring rubric** (value function) the agent applies in Stage 2/3: four 0–3 axes (Novelty-to-informed-reader, Timeliness, Non-circularity, Synthesis depth) with bands, hard gates, and worked examples. A durable artifact a later automated critic stage can attack. |
| `submit.py` | Helper script: validates a Story bundle JSON file against `schema/story.schema.json`, then POSTs it to the API. Supports `--dry-run` to validate without POSTing. **A bad bundle never reaches the API** — the script exits nonzero on any validation failure. The integrity gate (`integrity.py`) recomputes every shipped statistic from the bundle rows: a `Visual.stats.pearson_r` (bivariate, via `source_dataset_id` + `value_columns`) **and** a `Visual.stats.model` **regression badge** (multivariate — `relationship:"regression"`, `outcome` + ordered `predictors[]` each with `beta_std`/`transform`(`raw`\|`log`)/optional `partial_r`/`vif`, plus `r2`/`n`). The gate re-runs `catalog.derive.regress_from_rows` on the raw shipped rows (the same core `multi_regress` uses), so a fabricated `r2`/`beta_std`/`partial_r` is fatal — model numbers match **by construction** or fail. |
| `core/bundle_builder.py` | **Programmatic bundle builder** (`BundleBuilder`) — the agent calls this in Stage 5 instead of hand-writing the story JSON. `add_catalog_dataset(id, year=)` and `add_derived_join(...)` pull catalog rows **verbatim** (no rounding → row-provenance passes), and `add_scatter(..., stats_from=(a,b))` **computes** the stats and auto-fills `n`/`pearson_r`/`value_columns`/`source_dataset_id` from those exact rows. **Multivariate helpers (all betas COMPUTED, never hand-typed):** `add_regression(outcome_id, [predictor_ids], year=)` runs `catalog.derive.multi_regress`, ships the RAW joined rows, attaches the certified `model` badge (outcome/predictors/beta_std/partial_r/transform/vif/r2/adj_r2/n/pooled built straight from the engine, so integrity **recompute-passes** by construction), and draws an **added-variable / partial-regression plot** of the lead predictor's controlled effect by default; `add_bubble(ds, x, y, size, color=, stats_from=)` is a 3–4-D scatter (size + continuous color); `add_small_multiples(ds, x, y, facet, stats_from=)` is a faceted small-multiples view of the relationship across groups. Because no load-bearing number is typed by hand, its output passes `submit.py --dry-run --strict` + integrity + `render_lint --strict` on the first try. `add_visual(...)` is the escape hatch for any mark; read the module docstring for the full API. Stdlib only (may import `catalog.join`/`catalog.derive`). |
| `news.py` | Discovery script (the news analog of the data catalog): harvests **current headlines** from a curated set of agent-fetchable RSS/Atom feeds (Al Jazeera, Google News, BBC, Guardian, NPR, PBS, CNBC) and prints them structured (headline / source / url / date), with a `--json` mode. The agent runs it FIRST (Stage 1) to **observe what is actually in the news** and extract candidate themes — instead of guessing an angle from memory and searching to confirm it. Stdlib-only; fails gracefully per source; exits nonzero only if every source fails. |
| `critique.py` | Helper script (the **editorial sibling** of the statistical-integrity gate): a deterministic "hostile editor" that runs over a finished `bundle.json` and attacks the `scoring.md` rubric axes — flags **overclaim-on-a-weak-r** (strong/reversal wording over `\|r\| < 0.3`), **textbook patterns** (ecological-fallacy "both track wealth" chestnuts), **circularity candidates** (true-by-construction findings), **low-synthesis** (single famous series, no join), and **evergreen-without-peg**. Severity-tagged + actionable. `--strict` promotes warnings to fatal (advisories never block). Used in Stage 6.5. Stdlib-only; clean exit codes. |
| `core/render_lint.py` | Helper script (the **render sibling** of the integrity gate): statically inspects each visual's `vega_lite` spec **together with its dataset rows** and flags chart-legibility tells BEFORE a browser render — **point-label crowding** (the 57-point connected-scatter case the frontend auto-labels into a mess), **too-many-series** (>8 nominal color/detail categories), **annotation-out-of-range** (a literal point/band/threshold coordinate outside the plotted data), plus advisories (scatter overplot, many-category bars). Mirrors `enhanceSpec.ts` so it predicts the rendered mark, not just the literal JSON. `--strict` promotes warnings to fatal; `--json` for a findings array. Used in Stage 6. Stdlib-only; clean exit codes. |
| `core/dedupe.py` | Helper script: fetches `GET /api/stories` and prints existing published slugs + titles, so the agent knows what topics to avoid repeating. |
| `TASTE.md` | **Taste memory** — the durable, repo-resident, append-only record of THIS owner's concrete editorial calls (publishes, rejections, corrections). The *compounding* layer ON TOP of `scoring.md` (the *general* value function) and `critique.py` (the deterministic critic): the rubric says what makes any candidate good; taste memory is the accumulating record of what this owner specifically said yes/no to, so the agent converges on the owner's taste over runs without re-guidance. Human-readable Markdown whose `### LESSON` + fenced `taste` blocks (`KEY: value`) are trivially machine-parsable. Read at the start of every run (Stage 1) and re-checked in Stage 6.5. Seeded with the five real owner corrections. |
| `taste.py` | Canonical reader/writer for taste memory: `load_lessons()`/`append_lesson()` for other scripts, plus a CLI (`python3 agents/journalist/taste.py`, `--json`) that lists the current lessons. The agent runs it in Stage 1 right before `news.py`. Stdlib-only; clean exit codes. |
| `record_feedback.py` | The **reviewer feedback loop**: the owner/reviewer runs it on each publish/reject (or to record a standing preference) to append a structured lesson to `TASTE.md` — `--slug --decision {publish\|reject\|note} --reason "…" [--lesson "…"]`. Validates input (non-empty reason, known decision), is idempotent-ish (refuses exact-content duplicates), and prompts for or stores a `TODO` placeholder when `--lesson` is omitted. The durable mechanism that feeds reviewer decisions back into the agent's memory. Stdlib-only. |
| `RUNNING.md` | Operator documentation: how to run the pipeline on demand (there is **no** automatic schedule), required env vars, billing/auth constraints, and the human review workflow. |
| `README.md` | This file. |

---

## Run flow (one pipeline execution)

```
taste.py                 →   this owner's accumulated taste lessons (Stage 1, read FIRST)
news.py                  →   harvests live headlines → themes (Stage 1, observe)
core/dedupe.py           →   prints existing slugs (Stage 1, dedupe)
     ↓
Agent turns themes into candidates + vets, honoring taste memory  (Stages 2–3)
     ↓
Agent fetches real data     (Stage 4, via web/API fetches)
     ↓
Agent builds bundle.json    (Stage 5)
     ↓
submit.py --dry-run bundle.json   →   validates schema + integrity (Stage 6)
core/render_lint.py --strict bundle.json → lints chart legibility before render (Stage 6)
     ↓
critique.py --strict bundle.json  →   red-teams the finding editorially (Stage 6.5)
+ re-check the pick against taste.py lessons (Stage 6.5, judgment)
     ↓
submit.py bundle.json             →   POSTs draft (Stage 7)
     ↓
Human reviews /api/admin/drafts   →   approves or rejects (Stage 7 handoff)
     ↓
record_feedback.py --decision … →   reviewer appends the decision to TASTE.md (feeds the
                                     NEXT run's Stage 1 — the compounding loop)
```

---

## Taste memory — the compounding feedback loop

`scoring.md` is the *general* value function and `critique.py` enforces it deterministically.
Neither remembers what THIS owner specifically said about a past story. **Taste memory closes
that gap.** Without it the agent re-learns the owner's taste from scratch every run, and the
owner has to repeat the same corrections.

- **Read path (every run, Stage 1 + 6.5).** `python3 agents/journalist/taste.py` lists the lessons in
  `TASTE.md`; the agent honors them while scoring (Stage 2/3) and re-checks the chosen pick
  against them in the red-team (Stage 6.5). A pick that repeats a recorded *reject* shape is a
  failed run even if `critique.py` passed.
- **Write path (after review).** When the owner publishes or rejects a draft, they run
  `record_feedback.py` to append the decision + reason + a distilled durable lesson. That
  lesson is in memory for the next run — the loop compounds.

```bash
# Owner rejects a draft and records why, with the durable lesson it teaches:
python3 agents/journalist/record_feedback.py --slug some-draft-slug --decision reject \
  --reason "evergreen with no live peg" \
  --lesson "Evergreen picks need a live news peg; prefer a timelier candidate."

# Owner publishes a draft they liked:
python3 agents/journalist/record_feedback.py --slug another-slug --decision publish \
  --reason "normalization flip pegged to a fresh report" \
  --lesson "Per-capita re-rankings of a famous leaderboard, pegged to a live report, are a yes."

# Record a standing preference unattached to a slug (omit --slug):
python3 agents/journalist/record_feedback.py --decision note --reason "wants more maps and joins" \
  --lesson "Favor multi-source joins and maps over single-series displays."

# List what the agent will read next run:
python3 agents/journalist/taste.py            # human-readable
python3 agents/journalist/taste.py --json     # machine-readable
```

### Wiring the API reject/publish into the loop (documented follow-up — NOT implemented)

Today the durable capture path is the **CLI** above: the reviewer runs `record_feedback.py`
by hand after a publish/reject. That is the verifiable, agent-side mechanism and it is fully
implemented. The API endpoints `POST /api/stories/{id}/publish` and
`POST /api/stories/{id}/reject` (`internal/api/api.go`, `handlePublish`/`handleReject`) do **not**
yet feed taste memory. A clean future follow-up, intentionally left for a task with a
browser/HTTP verification loop:

1. Add an optional `reason` (and optional `lesson`) field to the reject/publish request body,
   surfaced as a small textbox in the review UI.
2. On a publish/reject with a reason, have the handler shell out to (or reimplement in Go the
   append of) `record_feedback.py --slug <slug> --decision {publish|reject} --reason <reason>
   [--lesson <lesson>]`, so a reviewer's in-UI decision lands in `TASTE.md` automatically.

That would make the loop zero-friction, but it requires touching Go/HTTP and the frontend
review UI (out of scope here), so it is documented rather than built. The CLI keeps the loop
fully usable in the meantime.

---

## How to test a dry run locally

### 1. Check Python compiles

```bash
python3 -m py_compile agents/journalist/submit.py core/dedupe.py agents/journalist/news.py \
  agents/journalist/critique.py core/render_lint.py agents/journalist/taste.py agents/journalist/record_feedback.py
echo "Compile: OK"
```

### 2. Read taste memory (Stage 1, read FIRST — no server needed)

```bash
python3 agents/journalist/taste.py            # lists this owner's accumulated lessons
python3 agents/journalist/taste.py --json     # machine-readable
```

Expected: the five seeded owner lessons; exit 0. Append a new lesson with
`agents/journalist/record_feedback.py` (see "Taste memory" above).

### 3. Harvest live headlines (Stage 1 observe)

```bash
python3 agents/journalist/news.py            # human-readable, grouped by source
python3 agents/journalist/news.py --json     # machine-readable for the agent
```

Expected: current headlines from at least one feed; exit 0 (nonzero only if every
source is blocked). The unit tests (`python3 -m unittest discover -s agents/journalist/tests`) mock all
HTTP, so they run without network.

### 4. Validate the example story (no server needed)

```bash
python3 agents/journalist/submit.py --dry-run schema/examples/example-story.json
```

Expected: `VALIDATION PASSED`, exit 0.

### 5. Red-team a bundle editorially (no server needed)

```bash
python3 agents/journalist/critique.py --strict schema/examples/example-story-annotated.json
```

Expected: `Clean — the finding survived the red-team pass`, exit 0. Run it on your own
`bundle.json` in Stage 6.5; warnings (overclaim-on-a-weak-r, textbook pattern) block under
`--strict`. Add `--json` for a machine-readable findings array.

### 5b. Lint chart legibility (no server needed)

```bash
python3 core/render_lint.py --strict schema/examples/example-story-annotated.json
```

Expected: `Clean — no render-legibility tells`, exit 0. Run it on your own `bundle.json` in
Stage 6; it flags point-label crowding (the 57-point connected-scatter mess), >8-series
legends, and out-of-range annotations before they ever reach a browser. Warnings block under
`--strict`; advisories are coaching. Add `--json` for a findings array.

### 5c. Look at the rendered charts — one per visual (browser, Stage 6)

`render_lint.py` is static; to confirm each chart actually *draws*, render it. `scripts/verify-ui.mjs`
now writes a **per-visual screenshot (`verification/visual-*.png`) for EACH chart**, not just
whole-page shots — so the self-review scrutinizes one beat at a time. Boot the backend + Vite
dev server, seed/publish the story, then run the harness; **Read every `verification/visual-*.png`**
and confirm each chart plots real data (not blank), the surprise is legible, and any choropleth
is filled (not the blank-map mismatch).

### 6. Check dedupe against a running server

```bash
# Start the server first (from the project root):
#   go run ./cmd/server
export API_BASE=http://localhost:8080
python3 core/dedupe.py
```

### 7. Submit the example story as a real draft (server must be running)

```bash
export API_BASE=http://localhost:8080
export AUTH_TOKEN=<your-token>
python3 agents/journalist/submit.py schema/examples/example-story.json
```

Expected: HTTP 201 with `{"id": "...", "slug": "global-child-mortality-decline"}`.

### 8. Run the full agent pipeline interactively

Open Claude Code and paste the contents of `agents/journalist/PROMPT.md` as your prompt, with the
working directory set to the project root. The agent will run all 8 stages and call
`submit.py` at the end.

---

## Environment variables

| Variable    | Used by | Description |
|-------------|---------|-------------|
| `API_BASE`  | `submit.py`, `core/dedupe.py` | Base URL of the server. Default: `http://localhost:8080`. |
| `AUTH_TOKEN`| `submit.py` | Bearer token for protected API endpoints. Required for live submit; not needed for `--dry-run`. |

**Do NOT set `ANTHROPIC_API_KEY`.** See `RUNNING.md` for why.

---

## Key design decisions

**Why Python stdlib only?**
The helper scripts must run inside the scheduled agent environment with no package
installation step. stdlib-only guarantees zero dependency issues.

**Why `--dry-run` before submit?**
The Go API validates bundles server-side, but client-side pre-validation (a) gives
cleaner error messages, (b) catches cross-field errors (dataset_id references, column
name checks) before any network round-trip, and (c) makes the "no unsourced data
reaches the API" guarantee enforceable locally.

**Why is `jsonschema` used when available but not required?**
`jsonschema` gives full JSON Schema Draft 2020-12 validation. When it is absent, the
structural checks in `submit.py` cover the same ground for the fields the API actually
cares about. Either path exits nonzero on a bad bundle.

**Why run on demand rather than continuously or daily?**
There is no automatic schedule — you trigger a run when you want a story. A longer gap between
manual runs gives the agent a larger pool of fresh data and news context, enabling more
selective topic picking. Frequent runs burn more Agent SDK credit and tend to produce
lower-quality, more hurried story picks. See `RUNNING.md` for how to run it and the credit budget.
