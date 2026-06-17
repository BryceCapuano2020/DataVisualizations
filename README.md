# DataViz

A lightweight, beautiful data-visualization site for **data-only storytelling**. A shared
platform hosts agent types on common data, stats, integrity, and publishing rails; the
**journalist** is the first and currently only agent. On a schedule it finds a
**true-but-surprising** finding in **well-sourced open data**, builds it into a sourced
Story bundle, and submits it to a review queue. A human approves; the story goes public.

The differentiator isn't "AI makes charts." It's **trustworthy, traceable data** that
overturns a reasonable prior — every plotted number traces back to a committed, sourced
dataset, and the API rejects anything unsourced. There is **no agent-authored prose**:
the page speaks through visuals, factual captions, dataset provenance, and links to real
articles. Editorial judgment belongs to the human reviewer.

See [`docs/DESIGN.md`](docs/DESIGN.md) for the original design rationale.

## ▶️ Run it (3 terminals, from the project root)

```bash
# 1. Backend API — listens on :8080
AUTH_TOKEN=testtoken DATABASE=./dataviz.db go run ./cmd/server

# 2. Seed an example story (run once, after the server is up)
AUTH_TOKEN=testtoken ./scripts/seed.sh

# 3. Frontend  ← MUST run on :5173 (CORS), and MUST be inside frontend/
cd frontend && npm install && npm run dev
```

Then open **http://localhost:5173**. Review queue: **/review** (paste `testtoken`).

> ⚠️ Two gotchas: there is no `package.json` at the repo root — `npm` commands only work
> inside `frontend/`. And the dev server **must** be on `localhost:5173` — the Go API's
> CORS allowlist is fixed to that origin, so any other port makes the frontend silently
> fall back to the bundled example story.

---

## Architecture

The system is five layers around one data contract — a **Story bundle** (datasets +
Vega-Lite visuals + optional articles) validated end to end. The contract carries an
optional `agent_type` field (enum, default `journalist`) and an optional loose `payload`
object to support future agent types.

Each agent **genre** declares its own required format through a four-seam **genre
registry**: the JSON Schema (`agent_type` enum + per-genre `allOf` if/then + `<Genre>Payload`
$defs), the Go genre table (`internal/validate/genre.go`), the Python registry
(`core/genre.py` + per-genre self-registration under `agents/<genre>/genre.py`), and the
frontend renderer registry (`frontend/src/renderers/registry.ts`). Absent `agent_type`
resolves to the journalist default at every seam, and the certified data core stays
genre-blind. Journalist is the only registered genre today; the registry is built to
take a second genre (which may add a structured `payload`) without restructuring. To
add one, see [`docs/adding-a-genre.md`](docs/adding-a-genre.md).

| Layer | Stack | Location |
|-------|-------|----------|
| Data contract | JSON Schema (draft 2020-12) | `schema/`, `internal/validate/` |
| Backend API | Go + SQLite (`modernc.org/sqlite`) | `cmd/server`, `internal/` |
| Frontend | Vite + React + TS + Tailwind + Vega-Lite | `frontend/` |
| Shared rails | Genre-neutral integrity, claim-lint, render-lint, bundle builder | `core/` |
| Agents | Prompt-driven pipelines (journalist is first and only); imports `core/` | `agents/journalist/` |
| Dataset catalog | Pre-vetted joinable open data + deterministic math cores | `catalog/` |

The flow: **journalist agent** discovers a finding and emits a bundle → **Go API**
validates it hard and stores it as a `draft` → a human **reviews/publishes** → the
**React/Vega frontend** renders it. The Go API is a strict gatekeeper; all judgment and
discovery live in the agent.

### Editorial doctrine

