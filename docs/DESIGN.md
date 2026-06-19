# DataViz — Design Doc

A lightweight, beautiful data-visualization site. **On demand** (not on any timer), an
agent pipeline finds **under-reported** stories backed by **interesting, well-sourced
datasets**, builds visualizations, and publishes them to a review queue. A human
approves; the story goes public.

The differentiator is not "AI makes charts." It's **trustworthy, traceable data on
stories that aren't dominating the headlines.**

The single load-bearing idea — read this first:

> **A number you did not compute is prose.** Every statistic on the page (a correlation,
> slope, percentile, share, count) must be **recomputable from the raw rows shipped in the
> bundle**. The integrity gate recomputes each one and **fails the bundle** on a mismatch;
> an unverifiable number is treated as fabricated. Datasets carry full provenance or they
> don't ship.

---

## 1. Principles

1. **Sourcing is structural, not aspirational.** A chart can only render numbers that
   exist in a committed, sourced dataset. The API rejects unsourced data. There is no
   path for a "remembered" number to reach the screen.
2. **Declarative content.** The agent emits JSON (a Story bundle): datasets with full
   provenance, Vega-Lite specs, factual captions, per-chart titles and provenance, and
   (genre-dependent) a structured `payload`. The frontend knows how to render it — no
   bespoke code per story.
3. **Strict API, smart agent.** The Go API is an unforgiving gatekeeper. All judgment
   and discovery live in the agent pipeline; the API only admits bundles that pass.
4. **Lightweight.** SQLite + JSON to start. One box can run the whole thing.
5. **Reusable components via one data contract.** A base Chart renders generically;
   chart types are specializations sharing the same dataset/spec contract.
6. **Recompute-by-construction integrity.** No statistic is trusted on the agent's word.
   The gate (`core/integrity.py`) re-derives every certified stat from the shipped rows
   using the same shared math the agent used, and fails on any real difference. This is
   genre-blind: it never relaxes for any genre.
7. **Editorial stance is genre-scoped, not universal.** What prose a genre may author is
   the genre's own editorial policy — see §6. The data/provenance/recompute rules above
   bind *every* genre identically; only the editorial layer varies.

> The journalist genre deliberately authors **no** narrative prose (it communicates
> through visuals, factual captions, provenance, and links to real articles). That is the
> journalist's editorial stance — **not** a system-wide ban. The market-research and
> industry-forecaster genres author structured explanatory `payload.sections[]` by design,
> each with a required non-empty `prose` field. See §6.

---

## 2. Core data contract

The whole system hinges on this. (Illustrative shapes; the authoritative JSON Schema
lives in `schema/story.schema.json`, embedded into the Go binary as
`internal/validate/story.schema.json` — the two are kept byte-identical.)

```jsonc
// Story (top-level envelope — the same 8 required fields for every genre)
{
  "slug": "string",                 // unique, URL-safe (REQUIRED)
  "title": "string",                // REQUIRED
  "dek": "string",                  // one-sentence factual subhead (REQUIRED)
  "topic_tags": ["string"],         // REQUIRED
  "status": "draft | published",    // REQUIRED
  "published_at": "RFC3339 | null", // REQUIRED (may be null)
  "datasets": [Dataset],            // REQUIRED
  "visuals": [Visual],              // REQUIRED

  // Genre seam (both OPTIONAL at the envelope level):
  "agent_type": "journalist | market-research | industry-forecaster",
                                    // ABSENT == journalist (the grandfathered default)
  "payload": { /* genre-specific structured content; shape per genre, see §6 */ },

  "articles": [Article]             // journalism-specific, OPTIONAL
}

// Dataset — provenance is REQUIRED
{
  "id": "string",
  "columns": [{ "name": "string", "type": "number|string|date", "unit": "string?" }],
  "rows": [ /* the REAL fetched data */ ],
  "source_url": "https://...",      // REQUIRED
  "publisher": "string",            // REQUIRED
  "license": "string",              // REQUIRED
  "retrieved_at": "RFC3339",        // REQUIRED
  "methodology_note": "string?"     // REQUIRED on a derived dataset
}

// Visual — references a dataset; cannot invent data
{
  "id": "string",
  "dataset_id": "string",           // must match a Dataset.id in this story
  "title": "string",                // REQUIRED — short takeaway headline (the point the
                                    //   chart makes); distinct from `caption`
  "caption": "string",              // REQUIRED — accessible description
  "provenance": {                   // REQUIRED — per-chart reader auditability
    "columns": ["string"],          //   the dataset columns (or transform outputs) this
                                    //   visual encodes; each must resolve to a real column
    "n": 123                        //   contributing row count; must not exceed shipped rows
  },
  "vega_lite": { /* Vega-Lite spec; encodings map to dataset columns */ },
  "callout": { /* optional */ },
  "annotations": [ /* optional */ ],
  "stats": { /* optional certified-stat linkage the integrity gate recomputes */ }
}

// Article — supporting news coverage (journalism genre)
{
  "title": "string",
  "url": "https://...",
  "publisher": "string",
  "published_at": "RFC3339"
}
```

