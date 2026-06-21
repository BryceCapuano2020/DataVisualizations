# Production considerations — what's deliberately out of scope

Throughline is a single-author research artifact, not a hosted service. The point of the project is
the **verification gate**, and the surrounding system is scoped to exactly what proves that gate
works — no more. This document is the honest inventory of what a production deployment would need that
this codebase intentionally does *not* have, so the scope choices read as deliberate, not missed.

The discipline is the same one the gate applies to every number: state the boundary plainly rather
than imply it isn't there.

## Auth & access control
- **What exists:** a single bearer token (`AUTH_TOKEN`) guards every write/admin endpoint; the server
  refuses to start without it. Read endpoints are public.
- **Not built:** user accounts, role separation (read vs. admin vs. publish), token rotation/expiry,
  rate limiting, audit logging of who published what. A real deployment would split the admin token
  from a publish token and put the write path behind real identity.

## Storage & data layer
- **What exists:** each story is one validated JSON bundle in a single SQLite column plus a few indexed
  fields (slug, status, published_at, tags, `agent_type`). `modernc.org/sqlite`, no CGO.
- **Not built:** schema migrations framework, connection pooling tuned for concurrency, backups/PITR,
  read replicas, or any HA story. SQLite is the right call for a single-author local tool and the wrong
  call for a multi-writer service; moving to Postgres is a store-layer swap (`internal/store`), not a
  rewrite, because the bundle is opaque to the column.

## Pipeline & orchestration
- **What exists:** the agent pipeline is **hand-triggered** — you open Claude Code at the repo root and
  run a genre prompt. Each run is one pass; `reports/<slug>/` persists the working material.
- **Not built:** a scheduler, a job queue, retry/backoff, idempotency keys, mid-run resumability, or run
  observability (status/timing/failed-stage surfaced anywhere but the terminal). This is deliberate:
  the journalist mandate is *earn the surprise*, and surprising true findings don't arrive on a cron.
  An autonomous outlet should publish on curation, not cadence (see [NORTHSTAR.md](NORTHSTAR.md)).

## Verification scope (the load-bearing boundary)
The gate recomputes every **shipped statistic** from the **raw rows carried in the bundle**. Three
edges are open and named, not hidden — the [`eval/`](../eval) self-test asserts the boundaries it can:
- **Prose gap.** Only numbers expressed as structured badges are recomputed. A statistic stated only in
  prose has nothing to recompute and is not caught. Closing it well is near-NLP-complete; the near-term
  posture is *bound and document*, not *fail every numeral*.
- **Value-level provenance.** `catalog/reverify.py` re-fetches each root source and diffs a SHA-256
  fingerprint of the raw bytes — byte-level reproducibility. It does **not** yet re-parse and
  re-recompute the statistic from freshly re-fetched data.
- **Adversarial robustness.** The gate catches *naive* corruption (a flipped sign), not an agent that
  knows the rules and games them (e.g. routing a claim through prose to dodge the badge requirement).
  Robustness to an active evader is the open research problem, not a solved feature.

## Data sources
- **What exists:** authoritative public providers via the catalog (raw bytes → parse → tidy long), with
  full provenance. FRED is the reliable keyless workhorse; OWID reliable; EDGAR works with a descriptive
  User-Agent.
- **Not built / best-effort:** Stooq is datacenter-IP-blocked by a JS anti-bot and unreliable from CI.
  There is no fetch SLA, no caching tier, no automated freshness monitor. On a fetch failure the
  discipline is to record a dated `coverage.gaps` entry and re-anchor on a FRED equivalent — **never
  fabricate** — but that is an agent convention, not an enforced retry/idempotency layer.

## Frontend
- **What exists:** a Vite SPA; provenance always rendered; `enhanceSpec` legibility invariants covered by
  vitest. If the API is unreachable it falls back to the bundled example story so `npm run dev` shows
  content without a backend — the fallback is flagged with a loud, persistent "Demo data" caution
  banner so it is never mistaken for live published content.
- **Not built:** SSR/SEO, accessibility audit, error monitoring, or a CDN story. The CORS allowlist is
  env-configurable (`CORS_ALLOWED_ORIGIN`) but defaults to the local dev origin.

## Deployment & ops
- **What exists:** local-only. `go build` produces a server binary; `npm run build` produces static
  assets. CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs Go + Python + Frontend.
- **Not built:** any hosted deployment, container/orchestration manifests, secrets management, TLS
  termination, metrics/tracing/alerting, or uptime monitoring. The project runs on a laptop on purpose.

## Testing & CI notes
- The Python suites share the package name `tests`, so each must be discovered **per-directory** (a
  single rootdir collection collides). `core/tests` runs under pytest; the agent/catalog suites under
  stdlib unittest. See the [README Testing section](../README.md#testing). The `eval/` self-test is
  stdlib-only and deterministic.

---

**The through-line:** every absence above is a scope decision in service of keeping the verification
gate the center of gravity. Production-hardening any one of these is tractable and bounded — the point
is that none of them is what makes the project interesting, and pretending they're done would violate
the one rule the whole project exists to enforce.