- **Earn the surprise.** A story is worth publishing only if a smart reader would *guess
  wrong* before seeing the data. Every run writes an **expectation** and a **finding**
  that contradicts, complicates, or reverses it. A correct-but-obvious story ("richer
  countries emit more") is a failed run even though every number is sourced.
- **Structure over single-winner.** On collinear observational data, crowning one
  "driver" is often dishonest. The agent prefers structure-first shapes — a *typology*
  (the population splits into N profiles) or the *defiers* of a joint model (entities
  shipped as residuals-as-subject) — when no single coefficient is separately
  interpretable.
- **Correlation is a fact; causation is prose.** Quality is enforced by a
  **three-layer gate**: (1) numeric integrity — recompute/badge-match/provenance —
  `core/integrity.py`, universal; (2) claim integrity — badge-scoped prose honesty,
  mediation-language and categorical-causal-language bans — `core/claim_lint.py`,
  universal; (3) journalism-editorial — broad causation-language ban and taste —
  `agents/journalist/editorial_journalist.py` + `agents/journalist/critique.py`. The
  journalist's `submit.py` composes all three.
- **Data-only.** No narrative paragraphs, no article blurbs — only visuals, factual
  captions, provenance, and article links.

### Backend (Go API, `:8080`)

Small HTTP service storing each story as a validated JSON bundle in **one SQLite column**
plus a few indexed fields (slug, status, published_at, tags). Validation is two-stage:
JSON Schema (draft 2020-12) **plus** cross-field rules — every `Visual.dataset_id`
resolves to a `Dataset` in the same story, every encoded column exists, every dataset
carries full provenance. A single bearer token (`AUTH_TOKEN`) guards write/admin
endpoints. Layout: `cmd/server`, `internal/api`, `internal/store`, `internal/validate`.

> The schema is a **dual-file** contract that must stay byte-identical:
> `schema/story.schema.json` is **canonical** (used by `agents/journalist/submit.py`
> for client-side pre-validation), and `internal/validate/story.schema.json` is an
> `//go:embed` copy compiled into the Go binary (the copy the server enforces).
> `TestSchemaFilesByteIdentical` in
> [`internal/validate/schema_sync_test.go`](internal/validate/schema_sync_test.go)
> fails if they drift. **Any schema edit must touch BOTH files** — edit the canonical
> root file, then copy it verbatim to the embedded path.

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | `/api/stories` | token | Submit a Story bundle → `draft` (validates hard) |
| POST | `/api/stories/{id}/publish` | token | draft → published |
| POST | `/api/stories/{id}/reject` | token | discard a draft |
| GET | `/api/stories` | public | List published (filters: `?tag=`, `?limit=`) |
| GET | `/api/stories/{slug}` | public | Full published story |
| GET | `/api/admin/drafts` | token | Review queue |
| GET | `/api/admin/drafts/{id}` | token | Full draft bundle (for review) |
| GET | `/api/healthz` | public | Health check |

Write/admin endpoints require `Authorization: Bearer $AUTH_TOKEN`.

| Env var | Default | Purpose |
|---------|---------|---------|
| `PORT` | `8080` | TCP port |
| `DATABASE` | `dataviz.db` | SQLite file path |
| `AUTH_TOKEN` | _(unset)_ | Bearer token for write/admin. **Required** — if unset, protected endpoints are disabled. |

### Frontend (React + Vega-Lite, `:5173`)

A Vite SPA. One `<Chart>` primitive renders **any** Vega-Lite spec — "line/bar/scatter/
choropleth" are just different specs, not different components. The render pipeline is:

```
vega_lite spec ──▶ enhanceSpec() ──▶ annotateSpec() ──▶ <Chart> (react-vega)
                   render-time          literal annotation
                   invariants:          layers (findings,
                   axis/legend/label    callouts, thresholds)
                   legibility, geo fit   composed over the spec
```

`enhanceSpec` applies width-independent legibility invariants (so chart-quality bugs are
prevented structurally, not by agent compliance — covered by vitest regression tests);
`annotateSpec` composes literal annotation layers over the original spec. Provenance is
always rendered — sourcing is visible to the reader, never buried.

| Path | Page |
|---|---|
| `/` | `HomeFeed` — card grid of published stories |
| `/story/:slug` | `StoryPage` — full story with charts, sourcing, related articles |
| `/review` | admin review queue (paste `AUTH_TOKEN`; stored in `localStorage`) |

If the API is unreachable, the frontend falls back to the bundled example story, so
`npm run dev` shows content even without a backend. `VITE_API_BASE` (default
`http://localhost:8080`) overrides the API base.

### Shared rails (`core/`) and journalist agent (`agents/journalist/`)

`core/` is **genre-neutral**: it provides the integrity, claim-lint, render-lint, bundle
builder, dedupe, and bundle-size primitives reusable by any future agent type. Nothing in
`core/` imports a genre-specific module.

`agents/journalist/` is the journalist genre layer. Its prompt
([`agents/journalist/PROMPT.md`](agents/journalist/PROMPT.md)) runs the whole loop:
observe live news → score candidates → fetch real data → build a bundle → self-gate →
submit a draft. Helper scripts are **Python stdlib only** (they run in the scheduled
agent environment with no `pip install`). See [`agents/journalist/README.md`](agents/journalist/README.md).

The keystone is the **three-layer quality gate**:

1. **Numeric integrity** (`core/integrity.py`, universal) — every shipped statistic is
   **recomputed from the raw bundle rows** before submit. The agent never hand-writes a
   load-bearing number — `core/bundle_builder.py` (class `BundleBuilder`) *computes*
   every stat from the exact rows it ships, and `core/integrity.py` re-runs the **same
   shared deterministic math cores** from `catalog/derive.py` on those rows. A fabricated
   `r`, `beta_std`, `r2`, or partition is fatal by construction.

2. **Claim integrity** (`core/claim_lint.py`, universal) — badge-scoped prose honesty:
   mediation-language and categorical-causal-language bans, single-winner-on-collinear
   lint.

3. **Journalism-editorial** (`agents/journalist/editorial_journalist.py` + `agents/journalist/critique.py`) — broad causation-language ban, hypothesis-before-correlation, robustness nudge, and novelty/timeliness/synthesis taste checks.

`agents/journalist/submit.py` composes all three gates before POSTing a draft.

### Per-report workspace (`reports/<slug>/`)

Owned by the genre-neutral `core/report_workspace.py`, every report gets a gitignored
folder `reports/<slug>/` that persists the material behind the certified bundle so it
isn't lost to `/tmp`: `raw/` holds the fetched/internal inputs verbatim (each recorded
with provenance + a sha256 hash), `scripts/` holds the fetch/derive/build scripts the
agent wrote (each with a one-line purpose), `bundle.json` is a copy of the final certified
bundle, and `manifest.json` is the auditable index. The shared submitter finalizes the
manifest best-effort after a successful POST; reject/hard-delete keeps the folder and sets
`status=archived`. It serves **every** genre the same genre-blind way — the journalist
stops losing gathered data, and any future genre gets the same home for internal data +
working scripts. This folder is a filesystem
**sidecar only**: it's data (possibly proprietary), never source, and the certified bundle
plus the integrity gate remain the single source of truth — the workspace doesn't change them.
See `core/report_workspace.py` for the public API and the full manifest schema.

