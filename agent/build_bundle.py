#!/usr/bin/env python3
"""build_bundle.py — Programmatic builder for Story bundles the validators accept on the first try.

Hand-writing the story JSON is where the agent keeps losing: it rounds a raw value
(`17.71` when the catalog has `17.7089`) and trips row-provenance, or it hand-types
`stats.value_columns` / `stats.source_dataset_id` / `stats.n` / `stats.pearson_r` and they
drift from the rows actually shipped. Both failure modes are STRUCTURAL — they come from a
human transcribing numbers that a machine should derive. This module removes the transcription:

  * Rows are pulled from the catalog VERBATIM (the exact strings/floats on disk, never
    re-typed, never rounded), so integrity's row-provenance check passes by construction.
  * Every stats linkage field (value_columns, source_dataset_id, n, pearson_r) is COMPUTED
    from the rows actually shipped — reusing the same `catalog.join._pearson` the gate
    recomputes with — so they can never disagree with the data.

The guiding invariant: a bundle produced by this builder passes
`agent/submit.py --dry-run --strict` AND the integrity gate on the FIRST try, because no
load-bearing number is ever typed by hand.

Importable API (the agent calls this instead of writing JSON):

    from agent.build_bundle import BundleBuilder

    b = BundleBuilder(slug="health-and-wealth", title="...", dek="...",
                      topic_tags=["health", "economy"])
    b.set_expectation("Richer countries should live longer, but with sharp diminishing returns.")

    # Ship the two underlying catalog series VERBATIM (these pass catalog row-provenance):
    b.add_catalog_dataset("life-expectancy")
    b.add_catalog_dataset("gdp-per-capita")

    # A single-year cross-section join of the two, built via catalog.join (carries
    # derived_from provenance; value columns keep their original names so stats line up):
    ds = b.add_derived_join("life-expectancy", "gdp-per-capita", year=2018)

    # A scatter whose stats are COMPUTED from the shipped rows — never typed:
    b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                  caption="Across 198 countries in 2018, ...",
                  stats_from=("gdp_per_capita", "life_expectancy"))

    b.write("/tmp/bundle.json")          # or  bundle = b.build()

Key methods:

    set_dek / set_title / set_slug / set_topic_tags / set_status
    set_finding(text) / set_expectation(text)              -> top-level legibility strings
    add_catalog_dataset(id, year=None)                     -> verbatim catalog rows + provenance
    add_derived_join(id_a, id_b, year=None, ...)           -> single-year cross-section, derived_from
    add_article(title, url, publisher, published_at)
    add_scatter(dataset_id, x, y, caption, stats_from=..., color=None, annotations=None, ...)
    add_visual(dataset_id, caption, vega_lite, ...)        -> escape hatch for any mark
    build() -> dict   /   to_json() -> str   /   write(path)

This is a builder, not a validator: it constructs a bundle the gates accept. Run
submit.py / integrity / render_lint on the output as usual — they should be clean.

Stdlib only (may import catalog.join / catalog.derive; both are stdlib too).
"""

import csv
import datetime as _dt
import json
import os
import sys

# Make the repo root importable so `from catalog.join import ...` resolves even when
# this module is imported as `agent.build_bundle` or run as `python3 agent/build_bundle.py`.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from catalog.join import _pearson, inner_join  # noqa: E402  (shared Pearson + cross-section join)
from catalog.derive import (  # noqa: E402  (certified multivariate engine + shared OLS)
    multi_regress,
    regress_from_rows,
    residuals_from_rows,
    within_regress,
    cluster_entities,
    segment_series_from_rows,
    decompose_association,
    _ols_multi,
    _is_right_skewed,
    multi_join,
    _safe_field as _derive_safe_field,
)

# ---------------------------------------------------------------------------
# Catalog locations (the single source of verbatim rows + provenance).
# ---------------------------------------------------------------------------

_CATALOG_DIR = os.path.join(_REPO_ROOT, "catalog")
_DATA_DIR = os.path.join(_CATALOG_DIR, "data")
_MANIFEST = os.path.join(_CATALOG_DIR, "manifest.json")

# The API server rejects a POST body over 2 MiB (internal/api/api.go:151,
# http.MaxBytesReader(... 2<<20)). build() fails a touch BELOW that so the agent
# gets a friendly, actionable message naming the largest datasets instead of a
# mystery HTTP 413 at submit time. _SOFT leaves headroom for the few bytes of
# JSON framing submit.py adds (it serializes with default separators, not compact).
_MAX_BUNDLE_BYTES = 2 << 20                       # the hard server cap (2 MiB)
_SOFT_BUNDLE_BYTES = int(1.9 * (1 << 20))         # builder fails here, just under the cap

# Key columns shared with the catalog CSVs (strings, never coerced — they must match
# the catalog cell-for-cell so row-provenance keys line up). Everything else is a value.
_KEY_COLS = ("iso3", "m49", "fips", "year")


# ---------------------------------------------------------------------------
# Catalog readers — pull rows VERBATIM. Numeric value columns are float()-parsed
# so the bundle ships JSON numbers (not strings), but the parse is round-trip exact
# under integrity's 1e-6 relative tolerance; keys stay strings, byte-for-byte.
# ---------------------------------------------------------------------------

def _load_manifest():
    with open(_MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)


def _manifest_entry(ds_id):
    man = _load_manifest()
    entries = man.get("datasets") if isinstance(man, dict) else None
    for d in entries or []:
        if d.get("id") == ds_id:
            return d
    raise KeyError(
        f"{ds_id!r} is not a catalog dataset (see catalog/manifest.json). "
        "add_catalog_dataset only ships datasets the catalog vouches for."
    )


def _meta_path(ds_id):
    return os.path.join(_DATA_DIR, f"{ds_id}.meta.json")


def _csv_path(ds_id):
    return os.path.join(_DATA_DIR, f"{ds_id}.csv")


def _load_meta(ds_id):
    """Per-dataset provenance: source_url / publisher / license / retrieved_at / title.

    Prefer the materialised <id>.meta.json (carries retrieved_at); fall back to the
    manifest entry for the static fields. Raises if neither has the required fields.
    """
    meta = {}
    mp = _meta_path(ds_id)
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as fh:
            meta = json.load(fh)
    entry = _manifest_entry(ds_id)
    out = {
        "title": meta.get("title") or entry.get("title") or ds_id,
        "source_url": meta.get("source_url") or entry.get("source_url"),
        "publisher": meta.get("publisher") or entry.get("publisher"),
        "license": meta.get("license") or entry.get("license"),
        "retrieved_at": meta.get("retrieved_at"),
        "value_columns": meta.get("value_columns") or entry.get("value_columns") or [],
    }
    missing = [k for k in ("source_url", "publisher", "license") if not out[k]]
    if missing:
        raise ValueError(f"catalog dataset {ds_id!r} is missing provenance fields {missing}.")
    if not out["retrieved_at"]:
        # Catalog meta should always carry it; synthesise a valid RFC3339 stamp so the
        # structural validator's retrieved_at check passes rather than failing opaquely.
        out["retrieved_at"] = _now_rfc3339()
    return out


def _read_catalog_csv(ds_id):
    """Return (headers, list[dict]) for a materialised catalog CSV, values VERBATIM.

    Cells are kept as the raw CSV strings here; typing happens in _typed_rows so the
    column type drives the coercion (and provenance stays exact)."""
    path = _csv_path(ds_id)
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"catalog/data/{ds_id}.csv is not materialised. Run catalog/fetch.py first "
            "so the builder can ship verbatim rows."
        )
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        headers = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
    return headers, rows


def _infer_type(header, sample_rows):
    """number / string / date for a CSV column, from its values. Keys stay strings."""
    if header in _KEY_COLS:
        return "string"
    saw_value = False
    for r in sample_rows:
        v = r.get(header)
        if v is None or v == "":
            continue
        saw_value = True
        try:
            float(v)
        except (TypeError, ValueError):
            return "string"
    return "number" if saw_value else "string"


def _typed_cell(value, col_type):
    """Coerce one raw CSV string per its column type. number -> float (verbatim), else str."""
    if value is None or value == "":
        return None
    if col_type == "number":
        return float(value)  # exact round-trip; integrity compares with 1e-6 rel tol
    return value


def _key_cell(value):
    """Ship a join-key cell (iso3/m49/fips/year) VERBATIM as a string. Unlike _typed_cell,
    an empty cell stays "" (not None) so the integrity row-provenance key — built as
    str(cell).strip() over both the shipped row and the catalog CSV — matches the catalog's
    own blank cell rather than becoming the literal "None"."""
    if value is None:
        return ""
    return value


# ---------------------------------------------------------------------------
# Small helpers.
# ---------------------------------------------------------------------------

def _now_rfc3339():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_field(ds_id):
    return ds_id.replace("-", "_")


def _demean_transform(entity_field, fields):
    """THE single source of truth for the in-spec within-entity (fixed-effects) demean.

    Returns the Vega-Lite `transform` list that, with NO Python-precomputed columns,
    demeans each of `fields` by its mean WITHIN each entity (grouped by `entity_field`):

      1. one `joinaggregate` computing the mean of every field grouped by `entity_field`,
         into helper columns `_<field>_entity_mean`;
      2. one `calculate` per field producing `<field>_within` = raw value − entity mean.

    Output/helper column names are deterministic and collision-safe; the resulting
    `<field>_within` columns are what a within scatter encodes (the point cloud IS the
    within relationship — no per-entity color/detail, so it lints clean)."""
    mean_col = lambda f: f"_{f}_entity_mean"
    joinagg = {
        "joinaggregate": [
            {"op": "mean", "field": f, "as": mean_col(f)} for f in fields
        ],
        "groupby": [entity_field],
    }
    calcs = [
        {"calculate": f"datum['{f}'] - datum['{mean_col(f)}']", "as": f"{f}_within"}
        for f in fields
    ]
    return [joinagg] + calcs


def _math_log(v):
    import math
    return math.log(v)


def _round_or_none(v, places=6):
    """Round a stat for the badge, leaving None as None. The integrity gate recomputes
    with a 0.02 tolerance, so 6 decimals is always exact enough yet keeps JSON tidy."""
    if v is None:
        return None
    return round(float(v), places)


