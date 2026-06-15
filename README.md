# DataViz

## ▶️ Run it (3 terminals, from the project root)

```bash
# 1. Backend API
AUTH_TOKEN=testtoken DATABASE=./dataviz.db go run ./cmd/server

# 2. Seed an example story (run once, after the server is up)
AUTH_TOKEN=testtoken ./scripts/seed.sh

# 3. Frontend  ← note the `cd frontend`
cd frontend && npm install && npm run dev
```

Then open **http://localhost:5173**. Review queue: **/review** (paste `testtoken` when prompted).

> ⚠️ `npm run dev` only works inside `frontend/` — there is no `package.json` at the root.

---

A lightweight, beautiful data-visualization site. Twice a week an automated agent
takes a **current news story** and builds the **data-driven context behind it** from
**well-sourced datasets** — then submits it to a review queue. A human approves; the
story goes public.

The differentiator isn't "AI makes charts." It's **trustworthy, traceable data that
explains the stories in the news right now** — the history, scale, and breakdown behind
the headline. Sourcing is structural — a chart can
only render numbers that exist in a committed, sourced dataset, and the API rejects
unsourced data.

See [`docs/DESIGN.md`](docs/DESIGN.md) for the full design rationale.

## Architecture

| Layer | Stack | Location |
|-------|-------|----------|
| Data contract | JSON Schema (draft 2020-12) | `schema/` |
| Backend API | Go + SQLite (`modernc.org/sqlite`) | `cmd/server`, `internal/` |
| Frontend | Vite + React + TypeScript + Tailwind + Vega-Lite | `frontend/` |
| Agent pipeline | Scheduled Claude agent (prompt + helper scripts) | `agent/` |

The Go API is a strict gatekeeper: it validates every submission against the schema
plus cross-field rules (visual→dataset references, encoding fields, provenance) before
storing it. The React SPA renders the resulting Story bundles; one `<Chart>` primitive
renders any Vega-Lite spec.

## Prerequisites

- **Go** 1.22+
- **Node** 18+ and npm
- `jq` and `curl` (for the seed script) — optional but handy

## Quick start

You need two processes running: the Go API and the Vite dev server.

### 1. Backend (Go API)

From the project root:

```bash
AUTH_TOKEN=testtoken DATABASE=./dataviz.db go run ./cmd/server
```

The server listens on **http://localhost:8080**.

| Env var | Default | Purpose |
|---------|---------|---------|
| `PORT` | `8080` | TCP port |
| `DATABASE` | `dataviz.db` | SQLite file path |
| `AUTH_TOKEN` | _(unset)_ | Bearer token for write/admin endpoints. **Required** — if unset, protected endpoints are disabled. |

### 2. Seed an example story (optional, recommended)

With the server running, in another terminal:

```bash
AUTH_TOKEN=testtoken ./scripts/seed.sh
```

This POSTs the example story (`schema/examples/example-story.json`) as a draft,
publishes it, and prints the results — so the site has content to show.

### 3. Frontend (React SPA)

```bash
cd frontend
npm install      # first time only
npm run dev
```

The site is at **http://localhost:5173**.

| Env var | Default | Purpose |
|---------|---------|---------|
| `VITE_API_BASE` | `http://localhost:8080` | Backend API base URL |

> If the API is unreachable, the frontend falls back to rendering the bundled
> example story, so `npm run dev` shows content even without the backend.

### 4. Open the site

- **http://localhost:5173/** — public home feed
- **http://localhost:5173/story/:slug** — a published story
- **http://localhost:5173/review** — admin review queue (paste `AUTH_TOKEN` when prompted; stored in `localStorage`)

## API endpoints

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

## Building for production

```bash
# Backend binary
go build -o bin/server ./cmd/server

# Frontend static assets (output in frontend/dist)
cd frontend && npm run build
```

## Testing

```bash
# Go: build, vet, unit tests (schema + cross-field validation)
go build ./... && go vet ./... && go test ./...

# Frontend: typecheck + production build
cd frontend && npm run build
```

### Browser / UI verification

A passing build proves the frontend compiles, not that it renders. To verify the
running UI in a real browser, start both servers (with a seeded story), then:

```bash
node scripts/verify-ui.mjs
```

This drives headless Chromium (Playwright), screenshots home / story / review into
`verification/*.png`, asserts the Vega charts actually draw, and reports console
errors. Optional env: `BASE_URL` (default `http://localhost:5173`), `ADMIN_TOKEN`.

## The agent pipeline

The scheduled curation agent lives in [`agent/`](agent/):

- `agent/PROMPT.md` — the operating prompt (8-stage pipeline, source list, hygiene rules)
- `agent/submit.py` — validate-and-submit a story bundle (`--dry-run` to validate only)
- `agent/check_dedupe.py` — list existing published slugs to avoid repeats
- `agent/SCHEDULE.md` — how to register it as a twice-weekly routine (and billing/auth constraints)

See [`agent/README.md`](agent/README.md) for details. **Note:** the agent must
authenticate via the Claude subscription (OAuth); do **not** set `ANTHROPIC_API_KEY`,
which bypasses the subscription and bills at full API rates.

## Project layout

```
schema/              JSON Schema + example story (the data contract)
cmd/server/          Go HTTP server entrypoint
internal/api/        HTTP handlers, auth, CORS
internal/store/      SQLite store
internal/validate/   Schema + cross-field validation
frontend/            React SPA (components, pages, API client)
agent/               Scheduled curation agent (prompt + helper scripts)
scripts/             seed.sh (smoke test), verify-ui.mjs (browser verification)
docs/DESIGN.md       Design doc
```
