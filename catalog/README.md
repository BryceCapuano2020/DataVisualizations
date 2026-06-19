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
                       (--year YYYY: single-year cross-section, badge-accurate stat)
  derive.py            synthesis primitives: multi-join, per-capita/ratio/index, residualize,
                       multi_regress (multivariate OLS: betas / partial_r / VIF / r2)
  screen.py            3 modes: pair-sweep (survive wealth), --outcome (strongest independent
                       driver, multivariate), --reversals (Simpson's sign-flip scanner,
                       grouped by year + region + income group)
  classify.py          load the categorical entity classification (iso3 -> region/income group)
  mapcheck.py          check a dataset's region keys cover a map geometry (run before any map)
  README.md            this file
  data/                materialized outputs (created by fetch.py)
    <id>.raw           the exact bytes fetched (OWID CSV; FRED entries store a marker)
    <id>.csv           TIDY LONG: one row per observation, string-typed join key
    <id>.meta.json     {retrieved_at, row_count, key_coverage, source_url, publisher,
                        license, source_fingerprint}  # SHA-256 of the raw fetched bytes
    classifications.json  iso3 -> {country, region, income_group} categorical lookup
                          (NOT a tidy series — see "Entity classification" below)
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

These are the exact failure classes called out in `agents/journalist/PROMPT.md`; the catalog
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
python3 catalog/join.py <id_a> <id_b> [--on iso3,year] [--value-a col] [--value-b col] [--year YYYY]
```

**`--year YYYY` (single-year cross-section mode).** The default pools all years, so its
Pearson r is computed over a panel. A one-year scatter, though, ships only that year's rows —
and its `stats` badge must equal what the integrity gate recomputes from those exact rows.
`--year YYYY` (and `inner_join(year=)`) joins on the **non-year** entity key for that one year
and computes Pearson over exactly those rows, so the shipped badge matches. **For any
single-year scatter, take the badge number from `--year`, not from the pooled default.**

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

## Synthesis primitives (`derive.py`) — beyond a single pairwise r

`join.py` answers one question: *do A and B move together?* `derive.py` is the next
analytic layer — the cross-dataset and confounder-control moves the agent previously
hand-rolled in throwaway scripts, now as named, reusable operations. Every builder reuses
`join.py`'s pure-Python Pearson and its **duplicate-key guard** on each input, so the
integrity gate recomputes identical numbers. Stdlib only.

Importable API:
```python
from catalog.derive import multi_join, per_capita, ratio, index_to_base, residualize, multi_regress
```

CLI (each prints copy-paste-ready numbers; add `--json` for the full derived dataset):
```
python3 catalog/derive.py multi-join   <id_a> <id_b> <id_c> [...]   [--on iso3,year]
python3 catalog/derive.py per-capita   <id_x> <id_pop>
python3 catalog/derive.py ratio        <id_x> <id_y>   [--label name]
python3 catalog/derive.py per-dollar   <id_x> <id_dollars>          # X per $ of Y (intensity)
python3 catalog/derive.py index-to-base <id_x> --base-year 1965 [--by iso3]
python3 catalog/derive.py residualize  <id_outcome> <id_predictor> <id_control>
python3 catalog/derive.py multi_regress --outcome <id> --predictors a,b,c [--year YYYY|auto]
```

- **`multi_join`** — inner-join 3+ datasets on the shared key (e.g. oil × GDP × CO₂). Each
  output row carries one value column per input (named by dataset id) plus the key columns.
- **`per_capita` / `ratio` / `per_dollar` / `index_to_base`** — the normalization moves:
  X/pop, X/Y, X per dollar of Y, and rebasing a series to `base_year = 100` (per-entity for
  panel data via `--by`). Each emits a shippable **derived dataset** (rows + columns).
- **`residualize` (the marquee primitive)** — control for a confounder. It runs a pure-Python
  OLS to partial the control out of BOTH the outcome and the predictor, then correlates the
  residuals. It prints **`raw r` vs `partial r`**: a high raw r that collapses to ~0 is the
  confound (the link was the control all along); a raw r that survives is a genuinely novel
  finding. This is the honest "does the relationship survive the wealth confound?" test that
  powers the Synthesis axis of `agents/journalist/scoring.md`. **For a right-skewed positive control (GDP,
  population) it ALSO computes a LOG-control partial and reports `headline_partial_r` — the
  honest number.** When the linear and log partials disagree, trust the log one (the linear
  partial leaves wealth variance in the residuals). It also **warns when the panel is POOLED**
  across years (the `[iso3, year]` join double-counts entities → autocorrelation-inflated
  n/r); don't trust a partial on a pooled panel — restrict to a single cross-section first.
  Real catalog example — note the honest number collapses where the linear partial misleads:
  ```
  $ python3 catalog/derive.py residualize life-expectancy meat-consumption gdp-per-capita
    raw   r(predictor, outcome):           +0.6872
    partial r (linear control, both):      +0.4296
    partial r (LOG control, both):         +0.0985   <- headline_partial_r (the honest one)
    WARNING: pooled panel … restrict to a single cross-section (one --year).
    caption-ready: "… after controlling for gdp-per-capita (log-control), partial r = +0.10
                    (the link is the control confound — it collapses …)"
  ```
  The returned dataset adds `resid_outcome` / `resid_predictor` columns; ship it as the
  `derived_from` Dataset for the relate beat and put `headline_partial_r` (and `raw_r`) in the
  caption.
- **`multi_regress` (the multivariate primitive)** — a multiple-regression analogue of
  `residualize`: instead of one predictor + one control, fit the outcome on a WHOLE SET of
  predictors at once and ask **which one matters most, holding the others constant**. It
  inner-joins the outcome + every predictor on the shared key, optionally restricts to a
  single-year cross-section (`--year YYYY|auto`; `auto` picks the year maximizing joined n —
  do this to dodge the same pooled-panel autocorrelation `residualize` warns about), then runs
  a pure-stdlib OLS (normal equations via Gaussian elimination with partial pivoting). For each
  predictor it reports the **standardized beta** (`beta_std`, the headline cross-comparable
  "which matters most" number), the **partial r** (controlling for all OTHER predictors), the
  **transform** (`raw`|`log` — right-skewed positive predictors are logged using residualize's
  exact skew rule), and the **VIF** (variance inflation factor; >5 = caution, >10 = severe
  collinearity, beta unstable). Model fit is `r2` / `adj_r2`. It **ships the RAW joined rows**
  and records each predictor's transform, so a downstream integrity gate re-derives every stat
  deterministically (standardization is just z-scoring the shipped columns; logs are
  reproducible from the recorded `transform`). `warnings` carries the pooled-panel note, the
  collinearity flags, and the log-transform note.
  ```
  python3 catalog/derive.py multi_regress --outcome <id> --predictors a,b,c [--year YYYY|auto] [--json]

  $ python3 catalog/derive.py multi_regress --outcome obesity-adults \
        --predictors meat-consumption,gdp-per-capita,alcohol-consumption --year auto
    predictor              beta_std  partial_r  transform   VIF
    meat_consumption        +0.7347    +0.5885       raw   1.99   <- the real driver
    alcohol_consumption     -0.3100    -0.3421       raw   1.42
    gdp_per_capita          +0.0755    +0.0708       log   2.21   <- wealth adds little
    R^2: 0.4889   adj R^2: 0.4801   n: 178 (cross-section 2019)
  ```
  Returns the same `op`/`ids`/`columns`/`rows`/`n`/`stats` envelope as `residualize` with
  `"op": "multi_regress"`; the per-predictor block lives at `stats["predictors"][<field>]`.
  When VIF flags collinearity (e.g. GDP and HDI together, both >10), the betas of the collinear
  pair are not separately interpretable — drop one or read the partials with caution.

> The numbers `derive.py` prints are **exact** (copy them verbatim into captions / `stats`
> badges); the integrity gate recomputes them from the rows you ship, so a typo fails the
> bundle. `partial_r` equals `Pearson(resid_predictor, resid_outcome)` over the residual
> columns the dataset carries.

## Screening for non-confound findings (`screen.py`)

`screen.py` is the high-leverage "find a niche, non-obvious finding" move (Stage 2–3 of
`agents/journalist/PROMPT.md`). Instead of hand-testing pairs one at a time, it sweeps **every** pair of
catalog series, holds a wealth/development control constant via `derive.py::residualize` (so
it uses the same honest `headline_partial_r` math), and ranks the relationships that **survive**
the control above the confounds that collapse.

```
python3 catalog/screen.py --control gdp-per-capita[,<id>...] [--year auto] [--min-n N] [--top K] [--json]
```
- `--control` — one or more catalog ids to hold constant (default `gdp-per-capita`, then HDI).
  Pass the raw GDP series, not a pre-logged one — `residualize` log-transforms a right-skewed
  control internally (double-logging is wrong).
- `--year` — a fixed cross-section year, or `auto` (default): per pair, the year that maximizes
  joined coverage (so each ranked r is a true one-row-per-country cross-section, not a pooled
  panel).
- The survivors (raw |r|≥0.3 whose honest partial stays meaningful) are candidate findings;
  the collapsing pairs are the textbook wealth-confound traps to skip.

`screen.py` also runs two **multivariate** modes (it reuses `derive.py`'s certified math — no
OLS/Pearson reimplemented):

```
python3 catalog/screen.py --outcome <id> [--predictors a,b,c | auto] [--year auto|YYYY] [--top K] [--json]
python3 catalog/screen.py --reversals [--min-n N] [--top K] [--json]
```
- **`--outcome` (multivariate driver screen)** runs `derive.py::multi_regress` to regress one
  outcome on a candidate predictor set (`auto` = every other joining series, capped so n >> k) and
  ranks the predictors by `|beta_std|`. The headline is the **strongest INDEPENDENT driver** —
  which predictor still predicts the outcome once the others (incl. wealth) are held constant —
  and it names the candidates that **collapse** (a real simple `r` but a ~0 independent beta).
  It flags severe collinearity (VIF>10, whose beta is not separately interpretable) and the
  pooled-panel warning; `--year` gives the single-year cross-section.
- **`--reversals` (Simpson's scanner)** compares each pair's POOLED correlation sign to the sign
  WITHIN each subgroup and surfaces the genuine sign-reversals ("pooled says +, but within every
  group it's −"), ranked by how stark the flip is. It now scans **three grouping dimensions**:
  `year` (a column on every panel) plus the categorical entity classifications `region` and
  `income_group` (iso3 → group via `classifications.json`; see "Entity classification"). The
  entity dimensions surface cross-country development reversals a year-only scan structurally
  cannot. A well-formed empty result for a dimension means no pair's pooled and within-group signs
  disagree there. If `classifications.json` is not materialized, the entity dimensions are skipped
  with a note (year still runs). Example real finding: `energy-use-per-capita × renewable-share`
  pools to `r=+0.10` but is **negative within every income group** (−0.25, −0.26).

## Entity classification (`classifications.json` + `classify.py`)

The catalog is otherwise tidy numeric `[iso3, year, value]` series, but two moves need a
**categorical** grouping of countries that does not fit that shape: the Simpson's `--reversals`
scan (group by region / income) and small-multiples faceting (one panel per **real** income tier,
not a GDP tercile proxy). That grouping is a single JSON lookup, not a per-id tidy CSV:

```
data/classifications.json
{ "version": 1, "retrieved_at": ..., "sources": {...},
  "iso3": { "USA": {"country":"United States","region":"North America",
                    "income_group":"High-income countries"}, ... },
  "coverage": {"distinct_iso3": 245, "with_region": 244, "with_income_group": 220} }