def _compact_bytes(obj):
    """Serialize `obj` the way the size guard measures it: compact JSON, UTF-8 bytes.
    This is the smallest a json.dumps of the bundle can be, so the guard is conservative
    (the server's own decode of submit.py's slightly-larger framing fails at the same cap)."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _largest_datasets(datasets, top=3):
    """Return up to `top` (id, row_count, approx_bytes) tuples, biggest by bytes first.

    approx_bytes is the compact-JSON size of that dataset object alone — the per-dataset
    contribution to the POST body — so the over-cap message can name the real culprits."""
    sized = []
    for ds in datasets:
        if not isinstance(ds, dict):
            continue
        rows = ds.get("rows")
        n = len(rows) if isinstance(rows, list) else 0
        sized.append((ds.get("id"), n, len(_compact_bytes(ds))))
    sized.sort(key=lambda t: t[2], reverse=True)
    return sized[:top]


def _oversize_message(total_bytes, datasets):
    """Friendly, actionable over-cap message: the size, the cap, the three largest
    datasets, and the fix. Shared in spirit with submit.py's 413 guidance."""
    mib = total_bytes / (1 << 20)
    lines = [
        f"bundle is {mib:.2f} MiB serialized — over the {_MAX_BUNDLE_BYTES / (1 << 20):.0f} MiB "
        "API POST cap (the server returns HTTP 413).",
        "Largest datasets (by serialized bytes):",
    ]
    for ds_id, n, b in _largest_datasets(datasets):
        lines.append(f"    - {ds_id!r}: {n} rows, ~{b / (1 << 20):.2f} MiB")
    lines.append(
        "Fix: ship a single-year cross-section. Pass year= to the helper "
        "(add_derived_join / add_regression / add_residual_plot / add_typology), or "
        "add_catalog_dataset(id, year=YYYY). The helpers DEFAULT to trimming scaffolding "
        "parents to your story year; pre-add a parent full (no year) ONLY for a multi-year "
        "trend beat."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The builder.
# ---------------------------------------------------------------------------

class BundleBuilder:
    """Assemble a Story bundle the validators accept on the first try.

    Construct with the story-level essentials, add datasets and visuals, then build().
    Datasets returned by add_catalog_dataset / add_derived_join carry an "id" you pass to
    add_scatter / add_visual as `dataset_id`. add_scatter derives every stats field from the
    shipped rows so nothing is hand-typed.
    """

    def __init__(self, slug, title, dek, topic_tags=None, status="draft",
                 finding=None, expectation=None):
        self.slug = slug
        self.title = title
        self.dek = dek
        self.topic_tags = list(topic_tags or [])
        self.status = status
        self.finding = finding
        self.expectation = expectation
        self.published_at = None
        self._datasets = []          # list[dict] (story datasets)
        self._dataset_ids = set()
        self._dataset_years = {}     # ds_id -> the year it was added with (None == full panel)
        self._visuals = []
        self._articles = []
        self._robustness = {}        # dataset_id -> auto robustness sentence (from join diagnostics)
        self._last_regression = None  # metadata from the most recent add_regression call
        self._last_change_point = None  # metadata from the most recent add_change_point call
        self._last_within = None  # metadata from the most recent add_within_regression call
        self._last_decomposition = None  # metadata from the most recent add_decomposition call

    # --- story-level setters (chainable) ---

    def set_slug(self, slug):
        self.slug = slug
        return self

    def set_title(self, title):
        self.title = title
        return self

    def set_dek(self, dek):
        self.dek = dek
        return self

    def set_topic_tags(self, tags):
        self.topic_tags = list(tags)
        return self

    def set_status(self, status):
        self.status = status
        return self

    def set_finding(self, text):
        """Top-level one-line surprise (what's true)."""
        self.finding = text
        return self

    def set_expectation(self, text):
        """Top-level hypothesis stated BEFORE the correlation (silences the
        hypothesis-before-correlation warn when a visual ships stats)."""
        self.expectation = text
        return self

    # --- datasets ---

    def add_catalog_dataset(self, ds_id, year=None):
        """Ship a catalog dataset VERBATIM and record its provenance.

        Reads catalog/data/<ds_id>.csv and copies the rows exactly as stored — numeric
        columns become JSON numbers via a round-trip-exact float() parse, keys stay
        strings — so integrity's row-provenance check (which matches the shipped cells
        against the same CSV with a 1e-6 tolerance) passes by construction. Optionally
        filter to a single `year`. Returns the dataset id (== ds_id) for use as dataset_id.

        Idempotent, with year precedence (this is how a normal multi-predictor run stays
        small without breaking the legitimate multi-year-trend case):
          * Same id + SAME year already added -> return the existing one (no-op).
          * Existing add is FULL (year=None) and this requests a specific year -> KEEP the
            existing full panel and return early (no error): a full panel is a superset
            that already passes provenance for the requested year. This is what lets an
            agent pre-add a parent FULL for a trend beat, then have a helper request that
            parent for a single year — the full panel wins.
          * Existing add is year=Y and this requests None (full) -> KEEP existing year=Y
            and return early (the earlier explicit single-year add is honored).
          * Both years are non-None and DIFFER -> raise ValueError (a real conflict the
            agent must resolve; this closes a silent-overwrite bug where the second add
            with a different year used to be ignored).
        """
        if ds_id in self._dataset_ids:
            prev = self._dataset_years.get(ds_id)
            if prev == year:
                return ds_id
            if prev is None or year is None:
                # One side is a full panel (superset). Keep whatever is already shipped;
                # a full panel covers any specific year, and an explicit single-year add
                # is honored over a later "full" request.
                return ds_id
            raise ValueError(
                f"{ds_id!r} already added with year={prev!r}; re-adding with year={year!r}. "
                "Add it once with the year your story needs (pre-add it full — year=None — "
                "BEFORE the helper if you plot it as a multi-year trend; otherwise let the "
                "helper trim it)."
            )
        headers, raw = _read_catalog_csv(ds_id)
        if year is not None:
            if "year" not in headers:
                raise ValueError(f"{ds_id!r} has no 'year' column; cannot filter to {year}.")
            raw = [r for r in raw if str(r.get("year", "")).strip() == str(year)]
        types = {h: _infer_type(h, raw) for h in headers}
        columns = [{"name": h, "type": types[h]} for h in headers]
        # Key columns are shipped as the VERBATIM catalog string — including an empty cell as
        # "" (NOT None) — so the integrity row-provenance key built from them
        # (str(cell).strip()) matches the catalog's own empty cell. Coercing an empty key to
        # None would ship "None" and mis-key any entity with a blank m49/fips (e.g. dependent
        # territories), which trimming to a single year can pull into the provenance sample.
        rows = [
            {h: (_key_cell(r.get(h)) if h in _KEY_COLS else _typed_cell(r.get(h), types[h]))
             for h in headers}
            for r in raw
        ]

        meta = _load_meta(ds_id)
        self._datasets.append({
            "id": ds_id,
            "columns": columns,
            "rows": rows,
            "source_url": meta["source_url"],
            "publisher": meta["publisher"],
            "license": meta["license"],
            "retrieved_at": meta["retrieved_at"],
        })
        self._dataset_ids.add(ds_id)
        self._dataset_years[ds_id] = year
        return ds_id

    def add_derived_join(self, id_a, id_b, year=None, on=None,
                         value_a=None, value_b=None, ds_id=None):
        """Add a single-year cross-section (or pooled) join of two catalog datasets.

        Built via catalog.join.inner_join so the joined rows trace to the catalog, then
        the two value series are emitted under their ORIGINAL catalog column names (e.g.
        life_expectancy / gdp_per_capita) — NOT join.py's generic value_a/value_b — so a
        scatter can name them in stats.value_columns and read as a normal chart. The
        dataset is marked `derived_from=[id_a, id_b]` with a methodology_note, so integrity
        checks it by Pearson recompute (not catalog row-provenance) per its contract.

        Both underlying catalog datasets are auto-added (verbatim) as the derived_from
        parents so the cross-field rule resolves. Returns the new derived dataset id.

        Scaffolding-parent trimming: an auto-added parent is SCAFFOLDING (it only has to
        resolve derived_from + pass row-provenance for this story's year), so it is added
        TRIMMED to `year` by default — a normal single-year run stays well under the 2 MiB
        POST cap. If you pre-added a parent FULL (year=None) to plot it as a multi-year
        TREND beat, add_catalog_dataset's year precedence KEEPS that full panel (a superset
        covers this year), so the trend beat is preserved. When `year is None` (pooled) the
        parents are added full, unchanged.
        """
        # Ensure the parents are shipped verbatim so derived_from resolves and they each
        # pass their own row-provenance check. Trim to the story year by default; a parent
        # pre-added full (year=None) is kept full by add_catalog_dataset's year precedence.
        self.add_catalog_dataset(id_a, year=year)
        self.add_catalog_dataset(id_b, year=year)

        res = inner_join(id_a, id_b, on=on, value_a=value_a, value_b=value_b,
                         data_dir=_DATA_DIR, year=year)
        col_a = res["value_a"]   # original catalog column name (e.g. life_expectancy)
        col_b = res["value_b"]
        keys = list(res["on"])
        has_year = res.get("year") is not None or any(
            "year" in r for r in res["rows"][:1]
        )

        new_id = ds_id or f"{id_a}-{id_b}" + (f"-{year}" if year is not None else "")
        if new_id in self._dataset_ids:
            return new_id

        # Re-emit join.py's value_a/value_b under the original column names + a label.
        out_rows = []
        for r in res["rows"]:
            row = {}
            for k in keys:
                row[k] = r[k]
            if "year" in r:
                row["year"] = r["year"]
            row["country"] = r.get("label")
            row[col_a] = r["value_a"]
            row[col_b] = r["value_b"]
            out_rows.append(row)

        columns = []
        for k in keys:
            columns.append({"name": k, "type": "string"})
        if has_year and "year" not in keys:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        columns.append({"name": col_a, "type": "number"})
        columns.append({"name": col_b, "type": "number"})

        year_phrase = f" for {year}" if year is not None else ""
        note = (
            f"Inner join of catalog datasets {id_a!r} and {id_b!r} on "
            f"{'+'.join(keys)}{year_phrase}, keeping only entities present in both. "
            f"Value columns {col_a!r} and {col_b!r} are carried verbatim from the parents."
        )
        meta_a = _load_meta(id_a)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta_a["source_url"],
            "publisher": meta_a["publisher"],
            "license": meta_a["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [id_a, id_b],
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)
        self._robustness[new_id] = self._robustness_sentence(res["stats"])
        return new_id

    @staticmethod
    def _robustness_sentence(jstats):
        """Build a robustness note from catalog.join's diagnostics (drop-extreme + log).

        These are the exact checks integrity's robustness-nudge asks for, so a scatter over
        this dataset clears --strict by default without the agent hand-writing the sentence.
        Returns None if the join did not produce a usable r."""
        if not jstats or jstats.get("pearson_r") is None:
            return None
        parts = []
        drop = jstats.get("pearson_r_drop_extreme")
        pt = jstats.get("dropped_point") or {}
        if drop is not None:
            label = pt.get("label") or pt.get("iso3") or "the most extreme point"
            parts.append(f"survives dropping the most extreme point ({label}, r={drop:+.2f})")
        if jstats.get("log_applicable") and jstats.get("pearson_r_log") is not None:
            parts.append(f"holds on a log scale (r={jstats['pearson_r_log']:+.2f})")
        if not parts:
            return None
        return " and ".join(parts) + "."

    def add_article(self, title, url, publisher, published_at):
        """Add a sourcing article (the news/report hook)."""
        self._articles.append({
            "title": title,
            "url": url,
            "publisher": publisher,
            "published_at": published_at,
        })
        return self

    # --- visuals ---

    def add_visual(self, dataset_id, caption, vega_lite, visual_id=None,
                   callout=None, annotations=None, stats=None):
        """Escape hatch: add an arbitrary Vega-Lite visual over a shipped dataset.

        Does NOT inject `data` into the spec (the renderer wires the dataset rows in and
        exposes them as the named dataset 'source'); pass a spec without a top-level data
        key for ordinary charts. If you pass `stats`, you own keeping it consistent — prefer
        add_scatter, which derives stats from the rows.
        """
        self._require_dataset(dataset_id)
        vis = {
            "id": visual_id or f"v{len(self._visuals) + 1}-{dataset_id}",
            "dataset_id": dataset_id,
            "caption": caption,
            "vega_lite": vega_lite,
        }
        if callout is not None:
            vis["callout"] = callout
        if annotations is not None:
            vis["annotations"] = annotations
        if stats is not None:
            vis["stats"] = stats
        self._visuals.append(vis)
        return vis["id"]

    def add_scatter(self, dataset_id, x, y, caption, stats_from,
                    color=None, x_title=None, y_title=None, tooltip=None,
                    visual_id=None, callout=None, annotations=None, robustness=None):
        """Add a scatter whose `stats` block is COMPUTED from the shipped rows.

        `stats_from=(col_a, col_b)` names the two numeric columns to correlate; this method
        reads those columns out of the dataset's actual shipped rows, recomputes n and
        Pearson r with the SAME `catalog.join._pearson` the integrity gate uses, and fills
        stats.{relationship, pearson_r, n, source_dataset_id, value_columns} so they can
        never drift from the data. `x` / `y` are the columns mapped to the axes (usually the
        same two columns). A quantitative `color` field is exempt from the 8-series legend
        cap; pass `color=` only when it's a continuous measure. Returns the visual id.
        """
        ds = self._dataset(dataset_id)
        col_a, col_b = stats_from
        n, r = self._recompute_stats(ds, col_a, col_b)

        stats = {
            "relationship": "correlation",
            "pearson_r": round(r, 4),
            "n": n,
            "source_dataset_id": dataset_id,
            "value_columns": [col_a, col_b],
        }
        # Robustness note: explicit wins; else reuse the join's drop-extreme/log diagnostics
        # so the scatter clears integrity's --strict robustness-nudge without hand-writing.
        if robustness is None:
            robustness = self._robustness.get(dataset_id)
        if robustness is not None:
            stats["robustness"] = robustness

        encoding = {
            "x": {"field": x, "type": "quantitative",
                  "title": x_title or x},
            "y": {"field": y, "type": "quantitative",
                  "title": y_title or y},
        }
        if color is not None:
            encoding["color"] = {"field": color, "type": "quantitative",
                                 "title": color}
        if tooltip is not None:
            encoding["tooltip"] = tooltip

        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.75, "size": 70},
            "encoding": encoding,
        }
        return self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats,
        )

    # --- multivariate helpers (model badge + multidimensional visuals) ---

    def add_regression(self, outcome_id, predictor_ids, year=None, on=None,
                       caption=None, x_title=None, y_title=None, tooltip=None,
                       visual_id=None, callout=None, annotations=None,
                       ds_id=None, log_skewed=True, lead=None):
        """Ship a MULTIVARIATE finding: a certified `model` badge + a legible visual.

        Runs catalog.derive.multi_regress(outcome_id, predictor_ids, year=, on=) to fit a
        pure-stdlib OLS, ships the RAW joined rows as a derived dataset (verbatim values +
        derived_from provenance), and attaches the `model` stats badge built STRAIGHT from
        the engine envelope — outcome / predictors[name,beta_std,partial_r,transform,vif] /
        r2 / adj_r2 / n / pooled. Because the badge columns are the raw shipped columns and
        the betas come from the same engine the integrity gate recomputes with, the badge
        recompute-PASSES integrity by construction (never hand-typed).

        The DEFAULT visual is an ADDED-VARIABLE (partial-regression) plot for the lead
        predictor: x = lead predictor residualized on the OTHER (transformed) predictors,
        y = outcome residualized on the same others. The slope of that cloud IS the
        controlled effect the badge certifies, so it shows the multivariate model honestly
        rather than a misleading raw pairwise scatter. Residual columns are computed via
        derive's OLS (no reimplementation) and shipped ALONGSIDE the raw columns (the raw
        columns stay present so the badge recompute still resolves). For the raw
        multi-predictor view instead, call add_small_multiples on the same dataset.

        `lead` picks the predictor to feature (default: the predictor with the largest
        |beta_std|). `year='auto'` chooses the year maximizing joined n. Returns the
        visual id; the derived dataset id is available as the returned visual's
        `source_dataset_id` (also stored on self for chaining via the last call).

        Scaffolding-parent trimming: the outcome + predictor catalog parents are auto-added
        TRIMMED to the RESOLVED single year (res['year']) by default, so a multi-predictor
        run stays under the 2 MiB POST cap. A parent you pre-added FULL (year=None) for a
        separate trend beat is KEPT full by add_catalog_dataset's year precedence. When the
        fit is pooled (res['year'] is None) the parents are added full, unchanged.
        """
        res = multi_regress(outcome_id, predictor_ids, year=year, on=on,
                            log_skewed=log_skewed, data_dir=_DATA_DIR)
        if res is None:
            raise ValueError(
                f"multi_regress({outcome_id!r}, {list(predictor_ids)!r}) returned no model "
                "(underdetermined n<=k+1 or singular design). Loosen the year/predictors."
            )
        outcome_field = res["outcome_field"]
        pred_fields = list(res["predictor_fields"])
        stats_block = res["stats"]
        pred_stats = stats_block["predictors"]

        # Ship the parents verbatim so derived_from resolves (each passes row-provenance).
        # Trim to the RESOLVED story year by default (small bundle); a parent pre-added full
        # (year=None) is kept full by add_catalog_dataset's year precedence for a trend beat.
        parent_year = res.get("year")
        for pid in [outcome_id] + list(predictor_ids):
            self.add_catalog_dataset(pid, year=parent_year)

        # --- Build the derived dataset id + columns from the engine's raw rows. ---
        year_tag = res.get("year")
        new_id = ds_id or (
            f"{outcome_id}-vs-" + "-".join(predictor_ids)
            + (f"-{year_tag}" if year_tag is not None else "")
        )
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Decide the lead predictor (largest |beta_std|, ties broken by field order).
        def _abeta(f):
            b = pred_stats[f].get("beta_std")
            return abs(b) if isinstance(b, (int, float)) else -1.0
        lead_field = None
        if lead is not None:
            lead_field = _derive_safe_field(lead) if lead not in pred_fields else lead
            if lead_field not in pred_fields:
                raise ValueError(
                    f"lead={lead!r} is not one of the predictors {pred_fields!r}.")
        else:
            lead_field = max(pred_fields, key=_abeta)
        other_fields = [f for f in pred_fields if f != lead_field]

        # --- Compute added-variable residuals via derive's OLS (no reimplementation). ---
        # Residualize the lead predictor AND the outcome on the OTHER predictors, applying
        # each other predictor's recorded transform so the residual slope equals the
        # controlled (partial) effect the badge certifies. With no other predictors the
        # AV plot degenerates to the raw lead-vs-outcome scatter.
        rows = res["rows"]
        n = len(rows)
        transforms = {f: pred_stats[f]["transform"] for f in pred_fields}
        lead_col = [float(r[lead_field]) for r in rows]
        out_col = [float(r[outcome_field]) for r in rows]
        resid_x = list(lead_col)
        resid_y = list(out_col)
        if other_fields:
            def _transformed(f):
                col = [float(r[f]) for r in rows]
                if transforms[f] == "log":
                    return [_math_log(v) for v in col]
                return col
            other_cols = [_transformed(f) for f in other_fields]
            other_rows = [list(v) for v in zip(*other_cols)]
            fit_x = _ols_multi(other_rows, lead_col)
            fit_y = _ols_multi(other_rows, out_col)
            if fit_x is None or fit_y is None:
                raise ValueError(
                    "could not residualize the added-variable plot (singular design on "
                    "the other predictors); ship the raw scatter via add_small_multiples.")
            kk = len(other_fields)
            resid_x = [lead_col[i] - (fit_x["coef"][0]
                       + sum(fit_x["coef"][a + 1] * other_rows[i][a] for a in range(kk)))
                       for i in range(n)]
            resid_y = [out_col[i] - (fit_y["coef"][0]
                       + sum(fit_y["coef"][a + 1] * other_rows[i][a] for a in range(kk)))
                       for i in range(n)]

        av_x = f"resid_{lead_field}"
        av_y = f"resid_{outcome_field}"

        # --- Assemble shipped rows: keys + label + RAW value cols + the two residuals. ---
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        has_year = "year" in res["columns"] or year_tag is not None
        out_rows = []
        for i, r in enumerate(rows):
            nr = {}
            for k in key_cols:
                if k in r:
                    nr[k] = r[k]
            if has_year and "year" not in nr:
                yv = r.get("year", year_tag)
                if yv is not None:
                    nr["year"] = yv
            nr["country"] = r.get("label", "")
            nr[outcome_field] = float(r[outcome_field])
            for f in pred_fields:
                nr[f] = float(r[f])
            nr[av_x] = resid_x[i]
            nr[av_y] = resid_y[i]
            out_rows.append(nr)

        columns = [{"name": k, "type": "string"} for k in key_cols if k != "year"]
        if has_year:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        columns.append({"name": outcome_field, "type": "number"})
        for f in pred_fields:
            columns.append({"name": f, "type": "number"})
        columns.append({"name": av_x, "type": "number"})
        columns.append({"name": av_y, "type": "number"})

        pred_human = ", ".join(predictor_ids)
        year_phrase = f" for {year_tag}" if year_tag is not None else ""
        note = (
            f"Multiple-regression join of catalog datasets {outcome_id!r} (outcome) on "
            f"predictors {list(predictor_ids)!r} over {'+'.join(res['on'])}{year_phrase}, "
            f"keeping only entities present in all. Columns {outcome_field!r} and the "
            f"predictor columns carry verbatim parent values; {av_x!r}/{av_y!r} are the "
            f"added-variable residuals (lead predictor and outcome residualized on the "
            f"other predictors via OLS) for the partial-regression plot."
        )
        meta_o = _load_meta(outcome_id)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta_o["source_url"],
            "publisher": meta_o["publisher"],
            "license": meta_o["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [outcome_id] + list(predictor_ids),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # --- The certified model badge, built straight from the engine envelope. ---
        stats = self._build_model_badge(new_id, outcome_field, pred_fields,
                                        stats_block, pred_stats)

        # --- The default added-variable visual (residual x vs residual y). ---
        lead_label = lead_field.replace("_", " ")
        out_label = outcome_field.replace("_", " ")
        others_label = (", ".join(f.replace("_", " ") for f in other_fields)
                        or "no other predictors")
        if caption is None:
            partial = pred_stats[lead_field].get("partial_r")
            pr = f" (partial r = {partial:+.2f})" if isinstance(partial, (int, float)) else ""
            caption = (
                f"Added-variable plot: the effect of {lead_label} on {out_label}, holding "
                f"{others_label} constant{pr}. Each point is an entity; the slope is the "
                f"controlled effect the regression badge certifies, not a raw correlation."
            )
        encoding = {
            "x": {"field": av_x, "type": "quantitative",
                  "title": x_title or f"{lead_label} (residual, controls held constant)"},
            "y": {"field": av_y, "type": "quantitative",
                  "title": y_title or f"{out_label} (residual)"},
        }
        if tooltip is not None:
            encoding["tooltip"] = tooltip
        else:
            encoding["tooltip"] = [
                {"field": "country", "type": "nominal"},
                {"field": av_x, "type": "quantitative"},
                {"field": av_y, "type": "quantitative"},
            ]
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.75, "size": 70},
            "encoding": encoding,
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats,
        )
        self._last_regression = {
            "visual_id": vid, "source_dataset_id": new_id,
            "lead_field": lead_field, "av_x": av_x, "av_y": av_y,
        }
        return vid

    @staticmethod
    def _build_model_badge(source_dataset_id, outcome_field, pred_fields,
                           stats_block, pred_stats):
        """Build the certified `model` stats badge straight from a multi_regress engine
        envelope. Shared by add_regression and add_residual_plot so the badge is built
        IDENTICALLY (same rounding, same fields) regardless of which visual ships it.

        `source_dataset_id` is the derived dataset (carrying the raw outcome + predictor
        columns) the integrity gate recomputes the fit from; `stats_block` is the
        multi_regress `stats` dict; `pred_stats` its `predictors` sub-dict keyed by field.
        """
        predictors_badge = []
        for f in pred_fields:
            p = pred_stats[f]
            entry = {
                "name": f,
                "beta_std": _round_or_none(p["beta_std"]),
                "transform": p["transform"],
            }
            if p.get("partial_r") is not None:
                entry["partial_r"] = _round_or_none(p["partial_r"])
            if p.get("vif") is not None:
                entry["vif"] = _round_or_none(p["vif"])
            else:
                entry["vif"] = None
            predictors_badge.append(entry)

        model = {
            "outcome": outcome_field,
            "predictors": predictors_badge,
            "r2": _round_or_none(stats_block["r2"]),
            "n": stats_block["n"],
            "pooled": bool(stats_block.get("pooled")),
        }
        if stats_block.get("adj_r2") is not None:
            model["adj_r2"] = _round_or_none(stats_block["adj_r2"])
        # A within (fixed-effects) fit carries within=True + n_entities so the gate
        # demeans by the entity key and recomputes the within model (a pooled fit sets
        # neither). within fits do not set `pooled`, so it stays False above.
        if stats_block.get("within"):
            model["within"] = True
            if stats_block.get("n_entities") is not None:
                model["n_entities"] = stats_block["n_entities"]
        return {
            "relationship": "regression",
            "source_dataset_id": source_dataset_id,
            "n": stats_block["n"],
            "model": model,
        }

    def add_residual_plot(self, outcome_id, predictor_ids, year=None, on=None,
                          caption=None, visual_id=None, callout=None, annotations=None,
                          ds_id=None, log_skewed=True, top=6, x_title=None, y_title=None,
                          tooltip=None):
        """Ship a STRUCTURE-FIRST "who defies the joint model" finding.

        Runs the SAME certified multi_regress fit add_regression runs, then ships a
        residuals-as-subject dataset: per-entity keys + label + the RAW outcome and
        predictor columns + `predicted`/`residual`/`residual_z`. The three residual
        columns are computed by catalog.derive.residuals_from_rows on the EXACT float
        values the dataset ships, so the integrity gate (which rebuilds clean_rows from
        the shipped rows and recomputes residuals_from_rows) certifies them by
        construction. The certified `model` badge (relationship "regression",
        source_dataset_id = this dataset) is attached EXACTLY as add_regression builds it.

        The default visual is an actual-vs-predicted scatter (x=predicted, y=outcome) — a
        45-degree reference line means an entity ON the line is exactly explained; the
        points farthest off the line are the defiers the story headlines. `top` controls
        how many over- and under-performers the caption names (by |residual_z|). Returns
        the visual id; the derived dataset id is stored on self._last_residual_plot.

        Scaffolding-parent trimming: the outcome + predictor catalog parents are auto-added
        TRIMMED to the RESOLVED single year (res['year']) by default, so the bundle stays
        under the 2 MiB POST cap. A parent pre-added FULL (year=None) for a separate trend
        beat is KEPT full by add_catalog_dataset's year precedence. A pooled fit (res['year']
        is None) adds the parents full, unchanged.
        """
        res = multi_regress(outcome_id, predictor_ids, year=year, on=on,
                            log_skewed=log_skewed, data_dir=_DATA_DIR)
        if res is None:
            raise ValueError(
                f"multi_regress({outcome_id!r}, {list(predictor_ids)!r}) returned no model "
                "(underdetermined n<=k+1 or singular design). Loosen the year/predictors."
            )
        outcome_field = res["outcome_field"]
        pred_fields = list(res["predictor_fields"])
        stats_block = res["stats"]
        pred_stats = stats_block["predictors"]

        # Ship the parents verbatim so derived_from resolves (each passes row-provenance).
        # Trim to the RESOLVED story year by default; a parent pre-added full (year=None) is
        # kept full by add_catalog_dataset's year precedence for a trend beat.
        year_tag = res.get("year")
        for pid in [outcome_id] + list(predictor_ids):
            self.add_catalog_dataset(pid, year=year_tag)
        new_id = ds_id or (
            f"{outcome_id}-residuals-" + "-".join(predictor_ids)
            + (f"-{year_tag}" if year_tag is not None else "")
        )
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        rows = res["rows"]
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        has_year = "year" in res["columns"] or year_tag is not None

        # --- Build the SHIPPED rows first (full-precision floats), THEN compute the
        # residual columns from those exact float values so the gate's recompute (which
        # reads the shipped rows back) matches bit-for-bit. ---
        shipped_floats = []
        out_rows = []
        for r in rows:
            nr = {}
            for k in key_cols:
                if k in r:
                    nr[k] = r[k]
            if has_year and "year" not in nr:
                yv = r.get("year", year_tag)
                if yv is not None:
                    nr["year"] = yv
            nr["country"] = r.get("label", "")
            nr[outcome_field] = float(r[outcome_field])
            for f in pred_fields:
                nr[f] = float(r[f])
            out_rows.append(nr)
            # The float view residuals_from_rows consumes is EXACTLY the shipped values.
            fv = {outcome_field: nr[outcome_field]}
            for f in pred_fields:
                fv[f] = nr[f]
            shipped_floats.append(fv)

        predictor_specs = [(f, pred_stats[f]["transform"]) for f in pred_fields]
        rr = residuals_from_rows(shipped_floats, outcome_field, predictor_specs)
        if rr is None:  # pragma: no cover - multi_regress already proved the fit
            raise ValueError(
                "residuals_from_rows could not fit the shipped rows (underdetermined / "
                "singular / log-of-nonpositive). Loosen the year/predictors.")
        residuals = rr["residuals"]
        # Attach predicted/residual/residual_z at FULL precision (no rounding — the gate's
        # abs+relative tolerance then passes trivially; rounding could break the recompute).
        for nr, rz in zip(out_rows, residuals):
            nr["predicted"] = rz["predicted"]
            nr["residual"] = rz["residual"]
            nr["residual_z"] = rz["residual_z"]

        columns = [{"name": k, "type": "string"} for k in key_cols if k != "year"]
        if has_year:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        columns.append({"name": outcome_field, "type": "number"})
        for f in pred_fields:
            columns.append({"name": f, "type": "number"})
        columns.append({"name": "predicted", "type": "number"})
        columns.append({"name": "residual", "type": "number"})
        columns.append({"name": "residual_z", "type": "number"})

        pred_human = ", ".join(predictor_ids)
        year_phrase = f" for {year_tag}" if year_tag is not None else ""
        note = (
            f"Multiple-regression join of catalog datasets {outcome_id!r} (outcome) on "
            f"predictors {list(predictor_ids)!r} over {'+'.join(res['on'])}{year_phrase}, "
            f"keeping only entities present in all. {outcome_field!r} and the predictor "
            f"columns carry verbatim parent values; 'predicted'/'residual'/'residual_z' are "
            f"the OLS fit residuals — predicted is the joint model's fitted value, residual = "
            f"actual - predicted (which entities the model over/under-predicts), and "
            f"residual_z standardizes the residual (population sd). The largest |residual_z| "
            f"rows are the entities that most defy the certified joint model."
        )
        meta_o = _load_meta(outcome_id)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta_o["source_url"],
            "publisher": meta_o["publisher"],
            "license": meta_o["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [outcome_id] + list(predictor_ids),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # --- Certified model badge (identical construction to add_regression). ---
        stats = self._build_model_badge(new_id, outcome_field, pred_fields,
                                        stats_block, pred_stats)

        # --- Name the top over- and under-performers from residual_z for the caption. ---
        ranked = sorted(out_rows, key=lambda nr: nr["residual_z"])
        n_each = max(1, min(top, len(ranked) // 2 or 1))
        unders = ranked[:n_each]          # most negative residual_z (model OVER-predicts)
        overs = list(reversed(ranked[-n_each:]))  # most positive (model UNDER-predicts)

        def _names(group):
            return ", ".join(str(nr.get("country") or nr.get(key_cols[0] if key_cols else ""))
                             for nr in group)

        out_label = outcome_field.replace("_", " ")
        if caption is None:
            caption = (
                f"Each entity's actual {out_label} vs the joint model's prediction; points "
                f"far off the 45-degree line are the ones the model misses. Biggest "
                f"over-performers (higher {out_label} than predicted): {_names(overs)}. "
                f"Biggest under-performers: {_names(unders)}. The subject is who defies the "
                f"joint fit, not any one coefficient."
            )

        # Actual-vs-predicted scatter with a 45-degree reference line (layered). The
        # reference is a LINE mark over (predicted, predicted): plotting y=x against the
        # same x sweep draws the diagonal an exactly-explained entity would sit on; points
        # off it are the defiers. (A `rule` mark cannot draw a diagonal — it only does
        # horizontal/vertical reference lines — so this must be a line.)
        point_layer = {
            "mark": {"type": "circle", "opacity": 0.75, "size": 70},
            "encoding": {
                "x": {"field": "predicted", "type": "quantitative",
                      "title": x_title or f"predicted {out_label} (joint model)"},
                "y": {"field": outcome_field, "type": "quantitative",
                      "title": y_title or f"actual {out_label}"},
                "tooltip": tooltip if tooltip is not None else [
                    {"field": "country", "type": "nominal"},
                    {"field": outcome_field, "type": "quantitative"},
                    {"field": "predicted", "type": "quantitative"},
                    {"field": "residual_z", "type": "quantitative"},
                ],
            },
        }
        ref_layer = {
            "mark": {"type": "line", "color": "#888", "strokeDash": [4, 4],
                     "opacity": 0.7, "point": False, "tooltip": False},
            "encoding": {
                "x": {"field": "predicted", "type": "quantitative"},
                "y": {"field": "predicted", "type": "quantitative"},
            },
        }
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "layer": [ref_layer, point_layer],
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats,
        )
        self._last_residual_plot = {"visual_id": vid, "source_dataset_id": new_id}
        return vid

    def add_within_regression(self, outcome_id, predictor_ids, entities=None, on=None,
                              log_skewed=True, caption=None, visual_id=None, callout=None,
                              annotations=None, ds_id=None, x_title=None, y_title=None,
                              tooltip=None):
        """Ship a WITHIN-ENTITY (fixed-effects) panel finding: a certified within `model`
        badge + the classic within/FE trajectory visual.

        Runs catalog.derive.within_regress(outcome_id, predictor_ids, entities=) to inner-
        join the outcome + predictors on their shared [entity, year] key and fit the within
        model (every variable demeaned by its entity mean, so time-invariant entity levels
        are absorbed). Ships the RAW joined panel rows VERBATIM (no residual columns) and a
        within `model` badge (within=True, n_entities); because the badge columns are the raw
        shipped columns and the within fit comes from the same engine the integrity gate
        recomputes with (demean by the entity key, refit), the badge recompute-PASSES
        integrity by construction. within fits never set `pooled`.

        `entities` restricts the panel to a subset of entity keys/labels BEFORE the fit (for
        a focused within story). The default visual is a DEMEANED within-transformation
        scatter: an in-spec joinaggregate→calculate (via _demean_transform) demeans the first
        predictor and the outcome by their entity mean, and a plain circle-mark point cloud
        plots demeaned-predictor (x) vs demeaned-outcome (y). There is NO color/detail keyed
        on the entity — the point cloud itself IS the within relationship — so the default
        lints clean under render_lint --strict (no too-many-series legend). The demean lives
        only in the spec; the shipped RAW rows carry verbatim parent values, no extra columns.
        The caption summarizes the headline within-vs-pooled (between) contrast for the top
        predictor. Returns the visual id; the derived dataset id is stored on
        self._last_within.

        Unlike the cross-section helpers, the outcome + predictor catalog parents are auto-
        added FULL (no year trim) — the within fit needs the whole time range, not a single
        cross-section.
        """
        res = within_regress(outcome_id, list(predictor_ids), entities=entities, on=on,
                             log_skewed=log_skewed, data_dir=_DATA_DIR)
        if res is None:
            raise ValueError(
                f"within_regress({outcome_id!r}, {list(predictor_ids)!r}) returned no model "
                "(not an estimable within panel — no [entity,year] key, <2 entities, or "
                "insufficient within df). Loosen the entities/predictors."
            )
        entity_field = res["entity_field"]
        outcome_field = res["outcome_field"]
        pred_fields = list(res["predictor_fields"])
        stats_block = res["stats"]
        pred_stats = stats_block["predictors"]
        rows = res["rows"]  # RAW joined panel rows the within badge was fit on (ship verbatim).

        # Ship the parents verbatim so derived_from resolves (each passes row-provenance).
        # The within fit needs the FULL panel (the whole time range), so add the parents
        # full — never year-trimmed.
        for pid in [outcome_id] + list(predictor_ids):
            self.add_catalog_dataset(pid)

        new_id = ds_id or f"{outcome_id}-within-" + "-".join(predictor_ids)
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # The key columns present in the join (the entity key + year); the join also carries
        # a 'label' column shipped as 'country'.
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        has_year = "year" in res["columns"]

        # --- Assemble shipped rows: entity key (string) + year (string) + country (string)
        # + the RAW outcome and predictor values (float, verbatim). NO residual columns. ---
        out_rows = []
        for r in rows:
            nr = {entity_field: r[entity_field]}
            if has_year and "year" in r:
                nr["year"] = r["year"]
            nr["country"] = r.get("label", "")
            nr[outcome_field] = float(r[outcome_field])
            for f in pred_fields:
                nr[f] = float(r[f])
            out_rows.append(nr)

        columns = [{"name": entity_field, "type": "string"}]
        if has_year:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        columns.append({"name": outcome_field, "type": "number"})
        for f in pred_fields:
            columns.append({"name": f, "type": "number"})

        # --- Within-vs-pooled (between) contrast per predictor, for the note + caption. ---
        pooled_betas = stats_block.get("pooled_betas") or {}
        contrast = []
        for f in pred_fields:
            wb = pred_stats[f].get("beta_std")
            pb = (pooled_betas.get(f) or {}).get("beta_std")
            wb_s = f"{wb:+.2f}" if isinstance(wb, (int, float)) else "n/a"
            pb_s = f"{pb:+.2f}" if isinstance(pb, (int, float)) else "n/a"
            contrast.append(f"{f}: within β={wb_s} vs pooled β={pb_s}")

        ents_phrase = (f" restricted to {len(entities)} entities ({', '.join(entities)})"
                       if entities else " across all joined entities")
        note = (
            f"Within-entity (fixed-effects) join of catalog datasets {outcome_id!r} "
            f"(outcome) on predictors {list(predictor_ids)!r}: inner-joined on "
            f"{'+'.join(res['on'])}{ents_phrase}, then every variable demeaned by its "
            f"{entity_field} mean and refit via catalog.derive.within_regress_from_rows "
            f"(deterministic, pure-stdlib OLS; the integrity gate recomputes the within model "
            f"by demeaning the shipped columns by {entity_field} and refitting). The outcome "
            f"and predictor columns carry verbatim parent values (the FULL panel, no year "
            f"trim — the within fit spans the whole time range). Within vs pooled (between) "
            f"betas: " + "; ".join(contrast) + "."
        )
        meta_o = _load_meta(outcome_id)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta_o["source_url"],
            "publisher": meta_o["publisher"],
            "license": meta_o["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [outcome_id] + list(predictor_ids),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # --- The certified within model badge (within=True + n_entities via the shared
        # builder, which reads stats_block["within"]/["n_entities"]). ---
        badge = self._build_model_badge(new_id, outcome_field, pred_fields,
                                        stats_block, pred_stats)

        # --- Default caption: the headline within-vs-between contrast for the top predictor
        # (largest |within beta|). ---
        if caption is None:
            def _awb(f):
                b = pred_stats[f].get("beta_std")
                return abs(b) if isinstance(b, (int, float)) else -1.0
            top_pred = max(pred_fields, key=_awb)
            wb = pred_stats[top_pred].get("beta_std")
            pb = (pooled_betas.get(top_pred) or {}).get("beta_std")
            pred_label = top_pred.replace("_", " ")
            out_label = outcome_field.replace("_", " ")
            if isinstance(wb, (int, float)) and isinstance(pb, (int, float)):
                if (wb * pb) < 0:
                    cmp_word = "opposite to"
                elif abs(wb) < abs(pb):
                    cmp_word = "weaker than"
                else:
                    cmp_word = "stronger than"
                caption = (
                    f"Within entities over time, {pred_label} tracks {out_label} at "
                    f"standardized β={wb:+.2f} — {cmp_word} the pooled cross-entity "
                    f"β={pb:+.2f}. Fixed effects hold each entity's stable level constant."
                )
            else:
                caption = (
                    f"Within entities over time, {pred_label} tracks {out_label} after "
                    f"holding each entity's stable level constant (fixed effects)."
                )

        # --- The within visual: an IN-SPEC demeaned within-transformation scatter. A
        # joinaggregate→calculate (the shared _demean_transform) demeans the first predictor
        # and the outcome by their entity mean; the chart is a plain circle-mark point cloud
        # of demeaned-X vs demeaned-Y. No entity color/detail (so it lints clean under
        # --strict) — the point cloud IS the within relationship. The demean is spec-only;
        # the shipped RAW rows are unchanged (verbatim parent values, no extra columns). ---
        pred0 = pred_fields[0]
        transform = _demean_transform(entity_field, [pred0, outcome_field])
        tooltip_default = [
            {"field": "country", "type": "nominal"},
            {"field": "year", "type": "ordinal"},
            {"field": pred0, "type": "quantitative"},
            {"field": outcome_field, "type": "quantitative"},
        ]
        if not has_year:
            # Drop the year tooltip entry when year is not a shipped column.
            tooltip_default = [t for t in tooltip_default if t["field"] != "year"]
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "transform": transform,
            "mark": {"type": "circle", "opacity": 0.5},
            "encoding": {
                "x": {"field": f"{pred0}_within", "type": "quantitative",
                      "title": x_title or f"{pred0.replace('_', ' ')} (within entity)"},
                "y": {"field": f"{outcome_field}_within", "type": "quantitative",
                      "title": y_title or f"{outcome_field.replace('_', ' ')} (within entity)"},
                "tooltip": tooltip if tooltip is not None else tooltip_default,
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge,
        )
        self._last_within = {"visual_id": vid, "source_dataset_id": new_id,
                             "n_entities": stats_block.get("n_entities")}
        return vid

    def add_decomposition(self, outcome_id, focal_id, adjustor_ids, year="auto", on=None,
                          log_skewed=True, caption=None, visual_id=None, callout=None,
                          annotations=None, ds_id=None, x_title=None, y_title=None,
                          tooltip=None):
        """Ship a DESCRIPTIVE association-decomposition finding: a certified `decomposition`
        badge + a legible scatter of the unadjusted association the badge decomposes.

        Runs catalog.derive.decompose_association(outcome_id, focal_id, adjustor_ids, ...) to
        inner-join the outcome + focal + adjustors on their shared key (a single
        cross-section), report the UNADJUSTED Pearson association of the focal with the outcome
        (total_r), the ADJUSTED (partial) association after adjusting for the adjustor set
        (adjusted_r) via the shared certified OLS core, and the share of the association
        accounted for by the adjustor set. Ships the RAW joined cross-section rows VERBATIM so
        the integrity gate recomputes all three numbers from them; the `decomposition` badge is
        built straight from the engine envelope, so it recompute-PASSES integrity by
        construction.

        STRICTLY DESCRIPTIVE: this decomposes an OBSERVED association under adjustment — it is
        NOT evidence of a mediation, pathway, channel, or any causal mechanism, and the default
        caption / methodology note use only descriptive attenuation language (the integrity
        gate's mediation lint bans causal-mechanism wording on a decomposition).

        The default visual is a scatter of the unadjusted focal–outcome association the badge
        decomposes, colored by the first adjustor so the adjustor structure is visible. Returns
        the visual id; the derived dataset id is stored on self._last_decomposition.
        """
        adjustor_ids = list(adjustor_ids)
        res = decompose_association(outcome_id, focal_id, adjustor_ids, year=year, on=on,
                                    log_skewed=log_skewed, data_dir=_DATA_DIR)
        if res is None:
            raise ValueError(
                f"decompose_association({outcome_id!r}, {focal_id!r}, {adjustor_ids!r}) "
                "returned no model (not an estimable decomposition — constant series, "
                "singular fit, or too few rows). Loosen the year/adjustors."
            )
        outcome_field = res["outcome_field"]
        focal_field = res["focal_field"]
        adj_fields = list(res["adjustor_fields"])
        stats_block = res["stats"]
        rows = res["rows"]  # the RAW joined cross-section rows the badge was computed on.
        year_tag = res["year"]

        # Ship the parents verbatim (trimmed to the resolved cross-section) so derived_from
        # resolves; a parent pre-added full (year=None) is kept full by year precedence.
        for pid in [outcome_id, focal_id] + adjustor_ids:
            self.add_catalog_dataset(pid, year=year_tag)

        new_id = ds_id or (f"{outcome_id}-decomp-{focal_id}-by-"
                           + "-".join(adjustor_ids))
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Key cols present in the join (the entity key + year); the join carries 'label'.
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        entity_key = next((c for c in key_cols if c != "year"), None)
        has_year = "year" in key_cols

        # --- Ship rows: entity key (string) + year (string) + country (string) + the RAW
        # outcome / focal / adjustor values (float, verbatim) — EXACTLY so the gate recomputes
        # total_r / adjusted_r / share from them. ---
        out_rows = []
        for r in rows:
            nr = {}
            if entity_key is not None and entity_key in r:
                nr[entity_key] = r[entity_key]
            if has_year and "year" in r:
                nr["year"] = r["year"]
            nr["country"] = r.get("label", "")
            nr[outcome_field] = float(r[outcome_field])
            nr[focal_field] = float(r[focal_field])
            for f in adj_fields:
                nr[f] = float(r[f])
            out_rows.append(nr)

        columns = []
        if entity_key is not None:
            columns.append({"name": entity_key, "type": "string"})
        if has_year:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        columns.append({"name": outcome_field, "type": "number"})
        columns.append({"name": focal_field, "type": "number"})
        for f in adj_fields:
            columns.append({"name": f, "type": "number"})

        s = stats_block
        adj_human = ", ".join(a["field"].replace("_", " ") for a in s["adjustors"])
        year_phrase = f" (single cross-section {year_tag})" if year_tag is not None else ""
        note = (
            f"Descriptive association-decomposition: inner-join of catalog datasets "
            f"{outcome_id!r} (outcome), {focal_id!r} (focal), and adjustors {adjustor_ids!r} "
            f"on {'+'.join(res['on'])}{year_phrase}, keeping only entities present in all. "
            f"Reports the UNADJUSTED Pearson association of {focal_field!r} with "
            f"{outcome_field!r} (total_r), the ADJUSTED (partial) association after adjusting "
            f"for {adjustor_ids!r} via catalog.derive.decompose_association_from_rows (the "
            f"shared certified OLS core the integrity gate recomputes with), and the share of "
            f"the association accounted for by the adjustor set. The outcome, focal, and "
            f"adjustor columns carry verbatim parent values. This is a DESCRIPTIVE "
            f"decomposition of an observational association — NOT evidence of a causal "
            f"mechanism."
        )
        meta = _load_meta(outcome_id)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta["source_url"],
            "publisher": meta["publisher"],
            "license": meta["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [outcome_id, focal_id] + adjustor_ids,
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # --- The certified decomposition badge, straight from the engine envelope. ---
        badge = {
            "relationship": "decomposition",
            "source_dataset_id": new_id,
            "n": res["n"],
            "decomposition": {
                "outcome": outcome_field,
                "focal": {"name": focal_field, "transform": s["focal"]["transform"],
                          "vif": _round_or_none(s["focal"]["vif"])},
                "adjustors": [{"name": a["field"], "transform": a["transform"],
                               "vif": _round_or_none(a["vif"])} for a in s["adjustors"]],
                "total_r": _round_or_none(s["total_r"]),
                "adjusted_r": _round_or_none(s["adjusted_r"]),
                "share_accounted": _round_or_none(s["share_accounted"]),
                "n": res["n"],
            },
        }

        # --- Default caption: strictly descriptive attenuation language (no banned words). ---
        if caption is None:
            caption = (
                f"The unadjusted association between {focal_field.replace('_', ' ')} and "
                f"{outcome_field.replace('_', ' ')} is r={s['total_r']:+.2f}; after adjusting "
                f"for {adj_human} it attenuates to r={s['adjusted_r']:+.2f}. About "
                f"{round(s['share_accounted'] * 100)}% of the association is accounted for by "
                f"the adjustor set."
            )

        # --- The default visual: a scatter of the unadjusted association the badge decomposes,
        # colored by the first adjustor so the adjustor structure is visible. ---
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.8, "size": 70},
            "encoding": {
                "x": {"field": focal_field, "type": "quantitative",
                      "title": x_title or focal_field.replace("_", " ")},
                "y": {"field": outcome_field, "type": "quantitative",
                      "title": y_title or outcome_field.replace("_", " ")},
                "color": {"field": adj_fields[0], "type": "quantitative",
                          "title": adj_fields[0].replace("_", " ")},
                "tooltip": tooltip if tooltip is not None else [
                    {"field": "country", "type": "nominal"},
                    {"field": focal_field, "type": "quantitative"},
                    {"field": outcome_field, "type": "quantitative"},
                    {"field": adj_fields[0], "type": "quantitative"}],
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge,
        )
        self._last_decomposition = {
            "visual_id": vid, "source_dataset_id": new_id,
            "total_r": s["total_r"], "adjusted_r": s["adjusted_r"],
            "share_accounted": s["share_accounted"],
        }
        return vid

    def add_typology(self, feature_ids, k=None, year=None, on=None, caption=None,
                     visual_id=None, callout=None, annotations=None, ds_id=None,
                     min_n=4, x_title=None, y_title=None, tooltip=None):
        """Ship a STRUCTURE-FIRST "the population falls into N distinct profiles" finding.

        Joins the feature datasets into one cross-section, deterministically clusters the
        entities (catalog.derive.cluster_entities — farthest-first init + Lloyd, no
        randomness), and ships a DERIVED dataset whose ONLY numeric columns are the raw
        feature values, plus a string `cluster` label. Because the cluster labels are
        computed from the EXACT shipped feature values with the SAME per-feature transform
        rule the integrity gate uses (log iff strictly positive AND right-skewed), the gate
        recomputes the SAME partition and certifies it via same_partition by construction.

        k: explicit cluster count (>= 2), or None = the deterministic silhouette pick
        catalog/screen.py uses (over 2..6, ties -> smallest, fallback 3). The default
        visual is a scatter on the first two features colored by `cluster` (nominal). No
        stats badge — a typology ships as data, within contract. Caption describes each
        profile from its per-cluster feature means. Returns the visual id; the dataset id
        is stored on self._last_typology.

        Scaffolding-parent trimming: the feature catalog parents are auto-added TRIMMED to
        the RESOLVED cross-section year by default (small bundle, under the 2 MiB POST cap);
        a parent pre-added FULL (year=None) for a separate trend beat is KEPT full by
        add_catalog_dataset's year precedence. Non-year-panel features are added full.
        """
        feature_ids = [f for f in (feature_ids or []) if f]
        if len(feature_ids) < 2:
            raise ValueError("add_typology needs >= 2 feature datasets.")

        # --- Build the cross-section join + pick k, mirroring screen_typology EXACTLY so
        # the shipped clustering is the same deterministic partition the gate recomputes.
        # (Done BEFORE adding the parents so we can trim them to the resolved year.) ---
        rows, feat_fields, ekey, chosen_year, label_lookup = self._typology_join(
            feature_ids, year)

        # Ship the feature parents verbatim so derived_from resolves. Trim to the RESOLVED
        # cross-section year by default (small bundle); a parent pre-added full (year=None)
        # is kept full by add_catalog_dataset's year precedence for a trend beat. When the
        # features are not a year panel (chosen_year is None) the parents are added full.
        for fid in feature_ids:
            self.add_catalog_dataset(fid, year=chosen_year)

        n = len(rows)
        if n < max(min_n, 2):
            raise ValueError(
                f"typology cross-section has only n={n} entities (need >= {max(min_n, 2)}). "
                "Loosen the year or pick features with wider overlap.")

        # Per-feature transform: screen_typology's exact right-skew auto-log rule.
        transforms = {}
        for f in feat_fields:
            col = [r[f] for r in rows]
            positive = all(v > 0 for v in col)
            transforms[f] = "log" if (positive and _is_right_skewed(col)) else "raw"
        feature_specs = [(f, transforms[f]) for f in feat_fields]

        resolved_k, k_method, silhouette = self._typology_pick_k(
            rows, feature_specs, k, n)

        cl = cluster_entities(rows, feature_specs, resolved_k)
        if cl is None:
            raise ValueError(
                f"cannot cluster into k={resolved_k}: fewer than k distinct feature points, "
                "or a log-of-nonpositive feature. Pick a smaller k or different features.")
        labels = cl["labels"]

        new_id = ds_id or ("typology-" + "-".join(feature_ids)
                           + (f"-{chosen_year}" if chosen_year is not None else ""))
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # --- Ship rows: entity key + year (string) + country (string) + raw feature values
        # (number) + cluster (string). NO other numeric-declared column, so the gate's
        # feature inference picks up EXACTLY the feature columns. ---
        out_rows = []
        for r, lab in zip(rows, labels):
            nr = {ekey: r[ekey]}
            if chosen_year is not None:
                nr["year"] = str(chosen_year)
            nr["country"] = label_lookup.get(r.get(ekey), r.get(ekey))
            for f in feat_fields:
                nr[f] = float(r[f])
            nr["cluster"] = str(lab)
            out_rows.append(nr)

        columns = [{"name": ekey, "type": "string"}]
        if chosen_year is not None:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        for f in feat_fields:
            columns.append({"name": f, "type": "number"})
        columns.append({"name": "cluster", "type": "string"})

        # Per-cluster feature means (RAW units) for the caption.
        profiles = []
        for c in range(resolved_k):
            members = [r for r, lab in zip(rows, labels) if lab == c]
            if not members:
                continue
            means = {f: sum(m[f] for m in members) / len(members) for f in feat_fields}
            desc = ", ".join(f"{f.replace('_', ' ')}~{means[f]:.3g}" for f in feat_fields)
            profiles.append(f"profile {c} (n={len(members)}): {desc}")

        year_phrase = f" for {chosen_year}" if chosen_year is not None else ""
        tf_desc = ", ".join(f"{f}:{transforms[f]}" for f in feat_fields)
        note = (
            f"Deterministic typology: inner-join of catalog datasets {list(feature_ids)!r} "
            f"on {ekey}{year_phrase} (one row per entity), clustered into k={resolved_k} "
            f"profiles by catalog.derive.cluster_entities (farthest-first init + Lloyd, "
            f"population-sd standardization — fully deterministic, zero randomness). Features "
            f"and transforms: {tf_desc} (a feature is log-transformed iff its raw column is "
            f"strictly positive and right-skewed). The 'cluster' label NUMBERS are arbitrary "
            f"(they reflect init order); only the PARTITION — which entities group together — "
            f"is meaningful. Feature columns carry verbatim parent values."
        )
        # Record the cluster quality of the FINAL resolved partition so a reviewer can see
        # whether the split is real vs a trivial 2-way (e.g. rich/poor). Same standardized-
        # space silhouette + verdict wording the --typology CLI prints (silhouette_verdict).
        from catalog.screen import silhouette_verdict as _sil_verdict
        verdict = _sil_verdict(silhouette, k_method)
        k_label = "explicit" if k_method == "explicit" else k_method
        if silhouette is None or k_method == "fallback(3)":
            note += f" k={resolved_k} ({k_label}); {verdict}."
        else:
            note += (f" k={resolved_k} ({k_label}); mean silhouette "
                     f"{silhouette:+.2f} ({verdict}).")
        meta_0 = _load_meta(feature_ids[0])
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": meta_0["source_url"],
            "publisher": meta_0["publisher"],
            "license": meta_0["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": list(feature_ids),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        if caption is None:
            caption = (
                f"The {n} entities fall into {resolved_k} distinct profiles by their "
                f"{', '.join(f.replace('_', ' ') for f in feat_fields)}. "
                + " ".join(profiles)
                + " (cluster label numbers are arbitrary; the grouping is the finding.)"
            )

        fx, fy = feat_fields[0], feat_fields[1]
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.8, "size": 80},
            "encoding": {
                "x": {"field": fx, "type": "quantitative", "title": x_title or fx.replace("_", " ")},
                "y": {"field": fy, "type": "quantitative", "title": y_title or fy.replace("_", " ")},
                "color": {"field": "cluster", "type": "nominal", "title": "profile"},
                "tooltip": tooltip if tooltip is not None else [
                    {"field": "country", "type": "nominal"},
                    {"field": "cluster", "type": "nominal"},
                    {"field": fx, "type": "quantitative"},
                    {"field": fy, "type": "quantitative"},
                ],
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations,
        )
        self._last_typology = {"visual_id": vid, "source_dataset_id": new_id,
                               "k": resolved_k, "features": list(feat_fields)}
        return vid

    @staticmethod
    def _typology_join(feature_ids, year):
        """Inner-join the feature datasets into a single cross-section, mirroring
        catalog/screen.py::screen_typology's join+year-slice path EXACTLY (same
        _entity_key / _best_year / year-slice + multi_join), so the rows clustered here are
        the rows that path would produce. Returns (rows, feat_fields, ekey, chosen_year,
        label_lookup)."""
        import csv as _csv
        import tempfile as _tempfile
        from pathlib import Path as _Path
        from catalog.join import _read_tidy as _rt, KEY_COLS as _KC
        from catalog.screen import (
            _entity_key as _ek, _best_year as _by, _write_year_slice as _wys,
            _label_lookup as _ll,
        )

        data_dir = _Path(_DATA_DIR)
        cache = {}
        for fid in feature_ids:
            cache[fid] = _rt(fid, data_dir)
        h0 = cache[feature_ids[0]][0]
        ekey = _ek(h0)
        if ekey is None or any(_ek(cache[f][0]) != ekey for f in feature_ids):
            raise ValueError("features do not share an entity key (not cross-sectionable).")

        loaded = [cache[f] for f in feature_ids]
        has_year = all("year" in h for h, _ in loaded)
        chosen_year = None
        if has_year:
            if year is None or str(year) == "auto":
                chosen_year, _cov = _by(loaded, ekey)
                if chosen_year is None:
                    raise ValueError("no common year across the typology features.")
            else:
                chosen_year = str(year)

        with _tempfile.TemporaryDirectory() as td:
            if has_year:
                for fid in feature_ids:
                    h, r = cache[fid]
                    _wys(td, fid, h, r, ekey, chosen_year)
            else:
                for fid in feature_ids:
                    h, r = cache[fid]
                    value_cols = [c for c in h if c not in _KC]
                    vcol = value_cols[0] if value_cols else None
                    out_headers = [ekey] + ([vcol] if vcol else [])
                    with open(__import__("os").path.join(td, f"{fid}.csv"), "w",
                              newline="", encoding="utf-8") as f:
                        w = _csv.writer(f)
                        w.writerow(out_headers)
                        for row in r:
                            w.writerow([row.get(ekey, "")]
                                       + ([row.get(vcol, "")] if vcol else []))
            joined = multi_join(feature_ids, on=[ekey], data_dir=td)

        rows = joined["rows"]
        feat_fields = joined["value_fields"]
        label_lookup = _ll(rows, ekey)
        return rows, feat_fields, ekey, chosen_year, label_lookup

    @staticmethod
    def _typology_pick_k(rows, feature_specs, k, n):
        """Resolve k: explicit (>= 2) or the deterministic silhouette pick over 2..6 that
        catalog/screen.py::screen_typology uses (ties -> smallest k, fallback 3). Reuses
        screen's _silhouette / _standardized_points + cluster_entities so the choice is
        identical.

        Returns (resolved_k, k_method, silhouette) — mirroring screen_typology's reported
        fields. `silhouette` is the mean silhouette of the FINAL resolved partition in the
        same standardized space screen uses (None when undefined / degenerate). `k_method`
        is "explicit", "silhouette", or "fallback(3)"."""
        from catalog.screen import (
            TYPOLOGY_K_RANGE as _KR, _silhouette as _sil,
            _standardized_points as _sp,
        )

        def _final_silhouette(resolved_k):
            cl = cluster_entities(rows, feature_specs, resolved_k)
            if cl is None:
                return None
            return _sil(_sp(rows, cl), cl["labels"], resolved_k)

        if k is not None:
            if k < 2:
                raise ValueError("typology k must be >= 2.")
            return k, "explicit", _final_silhouette(k)
        best_k, best_sil = None, None
        for cand_k in _KR:
            if cand_k > n:
                break
            cl = cluster_entities(rows, feature_specs, cand_k)
            if cl is None:
                continue
            sil = _sil(_sp(rows, cl), cl["labels"], cand_k)
            if sil is None:
                continue
            if best_sil is None or sil > best_sil:  # strict > -> smallest k on a tie
                best_sil, best_k = sil, cand_k
        if best_k is None:
            # No k yielded a valid silhouette: same documented fallback screen uses.
            return 3, "fallback(3)", _final_silhouette(3)
        return best_k, "silhouette", best_sil

    def add_change_point(self, series_id, entity=None, value=None, caption=None,
                         visual_id=None, callout=None, annotations=None, ds_id=None,
                         x_title=None, y_title=None, tooltip=None):
        """Ship a STRUCTURE-FIRST "the trend breaks into N segments" finding.

        Slices ONE entity's time series out of a catalog panel, deterministically segments
        it (catalog.derive.segment_series_from_rows — fixed binary segmentation, zero
        randomness), and ships a DERIVED dataset whose ONLY numeric value column (besides
        `fitted`) is the raw series value, plus a string `segment` label and a numeric
        `fitted` (the segment's piecewise-OLS prediction). Because the segment labels and
        fitted values are computed from the EXACT shipped (year, value) floats, the integrity
        gate recomputes the SAME partition + fitted and certifies it by construction (the
        change-point analogue of add_typology's same_partition path — no stats badge).

        series_id : a catalog dataset id (an entity x year panel, or a single-entity series).
        entity    : REQUIRED on a multi-entity panel — matched against the entity-key column
                    (iso3/fips) OR the label column (country/state). Ignored when the dataset
                    holds a single entity.
        value     : the value column to segment, or None = the first non-key, non-label,
                    non-year column.

        The default visual is a LAYERED line/scatter on year (quantitative): a faint context
        line, observed points colored by `segment`, and the piecewise fitted trend (one line
        per segment). Raises ValueError on a panel with no entity, an unknown entity/value,
        or a series with no detectable change point (n_segments < 2 — not a change-point
        story). The parent series is auto-added FULL (the whole time range, never trimmed —
        a change point needs every year). Returns the visual id; the dataset id is stored on
        self._last_change_point.
        """
        headers, raw = _read_catalog_csv(series_id)
        if "year" not in headers:
            raise ValueError(
                f"{series_id!r} has no 'year' column; change-point needs a time series.")
        ekey = next((k for k in _KEY_COLS if k != "year" and k in headers), None)
        lcol = next((c for c in ("country", "state") if c in headers), None)

        # Resolve the entity. On a multi-entity panel an entity is required; a single-entity
        # series proceeds unfiltered. Match against the entity key OR the label column.
        resolved_entity = None
        chosen = raw
        if ekey is not None:
            distinct = {r.get(ekey) for r in raw if r.get(ekey)}
            if len(distinct) > 1:
                if entity is None:
                    raise ValueError(
                        f"{series_id!r} is a panel of {len(distinct)} entities; pass "
                        "entity= (an entity key like an iso3/fips, or a country/state label) "
                        "to pick the one series to segment.")
                chosen = [r for r in raw if r.get(ekey) == entity
                          or (lcol and r.get(lcol) == entity)]
                if not chosen:
                    raise ValueError(
                        f"entity {entity!r} not found in {series_id!r} (by {ekey!r} or "
                        f"{lcol!r}).")
                ent_keys = {r.get(ekey) for r in chosen}
                resolved_entity = (entity if entity in ent_keys
                                   else (chosen[0].get(lcol) or entity))
            else:
                resolved_entity = next(iter(distinct), None)
        elif entity is not None and lcol is not None:
            chosen = [r for r in raw if r.get(lcol) == entity]
            if not chosen:
                raise ValueError(f"entity {entity!r} not found in {series_id!r} (by {lcol!r}).")
            resolved_entity = entity

        # Resolve the value column.
        if value is not None:
            if value not in headers:
                raise ValueError(
                    f"value column {value!r} is not a column of {series_id!r} (have {headers}).")
            vcol = value
        else:
            candidates = [h for h in headers if h not in _KEY_COLS and h != lcol
                          and h != "year"]
            if not candidates:
                raise ValueError(f"{series_id!r} has no value column to segment.")
            vcol = candidates[0]

        # Keep only rows with a year AND a clean numeric value — a real panel series can
        # carry gap years (blank/non-numeric cells), and the segmentation needs a clean,
        # contiguous (year, value) series. Coerce once here so float() cannot crash below.
        def _num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
        chosen = [r for r in chosen
                  if r.get("year") not in (None, "") and _num(r.get(vcol)) is not None]
        label_label = resolved_entity if lcol else None
        # The label column the dataset will carry (country/state) when present.
        if lcol is not None and chosen:
            label_label = chosen[0].get(lcol) or resolved_entity

        # --- Build the SHIPPED rows FIRST as verbatim floats (the exact values the gate
        # reads back), THEN segment those exact floats so the recompute matches bit-for-bit.
        shipped = []          # full output rows (keys + label + value verbatim float)
        seg_rows = []         # the (year, value) view fed to segment_series_from_rows
        for r in chosen:
            nr = {}
            if ekey is not None:
                nr[ekey] = _key_cell(r.get(ekey))
            nr["year"] = _key_cell(r.get("year"))
            if lcol is not None:
                nr[lcol] = r.get(lcol)
            nr[vcol] = float(r[vcol])
            shipped.append(nr)
            seg_rows.append({"year": nr["year"], vcol: nr[vcol]})

        seg = segment_series_from_rows(seg_rows, "year", vcol)
        if seg is None or seg["n_segments"] < 2:
            raise ValueError(
                f"series for {resolved_entity!r} in {series_id!r} has no detectable change "
                "point; not a change-point story.")

        # Map labels/fitted back to each shipped row via `order` (input indices in time-
        # sorted order). Attach the segment label (string) and fitted (full precision).
        order = seg["order"]
        labels = seg["labels"]
        fitted = seg["fitted"]
        for j, src_i in enumerate(order):
            shipped[src_i]["segment"] = str(labels[j])
            shipped[src_i]["fitted"] = fitted[j]
        break_years = [str(seg_rows[order[b]]["year"]) for b in seg["breakpoints"]]
        n_segments = seg["n_segments"]

        # Auto-add the parent FULL (the whole time range — never trim; a change point needs
        # every year). derived_from = [series_id].
        self.add_catalog_dataset(series_id)

        ent_slug = "".join(ch.lower() if ch.isalnum() else "-"
                           for ch in str(resolved_entity or "series"))
        new_id = ds_id or f"{series_id}-segments-{ent_slug}"
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Columns: [entity key], year, [label->country/state], value, segment, fitted.
        # EXACTLY one numeric value column besides `fitted` (the integrity contract).
        columns = []
        if ekey is not None:
            columns.append({"name": ekey, "type": "string"})
        columns.append({"name": "year", "type": "string"})
        if lcol is not None:
            columns.append({"name": lcol, "type": "string"})
        columns.append({"name": vcol, "type": "number"})
        columns.append({"name": "segment", "type": "string"})
        columns.append({"name": "fitted", "type": "number"})

        note = (
            f"Deterministic change-point segmentation of catalog dataset {series_id!r}, "
            f"entity {resolved_entity!r}, value column {vcol!r}, by "
            f"catalog.derive.segment_series_from_rows (fixed binary segmentation, zero "
            f"randomness): the (year, {vcol}) series is sorted by year and partitioned into "
            f"{n_segments} piecewise-OLS segments. The 'segment' label is each point's "
            f"contiguous segment index and 'fitted' is its segment's OLS prediction; both "
            f"carry verbatim from the shipped values (the gate recomputes the SAME partition "
            f"+ fitted). Detected break years: {', '.join(break_years) or 'none'}."
        )
        meta = _load_meta(series_id)
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": shipped,
            "source_url": meta["source_url"],
            "publisher": meta["publisher"],
            "license": meta["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": [series_id],
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        cap_label = label_label or resolved_entity or series_id
        if caption is None:
            caption = (
                f"{cap_label}'s {vcol.replace('_', ' ')} breaks into {n_segments} trend "
                f"segments; the change points fall at {', '.join(break_years)}."
            )

        layer1 = {
            "mark": {"type": "line", "color": "#cccccc", "opacity": 0.5, "point": False},
            "encoding": {
                "x": {"field": "year", "type": "quantitative", "title": x_title or "year"},
                "y": {"field": vcol, "type": "quantitative",
                      "title": y_title or vcol.replace("_", " ")},
            },
        }
        layer2 = {
            "mark": {"type": "circle", "size": 55, "opacity": 0.85},
            "encoding": {
                "x": {"field": "year", "type": "quantitative"},
                "y": {"field": vcol, "type": "quantitative"},
                "color": {"field": "segment", "type": "nominal", "title": "segment"},
                "tooltip": tooltip if tooltip is not None else [
                    {"field": "year", "type": "ordinal"},
                    {"field": vcol, "type": "quantitative"},
                    {"field": "segment", "type": "nominal"},
                ],
            },
        }
        layer3 = {
            "mark": {"type": "line", "strokeWidth": 3},
            "encoding": {
                "x": {"field": "year", "type": "quantitative"},
                "y": {"field": "fitted", "type": "quantitative"},
                "color": {"field": "segment", "type": "nominal"},
            },
        }
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "layer": [layer1, layer2, layer3],
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations,
        )
        self._last_change_point = {"visual_id": vid, "source_dataset_id": new_id,
                                   "break_years": break_years, "n_segments": n_segments}
        return vid

    def add_bubble(self, dataset_id, x, y, size, color=None, caption=None,
                   stats_from=None, x_title=None, y_title=None, size_title=None,
                   color_title=None, tooltip=None, visual_id=None, callout=None,
                   annotations=None, robustness=None):
        """A 3-4 dimensional scatter: x, y, size (and optional continuous color).

        Maps a third (and optional fourth) measure onto a point's AREA and color so a
        single chart carries more than two dimensions. `size` and `color` MUST be
        continuous measures — the frontend's enhanceScatter gives the size channel a sqrt
        scale (so a wide range stays decodable) and continuous size/color are exempt from
        the 8-series legend cap, exactly like add_scatter's color. If `stats_from=(a,b)` is
        given, the bivariate `stats` badge is COMPUTED from the shipped rows (same anti-drift
        path as add_scatter); omit it for a purely descriptive multidimensional view.
        Returns the visual id.
        """
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        for ch, fld in (("x", x), ("y", y), ("size", size)):
            if fld not in declared:
                raise ValueError(
                    f"bubble {ch} field {fld!r} is not a column of {dataset_id!r} "
                    f"(have {sorted(declared)}).")
        if color is not None and color not in declared:
            raise ValueError(
                f"bubble color field {color!r} is not a column of {dataset_id!r}.")

        stats = None
        if stats_from is not None:
            col_a, col_b = stats_from
            nn, rr = self._recompute_stats(ds, col_a, col_b)
            stats = {
                "relationship": "correlation",
                "pearson_r": round(rr, 4),
                "n": nn,
                "source_dataset_id": dataset_id,
                "value_columns": [col_a, col_b],
            }
            if robustness is None:
                robustness = self._robustness.get(dataset_id)
            if robustness is not None:
                stats["robustness"] = robustness

        encoding = {
            "x": {"field": x, "type": "quantitative", "title": x_title or x},
            "y": {"field": y, "type": "quantitative", "title": y_title or y},
            "size": {"field": size, "type": "quantitative", "title": size_title or size},
        }
        if color is not None:
            encoding["color"] = {"field": color, "type": "quantitative",
                                 "title": color_title or color}
        if tooltip is not None:
            encoding["tooltip"] = tooltip
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.7},
            "encoding": encoding,
        }
        if caption is None:
            caption = f"{y} vs {x}, sized by {size}" + (f" and colored by {color}." if color else ".")
        return self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats,
        )

    def add_small_multiples(self, dataset_id, x, y, facet, caption=None,
                            mark="circle", stats_from=None, columns_per_row=None,
                            x_title=None, y_title=None, tooltip=None,
                            visual_id=None, callout=None, annotations=None,
                            robustness=None):
        """Faceted small-multiples: the x->y relationship repeated across `facet` groups.

        Emits a Vega-Lite `facet` (column) view — the frontend renders composite/faceted
        specs natively (it sizes each panel by band step and drops a redundant color
        legend, so no frontend change is needed). `facet` is a categorical/binned column
        (e.g. a region or a binned year). `mark` is 'circle'/'point' (scatter panels) or
        'line' (trend panels). If `stats_from=(a,b)` is given a bivariate badge is COMPUTED
        over the POOLED shipped rows (the cross-facet relationship). Returns the visual id.
        """
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        for ch, fld in (("x", x), ("y", y), ("facet", facet)):
            if fld not in declared:
                raise ValueError(
                    f"small-multiples {ch} field {fld!r} is not a column of "
                    f"{dataset_id!r} (have {sorted(declared)}).")
        if mark not in ("circle", "point", "line"):
            raise ValueError("small-multiples mark must be 'circle', 'point', or 'line'.")

        stats = None
        if stats_from is not None:
            col_a, col_b = stats_from
            nn, rr = self._recompute_stats(ds, col_a, col_b)
            stats = {
                "relationship": "correlation",
                "pearson_r": round(rr, 4),
                "n": nn,
                "source_dataset_id": dataset_id,
                "value_columns": [col_a, col_b],
            }
            if robustness is None:
                robustness = self._robustness.get(dataset_id)
            if robustness is not None:
                stats["robustness"] = robustness

        inner_enc = {
            "x": {"field": x, "type": "quantitative", "title": x_title or x},
            "y": {"field": y, "type": "quantitative", "title": y_title or y},
        }
        if tooltip is not None:
            inner_enc["tooltip"] = tooltip
        inner_mark = ({"type": "line", "interpolate": "monotone", "strokeWidth": 2}
                      if mark == "line"
                      else {"type": mark, "opacity": 0.7, "size": 45})
        facet_def = {"field": facet, "type": "nominal", "title": facet.replace("_", " ")}
        if columns_per_row is not None:
            facet_def["columns"] = int(columns_per_row)
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "facet": facet_def,
            "spec": {"mark": inner_mark, "encoding": inner_enc},
        }
        if columns_per_row is not None:
            # Vega-Lite v5 wants `columns` at the top level for a facet operator.
            spec["columns"] = int(columns_per_row)
            facet_def.pop("columns", None)
        if caption is None:
            caption = f"{y} vs {x}, faceted by {facet} — one small panel per group."
        return self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats,
        )

    # --- stats recompute (the anti-drift core) ---

    def _recompute_stats(self, ds, col_a, col_b):
        """(n, r) over the CLEAN numeric pairs of two columns in a shipped dataset.

        Mirrors integrity._verify_explicit exactly: only rows where BOTH columns coerce to
        a number count, and r is the same `_pearson`. Raises if the columns are absent,
        there are <3 clean pairs, or a column is constant — so a bad scatter fails HERE,
        loudly, instead of silently shipping an unverifiable stat.
        """
        declared = {c["name"] for c in ds["columns"]}
        for c in (col_a, col_b):
            if c not in declared:
                raise ValueError(
                    f"stats column {c!r} is not a column of dataset {ds['id']!r} "
                    f"(have {sorted(declared)})."
                )
        xs, ys = [], []
        for row in ds["rows"]:
            a = row.get(col_a)
            b = row.get(col_b)
            if isinstance(a, bool) or isinstance(b, bool):
                continue
            if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                continue
            xs.append(float(a))
            ys.append(float(b))
        if len(xs) < 3:
            raise ValueError(
                f"dataset {ds['id']!r} yields only {len(xs)} clean numeric pair(s) over "
                f"({col_a}, {col_b}); need >= 3 to correlate."
            )
        r = _pearson(xs, ys)
        if r is None:
            raise ValueError(
                f"cannot correlate ({col_a}, {col_b}) in {ds['id']!r}: a column is constant."
            )
        return len(xs), r

    # --- internals ---

    def _dataset(self, ds_id):
        for ds in self._datasets:
            if ds["id"] == ds_id:
                return ds
        raise KeyError(f"no dataset {ds_id!r} in this bundle; add it before referencing it.")

    def _require_dataset(self, ds_id):
        if ds_id not in self._dataset_ids:
            raise KeyError(f"no dataset {ds_id!r} in this bundle; add it before referencing it.")

    # --- output ---

    def build(self):
        """Return the bundle as a dict. Cheap; safe to call repeatedly."""
        if not self._datasets:
            raise ValueError("a bundle needs at least one dataset.")
        if not self._visuals:
            raise ValueError("a bundle needs at least one visual.")
        bundle = {
            "slug": self.slug,
            "title": self.title,
            "dek": self.dek,
            "topic_tags": list(self.topic_tags),
            "status": self.status,
            "published_at": self.published_at,
            "datasets": self._datasets,
            "visuals": self._visuals,
            "articles": self._articles,
        }
        if self.finding:
            bundle["finding"] = self.finding
        if self.expectation:
            bundle["expectation"] = self.expectation

        # Pre-flight size guard: fail HERE (with a message naming the largest datasets)
        # rather than at submit with a mystery HTTP 413. One O(bundle) compact-serialize;
        # negligible on a normal single-year bundle. The soft limit sits just under the
        # server's 2 MiB cap so submit.py's slightly larger framing still fits.
        size = len(_compact_bytes(bundle))
        if size > _SOFT_BUNDLE_BYTES:
            raise ValueError(_oversize_message(size, self._datasets))

        return bundle

    def to_json(self, indent=2):
        return json.dumps(self.build(), indent=indent, ensure_ascii=False)

    def write(self, path):
        """Write the bundle JSON to `path` and return the path."""
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.to_json())
        return path


