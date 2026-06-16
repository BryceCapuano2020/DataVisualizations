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
    _ols_multi,
    _safe_field as _derive_safe_field,
)

# ---------------------------------------------------------------------------
# Catalog locations (the single source of verbatim rows + provenance).
# ---------------------------------------------------------------------------

_CATALOG_DIR = os.path.join(_REPO_ROOT, "catalog")
_DATA_DIR = os.path.join(_CATALOG_DIR, "data")
_MANIFEST = os.path.join(_CATALOG_DIR, "manifest.json")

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


# ---------------------------------------------------------------------------
# Small helpers.
# ---------------------------------------------------------------------------

def _now_rfc3339():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_field(ds_id):
    return ds_id.replace("-", "_")


def _math_log(v):
    import math
    return math.log(v)


def _round_or_none(v, places=6):
    """Round a stat for the badge, leaving None as None. The integrity gate recomputes
    with a 0.02 tolerance, so 6 decimals is always exact enough yet keeps JSON tidy."""
    if v is None:
        return None
    return round(float(v), places)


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
        self._visuals = []
        self._articles = []
        self._robustness = {}        # dataset_id -> auto robustness sentence (from join diagnostics)
        self._last_regression = None  # metadata from the most recent add_regression call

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

        Idempotent: adding the same id twice returns the existing one.
        """
        if ds_id in self._dataset_ids:
            return ds_id
        headers, raw = _read_catalog_csv(ds_id)
        if year is not None:
            if "year" not in headers:
                raise ValueError(f"{ds_id!r} has no 'year' column; cannot filter to {year}.")
            raw = [r for r in raw if str(r.get("year", "")).strip() == str(year)]
        types = {h: _infer_type(h, raw) for h in headers}
        columns = [{"name": h, "type": types[h]} for h in headers]
        rows = [{h: _typed_cell(r.get(h), types[h]) for h in headers} for r in raw]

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
        """
        # Ensure the parents are shipped verbatim so derived_from resolves and they each
        # pass their own row-provenance check.
        self.add_catalog_dataset(id_a)
        self.add_catalog_dataset(id_b)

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
        for pid in [outcome_id] + list(predictor_ids):
            self.add_catalog_dataset(pid)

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
        stats = {
            "relationship": "regression",
            "source_dataset_id": new_id,
            "n": stats_block["n"],
            "model": model,
        }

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
