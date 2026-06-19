# DataViz — Design Doc

A lightweight, beautiful data-visualization site. **On a schedule** an automated agent
finds **under-reported** stories backed by **interesting, well-sourced datasets**,
builds visualizations, and publishes them to a review queue. A human approves; the
story goes public.

The differentiator is not "AI makes charts." It's **trustworthy, traceable data on
stories that aren't dominating the headlines.**

---

## 1. Principles

1. **Sourcing is structural, not aspirational.** A chart can only render numbers that
   exist in a committed, sourced dataset. The API rejects unsourced data. There is no
   path for a "remembered" number to reach the screen.
2. **Declarative content.** The agent emits JSON (a Story bundle): datasets with full
   provenance, Vega-Lite specs, factual captions, and article references. The frontend
   knows how to render it. No bespoke code per story, and no prose narrative — the
   agent does not author analysis paragraphs or article blurbs.
3. **Strict API, smart agent.** The Go API is an unforgiving gatekeeper. All judgment
   and discovery live in the scheduled agent pipeline.
4. **Lightweight.** SQLite + JSON to start. One box can run the whole thing.
5. **Reusable components via one data contract.** A base Chart renders generically;
   chart types are specializations sharing the same dataset/spec contract.
6. **No agent-authored prose.** The curation agent does not write narrative analysis,
   context paragraphs, or article blurbs. The page communicates through visuals,
   factual captions, dataset provenance, and links to real articles. Editorial judgment
   belongs to the human reviewer, not the pipeline.

---

## 2. Core data contract

The whole system hinges on this. (Illustrative shapes; final JSON Schema lives in
`/schema`.)

```jsonc
// Story
{
  "slug": "string",                 // unique, URL-safe
  "title": "string",
  "dek": "string",                  // one-sentence factual subhead
  "topic_tags": ["string"],
  "status": "draft | published",
  "published_at": "RFC3339 | null",
  "datasets": [Dataset],
  "visuals": [Visual],
  "articles": [Article]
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
  "methodology_note": "string?"
}

// Visual — references a dataset; cannot invent data
{
  "id": "string",
  "dataset_id": "string",           // must match a Dataset.id in this story
  "caption": "string",
  "vega_lite": { /* Vega-Lite spec; encodings map to dataset columns */ }
}

// Article — supporting news coverage
{
  "title": "string",
  "url": "https://...",
  "publisher": "string",
  "published_at": "RFC3339"
}
```

### Validation rules (enforced by the API)
- Every `Dataset` has non-empty `source_url`, `publisher`, `license`, `retrieved_at`.
- Every `Visual.dataset_id` resolves to a `Dataset` in the same story.
- Every column referenced in a `vega_lite` encoding exists in that dataset's `columns`.
- `slug` is unique.
- 1–N datasets, 1–N visuals, 0–N articles (recommend 2–3 articles).

> **Rendering choice:** Vega-Lite is a JSON grammar of graphics — declarative, agent-
> friendly, beautiful defaults. The frontend wraps it in styled React components for
> the site shell.

---

## 3. Backend (Go)

Small HTTP service. SQLite (via `modernc.org/sqlite` or `mattn/go-sqlite3`) storing
stories as validated JSON blobs + a few indexed columns (slug, status, published_at,
tags).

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
- Validation: shared JSON Schema (`/schema/story.schema.json`) validated server-side;
  the agent uses the same schema to self-check before POSTing.
- Layout: `cmd/server`, `internal/store`, `internal/api`, `internal/validate`.

---

## 4. Frontend (React SPA + Vega-Lite)

Vite + React + TypeScript + Tailwind + `react-vega`. Consumes the Go API.

### Component hierarchy (the "good inheritance")
```
<StoryPage>
  <StoryHeader>          title, dek, date, tags
  <VisualBlock>          repeated per visual
    └ <Chart>            base — takes (dataset, vegaLiteSpec)
                         renders any Vega-Lite type generically
  <SourceList>           per-dataset provenance (publisher, link, retrieved date, license)
  <RelatedArticles>      the 2–3 linked pieces (title, publisher, date, URL — no blurbs)
<HomeFeed>               card grid of published stories
```

`<Chart>` is the single rendering primitive; "line/bar/choropleth/scatter" are just
different specs, not different components. Provenance is always rendered — sourcing is
visible to readers, not buried.

### SEO note (SPA caveat)
A pure SPA hurts SEO/link-sharing. Mitigations: pre-render published story routes at
deploy time (or add lightweight server-side meta-tag injection in Go for `/story/:slug`
so OpenGraph/title work when shared). Decide before launch; not blocking for v1.

---

## 5. The pipeline (scheduled cloud agent)

Runs **on a configurable schedule** (not continuously, and not necessarily daily). Two
reasons to keep the window wide: (1) a wider window means a larger pool of recent
news/data to draw from, so the agent can be more selective about what's genuinely
interesting and under-reported; (2) it keeps usage well within the Agent SDK credit
budget (see "Billing" below). Stages:

1. **Discover** — scan stable, non-buzzy sources for fresh or overlooked data.
2. **Vet** — filter for "interesting + under-reported"; dedupe against published slugs.
3. **Fetch real data** — pull the actual dataset; record `source_url`, `publisher`,
   `license`, `retrieved_at`.
4. **Build bundle** — datasets + Vega-Lite visuals with factual captions + article references (title/url/publisher/date).
5. **Self-validate** — check against `story.schema.json` locally.
6. **Submit** — `POST /api/stories` → lands as **draft**.
7. **Review (human)** — you approve/reject from the queue. → publish.
8. **Deploy** — published stories appear on the site.

### Source seed list (stable URLs, clear licenses)
Our World in Data · World Bank · FRED (St. Louis Fed) · Eurostat · data.gov · OECD ·
UN agencies · national statistical offices · academic data repositories.

### Billing & run hygiene
- The pipeline is **programmatic/non-interactive** use (run on demand, not on any timer).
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

## 6. Build order (suggested)

1. **Data contract first** — write `story.schema.json` + one hand-built example story
   end-to-end. This is the riskiest, highest-leverage piece. *(Validate the idea here
   before building UI.)*
2. **Go API** — store + validate + serve, against the schema.
3. **Frontend** — `<Chart>` + `<StoryPage>` rendering the example story.
4. **Review dashboard** — draft queue + approve/reject.
5. **Agent pipeline** — discovery → bundle → submit, run on demand.

---

## 7. Open questions / decisions deferred

- **SEO strategy**: pre-render vs. Go meta-injection vs. accept SPA limits for v1.
- **Hosting**: single VPS (simplest) vs. split static frontend + Go API.
- **Map visuals**: Vega-Lite supports geo, but choropleths need TopoJSON assets — add
  when first map story appears, not before.
- **Cadence/cost**: no automatic schedule and no fixed publishing cadence — the pipeline is
  run on demand (a wider gap between manual runs means a richer news pool and a leaner
  budget); tune how often you run after seeing quality.
- **Auto-publish graduation**: once curation quality is proven, relax the review gate
  (optionally to "auto-publish + alerts").
