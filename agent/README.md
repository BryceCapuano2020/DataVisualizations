# DataViz Pipeline Agent

This directory contains the scheduled agent pipeline that anchors each run to a current
news story, builds a sourced Story bundle giving the data-driven context behind it, and
submits it to the DataViz API as a draft for human review.

---

## Files

| File | Purpose |
|---|---|
| `PROMPT.md` | The operating prompt given to the scheduled Claude agent on each run. Encodes the 8 pipeline stages, source constraints, billing hygiene, and hard validation checklist. |
| `scoring.md` | The candidate **scoring rubric** (value function) the agent applies in Stage 2/3: four 0–3 axes (Novelty-to-informed-reader, Timeliness, Non-circularity, Synthesis depth) with bands, hard gates, and worked examples. A durable artifact a later automated critic stage can attack. |
| `submit.py` | Helper script: validates a Story bundle JSON file against `schema/story.schema.json`, then POSTs it to the API. Supports `--dry-run` to validate without POSTing. **A bad bundle never reaches the API** — the script exits nonzero on any validation failure. |
| `check_dedupe.py` | Helper script: fetches `GET /api/stories` and prints existing published slugs + titles, so the agent knows what topics to avoid repeating. |
| `SCHEDULE.md` | Operator documentation: how to register the twice-weekly schedule, required env vars, billing/auth constraints, and the human review workflow. |
| `README.md` | This file. |

---

## Run flow (one pipeline execution)

```
check_dedupe.py          →   prints existing slugs (Stage 1)
     ↓
Agent discovers + vets      (Stages 2–3, internal to the agent prompt)
     ↓
Agent fetches real data     (Stage 4, via web/API fetches)
     ↓
Agent builds bundle.json    (Stage 5)
     ↓
submit.py --dry-run bundle.json   →   validates (Stage 6)
     ↓
submit.py bundle.json             →   POSTs draft (Stage 7)
     ↓
Human reviews /api/admin/drafts   →   approves or rejects (Stage 7 handoff)
```

---

## How to test a dry run locally

### 1. Check Python compiles

```bash
python3 -m py_compile agent/submit.py agent/check_dedupe.py
echo "Compile: OK"
```

### 2. Validate the example story (no server needed)

```bash
python3 agent/submit.py --dry-run schema/examples/example-story.json
```

Expected: `VALIDATION PASSED`, exit 0.

### 3. Check dedupe against a running server

```bash
# Start the server first (from the project root):
#   go run ./cmd/server
export API_BASE=http://localhost:8080
python3 agent/check_dedupe.py
```

### 4. Submit the example story as a real draft (server must be running)

```bash
export API_BASE=http://localhost:8080
export AUTH_TOKEN=<your-token>
python3 agent/submit.py schema/examples/example-story.json
```

Expected: HTTP 201 with `{"id": "...", "slug": "global-child-mortality-decline"}`.

### 5. Run the full agent pipeline interactively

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