| Script | Role |
|---|---|
| `core/bundle_builder.py` | Programmatic bundle builder — computes every stat from shipped rows |
| `core/integrity.py` | Recompute-every-stat-from-raw-rows certification (called by `agents/journalist/submit.py`) |
| `core/claim_lint.py` | Universal claim-integrity: badge-scoped mediation/causal-language bans, collinearity honesty |
| `agents/journalist/submit.py` | Validate (schema + all three gate layers) then POST; `--dry-run` validates only |
| `core/render_lint.py` | Static chart-legibility lint (label crowding, >8 series, out-of-range annotations) — mirrors `enhanceSpec.ts` |
| `agents/journalist/editorial_journalist.py` | Journalism-editorial: broad causation-language ban, hypothesis-before-correlation, robustness nudge |
| `agents/journalist/critique.py` | Deterministic "hostile editor": overclaim-on-weak-r, textbook patterns, circularity, novelty/timeliness |
| `agents/journalist/news.py` | Harvests live headlines (RSS/Atom) so the agent observes before it hypothesizes |
| `agents/journalist/taste.py` / `record_feedback.py` | Owner taste memory (`TASTE.md`) — reviewer decisions feed back into the next run |

### Certified analytical devices

Each "story shape" is backed by a deterministic math core in `catalog/derive.py`, a
`BundleBuilder` helper that ships the raw rows, and an `integrity.py` recompute check —
so the headline stat is reproducible from the bundle, not asserted:

