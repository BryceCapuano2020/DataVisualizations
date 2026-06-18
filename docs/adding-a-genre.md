# Adding a genre

The Story bundle is the one data contract; each **agent genre** declares its own required
format on top of it. A genre is wired through a **four-seam registry** — schema, Go,
Python, frontend — plus one example bundle. Absence of an `agent_type` always resolves to
the **journalist** default at every seam, so existing bundles keep validating and rendering
unchanged.

This guide walks the four seams in order, with the exact file paths and the minimal change
each needs. **Two genres are registered today** — `journalist` (no payload) and
`market-research` (with a structured `MarketResearchPayload`). The examples below use a
hypothetical `data-engineer` genre (with a structured `DataEngineerPayload`) as the running
placeholder for "the genre you are adding." For live code to mirror, look at the journalist
seam (`agents/journalist/genre.py`, `frontend/src/renderers/JournalistStoryRenderer.tsx`) for
a payload-free genre, and the market-research seam (`agents/market_research/genre.py`, its
`MarketResearchPayload` `$def`, `frontend/src/renderers/MarketResearchStoryRenderer.tsx`) for
a payload-carrying one — plus the schema scaffold comments (`$comment-allOf` and
`$comment-genre-payload-slot` in `schema/story.schema.json`).

## Key invariant (read first)

> The certified data core — `core/integrity.py` (recompute-every-stat-from-raw-rows) and
> the integrity gate it powers — stays **genre-blind**. A new genre never touches the data
> math. `datasets`, `visuals`, and the recomputed stats are the only sourced, certified
> surfaces; a genre adds **only** an `agent_type` value and, optionally, a structured
> `payload`. If your genre needs to relax or change a numeric check, stop — that is not a
> genre concern.

## Seam 1 — Schema branch (`schema/story.schema.json` → embedded copy)

The schema is **dual-file** and must stay **byte-identical**:

- `schema/story.schema.json` — **canonical**, used by `agents/journalist/submit.py` for
  client-side pre-validation.
- `internal/validate/story.schema.json` — an `//go:embed` copy compiled into the Go binary
  (the copy the server actually enforces).

`TestSchemaFilesByteIdentical` in `internal/validate/schema_sync_test.go` fails if they
drift. **Always edit the canonical root file first, then copy it verbatim to the embedded
path** (e.g. `cp schema/story.schema.json internal/validate/story.schema.json`).

In the canonical file:

1. **Add the enum value.** Add your genre's name to the `agent_type` property's `enum`. The
   enum — not the `allOf` — is what rejects an unknown genre.
2. **Add a `<Genre>Payload` $def** (only if your genre needs a structured payload). Define
   it under `$defs` named `<Genre>Payload` (e.g. `DataEngineerPayload`), following the
   convention documented in the `$comment-genre-payload-slot` key. Journalist has no payload
   $def — its `payload` stays the loose generic object.
3. **Add an `allOf` if/then block.** Add one block to the top-level `allOf`. Its `if`
   **must** carry `"required": ["agent_type"]` plus `"properties": { "agent_type": { "const":
   "<genre>" } }`. That guard is why an **absent** `agent_type` matches no block — so no
   `then` fires and the bundle is validated purely by the journalist-default top-level shape
   (full back-compat). The `then` adds the genre's constraints, e.g. a `data-engineer` block
   would make `payload` required and `$ref` `#/$defs/DataEngineerPayload`. A genre with no extra schema
   constraints can use `"then": true` (as journalist does).
4. **Copy canonical → embedded**, then run `go test ./internal/validate/...` so
   `TestSchemaFilesByteIdentical` passes.

## Seam 2 — Go genre table (`internal/validate/genre.go`)

Add a const for the new `agent_type` value and a `genreTable` entry:

- Share the genre-neutral envelope via the existing `baseRequiredTopLevel` slice for
  `requiredTopLevel` (do **not** duplicate the literal — the journalist rule references that
  backing slice and a new genre should share the same one; adding requirements the schema
  does not also require would reject bundles the schema accepts).
