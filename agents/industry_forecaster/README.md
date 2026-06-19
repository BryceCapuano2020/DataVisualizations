# Industry-Forecaster Genre

This directory is the **industry-forecaster genre** of the DataViz pipeline. Where the journalist
genre hunts a surprising-but-true data finding, and the market-research genre **describes a past
move and bans all forward prose**, the industry-forecaster genre is the **inverse**: it produces a
single, forward-looking **industry / sector / technology FORECAST** — *where a subject is heading,
the forces shaping it, the leading signals, and the plausible paths* — under one hard rule, **every
forward claim is JUSTIFIED**. A forecast is honest only when each forward statement either names the
external projection it rests on (`source`) or points at the certified, recomputed evidence in the
same piece that grounds it (`grounds`); a naked prediction justified by neither is exactly what this
genre's honesty lint exists to catch.

The narrative unit is the bundle's top-level **`payload` explainer** (a forward `thesis`, an ordered
arc of sections, a `forward_claims` registry that licenses every forward sentence, and the certified
descriptive visuals the trajectory rests on), carried inside the same shared 8-field story envelope
every genre uses. The forecast is submitted to the DataViz API as a draft for human review.

---

## Files

| File | Purpose |
|---|---|
| `genre.py` | **The genre seam + structural payload validator.** Registers the `industry-forecaster` `Genre` into `core/genre.py` at import (agent_type / registry key `"industry-forecaster"` — the HYPHEN string in `INDUSTRY_FORECASTER_AGENT_TYPE`; package dir `industry_forecaster`, underscore). `validate_industry_forecaster_payload` is the local pre-POST mirror of `schema/story.schema.json#/$defs/IndustryForecasterPayload` — it checks `payload.as_of` (RFC3339), `thesis` (non-empty), `subject{kind,name,source(,ticker?)}` (kind in `SUBJECT_KINDS`), `forward_claims[{claim,basis,source?,grounds?}]` (**non-empty**; basis in `BASIS_KINDS`; each entry justified by an external `source` OR a non-empty `grounds` of ids resolving to top-level datasets/visuals), `coverage{covered[], gaps[{what,reason,as_of}]}`, `sections[{kind,heading,prose,visual_ids}]` (kind in `SECTION_KINDS`; `visual_ids` must resolve to top-level visuals), and `limits`. Collects ALL errors. |
| `editorial_industry_forecaster.py` | **The honesty lint** (the genre's `editorial_checks` hook) — the **justified-forecasts-only** guardrails: `if-as-of` (fatal), `if-causal-language` (fatal), `if-advice` (fatal) / `if-advice-ambiguous` (warn), **`if-forecast-unattributed` (fatal)** — forward prose with no `forward_claims` registry, **`if-claim-unjustified` (fatal)** — a registered claim with NEITHER a `source` NOR resolving `grounds` (the real teeth), `if-forward-misplaced` (warn) — forward language in a `state-of-play`, `drivers`, or `signals` beat, `if-no-dissent` (warn) — a thesis with no dissent section. Severities live in the `IF_SEVERITY` table (the policy owner). Forecasting is the PURPOSE (gated to justification, not banned); causal claims and action advice stay banned exactly as in market-research (it reuses those patterns). The `thesis` IS a scanned surface here. |
| `PROMPT.md` | **The operating doctrine.** The staged flow (pick subject + thesis → source the descriptive spine with graceful degradation → descriptive numeric backbone → the attributed `forward_claims` → dissent → assemble payload → self-validate → submit), the honesty boundary with DO/DON'T prose, and the two-kinds-of-source distinction (descriptive-spine data vs. forward-claim citations). |
| `scoring.md` | **The rubric.** Four 0–3 axes — Attribution rigor (gated), Trajectory evidence (gated), Honest restraint, Decision-relevance / notability — with gating semantics, a composite, and worked +/− examples. |
| `tests/` | Unit tests: `test_genre.py` (registration + descriptor), `test_payload_validator.py` (the structural validator), `test_editorial_industry_forecaster.py` (the honesty lint). Stdlib `unittest`, no network. |

The submit flow itself is the **shared** `agents/journalist/submit.py` — it is genre-neutral and
routes the industry-forecaster honesty checks through `genre.editorial_checks`. There is no separate
industry-forecaster submit script.

---

## How it plugs into the four genre seams

The genre registry is generalized into four seams; industry-forecaster fills each:

1. **Schema** — `schema/story.schema.json` carries `"industry-forecaster"` in the `agent_type` enum
   and an `IndustryForecasterPayload` `$def` (the `if agent_type == "industry-forecaster" then
   payload` shape, including `forward_claims` `minItems: 1`). The authoritative validator is the Go
   POST.
2. **Go genre table** — the server-side `genreTable` registers `"industry-forecaster"` so the POST
   enforces the envelope + payload server-side.
3. **`core/genre.py` registration** — `genre.py` here constructs `INDUSTRY_FORECASTER_GENRE`
   (`agent_type`, `required_top_level` = the shared 8-field base, `payload_validator`,
   `editorial_checks`) and self-registers it via `genre_core.register(...)` at import. `core/` never
   imports this; the industry-forecaster entrypoint imports it so `resolve()` can find it.
4. **FE renderer registry** — the frontend renderer for the industry-forecaster payload is added in a
   **later commit**; the data/validation seams (1–3) are wired now.

The **data core stays genre-blind**: the certified numeric primitives this genre leans on for its
descriptive backbone (`period_return`, `historical_percentile`, plus the shared correlation /
regression / change-point / concentration / residual / typology cores) live in `core/` +
`catalog/derive` and are recomputed by the universal integrity gate from the rows you ship — they
are **not** industry-forecaster-specific. They certify **descriptive past/present facts**; the
**forward thesis is attributed prose, never a certified number** — the `forward_claims` registry is
the genre's mechanism for that attribution, not a dataset.

---

## Data sources — two kinds, not interchangeable

This genre has **two** distinct kinds of source:

**1. Descriptive-spine data sources** (the past/present numbers the certified datasets/visuals are
computed from). The genre is **source-agnostic**: the agent picks whichever *authoritative* source
the question calls for (a statistical agency, a central bank, a regulator/exchange, an established
data provider, a primary release — or the three known-good paths below), held to one bar —
authoritative for the domain, `source_url` actually fetches + parses, full provenance, rows raw,
stats recomputed. Reachability **from this environment** is load-bearing for any source.

| Source | Helper | Reachability |
|---|---|---|
| **SEC EDGAR** | `catalog.providers_market.fetch_edgar_companyfacts(cik)` | **WORKS** (sends a descriptive User-Agent; SEC 403s the generic one). The workhorse for `company-cohort` / single-name fundamentals — the trajectory backbone. |
| **FRED** (St. Louis Fed) | `catalog.fetch.fetch_fred_series(series_id)`; curated `fred-*` manifest ids (`fred-sp500`, `fred-dgs10`, `fred-cpi`, `fred-vix`, `fred-wti`, …) | **RELIABLE, keyless.** A heavy-lifter for the macro/price backdrop a trajectory sits against — chosen when it measures the subject, not by default. |
| **Stooq** | `catalog.fetch.fetch_stooq(ticker)`; curated `stooq-*` ETF ids | **BEST-EFFORT, residential-only.** Blocked by a JS anti-bot from datacenter IPs; US symbols need a `.us` suffix. If it fails, record a dated `payload.coverage.gaps` entry and re-anchor on a FRED equivalent — **never fabricate**. |

Off-catalog and single-name pulls flow through `core/report_workspace.py`: fetch the raw bytes into
`reports/<slug>/raw/`, `register_raw` them with provenance + a content hash, parse in code, then
`BundleBuilder.add_fresh_dataset(...)`.

**2. `forward_claims` justification** — two paths, NEITHER a fabricated dataset. A forward claim
justifies itself by **EITHER**:
- **`source`** — an external, authoritative **CITATION**, NOT a dataset: an analyst house (Gartner,
  IDC, Goldman), a company's own guidance, a primary projection (IEA, EIA, IMF, a regulator's
  outlook), or a survey. These are **cited, not recomputed**; they never become shipped datasets.
