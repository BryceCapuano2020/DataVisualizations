# DataViz Frontend

A Vite + React + TypeScript + Tailwind SPA rendering data-journalism stories with Vega-Lite charts.

## Development

```bash
npm run dev
```

Starts a local dev server at `http://localhost:5173`. If the Go API (`http://localhost:8080`) is not running, the app automatically falls back to the bundled example story — no backend required to develop.

## Production build

```bash
npm run build
```

Output goes to `dist/`. TypeScript type-checking runs first via `tsc`.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE` | `http://localhost:8080` | Base URL for the Go API |

Set in a `.env.local` file or in your deployment environment:

```env
VITE_API_BASE=https://api.yourdomain.com
```

## Routing

| Path | Page |
|---|---|
| `/` | `HomeFeed` — card grid of published stories |
| `/story/:slug` | `StoryPage` — full story with charts, sourcing, related articles |