- Set `forbiddenTopLevel` (usually `nil`) and `payloadRequired` (a genre that needs a
  structured payload sets it `true` as defense-in-depth alongside the schema's `then`,
  catching a `Story` built directly that bypassed schema validation).

`resolveGenre` (absent `agent_type` → `defaultGenre`, unknown → error) and `enforceGenre`
run inside `Bundle()` in `internal/validate/validate.go`, **after** JSON-Schema validation
and the cross-field passes. No change to `Bundle()` is needed — that is the point of the
table.

## Seam 3 — Python registry (`core/genre.py` + `agents/<genre>/genre.py`)

`core/genre.py` is the **genre-neutral** protocol: the `Genre` dataclass and the
`register`/`resolve` registry, with `DEFAULT_AGENT_TYPE = "journalist"`. It must stay
import-clean of `agents/*` — dependencies flow downward only, never the reverse.

Create `agents/<genre>/genre.py` that **self-registers** at import time (mirror
`agents/journalist/genre.py` for a payload-free genre, or `agents/market_research/genre.py`
for one whose `payload_validator` mirrors a schema payload `$def`):

1. `from core import genre as genre_core`.
2. Define the genre's `required_top_level` envelope (the journalist base is the
   same 8 fields; `payload` is not listed — its presence is enforced by the schema and the
   payload validator).
3. Build a `genre_core.Genre(agent_type=..., required_top_level=..., payload_validator=...,
   editorial_checks=...)` and call `genre_core.register(...)` at module scope. Registration
   is idempotent (last-writer-wins), so repeated test imports are safe.
4. **Hooks** (both optional, default `None` == no-op):
   - `payload_validator(bundle) -> list[str]` — the authoring/submit-side mirror of the
     schema's payload check (e.g. a `data-engineer` validator would check whatever fields its
     `DataEngineerPayload` declares). It asserts **nothing** about datasets/visuals/stats.
   - `editorial_checks(bundle, finding_factory) -> findings` — genre-specific editorial
     findings (the journalist adapts `editorial_journalist.run_editorial_checks`; a
     payload-only genre supplies none).

`agents/journalist/submit.py` resolves the genre from the bundle's `agent_type`
(`genre_core.resolve(...)`, absent → journalist) and applies its `required_top_level` plus
the payload/editorial hooks. Importing the genre package is what registers it, so an
entrypoint must `import agents.<genre>.genre` for its side effect before resolving.

**Reference the shared header in the new genre's `PROMPT.md` (required, enforced).** The
genre-neutral operating rules live once in [`core/AGENT_HEADER.md`](../core/AGENT_HEADER.md) (no
interactive prompts; real data only with full provenance; compute every stat from the shipped
rows; descriptive + as-of, causation-is-prose; the per-report workspace; never set
`ANTHROPIC_API_KEY`). The new genre's `PROMPT.md` must open with a prominent pointer to it (e.g.
"BEFORE ANYTHING ELSE, read `core/AGENT_HEADER.md` — binding shared doctrine, applies in full to
this genre") and carry only the genre's editorial doctrine and genre-specific *extensions* of the
shared rules — never re-state or repeal the header. The guard test
`core/tests/test_agent_header.py` **fails CI** if any `agents/*/PROMPT.md` omits the
`core/AGENT_HEADER.md` reference.

Add tests under `agents/<genre>/tests/` (mirror the layout of `agents/journalist/tests/`). Run them with
unittest discover (this repo does **not** use pytest):

```bash
python3 -m unittest discover -s agents/<genre>/tests -p "test_*.py"
```

## Seam 4 — Frontend renderer (`frontend/src/renderers/registry.ts`)

Create `frontend/src/renderers/<Genre>Renderer.tsx` that **reuses the shared data/visual
layer** — `StoryHeader`, `VisualBlock`, `SourceList` (as `JournalistStoryRenderer.tsx`
does) — and renders the genre's extra payload on top. A payload-carrying renderer should
defensively narrow the loose `story.payload` to its own shape and still draw the shared
layer if the payload is missing or malformed.

