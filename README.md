# Throughline

> **I don't trust the model — I recompute its claims.**

**Throughline** is a data-journalism platform where an autonomous LLM agent *proposes* a data
story and an **independent integrity gate recomputes every statistic from the raw rows shipped in
the bundle**, rejecting anything it can't reproduce — plus anything that overclaims cause,
forecasts, or asserts a number with no source. The agent is treated as an untrusted author; the
gate is the thing you trust.

- **What** — An agent discovers a finding in open data, builds a self-contained **Story bundle**
  (datasets + Vega-Lite charts), and submits it. A deterministic gate re-derives every load-bearing
  number from the exact rows in that bundle. A human reviews what survives and publishes.
- **Why** — LLMs hallucinate statistics, overclaim causation, and crown a single "driver" on
  collinear data. "I built an AI app" is easy; *an AI app whose every number is mechanically
  verified before it can publish* is the hard, interesting part. This project is built around the
  **AI failure modes**, not around the model.
- **How** — The agent never hand-writes a stat. A builder computes each one from the rows it
  ships; the gate re-runs the **same deterministic math cores** on those rows and fails on any
  mismatch beyond floating-point tolerance. A fabricated `r`, `R²`, `β`, Gini, return, or
  percentile is fatal **by construction**.

> **Precise self-claim (this is a verification project, so the claim must itself be exact):** the
> gate recomputes every *shipped statistic* from the *raw rows carried in the bundle* (those rows
> carry source provenance and are sample-checked against the catalog CSV they cite). It does **not**
> independently re-fetch from the original publisher, and a statistic stated only in *prose* — with
> no machine-readable badge — is *not* recomputed. Closing that prose gap is exactly what the
> badge-everything discipline below is for.

📍 **Live:** _(deployment placeholder — not yet public)_
🖼️ **Screenshots:** _(add `docs/screenshots/*.png` here — home masthead, a published story, the
review queue)_

---

## Verification in practice — the gate in action

Every example below is **code-enforced and test-backed** (file references included), not
aspirational.

- **Recompute mismatch → fatal.** When a bundle claims a `pearson_r` / `R²` / `β` that doesn't
  match the value re-derived from its own rows, the gate fails with `stat-verification` and the
  message *"A number you did not compute is prose — fix stats.pearson_r or the rows."*
  ([`core/integrity.py:710`](core/integrity.py)). A real instance: the deleted
  `comparison-story.json` example shipped a caption claiming Pearson r = −0.93 with **no stats
  badge** (so the gate never checked it) while the real r on its rows was −0.958 — caught in human
  review and removed (commit `2ea7364`). That gap is precisely why every load-bearing number must
  live in a recomputed badge, not prose.
- **Forecast / advice language → fatal.** The market-research honesty lint rejects forward-looking
  and recommendation constructions: `mr-forecast` and `mr-advice` are fatal, so *"The index will
  rise next week."* and *"We recommend buying the dip."* are blocked, while descriptive past-tense
  prose ("sold off", "fell") passes by design
  ([`agents/market_research/editorial_market_research.py`](agents/market_research/editorial_market_research.py),
  tested in [`.../tests/test_editorial_market_research.py`](agents/market_research/tests/test_editorial_market_research.py)).
