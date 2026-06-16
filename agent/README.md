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
| `submit.py` | Helper script: validates a Story bundle JSON file against `schema/story.schema.json`, then POSTs it to the API. Supports `--dry-run` to validate without POSTing. **A bad bundle never reaches the API** — the script exits nonzero on any validation failure. |
| `news.py` | Discovery script (the news analog of the data catalog): harvests **current headlines** from a curated set of agent-fetchable RSS/Atom feeds (Al Jazeera, Google News, BBC, Guardian, NPR, PBS, CNBC) and prints them structured (headline / source / url / date), with a `--json` mode. The agent runs it FIRST (Stage 1) to **observe what is actually in the news** and extract candidate themes — instead of guessing an angle from memory and searching to confirm it. Stdlib-only; fails gracefully per source; exits nonzero only if every source fails. |
| `critique.py` | Helper script (the **editorial sibling** of the statistical-integrity gate): a deterministic "hostile editor" that runs over a finished `bundle.json` and attacks the `scoring.md` rubric axes — flags **overclaim-on-a-weak-r** (strong/reversal wording over `\|r\| < 0.3`), **textbook patterns** (ecological-fallacy "both track wealth" chestnuts), **circularity candidates** (true-by-construction findings), **low-synthesis** (single famous series, no join), and **evergreen-without-peg**. Severity-tagged + actionable. `--strict` promotes warnings to fatal (advisories never block). Used in Stage 6.5. Stdlib-only; clean exit codes. |
| `render_lint.py` | Helper script (the **render sibling** of the integrity gate): statically inspects each visual's `vega_lite` spec **together with its dataset rows** and flags chart-legibility tells BEFORE a browser render — **point-label crowding** (the 57-point connected-scatter case the frontend auto-labels into a mess), **too-many-series** (>8 nominal color/detail categories), **annotation-out-of-range** (a literal point/band/threshold coordinate outside the plotted data), plus advisories (scatter overplot, many-category bars). Mirrors `enhanceSpec.ts` so it predicts the rendered mark, not just the literal JSON. `--strict` promotes warnings to fatal; `--json` for a findings array. Used in Stage 6. Stdlib-only; clean exit codes. |
| `check_dedupe.py` | Helper script: fetches `GET /api/stories` and prints existing published slugs + titles, so the agent knows what topics to avoid repeating. |
| `SCHEDULE.md` | Operator documentation: how to register the twice-weekly schedule, required env vars, billing/auth constraints, and the human review workflow. |
| `README.md` | This file. |

---

## Run flow (one pipeline execution)

```
news.py                  →   harvests live headlines → themes (Stage 1, observe)
check_dedupe.py          →   prints existing slugs (Stage 1, dedupe)
     ↓
Agent turns themes into candidates + vets   (Stages 2–3, internal to the agent prompt)
     ↓
Agent fetches real data     (Stage 4, via web/API fetches)
     ↓
Agent builds bundle.json    (Stage 5)
     ↓
submit.py --dry-run bundle.json   →   validates schema + integrity (Stage 6)
render_lint.py --strict bundle.json →  lints chart legibility before render (Stage 6)
     ↓
critique.py --strict bundle.json  →   red-teams the finding editorially (Stage 6.5)
     ↓
submit.py bundle.json             →   POSTs draft (Stage 7)
     ↓
Human reviews /api/admin/drafts   →   approves or rejects (Stage 7 handoff)
```

---

## How to test a dry run locally

### 1. Check Python compiles

```bash
python3 -m py_compile agent/submit.py agent/check_dedupe.py agent/news.py \
  agent/critique.py agent/render_lint.py
echo "Compile: OK"
```

### 2. Harvest live headlines (Stage 1 observe)

```bash
python3 agent/news.py            # human-readable, grouped by source
python3 agent/news.py --json     # machine-readable for the agent
```

Expected: current headlines from at least one feed; exit 0 (nonzero only if every
source is blocked). The unit tests (`python3 -m unittest discover -s agent`) mock all
HTTP, so they run without network.

### 3. Validate the example story (no server needed)

```bash
python3 agent/submit.py --dry-run schema/examples/example-story.json
```

Expected: `VALIDATION PASSED`, exit 0.

### 4. Red-team a bundle editorially (no server needed)

```bash
python3 agent/critique.py --strict schema/examples/example-story-annotated.json
```

Expected: `Clean — the finding survived the red-team pass`, exit 0. Run it on your own
`bundle.json` in Stage 6.5; warnings (overclaim-on-a-weak-r, textbook pattern) block under
`--strict`. Add `--json` for a machine-readable findings array.

### 4b. Lint chart legibility (no server needed)

```bash
python3 agent/render_lint.py --strict schema/examples/example-story-annotated.json
```

Expected: `Clean — no render-legibility tells`, exit 0. Run it on your own `bundle.json` in
Stage 6; it flags point-label crowding (the 57-point connected-scatter mess), >8-series
legends, and out-of-range annotations before they ever reach a browser. Warnings block under
`--strict`; advisories are coaching. Add `--json` for a findings array.

### 5. Check dedupe against a running server

```bash
# Start the server first (from the project root):
#   go run ./cmd/server
export API_BASE=http://localhost:8080
python3 agent/check_dedupe.py
```

### 6. Submit the example story as a real draft (server must be running)

```bash
export API_BASE=http://localhost:8080
export AUTH_TOKEN=<your-token>
python3 agent/submit.py schema/examples/example-story.json
```

Expected: HTTP 201 with `{"id": "...", "slug": "global-child-mortality-decline"}`.

### 7. Run the full agent pipeline interactively

Open Claude Code and paste the contents of `agent/PROMPT.md` as your prompt, with the
working directory set to the project root. The agent will run all 8 stages and call
`submit.py` at the end.

---

## Environment variables

| Variable    | Used by | Description |
|-------------|---------|-------------|
| `API_BASE`  | `submit.py`, `check_dedupe.py` | Base URL of the server. Default: `http://localhost:8080`. |
| `AUTH_TOKEN`| `submit.py` | Bearer token for protected API endpoints. Required for live submit; not needed for `--dry-run`. |

**Do NOT set `ANTHROPIC_API_KEY`.** See `SCHEDULE.md` for why.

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

**Why twice weekly, not daily?**
A longer window gives the agent a larger pool of fresh data and news context, enabling
more selective topic picking. Daily runs burn more Agent SDK credit and tend to produce
lower-quality, more hurried story picks. See `SCHEDULE.md` for the credit budget.