Register it in `frontend/src/renderers/registry.ts`:

```ts
const registry: Record<string, StoryRenderer> = {
  journalist: JournalistStoryRenderer,
  // 'data-engineer': DataEngineerRenderer,
};
```

`getRenderer(agent_type)` falls back to the journalist renderer for an absent **or** unknown
`agent_type` (with a `console.warn`), so an unexpected genre never breaks rendering.
`StoryPage.tsx` calls `getRenderer(story.agent_type)`. Add a case to
`frontend/src/test/registry.test.ts`.

## Storage, authoring, and example

- **Storage needs nothing per-genre.** The `agent_type` column added in store migration v2
  (`internal/store/store.go`) is generic and nullable; `NULL` means the journalist default
  (no backfill).
- **Authoring:** `core/bundle_builder.py` exposes `set_agent_type(...)` and `set_payload(...)`.
  They emit the keys **only when set**, so a journalist bundle stays byte-identical (no
  `agent_type` key, never stamped to `"journalist"`).
- **Add an example** under `schema/examples/` (e.g. `schema/examples/data-engineer-story.json`,
  alongside the existing journalist examples) and add tests at each layer (a new Go
  `internal/validate/<genre>_test.go`, Python `agents/<genre>/tests/`, frontend
  `registry.test.ts`).
- **Wire the new Python suite into CI.** The suites are discovered per-directory, so add a
  discover step for `agents/<genre>/tests` to `.github/workflows/ci.yml` (mirroring the
  `agents/journalist/tests` step) — otherwise the suite never runs in CI.

## Per-report workspace (shared convention)

Every genre adopts the same per-report workspace through the genre-neutral
`core/report_workspace.py` — there is **no per-genre code** to write. It's genre-blind: the
`agent_type` is merely recorded in the manifest (`null` == journalist), exactly like the
storage column and the data core. Pick the report's slug early and work **inside** its
folder: fetched/internal inputs go to `reports/<slug>/raw/` (each registered with provenance
plus a sha256 hash), the fetch/derive/build scripts you write go to `reports/<slug>/scripts/`
(each with a one-line purpose) — **never `/tmp`**. The shared submit path
(`agents/journalist/submit.py`) finalizes the manifest automatically after a successful POST,
copying the certified bundle into `reports/<slug>/bundle.json` and recording it in
`manifest.json` (fields: slug, title, agent_type, created_at/updated_at, status, the `raw[]`
and `scripts[]` indexes, and the `bundle` block). `reports/` is gitignored — it's a
filesystem sidecar for data, never source.

Consistent with the key invariant above, the workspace does **not** touch the certified data
core or the integrity gate — the certified bundle remains the single source of truth; the
folder only persists the material behind it. See the `core/report_workspace.py` module
docstring for the public API and the authoritative manifest schema.

## Checklist

- [ ] `agent_type` enum value added (canonical schema)
- [ ] `<Genre>Payload` $def added (if structured payload) + `allOf` if/then block with the
      `required: [agent_type]` guard
- [ ] embedded copy synced; `go test ./internal/validate/...` green (byte-identity test)
- [ ] `genreTable` entry in `internal/validate/genre.go` (shares `baseRequiredTopLevel`)
- [ ] `agents/<genre>/genre.py` self-registers a `Genre` (+ hooks) + tests + CI discover step
- [ ] new genre's `PROMPT.md` opens with a prominent `core/AGENT_HEADER.md` reference
      (genre-neutral rules live there, not duplicated) — enforced by `core/tests/test_agent_header.py`
- [ ] `<Genre>Renderer.tsx` + `registry.ts` entry + `registry.test.ts` case
- [ ] example under `schema/examples/`
- [ ] per-report workspace adopted (no new per-genre code — `core/report_workspace.py` is genre-neutral)
- [ ] data math untouched — `core/integrity.py` stays genre-blind