### Validation rules (enforced by the API)
- Every `Dataset` has non-empty `source_url`, `publisher`, `license`, `retrieved_at`.
- Every `Visual` has a non-empty `title` and a `caption`, plus `provenance {columns, n}`:
  every entry in `provenance.columns` resolves to a real column of the visual's dataset
  (or a transform output), and `n` does not exceed the rows shipped in that dataset.
- Every `Visual.dataset_id` resolves to a `Dataset` in the same story.
- Every column referenced in a `vega_lite` encoding exists in that dataset's `columns`.
- `slug` is unique.
- `agent_type`, when present, is one of the registered genres; when absent, the bundle is
  validated as a journalist bundle. A genre that requires a `payload` (market-research,
  industry-forecaster) has it validated against that genre's payload schema.
- Beyond the schema: the **integrity gate** recomputes every certified statistic from the
  shipped rows (see §7) — this is what makes "a number you did not compute is prose"
  structural rather than aspirational.

> **Rendering choice:** Vega-Lite is a JSON grammar of graphics — declarative, agent-
> friendly, beautiful defaults. The frontend wraps it in styled React components, and
> applies render-time invariants (see §5) so charts draw legibly independent of width.

---

## 3. Backend (Go)

Small HTTP service. SQLite storing stories as validated JSON blobs + a few indexed
columns (slug, status, published_at, tags, `agent_type`).

### Endpoints
| Method | Path                      | Auth   | Purpose                              |
|--------|---------------------------|--------|--------------------------------------|
| POST   | `/api/stories`            | token  | Submit a Story bundle → `draft`. Validates hard. |
| POST   | `/api/stories/:id/publish`| token  | draft → published.                   |
| POST   | `/api/stories/:id/reject` | token  | discard/flag a draft.                |
| GET    | `/api/stories`            | public | List published (filters: tag, date). |
| GET    | `/api/stories/:slug`      | public | Full published story.                |
| GET    | `/api/admin/drafts`       | token  | Review queue.                        |

- Auth: single bearer token (env var) for write/admin. Keep it boring.
- Validation: the embedded JSON Schema is validated server-side, then cross-field passes,
  then **genre enforcement** (`internal/validate/genre.go`): `resolveGenre` maps
  `agent_type` to a genre (absent → journalist default, unknown → error) and applies that
  genre's required-envelope / `payloadRequired` rules. The agent uses the canonical copy of
  the same schema to self-check before POSTing — but the Go POST is the authoritative
  validator.
- Layout: `cmd/server`, `internal/store`, `internal/api`, `internal/validate`.

---

## 4. Frontend (React SPA + Vega-Lite)

Vite + React + TypeScript + Tailwind + `react-vega`. Consumes the Go API.

The frontend dispatches on `agent_type` through a **renderer registry**
(`frontend/src/renderers/registry.ts`): `getRenderer(agent_type)` returns the genre's
renderer, falling back to the journalist renderer for an absent or unknown genre (so an
unexpected genre never breaks rendering). Every genre renderer reuses the shared
data/visual layer (`StoryHeader`, `VisualBlock`, `SourceList`) and draws its genre payload
on top.

