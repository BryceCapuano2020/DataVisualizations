# DataViz Dataset Catalog

A registry of **pre-vetted, tidy, joinable** open datasets the story agent can "shop"
to find **surprising-but-valid cross-domain correlations** — without re-discovering data
from scratch every run.

Today the agent re-sources data each run, which biases it toward safe, obvious topics.
This catalog turns that into a combinatorial idea space: many datasets share a join key
(`[iso3, year]` for countries, `[fips]`/`[fips, year]` for US states), so the agent can
inner-join any compatible pair on a shared key and measure the relationship honestly.

Everything here is **stdlib-only Python** (it runs in the scheduled agent environment
with no `pip install`), and every dataset's provenance is real and drawn only from the
agent's seed source list (Our World in Data, FRED).

## File layout

```
catalog/
  manifest.json        registry of datasets (id, domain, join_keys, source_url, license, ...)
  fetch.py             download raw bytes -> parse -> tidy long CSV + provenance meta
  join.py              inner_join(id_a, id_b) -> joined rows + Pearson r with robustness
  README.md            this file
  data/                materialized outputs (created by fetch.py)
    <id>.raw           the exact bytes fetched (OWID CSV; FRED entries store a marker)
    <id>.csv           TIDY LONG: one row per observation, string-typed join key
    <id>.meta.json     {retrieved_at, row_count, key_coverage, source_url, publisher, license}
```

## How it works

1. **`manifest.json`** lists each dataset with its `id`, `domain`, `entity_grain`,
   `join_keys`, the **raw** `source_url`, `publisher`, `license`, `value_columns`,
   `cadence`, and `notes`. Datasets are deliberately spread across domains (health,
   climate, economy, demographics, culture/behavior, food, energy) and biased toward
   shared-key grains so many pairs are joinable.

2. **`fetch.py`** materializes the manifest:
   ```
   python3 catalog/fetch.py            # all entries
   python3 catalog/fetch.py co2-per-capita meat-consumption   # selected entries
   ```
   For each entry it downloads the raw bytes to `data/<id>.raw`, parses them, normalizes
   to **tidy long** with a canonical **string-typed** join key, and writes `data/<id>.csv`
   plus `data/<id>.meta.json`. It is **resilient**: an entry that fails to fetch or parse
   is skipped and logged, and the run continues with the rest.

3. **`join.py`** is the reusable relate/integrity engine (see "Joining" below).

## Tidy long output shape

- **Country entries** (`entity_grain: country_year`):
  `iso3, m49, country, year, <value...>`
  - `iso3` — upper-case ISO 3166-1 alpha-3 **string** (`USA`, `FRA`).
  - `m49` — UN M49 numeric **string** (`840`, `250`), or empty if unmapped. This is the
    geo key for a **world** choropleth (see pitfalls).
  - OWID aggregate "regions" (e.g. `OWID_AFR`) and `(UN M49)` meta-rows are dropped
    because they carry no real ISO3 code.
- **US-state entries** (`entity_grain: us_state`):
  `fips, state, year, <value...>`
  - `fips` — **zero-padded 2-char string** (`01`..`56`).
  - Monthly FRED series (unemployment) are reduced to an annual mean per state-year.

## Join-key conventions (read this — the two classic pitfalls)

These are the exact failure classes called out in `agent/PROMPT.md`; the catalog
encodes them so the agent doesn't re-hit them.

1. **US choropleth (`us-atlas`): join key is zero-padded STRING FIPS.**
   The geometry feature `id` is the FIPS code as a **string** (`"06"` California,
   `"06037"` LA County). A numeric or unpadded key (`6`, `"6"`) matches **zero**
   features and renders a blank map that still passes every schema check. `fetch.py`
   always emits FIPS as a zero-padded 2-char string.

2. **World choropleth (`world-atlas`): join key is UN M49 numeric STRING, NOT ISO3.**
   The world geometry feature `id` is the **UN M49 code as a string** (`"840"` USA,
   `"4"` Afghanistan). OWID/World Bank give you **ISO alpha-3** (`USA`, `AFG`), which
   matches **zero** world features. `fetch.py` therefore also emits an `m49` column
   (translated from ISO3 via an embedded table); use **`m49`** as the map join key, not
   `iso3`. The low-res `*-110m` geometry legitimately omits micro-states — a few
   non-matches there are expected; major countries dropping is a bug.

> **`join.py` joins on `[iso3, year]` (or `[fips, year]`/`[fips]`), not on `m49` or on
> country/state names** — names differ in spelling between sources. `m49` rides along on
> each row purely as the choropleth alias.