```

- **Sources (raw, parsed in code):** OWID continents (`region`) + World Bank income groups
  (`income_group`). Both are downloaded as raw OWID grapher CSVs and parsed by
  `fetch.parse_owid_categorical`, declared in `manifest.json` under `classifications` /
  `classification_conventions`.
- **Year reduction:** income classification is year-varying in the source; the lookup stores each
  country's **most recent** label (a documented reduction to a current cross-section, not a
  fabrication). Region is effectively time-invariant.
- **Materialize:** `python3 catalog/fetch.py classifications` (a pseudo-id; also fetched by a bare
  `fetch.py`). It honors the 24h freshness skip and `--force`.
- **Load:** `from catalog.classify import load_classifications, group_of`. `group_of(iso3, dim)`
  returns the group string or `None` (never raises on a lookup miss); `dim ∈ {"region",
  "income_group"}`. `screen.py --reversals` imports these.
- **Faceting:** attach an `income_group` column to a derived dataset's rows (via `group_of`) and
  pass `facet="income_group"` to `BundleBuilder.add_small_multiples` for a real per-income-tier
  small-multiples panel.

## Macronutrient-supply component series (the compositional question)

Three FAO food-balance series ship as separate tidy `country_year` datasets so all existing
tooling works unchanged:

- `calories-supply` — total dietary energy, kcal/person/day.
- `protein-supply` — protein, g/person/day.
- `fat-supply` — fat, g/person/day.

Together they make the **macronutrient mix** expressible. A `multi_regress` of `obesity-adults`
on `fat-supply, protein-supply, calories-supply, gdp-per-capita` becomes possible, and the
composition question — *does the MIX predict obesity beyond total calories?* — is built from
`derive.ratio`: `fat_kcal = 9 × fat_supply`, `fat_share = fat_kcal / calories`. The grams are
shipped raw; the kcal conversion (×4 protein, ×9 fat) is a documented caller-side scale, not a
fabricated column. Real finding (2022 cross-section, n≈179): net of calories + GDP, **fat supply
is the strongest independent driver of obesity** (β_std≈+0.49), and with **fat_share** in the
model calories and wealth collapse to ~0 while fat_share dominates (β_std≈+0.50, partial r≈+0.39).

## Map coverage check (`mapcheck.py`) — run before any choropleth

`mapcheck.py` is the structural guard against the classic blank-map mismatch (ISO-alpha3 keys
on a world map that expects M49; unpadded FIPS on a US map). **Validation cannot catch a blank
map — run this before committing to any choropleth.**

```
python3 catalog/mapcheck.py <dataset_id> --geo world|us-states|us-counties [--year YYYY]
```
It loads `data/<id>.csv`, auto-detects the region-key column (`m49` for world, `fips` for US;
override with `--key`), and reports how many of the geometry's features your keys cover plus the
unmatched ids. A low/zero match means you keyed on the wrong column (e.g. `iso3` instead of
`m49` for a world map) — fix the join key before building the beat. The low-res world geometry
legitimately omits micro-states; major countries dropping is a bug.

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