### Shared component hierarchy (the "good inheritance")
```
<StoryPage>              getRenderer(story.agent_type) →
  <StoryHeader>          title, dek, date, tags
  <VisualBlock>          repeated per visual
    └ <Chart>            base — takes (dataset, vegaLiteSpec)
                         renders any Vega-Lite type generically; per-chart title heading
                         above + a ChartSource provenance footer (publisher/license/n/
                         columns) below
  <SourceList>           per-dataset provenance (publisher, link, retrieved date, license)
  <RelatedArticles>      journalist genre — the linked pieces (title, publisher, date, URL)
  [genre payload]        market-research / industry-forecaster sections[] rendered here
<HomeFeed>               card grid of published stories (genre-aware preview)
```

`<Chart>` is the single rendering primitive; "line/bar/choropleth/scatter" are just
different specs, not different components. Title and provenance are always rendered —
sourcing is visible to readers, not buried.

### SEO note (SPA caveat)
A pure SPA hurts SEO/link-sharing. Mitigations: pre-render published story routes at
deploy time (or add lightweight server-side meta-tag injection in Go for `/story/:slug`
so OpenGraph/title work when shared). Decide before launch; not blocking for v1.

---

## 5. Render-invariants (chart quality is structural, not agent-trusted)

A passing build proves the frontend *compiles*, not that charts *draw legibly*. So chart
quality is enforced **structurally** at render time rather than by hoping the agent emits
a perfect spec: `enhanceSpec` applies width-independent invariants (year-axis spacing,
stacking order via a numeric rank field, tooltip/label normalization, end-label halos,
etc.), backed by vitest regression tests. New chart-quality bugs are fixed by adding an
invariant + a regression test, not by adding a rule to the agent prompt. UI changes that
matter are verified in a real headless browser (see the repo's CLAUDE.md for the harness).

---

## 6. The multi-agent / genre architecture

The pipeline is split into a **genre-neutral core** and **per-genre layers**:

```
core/                      shared, genre-BLIND rails (no imports from agents/*)
  genre.py                 the Genre descriptor + register()/resolve() registry
  integrity.py             recompute-by-construction statistical gate
  claim_lint.py, render_lint.py, bundle_builder.py, report_workspace.py, ...
  AGENT_HEADER.md          the binding, genre-neutral operating doctrine

agents/<genre>/            one directory per genre; depends on core/, never the reverse
  journalist/              the default genre — see below
  market_research/
  industry_forecaster/
```

Dependencies flow **downward only**: `agents/*` import from `core/`, never the reverse,
so the data math stays genre-blind. A genre adds **only** an `agent_type` value and,
optionally, a structured `payload` — it never touches the numeric integrity checks.

### Registered genres

- **journalist** (default; `agent_type` absent or `"journalist"`) — under-reported,
  surprising-but-true data stories. **Authors no narrative prose**: it communicates through
  visuals, factual captions, provenance, and 2–3 links to real articles. No `payload`.
- **market-research** — descriptive, on-demand market explainers. **Authors structured
  prose** in `payload.sections[]` (each section has a `kind`, `heading`, and a required
  non-empty `prose`), plus `subject`, `as_of`, `coverage {covered, gaps}`, and `limits`.
  Editorial honesty lint bans forecast/advice/causal prose — it explains the *measured*
  move, it does not predict.
- **industry-forecaster** — forward-looking industry/sector explainers. Like
  market-research it authors structured `payload.sections[]` prose, but it *exists* to make
  forward claims — **only** when each is attributed: `payload.forward_claims[]` is a
  non-empty list of `{claim, basis, ...}` where each claim is justified by a named external
  `source` **or** by `grounds` (ids resolving to shipped datasets/visuals). Its honesty
  lint enforces that every forward construction in prose is backed by a registered,
  justified claim.

### The four-seam registry

A genre is wired through four parallel seams plus an example bundle (full how-to in
`docs/adding-a-genre.md`):

1. **Schema** — add the `agent_type` enum value; (if it carries a payload) a
   `<Genre>Payload` `$def` and an `allOf` if/then block guarded by
   `required: [agent_type]` so an *absent* `agent_type` matches no block (full back-compat).
2. **Go** — a `genreTable` entry in `internal/validate/genre.go` sharing the genre-neutral
   required-envelope.
3. **Python** — `agents/<genre>/genre.py` self-registers a `core.genre.Genre` at import
   time, supplying the required envelope and optional `payload_validator` /
   `editorial_checks` hooks. Each genre's `PROMPT.md` must point to `core/AGENT_HEADER.md`
   (enforced by a guard test).
4. **Frontend** — a `<Genre>Renderer.tsx` registered in `renderers/registry.ts`.

Absence of `agent_type` always resolves to the journalist default at every seam, so
existing bundles keep validating and rendering unchanged.

---

## 7. The pipeline (on-demand, not scheduled)

The pipeline runs **on demand** — there is no cron and no automatic publishing cadence. A
wider gap between manual runs means a larger pool of recent news/data to draw from (so the
agent can be more selective about what's genuinely interesting and under-reported) and a
leaner credit budget (see "Billing" below). Stages:

1. **Discover** — scan stable, non-buzzy sources for fresh or overlooked data.
2. **Vet** — filter for "interesting + under-reported"; dedupe against published slugs.
3. **Fetch real data (raw bytes)** — download and parse the *actual* dataset bytes this
   run; never transcribe rows from a summarizing fetch. Record `source_url`, `publisher`,
   `license`, `retrieved_at`; a `source_url` that does not fetch-and-parse this run is a
   failed source.
4. **Build bundle** — datasets + Vega-Lite visuals (each with `title` + `provenance`) +
   factual captions; plus, for a payload-bearing genre, the structured `payload.sections[]`.
5. **Integrity + self-validate** — the integrity gate recomputes every certified stat from
   the shipped rows and checks against the schema locally.
6. **Submit** — `POST /api/stories` → lands as **draft** (the Go POST is the real gate).
7. **Review (human)** — you approve/reject from the queue → publish.
8. **Deploy** — published stories appear on the site.

Every run works inside a per-report workspace (`core/report_workspace.py`): fetched inputs
go to `reports/<slug>/raw/` (each hashed + provenanced), scripts to
`reports/<slug>/scripts/` — never `/tmp`. `reports/` is a gitignored filesystem sidecar,
never source.

### Source seed list (stable URLs, clear licenses)
Our World in Data · World Bank · FRED (St. Louis Fed) · Eurostat · data.gov · OECD ·
UN agencies · national statistical offices · SEC EDGAR · academic data repositories.

### Billing & run hygiene
- The pipeline is **programmatic/non-interactive** use, run on demand (not on any timer).
  As of 2026-06-15 it draws from the separate **Agent SDK credit** (~$20/mo on Pro), *not*
  the interactive subscription pool.
- Because runs are manual, cost is bounded by how often you choose to run; lean runs keep
  comfortably inside that budget.
- **Keep each run mechanical, not exploratory:** tight prompt, fixed source list, strict
  schema. Open-ended "go find something interesting" burns far more tokens.
- **Authenticate via the subscription (OAuth), not an API key.** A set `ANTHROPIC_API_KEY`
  bypasses the subscription and bills at full API rates — the documented cause of large
  surprise charges. Only set it if API billing is a deliberate choice.

---

## 8. Build order (suggested)

1. **Data contract first** — write `story.schema.json` + one hand-built example story
   end-to-end. This is the riskiest, highest-leverage piece. *(Validate the idea here
   before building UI.)*
2. **Go API** — store + validate + serve, against the schema.
3. **Frontend** — `<Chart>` + `<StoryPage>` rendering the example story.
4. **Review dashboard** — draft queue + approve/reject.
5. **Agent pipeline** — discovery → bundle → submit, run on demand.

---

## 9. Open questions / decisions deferred

- **SEO strategy**: pre-render vs. Go meta-injection vs. accept SPA limits for v1.
- **Hosting**: single VPS (simplest) vs. split static frontend + Go API.
- **Map visuals**: Vega-Lite supports geo, but choropleths need TopoJSON assets — add
  when first map story appears, not before. (County/single-state choropleth grains exist.)
- **Cadence/cost**: no automatic schedule and no fixed publishing cadence — the pipeline is
  run on demand (a wider gap between manual runs means a richer news pool and a leaner
  budget); tune how often you run after seeing quality.
- **Auto-publish graduation**: once curation quality is proven, relax the review gate
  (optionally to "auto-publish + alerts").