## Joining (the relate beat + integrity layer)

`join.py` inner-joins two fetched datasets on their shared key and computes correlation
with robustness checks — never estimated by eye.

CLI:
```
python3 catalog/join.py <id_a> <id_b> [--on iso3,year] [--value-a col] [--value-b col]
```

Importable API (other agents reuse this):
```python
from catalog.join import inner_join

result = inner_join(id_a, id_b, on=None, value_a=None, value_b=None, data_dir=None)
```
- `on` defaults to the auto-detected shared key (`[iso3, year]` or `[fips, year]`/`[fips]`).
- `value_a` / `value_b` default to each dataset's first value column.

`result` is a dict:
```python
{
  "id_a", "id_b",
  "on": [str, ...],
  "value_a", "value_b",
  "n": int,
  "rows": [ {<key>..., "value_a": float, "value_b": float, "label": str}, ... ],
  "stats": {
    "pearson_r": float | None,             # over all n points
    "n": int,
    "pearson_r_drop_extreme": float | None,# r after dropping the single most influential point
    "dropped_point": dict | None,          # which row was dropped
    "pearson_r_log": float | None,         # r on log10 axes (positive-only data)
    "log_applicable": bool,
  }
}
```

Use `result["rows"]` as the **derived** scatter dataset for the relate beat, and the
`stats` for a **factual, causation-free** caption, e.g.
`"Pearson r = +0.45, n = 10022, CO2 per capita vs daily meat per capita"`.
The two robustness numbers guard against a correlation that hinges on one outlier
(`pearson_r_drop_extreme`) or on scale (`pearson_r_log`).

## Adding a dataset

1. Find a stable **raw** data URL from the seed list. OWID grapher CSVs follow
   `https://ourworldindata.org/grapher/<slug>.csv?v=1&csvType=full&useColumnShortNames=false`
   (verify with `curl -sI` first — some intuitive slugs 404; see "Known-bad URLs").
   FRED single series: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID>`.
2. Add an entry to `manifest.json` with all fields (`id`, `title`, `domain`,
   `entity_grain`, `join_keys`, `source_url`, `publisher`, `license`, `value_columns`,
   `cadence`, `notes`). Bias toward a shared grain (`country_year` on `[iso3, year]` or
   `us_state` on `[fips, year]`) so it joins against the rest of the catalog.
3. For a **new shape** (not an OWID grapher CSV or a FRED per-state pattern), add a
   parser branch in `fetch.py` that emits the same tidy-long columns with the
   string-typed join key.
4. Run `python3 catalog/fetch.py <id>` and confirm non-trivial `key_coverage` in
   `data/<id>.meta.json`.

## From catalog entry to a bundle Dataset (provenance preserved)

A catalog entry becomes a Story `Dataset` with **provenance copied straight through** —
so every shipped number stays sourced:

- `source_url`, `publisher`, `license` come verbatim from the manifest entry.
- `retrieved_at` comes from `data/<id>.meta.json` (the RFC3339 UTC fetch time).
- `rows` / `columns` come from `data/<id>.csv` (the agent slices the rows it needs).
- For the **relate** beat, the agent builds a derived dataset from
  `inner_join(...)["rows"]`, sets `derived_from: [id_a, id_b]`, and writes a
  `methodology_note` stating the join key and `n` (e.g. *"inner join on [iso3, year];
  n = 10022; Pearson r = +0.45"*) — exactly the join-traceability the API requires.

Because the manifest's `source_url` is the **raw** bytes URL the agent (re)fetches, this
upholds the prompt's "real data only / full provenance" directives end to end: nothing
in a shipped story traces back to a summary or to memory.

## Known-bad URLs (seed sources to avoid)

These intuitive OWID grapher slugs returned **HTTP 404** during cataloging — use the
working slug in the manifest instead:

- `per-capita-co2-emissions` -> use **`co-emissions-per-capita`**
- `prevalence-of-obesity-in-adults-who-gho` -> use **`share-of-adults-defined-as-obese`**
- `fertility-rate-the-total-number-of-children-born-to-each-woman` -> use **`children-per-woman-un`**
- `self-reported-life-satisfaction` -> use **`happiness-cantril-ladder`**

General rule: an OWID grapher slug is the **last path segment of the chart's page URL**;
when unsure, open the chart page and copy the slug, then verify the `.csv` URL with a
`curl -sI` before adding it to the manifest. FRED per-state series follow
`<USPS><INDICATOR>` (e.g. `CAUR`, `NYRGSP`, `TXPOP`); note Louisiana-style collisions do
not occur for the `UR`/`RGSP`/`POP` suffixes used here.