| Device | What it shows | Builder |
|---|---|---|
| **Correlation** | Pairwise Pearson r with outlier/log robustness | `add_scatter` |
| **Multivariate model / defiers** | OLS on a predictor set (`beta_std`/`partial_r`/VIF/`r2`); ships defiers as residuals-as-subject + an added-variable plot | `add_regression` |
| **Typology / clustering** | Population splits into k profiles, with silhouette + a non-trivial-k guard | `add_typology` |
| **Change-point detection** | A structural break in a single series | `add_change_point` |
| **Within-entity (fixed-effects) panel** | Demeaned within-entity slope, certifying **both** the within and the pooled beta on the badge | `add_within_regression` |
| **Descriptive association-decomposition** | How an observed association attenuates after adjustment — **strictly non-causal** (mediation-language lint is fatal) | `add_decomposition` |

`add_bubble` and `add_small_multiples` are additional encodings of the relationship.
`*_from_dataset` variants take rows the agent already built.

### The dataset catalog (`catalog/`)

A registry of pre-vetted, tidy, **joinable** open datasets (Our World in Data, FRED, …)
so the agent doesn't re-source from scratch each run. Datasets share a join key
(`[iso3, year]` for countries, `[fips, year]`/`[fips]` for US states), turning the
catalog into a combinatorial idea space. See [`catalog/README.md`](catalog/README.md).

| File | Role |
|---|---|
| `manifest.json` | Registry: id, domain, `entity_grain`, `join_keys`, raw `source_url`, publisher, license |
| `fetch.py` | Download raw bytes → parse → **tidy long** CSV (string-typed join key) + provenance meta |
| `join.py` | `inner_join` two datasets → rows + Pearson r with robustness checks |
| `derive.py` | The shared **deterministic math cores** (multi-join, per-capita/ratio/index, residualize, `multi_regress`, within-regress, decompose, clustering) — reused verbatim by `integrity.py` |
| `screen.py` | Sweep modes: survive-the-wealth-control, strongest independent driver, Simpson's reversals, typology, change-point, within-sweep |
| `classify.py` | Categorical entity classification (iso3 → region / income group) for reversals + faceting |
| `mapcheck.py` | Verify a dataset's region keys cover a map geometry — run before any choropleth |

**Map join keys** are the two classic pitfalls the catalog encodes: a US choropleth keys
on **zero-padded string FIPS**, and a world choropleth keys on **UN M49 numeric string**
(not ISO alpha-3). Wrong-typed keys match zero features and render a blank map that still
passes schema validation — always run `mapcheck.py` first.

## Prerequisites

- **Go** 1.22+ (CI uses 1.25)
- **Node** 18+ and npm (CI uses 22)
- **Python** 3.x (stdlib only; CI uses 3.14)
- `jq` and `curl` for the seed script (optional)

## Testing

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs three jobs: Go, Python,
and Frontend. The Python suites share the package name `tests`, so a single rootdir
collection collides — each must be discovered **per-directory**. This repo uses
`unittest`, **not** pytest. CI runs the `core/`, `agents/journalist/`, and `catalog/`
suites as separate discover steps (a future genre adds its own `agents/<genre>/tests`
step).

