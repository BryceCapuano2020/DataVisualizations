# Unit contract — backend handoff (universal, all genres)

**Status:** frontend half shipped; backend half owed.
**Scope:** the genre-neutral **core** layer, so it binds *every* current and future
agent (journalist, market_research, and any new genre) — not one genre's prompt.
**Audience:** whoever owns `core/` + `schema/` (the data-integrity rails).

This is a coordination doc: the frontend now *consumes* per-column units; the
backend needs to *emit* them. The two halves meet at one field: `Column.unit`.

---

## 1. Why

Units exist in the data model (`Column.unit`, schema `#/$defs/Column`) but the
backend stamps none today — on the used-vehicle report every numeric column's
`unit` was empty. The renderer therefore could not put a unit on an axis, tooltip
or badge, and fell back to bare humanized field names ("Cpi", "Yoy pct"). The
frontend now surfaces units the moment they arrive; until then it *infers* them
from field names/values, which is necessarily imperfect (e.g. it cannot know a
`rate` column is a percent, or that `real_income` is in billions). Explicit
backend units remove the guessing.

## 2. What the frontend already does (the contract to target)

Source of truth for recognized tokens: **`frontend/src/lib/format.ts`** (`parseUnit`).

- `Chart.tsx` passes `dataset.columns` into `enhanceSpec`, which builds a
  `field → unit` resolver (`buildUnitResolver`): **an explicit `column.unit` always
  wins**; otherwise the unit is inferred; otherwise it's a plain number.
- The resolved unit drives: axis titles (`"Gas price ($/gal)"`), axis d3 formats
  (`$,.0f`, `.1%`, `~s`), tooltip value formats, the histogram rule label, and the
  StatsBadge observed/range values — all from one formatter so they never disagree.

So: **stamp the right token on `column.unit` and every surface reads correctly with
zero further frontend work.**

## 3. Canonical unit tokens (emit these strings)

The frontend recognizes these forms in `column.unit`. Emit the canonical token so
inference is never relied on:

| Meaning | Emit `unit` = | Frontend renders | Notes |
|---|---|---|---|
| Percent, value already ×100 (e.g. `45.2` = 45.2%) | `"%"` | `45.2%`, axis title `(%)` | **Most common. See §5.** |
| Ratio in 0–1 shown as percent (e.g. `0.452`) | `"fraction"` | `45.2%` (×100) | Use only if rows really are 0–1. |
| Per-unit dollars | `"$"` or `"$/<qualifier>"` e.g. `"$/gal"`, `"$/sq ft"` | `$3.40`, `$3.40/gal` | Qualifier kept as suffix. |
| A multiple | `"×"` | `3.2×` | |
| Temperature | `"°C"` / `"°F"` | `1.4°C` | |
| Anything else (index, level, ratio, count, rate in own units) | free-text, e.g. `"index (1982-84=100)"`, `"M units, SAAR"`, `"months of supply"`, `"bil $, chained 2017"` | plain number + `(…)` axis suffix | Verbatim label; **don't** force it into one of the above. |

Aggregate money (income/GDP/revenue in billions) must use the **free-text** form
(`"bil $, chained 2017"`), *not* `"$"` — a bare `$` prefix on a billions figure
misleads, and the frontend deliberately does **not** infer currency for those names.

## 4. Backend work items

1. **Schema** (`schema/story.schema.json`): keep `unit` optional at the JSON-schema
   level (string columns legitimately have none), but…
2. **Core gate** (genre-neutral, e.g. in `core/render_lint.py` or a new
   `core/unit_lint.py`): **require a non-empty `unit` on every column with
   `type: "number"`** that is plotted/encoded. Fail the build (or warn → fail) when
   a numeric encoded column ships unit-less. Because it lives in `core/`, it applies
   to all genres automatically.
3. **`core/bundle_builder.py`**: every `add_*` builder stamps `unit` on its numeric
   columns from the dataset/source metadata. Provide one core helper
   (`stamp_units(dataset, {field: unit})` or derive from a source-catalog field)
   so genres don't hand-roll it. Reuse the existing column-collection path rather
   than re-deriving field lists.
4. **Validation**: the Go POST validator already enforces required fields; extend it
   (or rely on the core gate) so a unit-less numeric column can't be published.
5. **Migrate fixtures** (example/test bundles) in lockstep so existing tests pass.

## 5. The one hazard to get right: fraction vs percent

This is the single most error-prone case and the source of past bugs.

- If a column's values are **already in percent units** (`-19.08 … 45.24`), emit
  `unit: "%"`. The frontend shows `45.2%` and will **not** multiply again.
- If values are a **0–1 fraction** (`-0.19 … 0.45`), emit `unit: "fraction"`. The
  frontend multiplies ×100.
- Never emit `"%"` for 0–1 data or `"fraction"` for ×100 data — the number will be
  off by 100×.

Pick one representation per column and stamp the matching token. (The frontend's
fallback guesses from the value range, but explicit is authoritative.)

## 6. Division of labor (already handled vs owed)

**Done in the frontend (do NOT also do these in the backend):**
- Acronym casing of titles ("Cpi yoy" → "CPI YoY") — `humanizeField`.
- Relabeling integer segment/era legends ("0/1/2" → "Era 1/2/3").
- Unit-aware, magnitude-aware number formatting everywhere.

**Owed by the backend (this doc):**
- Stamping `column.unit` per §3–§5, enforced by a core gate.

**Nice-to-have future backend addition (not required):** semantic labels for
segmented eras (e.g. the year range per `segment`), which the frontend can only
approximate today. If added, expose them as a labels map the renderer can read.

---

*Frontend contract reference: `frontend/src/lib/format.ts` (`parseUnit`,
`resolveUnit`), `frontend/src/components/enhanceSpec.ts` (`buildUnitResolver`,
`applyUnitsInView`). Keep the `column.unit` token strings in §3 compatible with
`parseUnit`.*