- **Causal overclaim on a descriptive stat → fatal.** A variance-decomposition may only be
  described, never causalized: `mediation-language` (banned: *"mediates"*, *"operates through"*,
  *"channel"*) and `categorical-causal-language` (banned: *"drives"*, *"determines"*, *"responsible
  for"*) are fatal. *"x operates through z … the channel that mediates it"* is rejected; the honest
  rewrite *"about 47% of the association is accounted for by z"* passes
  ([`core/claim_lint.py`](core/claim_lint.py), before/after in
  [`core/tests/test_mediation_lint.py`](core/tests/test_mediation_lint.py)).
- **Single-winner on collinear data → flagged.** Crowning one predictor ("the main driver") when
  the model's VIF signals collinearity fires `single-winner-on-collinear`
  ([`core/claim_lint.py:320`](core/claim_lint.py)); a decomposition built on a severely collinear
  adjustor set is **fatal** (`decomposition-collinear`, [`core/integrity.py`](core/integrity.py)) —
  the agent cannot present an unstable artifact as a finding.
- **Out-of-enum relationship → rejected before the gate even runs.** The schema whitelists exactly
  seven descriptive relationship types; an unknown or aspirational badge type is rejected at JSON
  Schema validation ([`schema/story.schema.json:582`](schema/story.schema.json)).

## The threat model (named explicitly)

The platform is designed against four specific ways an LLM data story goes wrong:

| Failure mode | What it looks like | Defense |
|---|---|---|
| **Hallucinated statistics** | A confidently-stated `r`/`R²`/return that isn't in the data | Recompute every badge from the shipped rows; mismatch is fatal |
| **Causal overclaim** | "X drives Y" from an observational association | Causal-language bans (broad journalist ban + `mediation`/`categorical` claim-lints) |
| **Single-winner-on-collinear** | Crowning one "driver" when predictors are collinear | VIF-gated single-winner lint; collinear decompositions fatal |
| **Stale data** | A "recent" market move quietly months out of date | `as_of` (RFC3339) required + `mr-as-of` fatal on undated market explainers |

## How it works

```mermaid
flowchart LR
    A["Autonomous agent<br/>proposes a story"] --> B["Story bundle<br/>datasets + Vega-Lite visuals"]
    B --> C{"Integrity gate<br/>recompute every stat<br/>from the raw rows"}
    C -- "mismatch / overclaim / unsourced" --> R["❌ Rejected"]
    C -- "reproduces cleanly" --> D["Human review"]
    D --> E["✅ Publish"]
```

A **genre-neutral core** (data, stats, integrity, publishing rails) hosts multiple **agent
genres** on common rails; the certified data core stays genre-blind. Three genres are implemented —
**journalist** (true-but-surprising findings), **market-research** (descriptive, as-of-dated market
explainers — never forecasts/advises/causalizes), and **industry-forecaster** (attributed-or-data-
grounded forward claims) — registered through a four-seam genre registry so a new genre slots in
without touching the data core. (The platform-as-product framing is intentionally kept light here;
the deep dive lives in [Architecture](#architecture) below.)

See [`docs/DESIGN.md`](docs/DESIGN.md) for the original design rationale and
[`docs/adding-a-genre.md`](docs/adding-a-genre.md) for how to add a genre.

## Verification eval

> _Scaffold — red-team numbers slot in here without restructuring._

A planned adversarial eval that measures the gate the way a reviewer would: feed it bundles with
**deliberately corrupted statistics, smuggled causal/forecast language, and stale dates**, and
report catch-rate and false-positive-rate per failure mode.

| Failure mode | Injected cases | Caught | Missed | False positives |
|---|---|---|---|---|
| Hallucinated statistic | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| Causal overclaim | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| Single-winner-on-collinear | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| Stale data | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

Today the guarantees are enforced by the unit/integration suites cited above (see
[Testing](#testing)); this section will hold the end-to-end red-team results.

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
> CORS allowlist is fixed to that exact origin, so any other port makes the frontend silently
> fall back to the bundled example story.

---

## Architecture

The system is layers around one data contract — a **Story bundle** (datasets + Vega-Lite
visuals + optional articles) validated end to end. The contract carries an optional `agent_type`
field (enum, default `journalist`) and an optional `payload` object so a genre can attach a
structured narrative without restructuring the envelope.

Each agent **genre** declares its own required format through a four-seam **genre registry**:
the JSON Schema (`agent_type` enum + a per-genre `allOf` if/then + a `<Genre>Payload` `$def`),
the Go genre table (`internal/validate/genre.go`), the Python registry (`core/genre.py` +
per-genre self-registration under `agents/<genre>/genre.py`), and the frontend renderer registry
(`frontend/src/renderers/registry.ts`). Absent `agent_type` resolves to the journalist default at
every seam, and the certified data core stays **genre-blind**. Three genres are registered today —
**journalist**, **market-research**, and **industry-forecaster**; the registry takes another
without restructuring. To add one, see [`docs/adding-a-genre.md`](docs/adding-a-genre.md).

| Layer | Stack | Location |
|-------|-------|----------|
| Data contract | JSON Schema (draft 2020-12) | `schema/`, `internal/validate/` |
| Backend API | Go + SQLite (`modernc.org/sqlite`) | `cmd/server`, `internal/` |
| Frontend | Vite + React + TS + Tailwind + Vega-Lite | `frontend/` |
| Shared rails | Genre-neutral integrity, claim-lint, render-lint, bundle builder, genre registry, report workspace | `core/` |
| Agent genres | Prompt-driven pipelines that import `core/`; one package per genre | `agents/journalist/`, `agents/market_research/`, `agents/industry_forecaster/` |
| Dataset catalog | Pre-vetted joinable open data + deterministic math cores | `catalog/` |

The flow: an **agent genre** discovers a finding (or explainer) and emits a bundle → the
**Go API** validates it hard and stores it as a `draft` → a human **reviews/publishes** → the
**React/Vega frontend** renders it through the genre's registered renderer. The Go API is a
strict gatekeeper; all judgment and discovery live in the agent.

### Genres

`agent_type` selects the genre. An **absent** `agent_type` is the grandfathered **journalist**
default — existing bundles validate and render unchanged. `core/` is import-clean of `agents/*`:
dependencies flow downward only, so the data core never knows which genre it is serving.

- **journalist** (`agents/journalist/`) — data-storytelling. Carries no structured payload (its
  `payload` stays the loose generic object). Its doctrine:
  - **Earn the surprise.** A story is worth publishing only if a smart reader would *guess wrong*
    before seeing the data. Every run writes an **expectation** and a **finding** that
    contradicts it. A correct-but-obvious story ("richer countries emit more") is a failed run.
  - **Structure over single-winner.** On collinear observational data, crowning one "driver" is
    often dishonest; the agent prefers a *typology* (the population splits into N profiles) or the
    *defiers* of a joint model (entities shipped as residuals-as-subject).
  - **Correlation is a fact; causation is prose.** A broad causation-language ban plus taste
    checks (novelty, timeliness, synthesis) run in the journalist-editorial gate.

- **market-research** (`agents/market_research/`) — on-demand market explainers. Requires a
  structured `payload` (validated by `MarketResearchPayload` in the schema): `as_of` (RFC3339),
  `subject`, `coverage` (covered[] + dated `gaps[]`), ordered `sections[]` (heading + descriptive
  prose + the certified `visual_ids` it references), and `limits`. Its remit is enforced by an
  **honesty lint** (`agents/market_research/editorial_market_research.py`): `mr-as-of`,
  `mr-causal-language`, `mr-forecast`, and `mr-advice` are **fatal**; ambiguous soft-forward /
  call-to-action wording **warns**; descriptive past-tense market prose ("sold off", "fell")
  passes clean by design. A missing macro tether warns. See
  [`agents/market_research/README.md`](agents/market_research/README.md).

- **industry-forecaster** (`agents/industry_forecaster/`) — the one **forward-looking** genre.
  Requires an `IndustryForecasterPayload`. Forward-looking prose is allowed, but only under an
  attributed-OR-data-grounded honesty model: every forward statement must map to a registered
  `forward_claims[]` entry that **cites an external source OR lists `grounds[]`** (ids of this
  bundle's datasets/visuals). Its lint (`editorial_industry_forecaster.py`) is fatal on
  `if-as-of`, `if-causal-language`, `if-advice`, `if-forecast-unattributed` (a forward construction
  with no backing claim), and `if-claim-unjustified` (a registered claim with neither a source nor
  grounds). **Data integrity is not relaxed** — datasets/visuals/stats remain the only recomputed
  surfaces; projections are sourced attributions, never recomputed numbers.

All three genres also expose an optional **feed/review summary preview** (the Go genre table's
`summaryPreview` hook), so cards on the home feed and review queue show a genre-aware blurb.

### The three-layer quality gate

Quality is enforced by a **three-layer gate**, two layers universal and one genre-specific:

1. **Numeric integrity** (`core/integrity.py`, universal) — recompute / badge-match / provenance.
2. **Claim integrity** (`core/claim_lint.py`, universal) — badge-scoped prose honesty:
   mediation-language and categorical-causal-language bans, single-winner-on-collinear lint.
3. **Genre-editorial** — the genre's own `editorial_checks` hook (journalist: broad
   causation-language ban + taste via `agents/journalist/editorial_journalist.py` and
   `critique.py`; market-research: the `mr-*` honesty lint).

The shared `agents/journalist/submit.py` is **genre-neutral**: it resolves the genre from the
bundle's `agent_type`, applies the genre's `required_top_level`, payload validator, and editorial
hooks, then POSTs. There is no separate per-genre submit script.

### Backend (Go API, `:8080`)

Small HTTP service storing each story as a validated JSON bundle in **one SQLite column** plus a
few indexed fields (slug, status, published_at, tags, `agent_type`). Validation is staged: JSON
Schema (draft 2020-12) → cross-field rules (every `Visual.dataset_id` resolves to a `Dataset` in
the same story, every encoded column exists, every dataset carries full provenance) → genre
enforcement (`resolveGenre`/`enforceGenre` in `internal/validate/genre.go`: envelope, forbidden
fields, `payloadRequired`). A single bearer token (`AUTH_TOKEN`) guards write/admin endpoints.
Layout: `cmd/server`, `internal/api`, `internal/store`, `internal/validate`.

> The schema is a **dual-file** contract that must stay byte-identical:
> `schema/story.schema.json` is **canonical** (used by `agents/journalist/submit.py` for
> client-side pre-validation), and `internal/validate/story.schema.json` is an `//go:embed`
> copy compiled into the Go binary (the copy the server enforces).
> `TestSchemaFilesByteIdentical` in
> [`internal/validate/schema_sync_test.go`](internal/validate/schema_sync_test.go) fails if they
> drift. **Any schema edit must touch BOTH files** — edit the canonical root file, then copy it
> verbatim to the embedded path.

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
| `AUTH_TOKEN` | _(unset)_ | Bearer token for write/admin. **Required** — the server refuses to start if unset. |

### Frontend (React + Vega-Lite, `:5173`)

A Vite SPA. `StoryPage` looks up the renderer for `story.agent_type` via the renderer registry
(`getRenderer` falls back to the journalist renderer for an absent or unknown genre); each genre
renderer reuses the shared data/visual layer (`StoryHeader`, `VisualBlock`, `SourceList`) and
draws its payload on top. One `<Chart>` primitive renders **any** Vega-Lite spec — "line/bar/
scatter/choropleth" are just different specs, not different components. The render pipeline is:

```
vega_lite spec ──▶ enhanceSpec() ──▶ annotateSpec() ──▶ <Chart> (react-vega)
                   render-time          literal annotation
                   invariants:          layers (findings,
                   axis/legend/label    callouts, thresholds)
                   legibility, geo fit   composed over the spec
```

`enhanceSpec` applies width-independent legibility invariants (so chart-quality bugs are
prevented structurally, not by agent compliance — covered by vitest regression tests);
`annotateSpec` composes literal annotation layers over the original spec. Provenance is always
rendered — sourcing is visible to the reader, never buried.

| Path | Page |
|---|---|
| `/` | `HomeFeed` — card grid of published stories (genre-aware preview) |
| `/story/:slug` | `StoryPage` — full story routed through the genre renderer |
| `/review` | admin review queue (paste `AUTH_TOKEN`; stored in `localStorage`) |

If the API is unreachable, the frontend falls back to the bundled example story, so `npm run dev`
shows content even without a backend. `VITE_API_BASE` (default `http://localhost:8080`) overrides
the API base.

### Shared rails (`core/`)

`core/` is **genre-neutral**: integrity, claim-lint, render-lint, the bundle builder, dedupe,
bundle-size, the genre registry, and the per-report workspace — all reusable by any genre.
Nothing in `core/` imports a genre-specific module.

| Script | Role |
|---|---|
| `core/bundle_builder.py` | Programmatic bundle builder (`BundleBuilder`) — computes every stat from the rows it ships; `set_agent_type` / `set_payload` declare a genre |
| `core/integrity.py` | Recompute-every-stat-from-raw-rows certification (the trust moat; genre-blind) |
| `core/claim_lint.py` | Universal claim-integrity: badge-scoped mediation/causal-language bans, collinearity honesty |
| `core/genre.py` | Genre-neutral registry — `Genre` dataclass + `register`/`resolve`, `DEFAULT_AGENT_TYPE = "journalist"` (import-clean of `agents/*`) |
| `core/render_lint.py` | Static chart-legibility lint (label crowding, >8 series, out-of-range annotations) — mirrors `enhanceSpec.ts` |
| `core/report_workspace.py` | Per-report workspace (`reports/<slug>/`) — provenance-only, genre-blind |
| `agents/journalist/submit.py` | Shared, genre-neutral submitter — validate (schema + all three gate layers) then POST; `--dry-run` validates only |
| `agents/journalist/editorial_journalist.py`, `critique.py`, `news.py`, `taste.py` | Journalist-editorial: causation-language ban, hostile-editor critique, live-headline harvest, owner taste memory |
| `agents/market_research/genre.py`, `editorial_market_research.py` | Market-research payload validator + `mr-*` honesty lint |
| `agents/industry_forecaster/genre.py`, `editorial_industry_forecaster.py` | Industry-forecaster payload validator + `if-*` attributed-or-grounded honesty lint |

### The certified-stat keystone

Every load-bearing number is **recomputed from the raw bundle rows** before submit. The agent
never hand-writes a stat: `core/bundle_builder.py` *computes* each one from the exact rows it
ships, and `core/integrity.py` re-runs the **same shared deterministic math cores** from
`catalog/derive.py` on those rows. A fabricated `r`, `beta_std`, `r2`, return, percentile, or
partition is fatal by construction. This gate is **genre-blind** — it is the trust moat both
genres lean on, never relaxed by a genre.

Each "story shape" is backed by a deterministic core in `catalog/derive.py`, a `BundleBuilder`
helper that ships the raw rows, and an `integrity.py` recompute check:

| Device / relationship | What it shows | Builder |
|---|---|---|
| **Correlation** | Pairwise Pearson r with outlier/log robustness | `add_scatter` |
| **Multivariate model / defiers** | OLS on a predictor set (`beta_std`/`partial_r`/VIF/`r2`); ships defiers as residuals-as-subject + an added-variable plot | `add_regression` |
| **Typology / clustering** | Population splits into k profiles, with silhouette + a non-trivial-k guard | `add_typology` |
| **Change-point detection** | A structural break in a single series | `add_change_point` |
| **Within-entity (fixed-effects) panel** | Demeaned within-entity slope, certifying **both** the within and the pooled beta | `add_within_regression` |
| **Association-decomposition** | How an observed association attenuates after adjustment — **strictly non-causal** (mediation-language lint is fatal) | `add_decomposition` |
| **Categorical / eta² decomposition** | Between-group share of variance explained by a categorical grouping | `add_categorical_decomposition` |
| **Concentration** | Gini coefficient + top-k share | `add_concentration` |
| **Period return** | Realized %-return of a price/level over a period (the move) | `add_period_return` |
| **Historical percentile** | Where today's move sits in its own historical distribution | `add_historical_percentile` |

`add_bubble` and `add_small_multiples` are additional encodings; `*_from_dataset` variants take
rows the agent already built.

### Per-report workspace (`reports/<slug>/`)

Owned by the genre-neutral `core/report_workspace.py`, every report gets a gitignored folder
`reports/<slug>/` that persists the material behind the certified bundle so it isn't lost to
`/tmp`: `raw/` holds the fetched/internal inputs verbatim (each recorded with provenance + a
sha256 hash), `scripts/` holds the fetch/derive/build scripts the agent wrote (each with a
one-line purpose), `bundle.json` is a copy of the final certified bundle, and `manifest.json` is
the auditable index (raw/derived registration, script lineage edges, statuses
working/certified/submitted/archived). The shared submitter finalizes the manifest best-effort
after a successful POST; reject/hard-delete keeps the folder and sets `status=archived`. It
serves **every** genre the same genre-blind way (the `agent_type` is merely recorded; `null` ==
journalist). This folder is a filesystem **sidecar only** — provenance, never source, and it
**never feeds certification**: the certified bundle plus the integrity gate remain the single
source of truth.

### The dataset catalog (`catalog/`)

A registry of pre-vetted, tidy, **joinable** open datasets so an agent doesn't re-source from
scratch each run. Datasets share a join key per grain, turning the catalog into a combinatorial
idea space. See [`catalog/README.md`](catalog/README.md).

| File | Role |
|---|---|
| `manifest.json` | Registry: id, domain, `entity_grain`, `join_keys`, raw `source_url`, publisher, license |
| `fetch.py` | Download raw bytes → parse → **tidy long** CSV (string-typed join key) + provenance meta (OWID, FRED, Stooq) |
| `providers_market.py` | SEC EDGAR company-facts (`fetch_edgar_companyfacts`; sends a descriptive User-Agent — SEC 403s the generic one) |
| `join.py` | `inner_join` two datasets → rows + Pearson r with robustness checks |
| `derive.py` | The shared **deterministic math cores** (multi-join, per-capita/ratio/index, residualize, `multi_regress`, within-regress, decompose, clustering, change-point, eta², Gini/top-k, `period_return_from_rows`, `historical_percentile_from_rows`) — reused verbatim by `integrity.py` |
| `screen.py` | Sweep modes: survive-the-wealth-control, strongest independent driver, Simpson's reversals, typology, change-point, within-sweep |
| `classify.py` | Categorical entity classification (iso3 → region / income group) for reversals + faceting |
| `mapcheck.py` | Verify a dataset's region keys cover a map geometry — run before any choropleth |

**Data sources** (authoritative public providers, raw bytes → parse, full provenance):

| Source | Grain(s) | Reachability |
|---|---|---|
| **Our World in Data** | `country_year` (`[iso3, year]`) | Reliable |
| **FRED** (St. Louis Fed) | `us_state`/`us_county` (`[fips, year]`), `fred_series` (national series at `[series_id, date]`) | Reliable, keyless — the macro + price workhorse |
| **Stooq** | `ticker_date` (`[ticker, date]`, daily price) | Best-effort — datacenter-IP-blocked by a JS anti-bot; US symbols need a `.us` suffix. On failure, record a dated `coverage.gaps` entry and re-anchor on a FRED equivalent — **never fabricate** |
| **SEC EDGAR** | company-facts (single-name fundamentals) | Works with a descriptive User-Agent |

**Map join keys** are the two classic pitfalls the catalog encodes: a US choropleth keys on
**zero-padded string FIPS**, a world choropleth on **UN M49 numeric string** (not ISO alpha-3).
Wrong-typed keys match zero features and render a blank map that still passes schema validation —
always run `mapcheck.py` first.

## Prerequisites

- **Go** 1.22+ (CI uses 1.25)
- **Node** 18+ and npm (CI uses 22)
- **Python** 3.x (stdlib only; CI uses 3.14)
- `jq` and `curl` for the seed script (optional)

## Testing

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs three jobs: Go, Python, and
Frontend. The Python suites share the package name `tests`, so a single rootdir collection
collides — each must be discovered **per-directory**. `core/tests` mixes `unittest.TestCase`
classes with pure-pytest modules (bare `def test_*`, `import pytest`), so it runs under **pytest**;
the four agent/catalog suites are pure stdlib **unittest**.

```bash
# Go: build, vet, unit tests (schema + cross-field validation, store, handlers)
go build ./... && go vet ./... && go test ./...

# Python — run each suite SEPARATELY (package-name collision if combined). core/tests
# needs pytest (it mixes unittest classes + pytest-style modules); the rest are unittest:
python3 -m pytest core/tests -p no:randomly
python3 -m unittest discover -s catalog/tests                    -p "test_*.py"
python3 -m unittest discover -s agents/journalist/tests          -p "test_*.py"
python3 -m unittest discover -s agents/market_research/tests      -p "test_*.py"
python3 -m unittest discover -s agents/industry_forecaster/tests  -p "test_*.py"

# Frontend: typecheck, lint, build, and vitest
cd frontend && npx tsc --noEmit && npm run lint && npm run build && npm test
```

> CI's Python job runs all five suites: `core/tests` (under pytest), plus `catalog/tests`,
> `agents/journalist/tests`, `agents/market_research/tests`, and `agents/industry_forecaster/tests`
> (under unittest). When adding a genre, wire its test suite into CI the same way, per the
> checklist in [`docs/adding-a-genre.md`](docs/adding-a-genre.md).

### Browser / UI verification

A passing build proves the frontend compiles, not that it renders. To verify the running UI,
start both servers (with a seeded story) and run the Playwright harness:

```bash
node scripts/verify-ui.mjs
```

It drives headless Chromium, writes per-page **and per-visual** screenshots to
`verification/*.png`, asserts the Vega charts actually draw (non-zero svg/canvas), and tallies
console errors. **Read the PNGs yourself** — assertions don't prove a chart shows real plotted
data. Optional env: `BASE_URL` (default `http://localhost:5173`), `ADMIN_TOKEN`.

## Running an agent

Agents authenticate via the **Claude subscription (OAuth)** — do **not** set `ANTHROPIC_API_KEY`,
which bypasses the subscription and bills at full API rates. To run one pipeline pass
interactively, open Claude Code at the project root and use the genre's prompt:

- journalist: [`agents/journalist/PROMPT.md`](agents/journalist/PROMPT.md)
- market-research: [`agents/market_research/PROMPT.md`](agents/market_research/PROMPT.md)
- industry-forecaster: [`agents/industry_forecaster/PROMPT.md`](agents/industry_forecaster/PROMPT.md)

Each runs every stage and ends by calling the shared `agents/journalist/submit.py`. There is
**no automatic schedule** — the pipeline runs only when you trigger it by hand. See
[`agents/journalist/RUNNING.md`](agents/journalist/RUNNING.md) for how to run it on demand
and for billing/auth constraints.

Local dry runs (no server needed):

```bash
python3 agents/journalist/submit.py --dry-run schema/examples/example-story.json          # journalist
python3 agents/journalist/submit.py --dry-run schema/examples/market-research-explainer.json  # market-research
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

- **Trunk-based**: commit straight to `main`, no PRs, no feature branches. Each commit is one
  self-contained, working unit — **build (and UI-verify where it matters) before you commit**, so
  `main` stays releasable. Stage by path; never `git add -A`.
- **Keep regenerable artifacts out of git** — already gitignored: `reports/`, `verification/`,
  `catalog/data/`, `*.db`, `node_modules/`, `__pycache__/`, `bin/`, `dist/`, root `bundle.json`.
  Check `git status` before committing so nothing bulky or secret slips in.
- **Data-sourcing discipline**: data comes only from authoritative providers via the catalog (raw
  bytes → parse), with full provenance (`source_url`, `publisher`, `license`, `retrieved_at`) and
  a strict tidy-long shape. Never transcribe rows from a summarizing fetch; never recall a number
  from memory.
- **Schema edits touch BOTH files** — edit canonical `schema/story.schema.json`, then copy it
  verbatim to `internal/validate/story.schema.json` (the byte-identity test enforces it).
- **Commit messages**: concise imperative subject + why; end with the
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>` trailer.

## Project layout

```
schema/              JSON Schema + example stories (the data contract)
cmd/server/          Go HTTP server entrypoint
internal/api/        HTTP handlers, auth, CORS
internal/store/      SQLite store (agent_type column, nullable)
internal/validate/   Schema + cross-field + genre validation (embedded schema, genre table)
frontend/            React SPA (components, pages, API client, render pipeline, renderer registry)
core/                Genre-neutral rails (bundle_builder, integrity, claim_lint, render_lint, genre, report_workspace, dedupe, bundle_size)
agents/journalist/   Journalist genre (PROMPT.md, genre.py, shared submit/critique, editorial/news/taste)
agents/market_research/  Market-research genre (PROMPT.md, genre.py + payload validator, honesty lint)
agents/industry_forecaster/  Industry-forecaster genre (PROMPT.md, genre.py + payload validator, if-* honesty lint)
catalog/             Pre-vetted joinable datasets + shared deterministic math cores
reports/             Per-report workspaces (raw/, scripts/, bundle + manifest) — gitignored, generated
scripts/             seed.sh (smoke test), verify-ui.mjs (browser verification), one-off probes
docs/DESIGN.md       Original design doc
docs/adding-a-genre.md   Four-seam guide for registering a new genre
```