```bash
# Go: build, vet, unit tests (schema + cross-field validation, store, handlers)
go build ./... && go vet ./... && go test ./...

# Python — run each suite SEPARATELY with unittest discover (package-name collision
# if combined; this repo uses unittest, not pytest):
python3 -m unittest discover -s core/tests               -p "test_*.py"
python3 -m unittest discover -s agents/journalist/tests  -p "test_*.py"
python3 -m unittest discover -s catalog/tests            -p "test_*.py"

# Frontend: typecheck, lint, build, and vitest
cd frontend && npx tsc --noEmit && npm run lint && npm run build && npm test
```

### Browser / UI verification

A passing build proves the frontend compiles, not that it renders. To verify the running
UI, start both servers (with a seeded story) and run the Playwright harness:

```bash
node scripts/verify-ui.mjs
```

It drives headless Chromium, writes per-page **and per-visual** screenshots to
`verification/*.png`, asserts the Vega charts actually draw (non-zero svg/canvas), and
tallies console errors. **Read the PNGs yourself** — assertions don't prove a chart shows
real plotted data. Optional env: `BASE_URL` (default `http://localhost:5173`),
`ADMIN_TOKEN`.

## Running the agent

The agent authenticates via the **Claude subscription (OAuth)** — do **not** set
`ANTHROPIC_API_KEY`, which bypasses the subscription and bills at full API rates. To run
one pipeline pass interactively, open Claude Code at the project root and use
[`agents/journalist/PROMPT.md`](agents/journalist/PROMPT.md) as the prompt; it runs every stage and calls
`agents/journalist/submit.py` at the end. See [`agents/journalist/SCHEDULE.md`](agents/journalist/SCHEDULE.md) to register it as a
recurring routine and for billing/auth constraints.

Local dry runs (no server needed):

```bash
python3 agents/journalist/submit.py --dry-run schema/examples/example-story.json   # schema + integrity
python3 core/render_lint.py --strict schema/examples/example-story-annotated.json
python3 agents/journalist/critique.py --strict schema/examples/example-story-annotated.json
python3 agents/journalist/taste.py                                      # owner taste memory
python3 agents/journalist/news.py                                       # live headline harvest
```

## Building for production

```bash
go build -o bin/server ./cmd/server   # backend binary
cd frontend && npm run build          # static assets → frontend/dist
```

## Contributing conventions

- **Trunk-based**: commit straight to `main`, no PRs, no feature branches. Each commit is
  one self-contained, working unit — **build (and UI-verify where it matters) before you
  commit**, so `main` stays releasable.
- **Keep regenerable artifacts out of git** — already gitignored: `verification/`,
  `catalog/data/`, `*.db`, `node_modules/`, `__pycache__/`, root `bundle.json`. Check
  `git status` before committing so nothing bulky or secret slips in.
- **Data-sourcing discipline**: data comes only from authoritative providers via
  `catalog/fetch.py` (raw bytes → parse), with full provenance (`source_url`, `publisher`,
  `license`, `retrieved_at`) and a strict tidy-long shape. Never transcribe rows from a
  summarizing fetch; never recall a number from memory.
- **Commit messages**: concise imperative subject + why; end with the
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>` trailer.

## Project layout

```
schema/              JSON Schema + example stories (the data contract)
cmd/server/          Go HTTP server entrypoint
internal/api/        HTTP handlers, auth, CORS
internal/store/      SQLite store
internal/validate/   Schema + cross-field validation (embedded schema)
frontend/            React SPA (components, pages, API client, render pipeline)
core/                Genre-neutral rails (bundle_builder, integrity, claim_lint, render_lint, dedupe, bundle_size)
agents/journalist/   Journalist pipeline (PROMPT.md, submit/critique, editorial/news/taste)
catalog/             Pre-vetted joinable datasets + shared deterministic math cores
reports/             Per-report workspaces (raw/, scripts/, bundle + manifest) — gitignored, generated
scripts/             seed.sh (smoke test), verify-ui.mjs (browser verification), one-off probes
docs/DESIGN.md       Original design doc
```