# ---------------------------------------------------------------------------
# CLI — demo / smoke: build a real cross-section bundle and print or write it.
# ---------------------------------------------------------------------------

def _demo_bundle():
    b = BundleBuilder(
        slug="wealth-and-longevity-2018",
        title="The price of years",
        dek="In 2018, richer countries lived longer — but the curve flattens fast.",
        topic_tags=["health", "economy"],
    )
    b.set_finding("Across 198 countries in 2018, national income tracks how long people live.")
    b.set_expectation("Richer countries should live longer, with sharply diminishing returns.")
    ds = b.add_derived_join("life-expectancy", "gdp-per-capita", year=2018)
    b.add_scatter(
        ds, x="gdp_per_capita", y="life_expectancy",
        x_title="GDP per capita (int-$)", y_title="Life expectancy (years)",
        caption=("Across 198 countries in 2018, higher GDP per capita lines up with longer "
                 "lives (Pearson r computed from the shipped rows)."),
        stats_from=("gdp_per_capita", "life_expectancy"),
        tooltip=[{"field": "country", "type": "nominal"}],
    )
    return b


def main():
    args = sys.argv[1:]
    out = None
    if args and args[0] not in ("-h", "--help"):
        out = args[0]
    b = _demo_bundle()
    if out:
        b.write(out)
        print(f"wrote {out}")
    else:
        print(b.to_json())


if __name__ == "__main__":
    main()