- **`grounds`** — the agent's OWN reasoned prediction, justified by the sourced, recomputed data
  already in the bundle: a non-empty list of ids resolving to this bundle's top-level `datasets[]` /
  `visuals[]` (the certified evidence the prediction extrapolates).

The `basis` field classifies either path (`analyst-projection`, `company-guidance`,
`trend-extrapolation`, `primary-projection`, `survey`). A forward claim with NEITHER a real `source`
NOR resolving `grounds` is a naked forecast (`if-claim-unjustified`, fatal).

---

## How to run its tests

```bash
python3 -m unittest discover agents/industry_forecaster/tests
```

Stdlib `unittest`, no network. Covers genre registration/descriptor, the structural payload
validator (including the non-empty `forward_claims` requirement), and the honesty lint (a justified
forecast — source-cited OR grounds-grounded — passes; a claim justified by neither, unattributed
forward prose, causal language, and advice fail; ambiguous / misplaced / no-dissent warn).

To self-validate a finished bundle locally (structural + schema + recompute integrity + the if-*
honesty lint, no server):

```bash
python3 agents/journalist/submit.py --dry-run --strict bundle.json
python3 core/render_lint.py --strict bundle.json
```

`--strict` promotes the warn-tier if-* checks (`if-advice-ambiguous`, `if-forward-misplaced`,
`if-no-dissent`) to fatal.

**Do NOT set `ANTHROPIC_API_KEY`.** The pipeline authenticates via subscription OAuth.
