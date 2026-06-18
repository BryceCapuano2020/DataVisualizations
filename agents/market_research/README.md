# Market-Research Genre

This directory is the **market-research genre** of the DataViz pipeline. Where the journalist
genre hunts a surprising-but-true data finding, the market-research agent produces a single,
focused, **on-demand market EXPLAINER** of a genuinely recent move — *what happened, how unusual
it is against the move's own history, and how it co-moved with macro context* — **strictly
descriptively**. It never forecasts, never recommends, and never explains a move with a cause.

The narrative unit is the bundle's top-level **`payload` explainer** (ordered sections, each
with a heading, descriptive prose, and the certified visuals it references), carried inside the
same shared 8-field story envelope every genre uses. The explainer is submitted to the DataViz
API as a draft for human review.

---

## Files

| File | Purpose |
|---|---|
| `genre.py` | **The genre seam + structural payload validator.** Registers the `market-research` `Genre` into `core/genre.py` at import (agent_type / registry key `"market-research"`; package dir `market_research`). `validate_market_research_payload` is the local pre-POST mirror of `schema/story.schema.json#/$defs/MarketResearchPayload` — it checks `payload.as_of` (RFC3339), `subject{kind,name,ticker?,source}` (kind in `SUBJECT_KINDS`), `coverage{covered[], gaps[{what,reason,as_of}]}`, `sections[{kind,heading,prose,visual_ids}]` (kind in `SECTION_KINDS`; `visual_ids` must resolve to top-level visuals), and `limits`. Collects ALL errors. |
| `editorial_market_research.py` | **The honesty lint** (the genre's `editorial_checks` hook). The descriptive-remit guardrails: `mr-as-of` (fatal), `mr-causal-language` (fatal), `mr-forecast` (fatal) / `mr-forecast-ambiguous` (warn), `mr-advice` (fatal) / `mr-advice-ambiguous` (warn), `mr-macro-tether` (warn). Severities live in the `MR_SEVERITY` table (the policy owner). FATAL on clear forecast/advice/causal language; WARN on ambiguous soft-forward / call-to-action wording — descriptive past-tense market prose ("sold off", "buyers", "fell") passes clean by design. |
| `PROMPT.md` | **The operating doctrine.** The staged flow (pick the move → source as-of with graceful degradation → period return + historical percentile → macro backdrop + co-movement → regime → breadth → diverging → assemble payload → self-validate → submit), the honesty boundary with DO/DON'T prose, and the data-source reachability reality. |
| `scoring.md` | **The rubric.** Four 0–3 axes — Recency/freshness (gated), Decision-relevance, Macro-tethering rigor (gated), Honest restraint — with gating semantics, a composite, and worked +/− examples. |
| `tests/` | Unit tests: `test_genre.py` (registration + descriptor), `test_payload_validator.py` (the structural validator), `test_editorial_market_research.py` (the honesty lint). Stdlib `unittest`, no network. |

The submit flow itself is the **shared** `agents/journalist/submit.py` — it is genre-neutral
and routes the market-research honesty checks through `genre.editorial_checks`. There is no
separate market-research submit script.

---

## How it plugs into the four genre seams

The genre registry is generalized into four seams; market-research fills each:

1. **Schema** — `schema/story.schema.json` carries `"market-research"` in the `agent_type` enum
   and a `MarketResearchPayload` `$def` (the `if agent_type == "market-research" then payload`
   shape). The authoritative validator is the Go POST.
2. **Go genre table** — the server-side `genreTable` registers `"market-research"` so the POST
   enforces the envelope + payload server-side.
3. **`core/genre.py` registration** — `genre.py` here constructs `MARKET_RESEARCH_GENRE`
   (`agent_type`, `required_top_level` = the shared 8-field base, `payload_validator`,
   `editorial_checks`) and self-registers it via `genre_core.register(...)` at import. `core/`
   never imports this; the market-research entrypoint imports it so `resolve()` can find it.
4. **FE renderer registry** — the frontend renderer for the market-research payload is added in
   a **later commit**; the data/validation seams (1–3) are wired now.

The **data core stays genre-blind**: the certified numeric primitives this genre leans on
(`period_return`, `historical_percentile`, plus the shared correlation / regression /
change-point / concentration / residual / typology cores) live in `core/` + `catalog/derive`
and are recomputed by the universal integrity gate from the rows you ship — they are not
market-research-specific. The two new descriptive primitives are:
- **`period_return`** — `BundleBuilder.add_period_return(dataset_id, price, period)` →
  `catalog.derive.period_return_from_rows`. The realized %-return of a price/level over a
  period (the MOVE).
- **`historical_percentile`** — `BundleBuilder.add_historical_percentile(dataset_id, move,
  observed=None)` → `catalog.derive.historical_percentile_from_rows`. Where today's move sits in
  its own historical distribution (where-today-sits).

---

## Data sources — source-agnostic, with known-good paths and reachability reality

The genre is **source-agnostic**: the agent picks whichever *authoritative* source the question
calls for (an official statistical agency, a central bank, a regulator/exchange, an established
data provider, a primary release — or the three known-good paths below), held to one bar —
authoritative for the domain, `source_url` actually fetches + parses, full provenance, rows raw,
stats recomputed. The three wired paths below are fast defaults *when they fit*, not a closed
allowlist. Reachability **from this environment** is load-bearing for any source, because a path
that 403s here is how a run would be tempted to fabricate a number. Source-appropriateness is
vetted in the adversarial pass and backstopped by the `mr-source-*` lint checks.

| Source | Helper | Reachability |
|---|---|---|
| **FRED** (St. Louis Fed) | `catalog.fetch.fetch_fred_series(series_id)`; curated `fred-*` manifest ids (`fred-sp500`, `fred-dgs10`, `fred-cpi`, `fred-vix`, `fred-wti`, `fred-dollar`, `fred-t10y2y`, `fred-unrate`, …) | **RELIABLE, keyless.** A heavy-lifter for US macro/price/co-movement — one option, chosen when it measures the subject, not by default. |
| **SEC EDGAR** | `catalog.providers_market.fetch_edgar_companyfacts(cik)` | **WORKS** (sends a descriptive User-Agent; SEC 403s the generic one). Agent-fresh single-name fundamentals. |
| **Stooq** | `catalog.fetch.fetch_stooq(ticker)`; curated `stooq-*` ETF ids (`stooq-spy`, `stooq-qqq`, `stooq-xlk`, …) | **BEST-EFFORT, residential-only.** Blocked by a JS anti-bot from datacenter IPs; US symbols need a `.us` suffix. If it fails, record a dated `payload.coverage.gaps` entry and re-anchor on a FRED equivalent — **never fabricate**. |

Off-catalog and single-name pulls flow through `core/report_workspace.py`: fetch the raw bytes
into `reports/<slug>/raw/`, `register_raw` them with provenance + a content hash, parse in code,
then `BundleBuilder.add_fresh_dataset(...)`.

---

## How to run its tests

```bash
python3 -m unittest discover agents/market_research/tests
```

Stdlib `unittest`, no network. Covers genre registration/descriptor, the structural payload
validator, and the honesty lint (clear-fatal vs ambiguous-warn vs clean-descriptive prose).

To self-validate a finished bundle locally (structural + schema + recompute integrity + the
mr-* honesty lint, no server):

```bash
python3 agents/journalist/submit.py --dry-run --strict bundle.json
python3 core/render_lint.py --strict bundle.json
```

A concrete reference bundle lives at `schema/examples/market-research-explainer.json`.

**Do NOT set `ANTHROPIC_API_KEY`.** The scheduled routine authenticates via subscription OAuth.
