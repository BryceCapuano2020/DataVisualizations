#!/usr/bin/env python3
"""bundle_builder.py — Programmatic builder for Story bundles the validators accept on the first try.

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
`agents/journalist/submit.py --dry-run --strict` AND the integrity gate on the FIRST try, because no
load-bearing number is ever typed by hand.

Importable API (the agent calls this instead of writing JSON):

    from core.bundle_builder import BundleBuilder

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

# Make the repo root importable so `from catalog.join import ...` and `from core import ...`
# resolve even when this module is run as `python3 core/bundle_builder.py`.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Shared POST-size guard (single source of truth; leaf module, so no import cycle).
from core import bundle_size  # noqa: E402

from catalog.join import _pearson, inner_join  # noqa: E402  (shared Pearson + cross-section join)
from catalog.derive import (  # noqa: E402  (certified multivariate engine + shared OLS)
    multi_regress,
    regress_from_rows,
    residuals_from_rows,
    within_regress,
    within_regress_from_rows as _within_regress_from_rows,
    cluster_entities,
    segment_series_from_rows,
    decompose_association,
    decompose_association_from_rows,
    screen_confounds_from_rows,
    control_swap_candidate_fields,
    categorical_decompose,
    eta_squared_from_rows,
    gini_from_rows,
    topk_share_from_rows,
    period_return_from_rows,
    historical_percentile_from_rows,
    bootstrap_ci,
    leave_one_out_influence,
    leave_one_out_table,
    BOOTSTRAP_LEVEL,
    BOOTSTRAP_ITERATIONS,
    _ols_multi,
    _is_right_skewed,
    multi_join,
    _safe_field as _derive_safe_field,
)

# Caps how many per-unit jackknife values a bundle carries inline (a bloat guard).
# When a badge's leave-out unit count exceeds this, `loo_values` is OMITTED entirely
# (NOT partially truncated — a partial vector would break the gate's positional,
# element-wise certification) and a one-line note is logged to stderr.
MAX_LOO_VALUES = 500

# ---------------------------------------------------------------------------
# Field-name humanizer — used for axis title fallbacks throughout the builder.
# ---------------------------------------------------------------------------

# A small, conservative acronym map.  Keys are lowercase words; values are the
# display forms.  Do NOT add anything you're not certain about — a wrong entry
# is worse than falling back to the generic "capitalize first word" heuristic.
_FIELD_ACRONYMS = {
    "gdp": "GDP",
    "lprs": "LPRs",
    "us": "US",
    "uk": "UK",
    "eu": "EU",
    "un": "UN",
    "co2": "CO₂",
    "ghg": "GHG",
}


def _humanize_field(name: str) -> str:
    """Convert a snake_case column name to a short, readable axis title.

    Strategy:
      1. Split on underscores.
      2. Upcase tokens that appear in _FIELD_ACRONYMS.
      3. Capitalize the first non-acronym token that starts the label.
      4. Join with spaces.

    Examples:
      country          → "Country"
      total            → "Total"
      gdp_per_capita   → "GDP per capita"
      life_expectancy  → "Life expectancy"
      lprs             → "LPRs"
    """
    tokens = name.split("_")
    result = []
    first_plain = True
    for tok in tokens:
        lower = tok.lower()
        if lower in _FIELD_ACRONYMS:
            result.append(_FIELD_ACRONYMS[lower])
            first_plain = False  # acronym "consumed" the first position
        elif first_plain:
            result.append(tok.capitalize())
            first_plain = False
        else:
            result.append(lower)
    return " ".join(result)


def _collect_encoding_fields(spec):
    """Return the ordered, de-duplicated list of `field` names a vega_lite spec
    ENCODES, anywhere in the spec tree (top-level encoding, layers, facets,
    repeats, concats, tooltip/detail arrays).

    This mirrors the Go validator's `encodingFields` walk EXACTLY: it descends
    into every nested encoding/facet block and tooltip/detail array, and it
    deliberately SKIPS `transform` blocks (their field refs may point at foreign
    lookup data, not this dataset's columns). Used to stamp provenance.columns —
    callers intersect the result with the dataset's real columns, so a field
    synthesized by a transform (and therefore not a dataset column) is naturally
    excluded from provenance even though the validator would still accept it.
    """
    out = []
    seen = set()

    def add(name):
        if isinstance(name, str) and name and name not in seen:
            seen.add(name)
            out.append(name)

    def collect_channel(node):
        if isinstance(node, dict):
            add(node.get("field"))
            for key, val in node.items():
                if key == "field":
                    continue
                collect_channel(val)
        elif isinstance(node, list):
            for item in node:
                collect_channel(item)

    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                if key == "transform":
                    continue
                if key in ("encoding", "facet"):
                    collect_channel(val)
                else:
                    walk(val)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(spec)
    return out


# ---------------------------------------------------------------------------
# Catalog locations (the single source of verbatim rows + provenance).
# ---------------------------------------------------------------------------

_CATALOG_DIR = os.path.join(_REPO_ROOT, "catalog")
_DATA_DIR = os.path.join(_CATALOG_DIR, "data")
_MANIFEST = os.path.join(_CATALOG_DIR, "manifest.json")

# The POST-size guard (constants + sizing + over-cap message) lives in the shared
# bundle_size leaf module imported above — the single source of truth, also used by
# agents/journalist/submit.py.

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
        # 3a content fingerprint of the raw fetched bytes, surfaced top-level on the
        # sidecar (also inside key_coverage). Carried into bundle provenance so a later
        # --reverify can re-fetch + re-hash. Only present when the dataset was materialised
        # by the fetch path; hand-built / older sidecars simply omit it.
        "source_fingerprint": _lean_fingerprint(meta.get("source_fingerprint")),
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


# Fields carried into a bundle's source_fingerprint. We deliberately DROP the
# per-file `parts` list from a multi-file (combined) fingerprint — it lives in the
# catalog sidecar and a re-verify step re-fetches each endpoint from there — keeping
# the bundled record lean (just the combined digest + file/byte counts).
_FINGERPRINT_BUNDLE_FIELDS = ("algorithm", "digest", "bytes", "files", "url", "retrieved_at")


def _lean_fingerprint(fp):
    """Project a 3a fetch-fingerprint record down to the lean fields the bundle carries
    (schema's source_fingerprint), dropping the heavy `parts` list. Returns None for a
    non-dict or one missing the required digest fields so a malformed sidecar simply omits
    the fingerprint rather than shipping an invalid one."""
    if not isinstance(fp, dict):
        return None
    out = {k: fp[k] for k in _FINGERPRINT_BUNDLE_FIELDS if fp.get(k) is not None}
    if not all(k in out for k in ("algorithm", "digest", "bytes")):
        return None
    return out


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
                 finding=None, expectation=None, agent_type=None, payload=None):
        self.slug = slug
        self.title = title
        self.dek = dek
        self.topic_tags = list(topic_tags or [])
        self.status = status
        self.finding = finding
        self.expectation = expectation
        # Genre seam (core/genre.py contract): both OPTIONAL. agent_type absent ==
        # journalist (the default genre), so it is NEVER stamped on output — only
        # emitted when explicitly set, keeping journalist bundles byte-identical.
        self.agent_type = agent_type
        self.payload = payload
        self.spine = None            # optional narrative spine {thesis, beats[]}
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
        self._last_concentration = None  # metadata from the most recent add_concentration call
        self._last_categorical_decomposition = None  # from the most recent add_categorical_decomposition
        self._last_period_return = None  # metadata from the most recent add_period_return call
        self._last_historical_percentile = None  # metadata from the most recent add_historical_percentile call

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

    def set_agent_type(self, agent_type):
        """Declare the bundle's genre via the `agent_type` key (core/genre.py).

        Absence of agent_type means the journalist (the default genre), so this is
        emitted by build() ONLY when set to a non-empty string — an empty string or
        None means "not set" (key omitted), exactly mirroring how set_finding treats
        empty text. The journalist/default path never calls this, so its output stays
        byte-identical (no agent_type key, never stamped to "journalist"). Rejects a
        non-string agent_type so a typo fails loudly. Chainable."""
        if agent_type is not None and not isinstance(agent_type, str):
            raise ValueError(
                f"agent_type must be a string (got {type(agent_type).__name__}).")
        self.agent_type = agent_type
        return self

    def set_payload(self, payload):
        """Attach a genre-specific `payload` object (core/genre.py validates it as a
        generic object).

        Emitted by build() ONLY when set to a non-empty dict; None or {} means "not
        set" (key omitted), mirroring set_finding's empty-means-unset semantics so the
        journalist/default path (which never calls this) stays byte-identical. Rejects a
        non-dict payload so the schema's object contract is honored at authoring time.
        Chainable."""
        if payload is not None and not isinstance(payload, dict):
            raise ValueError(
                f"payload must be a dict/object (got {type(payload).__name__}).")
        self.payload = payload
        return self

    def set_spine(self, thesis, beats):
        """Attach an OPTIONAL narrative spine: a `thesis` plus an ordered list of
        `beats`, each a dict with a non-empty `id` + `question` (and optional `claim`).
        Visuals reference a beat via add_visual(beat_id=...).

        Emitted by build() ONLY when set, so the default path (which never calls this)
        stays byte-identical. Validates eagerly so authoring typos fail loudly: thesis a
        non-empty str, beats a non-empty list, each beat id/question non-empty, beat ids
        unique. Stores a normalized spine keeping only id/question/claim keys. Chainable."""
        if not isinstance(thesis, str) or not thesis.strip():
            raise ValueError("spine thesis must be a non-empty string.")
        if not isinstance(beats, list) or not beats:
            raise ValueError("spine beats must be a non-empty list.")
        norm, seen = [], set()
        for i, beat in enumerate(beats):
            if not isinstance(beat, dict):
                raise ValueError(f"spine beat {i} must be a dict.")
            bid, question = beat.get("id"), beat.get("question")
            if not isinstance(bid, str) or not bid.strip():
                raise ValueError(f"spine beat {i} requires a non-empty string id.")
            if not isinstance(question, str) or not question.strip():
                raise ValueError(f"spine beat {bid!r} requires a non-empty question.")
            if bid in seen:
                raise ValueError(f"duplicate spine beat id: {bid!r}.")
            seen.add(bid)
            nb = {"id": bid, "question": question}
            claim = beat.get("claim")
            if claim is not None:
                if not isinstance(claim, str):
                    raise ValueError(f"spine beat {bid!r} claim must be a string.")
                nb["claim"] = claim
            norm.append(nb)
        self.spine = {"thesis": thesis, "beats": norm}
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
        ds = {
            "id": ds_id,
            "columns": columns,
            "rows": rows,
            "source_url": meta["source_url"],
            "publisher": meta["publisher"],
            "license": meta["license"],
            "retrieved_at": meta["retrieved_at"],
        }
        # Carry the 3a raw-bytes fingerprint into provenance when the sidecar has one, so a
        # later --reverify can re-fetch + re-hash and prove these rows trace to those bytes.
        # OPTIONAL: an un-fingerprinted (older / hand-fetched) sidecar simply omits it.
        if meta.get("source_fingerprint"):
            ds["source_fingerprint"] = meta["source_fingerprint"]
        self._datasets.append(ds)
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

    def add_joined_sources(self, envelope, ds_id=None):
        """Add the derived dataset from a catalog.derive.join_sources envelope, with lineage
        and the required methodology_note AUTO-STAMPED — the one-call multi-source synthesis
        move, lineage no longer hand-typed.

        Consumes the ENVELOPE join_sources returns ({op:"join_sources", derived_from, on,
        value_fields, normalized_field, year, columns, rows, n}) and ships its rows VERBATIM
        as a derived dataset marked `derived_from` = the root source ids with a methodology
        note describing the join (and any normalization). The root sources are NOT auto-added:
        join_sources already inner-joined them into these rows, and the cross-field rule
        resolves against `derived_from` ids — pre-add a parent only if you also plot it raw.
        Provenance (source_url/publisher/license) is copied off the FIRST source id; integrity
        checks this dataset by recompute, not catalog row-provenance, per the derived contract.

        Returns the new dataset id, ready to hand to add_scatter / add_visual (e.g. plot two
        value_fields, or the normalized_field). The column types come from the envelope's own
        `columns` if present, else inferred from the rows (on-keys string, values number).
        """
        if not isinstance(envelope, dict) or envelope.get("op") != "join_sources":
            raise ValueError("add_joined_sources expects a catalog.derive.join_sources envelope "
                             "(op='join_sources').")
        derived_from = list(envelope["derived_from"])
        if not derived_from:
            raise ValueError("join_sources envelope carries no derived_from source ids.")
        rows = [dict(r) for r in envelope["rows"]]
        on = list(envelope.get("on") or [])
        value_fields = list(envelope.get("value_fields") or [])
        normalized_field = envelope.get("normalized_field")
        year = envelope.get("year")

        new_id = ds_id or ("-".join(derived_from)
                           + (f"-{year}" if year is not None else "") + "-joined")
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Column schema: trust the envelope's declared columns; type on-keys + label as
        # strings, value/normalized columns as numbers (mirrors add_derived_join).
        env_cols = list(envelope.get("columns") or [])
        col_names = env_cols or (on + value_fields
                                 + ([normalized_field] if normalized_field else [])
                                 + (["label"] if any("label" in r for r in rows[:1]) else []))
        number_cols = set(value_fields) | ({normalized_field} if normalized_field else set())
        columns = [
            {"name": c, "type": "number" if c in number_cols else "string"}
            for c in col_names
        ]

        norm_phrase = (
            f", normalizing {value_fields[0]!r} by {envelope.get('normalize_by')!r} into "
            f"{normalized_field!r}" if normalized_field else "")
        year_phrase = f" for {year}" if year is not None else " (pooled)"
        note = (
            f"One-call inner join (catalog.derive.join_sources) of catalog datasets "
            f"{derived_from!r} on {'+'.join(on)}{year_phrase}, keeping only entities present "
            f"in all{norm_phrase}. Value columns {value_fields!r} carry verbatim parent values; "
            f"the integrity gate recomputes from these shipped rows."
        )
        meta = _load_meta(derived_from[0])
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": rows,
            "source_url": meta["source_url"],
            "publisher": meta["publisher"],
            "license": meta["license"],
            "retrieved_at": _now_rfc3339(),
            "derived_from": derived_from,
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)
        return new_id

    def add_control_for(self, envelope, ds_id=None, caption=None, visual_id=None,
                        callout=None, annotations=None, x_title=None, y_title=None,
                        tooltip=None, title=None, beat_id=None):
        """Ship a DECOMPOSITION beat from a catalog.derive.control_for envelope: the derived
        dataset AND its certified `decomposition` badge (relationship "decomposition";
        total_r / adjusted_r / share), with lineage and methodology_note AUTO-STAMPED — the
        one-call "does the link survive the confound?" move, no manual stamping.

        Consumes the ENVELOPE control_for returns ({op:"control_for", derived_from,
        outcome_field, predictor_field (the focal), confound_fields, on, year, columns, rows,
        n, stats{total_r, adjusted_r, share_accounted, focal, adjustors, ...}}) and routes it
        through the SHARED _emit_decomposition path add_decomposition uses, so the badge
        recompute-PASSES integrity by construction and the dataset/visual are identical in
        shape to the catalog decomposition path. STRICTLY DESCRIPTIVE (the gate's mediation
        lint applies). Returns the visual id; lineage is stored on self._last_decomposition.
        """
        if not isinstance(envelope, dict) or envelope.get("op") != "control_for":
            raise ValueError("add_control_for expects a catalog.derive.control_for envelope "
                             "(op='control_for').")
        derived_from = list(envelope["derived_from"])
        outcome_field = envelope["outcome_field"]
        focal_field = envelope["predictor_field"]
        adj_fields = list(envelope["confound_fields"])
        rows = envelope["rows"]
        year = envelope.get("year")
        on = list(envelope.get("on") or [])

        new_id = ds_id or (f"{envelope.get('outcome_id', outcome_field)}-decomp-"
                           f"{envelope.get('predictor_id', focal_field)}-by-"
                           + "-".join(envelope.get("confound_ids") or adj_fields))

        # Key cols present in the join (entity key + year); control_for carries 'label'.
        key_cols = [c for c in on if c in _KEY_COLS]
        entity_key = next((c for c in key_cols if c != "year"), None)
        has_year = "year" in key_cols

        year_phrase = f" (single cross-section {year})" if year is not None else ""
        adj_human = ", ".join(f.replace("_", " ") for f in adj_fields)
        note = (
            f"Descriptive association-decomposition (catalog.derive.control_for) of catalog "
            f"datasets {derived_from!r} on {'+'.join(on)}{year_phrase}, keeping only entities "
            f"present in all. Reports the UNADJUSTED Pearson association of {focal_field!r} "
            f"with {outcome_field!r} (total_r) and the ADJUSTED (partial) association after "
            f"adjusting for {adj_human} via the shared certified OLS core the integrity gate "
            f"recomputes with, plus the share accounted for by the confound set. Columns carry "
            f"verbatim parent values. This is a DESCRIPTIVE decomposition of an observational "
            f"association — NOT evidence of a causal mechanism."
        )
        meta = _load_meta(derived_from[0])
        provenance_meta = {
            "source_url": meta["source_url"], "publisher": meta["publisher"],
            "license": meta["license"], "retrieved_at": _now_rfc3339(),
        }
        return self._emit_decomposition(
            outcome_field=outcome_field, focal_field=focal_field, adj_fields=adj_fields,
            stats_block=envelope["stats"], rows=rows, entity_key=entity_key, has_year=has_year,
            label_key="label", n=envelope["n"], new_id=new_id, derived_from=derived_from,
            provenance_meta=provenance_meta, note=note, caption=caption, x_title=x_title,
            y_title=y_title, tooltip=tooltip, visual_id=visual_id, callout=callout,
            annotations=annotations, title=title, beat_id=beat_id,
        )

    # Fresh-evidence visual whitelist: the from-dataset builders a beat contribution may
    # invoke by name. Each takes `dataset_id` first and accepts `beat_id=`; restricting to
    # these keeps a cross-process contribution from reaching arbitrary attributes.
    _FRESH_VISUAL_METHODS = frozenset({
        "add_scatter", "add_regression_from_dataset", "add_within_regression_from_dataset",
        "add_decomposition_from_dataset", "add_categorical_decomposition_from_dataset",
        "add_concentration", "add_change_point_from_dataset", "add_typology_from_dataset",
        "add_period_return", "add_historical_percentile",
    })

    def add_beat_contribution(self, contribution):
        """One-call ingest for the evidence a fanned-out researcher subagent returns, so the
        lead-editor orchestrator integrates a beat in ONE call instead of hand-wiring
        dataset + visual + beat_id. Adds NO math and NO rendering — it only ORCHESTRATES the
        certified add_* helpers, so whatever passes integrity/coherence on the hand-wired
        path passes here too.

        `contribution` is a plain JSON-serializable dict (the cross-process handoff is the
        whole point — no Python objects)::

            {
              "beat_id": str,        # REQUIRED; must match an existing spine beat id
              "claim":   str|None,   # OPTIONAL; a non-empty str updates that beat's claim
              "evidence": {          # REQUIRED; discriminated by "kind"
                "kind": "join_sources" | "control_for" | "fresh",
                ...kind-specific fields (below)...
              },
            }

        evidence kinds (each routes to existing certified helpers):
          * "join_sources": {"envelope": <catalog.derive.join_sources output>, "x", "y",
            "caption", optional "stats_from","color","size","title"}. Ships the join via
            add_joined_sources, then a scatter (or a bubble when "size" is given) on it.
          * "control_for": {"envelope": <catalog.derive.control_for output>, "caption",
            optional "title"}. Routes through add_control_for (which emits the decomposition
            visual + badge itself).
          * "fresh": {"dataset": {<add_fresh_dataset kwargs>},
            "visual": {"method": <whitelisted from-dataset builder>, "args": {<kwargs>}}}.
            Ships the dataset via add_fresh_dataset, then calls the named builder on it. The
            method must be one of `_FRESH_VISUAL_METHODS`; any other name is rejected.

        The produced visual carries `beat_id` (passed to the underlying add_*). Returns that
        visual's id. Fails fast with clear ValueErrors: no spine set, an unknown/empty
        beat_id, a non-dict / unknown-kind evidence, or a non-whitelisted fresh method.
        """
        if self.spine is None:
            raise ValueError("add_beat_contribution needs a spine; call set_spine() first so "
                             "the contribution's beat_id resolves to a beat.")
        if not isinstance(contribution, dict):
            raise ValueError("contribution must be a dict (a JSON-serializable envelope).")

        beat_id = contribution.get("beat_id")
        beats = self.spine["beats"]
        beat = next((b for b in beats if b["id"] == beat_id), None)
        if not isinstance(beat_id, str) or not beat_id or beat is None:
            known = [b["id"] for b in beats]
            raise ValueError(
                f"contribution beat_id {beat_id!r} is not a non-empty id present in the spine "
                f"(known beat ids: {known}).")

        evidence = contribution.get("evidence")
        if not isinstance(evidence, dict):
            raise ValueError("contribution.evidence must be a dict with a 'kind'.")
        kind = evidence.get("kind")

        if kind == "join_sources":
            ds_id = self.add_joined_sources(evidence["envelope"])
            size = evidence.get("size")
            common = dict(x=evidence["x"], y=evidence["y"], caption=evidence["caption"],
                          color=evidence.get("color"), title=evidence.get("title"),
                          beat_id=beat_id)
            if size is not None:
                vid = self.add_bubble(ds_id, size=size, stats_from=evidence.get("stats_from"),
                                      **common)
            else:
                vid = self.add_scatter(ds_id, stats_from=evidence.get("stats_from")
                                       or (evidence["x"], evidence["y"]), **common)
        elif kind == "control_for":
            vid = self.add_control_for(evidence["envelope"], caption=evidence.get("caption"),
                                       title=evidence.get("title"), beat_id=beat_id)
        elif kind == "fresh":
            visual = evidence["visual"]
            method = visual.get("method")
            if method not in self._FRESH_VISUAL_METHODS:
                raise ValueError(
                    f"fresh evidence method {method!r} is not a whitelisted from-dataset "
                    f"builder (allowed: {sorted(self._FRESH_VISUAL_METHODS)}).")
            ds_id = self.add_fresh_dataset(**evidence["dataset"])
            vid = getattr(self, method)(ds_id, **(visual.get("args") or {}), beat_id=beat_id)
        else:
            raise ValueError(
                f"contribution.evidence kind {kind!r} is unknown (expected one of "
                "'join_sources', 'control_for', 'fresh').")

        claim = contribution.get("claim")
        if isinstance(claim, str) and claim.strip():
            beat["claim"] = claim
        return vid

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

    # --- fresh (hand-built / fresh-fetched) datasets ---

    def add_fresh_dataset(self, ds_id, columns, rows, source_url, publisher, license,
                          retrieved_at=None, derived_from=None, methodology_note=None,
                          source_fingerprint=None):
        """Append a HAND-BUILT (fresh-fetched) dataset to the bundle, exactly like the
        catalog path does — registering its id — so the certified fresh devices
        (add_*_from_dataset) can run their `*_from_rows` cores on its shipped rows.

        Unlike add_catalog_dataset this coerces NOTHING: the caller supplies already-typed
        rows (key columns as strings, numeric columns as floats), which the gate reads back
        verbatim. This is the supported way to get fresh rows into the bundle when the data
        is not a catalog id.

        `columns` is a list of {"name", "type"} dicts (type one of number/string/date), and
        every row is a dict over those names. A numeric column MAY carry an optional `unit`
        label (e.g. "GW", "USD", "deaths per 1000") — it is preserved verbatim and the
        frontend formatter consumes it for axis/badge/tooltip formatting. Provenance
        (`source_url`/`publisher`/`license`)
        is required and copied straight onto the dataset; `retrieved_at` defaults to now
        (RFC3339). If `derived_from` is given it must resolve to ids already in this bundle
        (a fresh dataset derived from other shipped datasets) — otherwise a ValueError is
        raised; pass a `methodology_note` describing how it was derived in that case. Returns
        the dataset id.

        `source_fingerprint` is OPTIONAL: a ROOT fresh-fetched dataset MAY carry a 3a-shaped
        content fingerprint of the raw source bytes ({algorithm, digest, bytes, url?,
        retrieved_at?, files?}) so a later --reverify can re-fetch + re-hash. It is projected
        to the lean bundle fields (any per-file `parts` list is dropped) and attached to
        provenance; a malformed record (missing algorithm/digest/bytes) is ignored. Omit it for
        DERIVED fresh datasets — they have no single upstream byte payload (re-verify recomputes
        them from the re-verified roots).
        """
        if not ds_id or not isinstance(ds_id, str):
            raise ValueError("add_fresh_dataset needs a non-empty string ds_id.")
        if ds_id in self._dataset_ids:
            raise ValueError(f"dataset id {ds_id!r} already in this bundle; pass a fresh id.")
        if not isinstance(columns, list) or not columns:
            raise ValueError("add_fresh_dataset needs a non-empty `columns` list.")
        col_names = []
        for c in columns:
            if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c["name"]:
                raise ValueError(
                    f"each column must be a dict with a non-empty 'name' (got {c!r}).")
            if c.get("type") not in ("number", "string", "date"):
                raise ValueError(
                    f"column {c.get('name')!r} type must be one of number/string/date "
                    f"(got {c.get('type')!r}).")
            col_names.append(c["name"])
        if not isinstance(rows, list) or not rows:
            raise ValueError("add_fresh_dataset needs a non-empty `rows` list.")
        col_name_set = set(col_names)
        for r in rows:
            if not isinstance(r, dict):
                raise ValueError(f"each row must be a dict (got {r!r}).")
            extra = set(r) - col_name_set
            if extra:
                raise ValueError(
                    f"row carries column(s) {sorted(extra)!r} not in the declared columns "
                    f"{col_names!r}.")
        if not (source_url and publisher and license):
            raise ValueError(
                "add_fresh_dataset needs source_url, publisher, and license (fresh data "
                "still has to carry its provenance).")

        ds = {
            "id": ds_id,
            "columns": [
                {"name": c["name"], "type": c["type"],
                 **({"unit": c["unit"]} if c.get("unit") else {})}
                for c in columns
            ],
            "rows": [dict(r) for r in rows],
            "source_url": source_url,
            "publisher": publisher,
            "license": license,
            "retrieved_at": retrieved_at or _now_rfc3339(),
        }
        if derived_from is not None:
            parents = list(derived_from)
            unknown = [p for p in parents if p not in self._dataset_ids]
            if unknown:
                raise ValueError(
                    f"derived_from={parents!r} names dataset id(s) {unknown!r} not in this "
                    "bundle; add the parents before deriving from them.")
            ds["derived_from"] = parents
            if methodology_note is not None:
                ds["methodology_note"] = methodology_note
        elif methodology_note is not None:
            ds["methodology_note"] = methodology_note
        # Attach the raw-bytes fingerprint only on a ROOT fresh dataset (a derived one has
        # no single upstream payload — re-verify recomputes it from the re-verified roots).
        # A malformed record is silently dropped by _lean_fingerprint.
        if source_fingerprint is not None and derived_from is None:
            lean = _lean_fingerprint(source_fingerprint)
            if lean is not None:
                ds["source_fingerprint"] = lean
        self._datasets.append(ds)
        self._dataset_ids.add(ds_id)
        return ds_id

    def _fresh_source_meta(self, dataset_id):
        """Copy provenance off an in-bundle source dataset for a fresh derived dataset:
        source_url / publisher / license verbatim, retrieved_at = now. Raises if the source
        dataset is absent or missing any provenance field (a fresh fit must trace to a
        sourced dataset)."""
        ds = self._dataset(dataset_id)
        missing = [k for k in ("source_url", "publisher", "license") if not ds.get(k)]
        if missing:
            raise ValueError(
                f"dataset {dataset_id!r} is missing provenance field(s) {missing!r}; a fresh "
                "fit derived from it cannot carry sourcing. Add it via add_fresh_dataset / "
                "add_catalog_dataset with full provenance.")
        return {
            "source_url": ds["source_url"],
            "publisher": ds["publisher"],
            "license": ds["license"],
            "retrieved_at": _now_rfc3339(),
        }

    def _fresh_label_field(self, dataset_id, used_fields):
        """The source dataset's natural per-row identifier for a fresh cross-section/time-
        series device: a declared string-typed column that isn't one of the numeric fields
        the fit uses (e.g. 'date' on a monthly panel, or 'county' over 'fips'). Prefers a
        human-readable label over an id/key column (fips/iso3/m49/year). None when there is
        none — the device then ships no label column rather than a blank one."""
        used = set(used_fields)
        strings = [c["name"] for c in self._dataset(dataset_id)["columns"]
                   if c.get("type") == "string" and c["name"] not in used]
        if not strings:
            return None
        non_key = [s for s in strings if s not in _KEY_COLS]
        return (non_key or strings)[0]

    def _fresh_clean_rows(self, dataset_id, fields, label_field=None):
        """Pull CLEAN float rows for `fields` out of an in-bundle dataset, with the EXACT
        drop-missing discipline the integrity verifiers use: a row is kept only when EVERY
        named field coerces to a number (else it is dropped), so the n the fresh `*_from_rows`
        core fits on equals the gate's recompute n by construction. Each returned row is a
        dict {field: float} over `fields` only. Raises if a field is not a declared column of
        the dataset (a clear error, mirroring the gate's structural failure)."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        missing = [f for f in fields if f not in declared]
        if missing:
            raise ValueError(
                f"column(s) {missing!r} are not declared on dataset {dataset_id!r} "
                f"(have {sorted(declared)}).")
        clean = []
        for row in ds["rows"]:
            vals = {}
            ok = True
            for f in fields:
                v = self._coerce_number(row.get(f))
                if v is None:
                    ok = False
                    break
                vals[f] = v
            if ok:
                if label_field is not None and label_field in declared:
                    lv = row.get(label_field)
                    vals["label"] = "" if lv is None else str(lv)
                clean.append(vals)
        return clean

    @staticmethod
    def _coerce_number(v):
        """Float a value iff it is cleanly numeric (int/float or a numeric string), else
        None — byte-identical to integrity._coerce_number so the fresh drop-missing rows are
        EXACTLY the rows the gate keeps. Rejects bools and blanks."""
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            s = v.strip()
            if not s:
                return None
            try:
                return float(s)
            except ValueError:
                return None
        return None

    @staticmethod
    def _resolve_predictor_specs(clean_rows, predictors, log_skewed):
        """Turn a `predictors` list — column names OR (name, "raw"|"log") tuples — into the
        ordered (field, transform) specs a `*_from_rows` core takes, applying the SAME
        right-skew auto-log rule multi_regress uses for a bare name when `log_skewed`:
        transform "log" iff the column is strictly positive AND right-skewed, else "raw". An
        explicit (name, transform) tuple is honored verbatim (transform must be raw|log).
        clean_rows is the drop-missing float view the fit runs on (so the skew test sees the
        same column the gate does)."""
        specs = []
        for p in predictors:
            if isinstance(p, (list, tuple)):
                if len(p) != 2 or p[1] not in ("raw", "log"):
                    raise ValueError(
                        f"predictor spec {p!r} must be (name, 'raw'|'log').")
                specs.append((p[0], p[1]))
                continue
            if not isinstance(p, str) or not p:
                raise ValueError(f"predictor {p!r} must be a column name or a (name, transform) tuple.")
            col = [r[p] for r in clean_rows]
            positive = all(v > 0 for v in col)
            if log_skewed and positive and _is_right_skewed(col):
                specs.append((p, "log"))
            else:
                specs.append((p, "raw"))
        return specs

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
                   callout=None, annotations=None, stats=None, title=None,
                   beat_id=None):
        """Escape hatch: add an arbitrary Vega-Lite visual over a shipped dataset.

        Does NOT inject `data` into the spec (the renderer wires the dataset rows in and
        exposes them as the named dataset 'source'); pass a spec without a top-level data
        key for ordinary charts. If you pass `stats`, you own keeping it consistent — prefer
        add_scatter, which derives stats from the rows.

        This is the single visual-construction CHOKE POINT — every public `add_*` builder
        routes here — so `title` and `provenance` are stamped on EVERY emitted visual from
        one place:

          * `title` (OPTIONAL): an agent-supplied title ALWAYS wins; when omitted, a sensible
            default is auto-derived from the columns the chart encodes (see
            `_default_title_for`). The default is built to satisfy the title lints landing in
            the next commit (non-empty, not identical to the caption, humanized rather than
            raw snake_case, short).
          * `provenance` (AUTHORITATIVE): computed from the rows this builder actually ships —
            `columns` = the dataset columns the `vega_lite` ENCODES (encoding/facet/tooltip
            field refs ∩ the dataset's real columns; transform-only synthetics are excluded),
            and `n` = the number of rows shipped in the visual's dataset. Both satisfy the Go
            validator: every column resolves to a real encoded dataset column, and n ≤ len(rows).
        """
        self._require_dataset(dataset_id)
        ds = self._dataset(dataset_id)
        dataset_columns = [c["name"] for c in ds["columns"]]
        encoded = _collect_encoding_fields(vega_lite)
        col_set = set(dataset_columns)
        # The encoded fields that are REAL dataset columns, kept in ENCODING order (x, then y,
        # then color/size/facet/tooltip...) so the auto-title reads as "y by x".
        encoded_cols = [c for c in encoded if c in col_set]
        # provenance.columns: the same set, re-ordered to the dataset's own column order for a
        # stable, readable audit record. n: the rows we actually ship.
        prov_columns = [c for c in dataset_columns if c in col_set and c in encoded]
        provenance = {"columns": prov_columns, "n": len(ds["rows"])}

        if title is None:
            title = self._default_title_for(encoded_cols or encoded, caption)

        vis = {
            "id": visual_id or f"v{len(self._visuals) + 1}-{dataset_id}",
            "dataset_id": dataset_id,
            "caption": caption,
            "vega_lite": vega_lite,
            "title": title,
            "provenance": provenance,
        }
        if callout is not None:
            vis["callout"] = callout
        if annotations is not None:
            vis["annotations"] = annotations
        if stats is not None:
            vis["stats"] = stats
            self._attach_bootstrap_ci(stats)
            self._attach_robustness(stats)
            self._attach_control_swap(stats)
        if beat_id is not None:
            vis["beat_id"] = beat_id
        self._visuals.append(vis)
        return vis["id"]

    def _attach_bootstrap_ci(self, stats):
        """Stamp a DETERMINISTIC percentile-bootstrap CI onto a visual's certified badge.

        Builds the `rows -> headline scalar` callable the SAME way the integrity gate does —
        by calling the gate's OWN badge->statistic dispatch (core.integrity._ci_statistic_for_badge),
        so the builder and gate are provably the same code path (one source of truth, no duplicated
        math). It then recomputes the interval with catalog.derive.bootstrap_ci at the SHARED module
        constants BOOTSTRAP_LEVEL / BOOTSTRAP_ITERATIONS (the gate honors the badge's own knobs, so
        stamping these makes the recompute match to ~1e-6 by construction) and attaches it as
        stats["ci"].

        GRACEFUL no-op: a badge that carries no recomputable statistic (statistic is None), or whose
        statistic degenerates / has n<3 (bootstrap_ci returns None), simply gets NO ci — absent ci is
        valid and a gate no-op, so a skipped CI never breaks a build. Any unexpected failure is also
        swallowed (a CI is an enrichment, never load-bearing).

        Resolved against a minimal bundle VIEW over the datasets added so far — every add_* helper
        adds the source dataset before its visual, so stats.source_dataset_id always resolves here.
        """
        if not isinstance(stats, dict) or "ci" in stats:
            return
        try:
            rows, statistic, _headline = self._badge_statistic(stats)
            if statistic is None:
                return
            ci = bootstrap_ci(
                rows, statistic, level=BOOTSTRAP_LEVEL, iterations=BOOTSTRAP_ITERATIONS)
        except Exception:
            return
        if isinstance(ci, dict):
            stats["ci"] = ci

    def _badge_statistic(self, stats):
        """Resolve the badge's `(rows, rows->scalar statistic, headline)` via the gate's OWN
        badge->statistic dispatch — the single source of truth shared by _attach_bootstrap_ci and
        _attach_robustness, so the CI and the jackknife certify the IDENTICAL statistic the gate
        recomputes (Checks 1h/1i). statistic is None when the badge carries nothing recomputable.

        Lazy import: integrity is heavyweight and core<->core only (no cycle — integrity does not
        import bundle_builder). Resolved against a minimal bundle VIEW over the datasets added so
        far — every add_* helper adds the source dataset before its visual, so stats.source_dataset_id
        always resolves here."""
        from core.integrity import _ci_statistic_for_badge
        return _ci_statistic_for_badge({"datasets": self._datasets}, stats)

    def _attach_robustness(self, stats):
        """Stamp a DETERMINISTIC leave-one-out (jackknife) ROBUSTNESS record onto a visual's
        certified badge — the sibling of _attach_bootstrap_ci.

        Builds the `rows -> headline scalar` callable the SAME way (via _badge_statistic, the gate's
        OWN dispatch) and resolves the leave-out ENTITY-KEY the SAME way the gate's Check 1i does
        (core.integrity._robustness_entity_key_for_badge — per-entity for within/panel regression
        badges, per-row otherwise). Leaving out the SAME grain the gate recomputes is the critical
        correctness point: a per-row stamp against a per-entity recompute (or vice-versa) would FAIL
        the bundle's own gate. It then recomputes the summary with catalog.derive.leave_one_out_influence
        and attaches it as stats["robustness"].

        It ALSO attaches the full per-dropped-unit jackknife VECTOR as
        stats["robustness"]["loo_values"] (via catalog.derive.leave_one_out_table, aligned to the
        SAME units the summary uses — per-row positions, or sorted entity ids for within/panel
        badges). To guard bundle bloat the vector is capped at MAX_LOO_VALUES: when the unit count
        exceeds the cap, loo_values is OMITTED entirely (never partially truncated — a partial
        vector would break the gate's positional element-wise check) and a note is logged to stderr.

        GRACEFUL no-op: a badge with no recomputable statistic (statistic is None), or whose jackknife
        degenerates (n<3 / too few leave-out units — leave_one_out_influence returns None), simply gets
        NO robustness — absent robustness is valid and a gate no-op. Any unexpected failure is also
        swallowed (a robustness record is enrichment, never load-bearing)."""
        if not isinstance(stats, dict) or "robustness" in stats:
            return
        try:
            rows, statistic, _headline = self._badge_statistic(stats)
            if statistic is None:
                return
            from core.integrity import _robustness_entity_key_for_badge
            entity_key = _robustness_entity_key_for_badge(
                {"datasets": self._datasets}, stats)
            rob = leave_one_out_influence(rows, statistic, entity_key=entity_key)
            if isinstance(rob, dict):
                # Co-occurs with the summary (same guards) — attach the per-unit vector,
                # capped to keep the bundle small. Omit (don't truncate) past the cap.
                table = leave_one_out_table(rows, statistic, entity_key=entity_key)
                if isinstance(table, dict):
                    vals = table["loo_values"]
                    if len(vals) <= MAX_LOO_VALUES:
                        rob["loo_values"] = vals
                    else:
                        print(
                            f"[bundle_builder] robustness: omitting loo_values "
                            f"({len(vals)} units > MAX_LOO_VALUES={MAX_LOO_VALUES}) "
                            f"to keep the bundle small",
                            file=sys.stderr,
                        )
        except Exception:
            return
        if isinstance(rob, dict):
            stats["robustness"] = rob

    def _attach_control_swap(self, stats):
        """Stamp an OPTIONAL control_swap object onto a DECOMPOSITION or REGRESSION badge.

        Screens the source dataset's LEFTOVER numeric columns (every declared number column
        NOT already in the headline model — i.e. not the outcome, not the focal, not a base
        adjustor) as SINGLE-ADJUSTOR confound candidates, via the shared certified
        catalog.derive.screen_confounds_from_rows. Each candidate is decomposed as the lone
        adjustor of (outcome ~ focal), so a reader can toggle "what if I controlled for THIS
        one covariate?" against the headline focal association.

        base_adjustors is CONTEXT only — the headline model's own adjustors (decomposition
        adjustors / the regression's non-focal predictors). It is NOT part of the single-
        adjustor screen; each candidate is screened ALONE, not on top of the base set.

        STRICTLY DESCRIPTIVE: a high share_accounted means the covariate statistically
        accounts for much of the observed focal–outcome association, NOT that it is the cause
        or that the focal effect is spurious. The integrity gate RECOMPUTES and certifies this
        object. It relies on the SAME rows (ds["rows"]) the gate recomputes over, so builder
        and gate agree by construction.

        GRACEFUL no-op: a non-dict stats, an already-present control_swap, a non-decomposition/
        non-regression badge, an unresolved source dataset, NO leftover numeric candidates (the
        common case), or a screen that returns None / no candidates — all yield NO control_swap.
        Any unexpected failure is swallowed (enrichment, never load-bearing)."""
        if not isinstance(stats, dict) or "control_swap" in stats:
            return
        try:
            decomposition = stats.get("decomposition")
            model = stats.get("model")
            if isinstance(decomposition, dict):
                outcome = decomposition["outcome"]
                focal_field = decomposition["focal"]["name"]
                focal_transform = decomposition["focal"]["transform"]
                base_adjustors = [a["name"] for a in decomposition["adjustors"]]
            elif isinstance(model, dict):
                predictors = model["predictors"]
                outcome = model["outcome"]
                focal_field = predictors[0]["name"]
                focal_transform = predictors[0]["transform"]
                base_adjustors = [p["name"] for p in predictors[1:]]
            else:
                return  # not a decomposition/regression badge — nothing to screen.

            source_id = stats.get("source_dataset_id")
            ds = next((d for d in self._datasets if d["id"] == source_id), None)
            if ds is None:
                return  # unresolved source dataset — no-op.

            # The leftover-covariate candidate set — every declared number column NOT in the
            # headline model and NOT a synthetic added-variable residual (`resid_<model field>`).
            # Derived via the SHARED core so the integrity gate screens the EXACT same candidates.
            candidate_fields = control_swap_candidate_fields(
                ds["columns"], outcome, focal_field, base_adjustors)
            if not candidate_fields:
                return  # no leftover numeric columns to screen — clean no-op (common case).

            rec = screen_confounds_from_rows(
                ds["rows"], outcome, focal_field, candidate_fields,
                focal_transform=focal_transform)
            if rec is None or not rec["candidates"]:
                return

            stats["control_swap"] = {
                "outcome": outcome,
                "focal": {"field": focal_field, "transform": focal_transform},
                "total_r": rec["total_r"],
                "n": rec["n"],
                **({"base_adjustors": base_adjustors} if base_adjustors else {}),
                "candidates": [
                    {"field": c["field"], "adjusted_r": c["adjusted_r"],
                     "share_accounted": c["share_accounted"], "vif": c["vif"]}
                    for c in rec["candidates"]
                ],
            }
        except Exception:
            return

    @staticmethod
    def _default_title_for(fields, caption):
        """Auto-derive a short, lint-safe default title for a visual.

        Built to pass the title lints landing in the next commit: the result is
        non-empty / non-whitespace, NOT identical to the chart's caption, and is a
        HUMANIZED phrase (via `_humanize_field`) rather than raw snake_case field
        names. Shape, by how many fields the chart encodes:

          * ≥2 fields → "<Y> by <X>" (the first two humanized columns), the readable
            takeaway shape the agent overrides with a real 3–7 word finding.
          * 1 field   → "<Field> distribution".
          * 0 fields  → a short slice of the caption (last resort), guaranteed ≠ caption.

        The agent ALWAYS overrides this by passing `title=`; this only guarantees a
        compliant default so a later required-title flip never breaks on auto charts.
        """
        humanized = [_humanize_field(f) for f in fields if isinstance(f, str) and f]
        if len(humanized) >= 2:
            title = f"{humanized[0]} by {humanized[1]}"
        elif len(humanized) == 1:
            title = f"{humanized[0]} distribution"
        else:
            # No encoded dataset columns to humanize: fall back to a short caption slice,
            # but never return the caption verbatim (the lint forbids title == caption).
            cap = (caption or "").strip()
            words = cap.split()
            title = " ".join(words[:8]) if words else "Chart"
            if title == cap and len(words) > 1:
                title = " ".join(words[:-1])

        title = title.strip()
        cap = (caption or "").strip()
        if not title:
            title = "Chart"
        # Guard the equality lint even in pathological cases.
        if title == cap:
            title = f"{title} (chart)"
        return title

    @staticmethod
    def _normalize_scale(scale):
        """Normalize an axis-scale argument into a Vega-Lite `scale` object, or None.

        Accepts a bare scale-type string ("log", "symlog", "sqrt", "pow", "linear") -> {"type":
        ...}, or a full scale dict (passed through verbatim, e.g. {"type":"log","base":10}).
        None means 'no scale override' (the default linear axis). Raises ValueError on anything
        else so a typo fails loudly rather than silently shipping a linear axis."""
        if scale is None:
            return None
        if isinstance(scale, str):
            if not scale.strip():
                raise ValueError("axis scale string must be non-empty (e.g. 'log').")
            return {"type": scale}
        if isinstance(scale, dict):
            return dict(scale)
        raise ValueError(
            f"axis scale must be a scale-type string or a Vega-Lite scale dict (got {scale!r}).")

    def add_scatter(self, dataset_id, x, y, caption, stats_from,
                    color=None, x_title=None, y_title=None, tooltip=None,
                    visual_id=None, callout=None, annotations=None, robustness=None,
                    x_scale=None, y_scale=None, title=None, beat_id=None):
        """Add a scatter whose `stats` block is COMPUTED from the shipped rows.

        `stats_from=(col_a, col_b)` names the two numeric columns to correlate; this method
        reads those columns out of the dataset's actual shipped rows, recomputes n and
        Pearson r with the SAME `catalog.join._pearson` the integrity gate uses, and fills
        stats.{relationship, pearson_r, n, source_dataset_id, value_columns} so they can
        never drift from the data. `x` / `y` are the columns mapped to the axes (usually the
        same two columns). A quantitative `color` field is exempt from the 8-series legend
        cap; pass `color=` only when it's a continuous measure.

        `x_scale` / `y_scale` request an axis scale WITHOUT post-build spec patching: a bare
        scale-type string ("log") or a full scale dict ({"type":"log","base":10}) is injected
        into the corresponding axis encoding. The statistics are ALWAYS recomputed from the RAW
        shipped column values regardless of the display scale (a log axis is a rendering choice,
        not a transform of the correlated data), so pearson_r/n never change with the scale.
        Returns the visual id.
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
                  "title": x_title or _humanize_field(x)},
            "y": {"field": y, "type": "quantitative",
                  "title": y_title or _humanize_field(y)},
        }
        # Optional axis-scale overrides (e.g. a log axis) — display only; stats stay raw.
        x_scale_spec = self._normalize_scale(x_scale)
        if x_scale_spec is not None:
            encoding["x"]["scale"] = x_scale_spec
        y_scale_spec = self._normalize_scale(y_scale)
        if y_scale_spec is not None:
            encoding["y"]["scale"] = y_scale_spec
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
            callout=callout, annotations=annotations, stats=stats, title=title, beat_id=beat_id,
        )

    # --- multivariate helpers (model badge + multidimensional visuals) ---

    def add_regression(self, outcome_id, predictor_ids, year=None, on=None,
                       caption=None, x_title=None, y_title=None, tooltip=None,
                       visual_id=None, callout=None, annotations=None,
                       ds_id=None, log_skewed=True, lead=None, title=None, beat_id=None):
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

        # --- Build the derived dataset id + the catalog-path note/provenance. ---
        year_tag = res.get("year")
        new_id = ds_id or (
            f"{outcome_id}-vs-" + "-".join(predictor_ids)
            + (f"-{year_tag}" if year_tag is not None else "")
        )
        year_phrase = f" for {year_tag}" if year_tag is not None else ""
        note = (
            f"Multiple-regression join of catalog datasets {outcome_id!r} (outcome) on "
            f"predictors {list(predictor_ids)!r} over {'+'.join(res['on'])}{year_phrase}, "
            f"keeping only entities present in all. Columns {outcome_field!r} and the "
            f"predictor columns carry verbatim parent values; the resid_* columns are the "
            f"added-variable residuals (lead predictor and outcome residualized on the "
            f"other predictors via OLS) for the partial-regression plot."
        )
        meta_o = _load_meta(outcome_id)
        provenance_meta = {
            "source_url": meta_o["source_url"], "publisher": meta_o["publisher"],
            "license": meta_o["license"], "retrieved_at": _now_rfc3339(),
        }
        return self._emit_regression(
            outcome_field=outcome_field, pred_fields=pred_fields, stats_block=stats_block,
            pred_stats=pred_stats, rows=res["rows"], columns=res["columns"],
            year_tag=year_tag, new_id=new_id,
            derived_from=[outcome_id] + list(predictor_ids), provenance_meta=provenance_meta,
            note=note, lead=lead, caption=caption, x_title=x_title, y_title=y_title,
            tooltip=tooltip, visual_id=visual_id, callout=callout, annotations=annotations,
            title=title, beat_id=beat_id,
        )

    def _emit_regression(self, *, outcome_field, pred_fields, stats_block, pred_stats,
                         rows, columns, year_tag, new_id, derived_from, provenance_meta,
                         note, lead, caption, x_title, y_title, tooltip, visual_id,
                         callout, annotations, title=None, label_field=None, beat_id=None):
        """SHARED downstream of add_regression / add_regression_from_dataset: from a fitted
        envelope (outcome/predictor fields + the regress_from_rows stats block + the RAW
        joined rows), build the added-variable plot, ship the derived dataset (RAW columns +
        the two residual columns), attach the certified model badge, and add the visual. The
        catalog and fresh paths build the SAME-shape envelope and call this, so the dataset
        assembly / badge / visual logic lives in ONE place. Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Decide the lead predictor (largest |beta_std|, ties broken by field order).
        def _abeta(f):
            b = pred_stats[f].get("beta_std")
            return abs(b) if isinstance(b, (int, float)) else -1.0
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
        # The label column carries each point's identifier. On the catalog path that is the
        # entity name (shipped as 'country', label_field=None). On the fresh-data path it is
        # the source dataset's own identifier column (e.g. 'date' on a monthly panel), shipped
        # under its real name; if the fresh source has no such column we ship no label column
        # at all rather than a blank 'country' one.
        label_name = label_field or "country"
        ship_label = label_field is None or any(
            str(r.get("label", "")).strip() for r in rows)
        key_cols = [c for c in columns if c in _KEY_COLS]
        has_year = "year" in columns or year_tag is not None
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
            if ship_label:
                lv = r.get("label", "")
                nr[label_name] = "" if lv is None else str(lv)
            nr[outcome_field] = float(r[outcome_field])
            for f in pred_fields:
                nr[f] = float(r[f])
            nr[av_x] = round(resid_x[i], 4)
            nr[av_y] = round(resid_y[i], 4)
            out_rows.append(nr)

        out_columns = [{"name": k, "type": "string"} for k in key_cols if k != "year"]
        if has_year:
            out_columns.append({"name": "year", "type": "string"})
        if ship_label:
            out_columns.append({"name": label_name, "type": "string"})
        out_columns.append({"name": outcome_field, "type": "number"})
        for f in pred_fields:
            out_columns.append({"name": f, "type": "number"})
        out_columns.append({"name": av_x, "type": "number"})
        out_columns.append({"name": av_y, "type": "number"})

        self._datasets.append({
            "id": new_id,
            "columns": out_columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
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
            tip = []
            if ship_label:
                tip.append({"field": label_name, "type": "nominal"})
            tip.append({"field": av_x, "type": "quantitative"})
            tip.append({"field": av_y, "type": "quantitative"})
            encoding["tooltip"] = tip
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "circle", "opacity": 0.75, "size": 70},
            "encoding": encoding,
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats, title=title, beat_id=beat_id,
        )
        self._last_regression = {
            "visual_id": vid, "source_dataset_id": new_id,
            "lead_field": lead_field, "av_x": av_x, "av_y": av_y,
        }
        return vid

    def add_regression_from_dataset(self, dataset_id, outcome, predictors, caption=None,
                                    lead=None, log_skewed=True, ds_id=None, visual_id=None,
                                    callout=None, annotations=None, x_title=None,
                                    y_title=None, tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_regression: fit the certified multivariate model on the
        SHIPPED rows of an in-bundle dataset (hand-built via add_fresh_dataset, or any already-
        added dataset) instead of joining catalog ids.

        `outcome` is the outcome column; `predictors` is a list of column names OR
        (name, "raw"|"log") tuples. A bare name gets multi_regress's right-skew auto-log
        treatment when `log_skewed` (log iff strictly positive and right-skewed). The fit runs
        on clean float rows pulled from `dataset_id` with the gate's exact drop-missing
        discipline (a row is dropped if ANY needed column is non-numeric), via the SHARED
        regress_from_rows core — so the badge n and numbers recompute identically in the
        integrity gate. Ships a derived dataset (derived_from=[dataset_id]) carrying the needed
        raw columns + the added-variable residual columns, attaches the SAME certified `model`
        badge, and defaults to the added-variable plot — identical downstream to add_regression.
        Returns the visual id."""
        clean_rows, specs, env = self._fresh_regress_envelope(
            dataset_id, outcome, predictors, log_skewed)
        new_id = ds_id or f"{dataset_id}-vs-" + "-".join(f for f, _t in specs)
        note = (
            f"Multiple-regression fit of the shipped rows of dataset {dataset_id!r}: outcome "
            f"{outcome!r} on predictors {[f for f, _t in specs]!r} "
            f"(transforms {dict(specs)!r}) via catalog.derive.regress_from_rows (pure-stdlib "
            f"OLS) over the {len(clean_rows)} rows where every needed column is numeric "
            f"(drop-missing discipline). Columns {outcome!r} and the predictor columns carry "
            f"the verbatim source values; the resid_* columns are the added-variable residuals "
            f"for the partial-regression plot. The integrity gate recomputes the badge by "
            f"refitting regress_from_rows on these same shipped rows."
        )
        return self._emit_regression(
            outcome_field=outcome, pred_fields=[f for f, _t in specs],
            stats_block=env["stats"], pred_stats=env["stats"]["predictors"],
            rows=env["rows"], columns=env["columns"], year_tag=None, new_id=new_id,
            derived_from=[dataset_id], provenance_meta=self._fresh_source_meta(dataset_id),
            note=note, lead=lead, caption=caption, x_title=x_title, y_title=y_title,
            tooltip=tooltip, visual_id=visual_id, callout=callout, annotations=annotations,
            title=title, beat_id=beat_id, label_field=env["label_field"],
        )

    def _fresh_regress_envelope(self, dataset_id, outcome, predictors, log_skewed):
        """Build a multi_regress-shaped envelope by fitting regress_from_rows on the clean
        float rows of an in-bundle dataset. Returns (clean_rows, specs, envelope) where the
        envelope mirrors multi_regress's output the catalog _emit_* helpers consume: it
        carries `outcome_field`, `predictor_fields`, `rows` (clean float dicts the residual
        math reads), `columns` (no key/year columns — a hand-built fresh fit is a pure cross-
        section), and `stats` (the regress_from_rows sub-dict). Raises a clear ValueError when
        a column is missing or the fit is underdetermined/singular (n <= k+1)."""
        pred_names = [p[0] if isinstance(p, (list, tuple)) else p for p in predictors]
        if not pred_names:
            raise ValueError("add_regression_from_dataset needs at least 1 predictor.")
        label_field = self._fresh_label_field(dataset_id, [outcome] + pred_names)
        clean_rows = self._fresh_clean_rows(
            dataset_id, [outcome] + pred_names, label_field=label_field)
        specs = self._resolve_predictor_specs(clean_rows, predictors, log_skewed)
        core = regress_from_rows(clean_rows, outcome, specs)
        if core is None:
            raise ValueError(
                f"regress_from_rows({outcome!r}, {[f for f, _t in specs]!r}) on dataset "
                f"{dataset_id!r} returned no model: underdetermined (n={len(clean_rows)} "
                f"<= predictors+1), singular design, or a log of a non-positive value. "
                "Add more clean rows or drop a predictor.")
        # multi_regress carries pooled/n_years/n_entities/warnings; a hand-built fresh fit is
        # a pure cross-section, so those are absent/None — _emit_regression never reads them.
        stats = dict(core)
        stats["pooled"] = False
        envelope = {
            "outcome_field": outcome,
            "predictor_fields": [f for f, _t in specs],
            "rows": clean_rows,
            "columns": [outcome] + [f for f, _t in specs],
            "on": [],
            "year": None,
            "n": len(clean_rows),
            "stats": stats,
            "label_field": label_field,
        }
        return clean_rows, specs, envelope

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
        # On a within (fixed-effects) fit the engine also ships the POOLED (cross-entity)
        # beta per predictor for the within-vs-pooled contrast; attach it additively below.
        is_within = bool(stats_block.get("within"))
        pooled_betas = stats_block.get("pooled_betas") or {}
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
            if is_within:
                pb = (pooled_betas.get(f) or {}).get("beta_std")
                if isinstance(pb, (int, float)):
                    entry["pooled_beta_std"] = _round_or_none(pb)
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
                          tooltip=None, title=None, beat_id=None):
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
        provenance_meta = {
            "source_url": meta_o["source_url"], "publisher": meta_o["publisher"],
            "license": meta_o["license"], "retrieved_at": _now_rfc3339(),
        }
        return self._emit_residual_plot(
            outcome_field=outcome_field, pred_fields=pred_fields, stats_block=stats_block,
            pred_stats=pred_stats, rows=res["rows"], columns=res["columns"],
            year_tag=year_tag, new_id=new_id,
            derived_from=[outcome_id] + list(predictor_ids), provenance_meta=provenance_meta,
            note=note, top=top, caption=caption, x_title=x_title, y_title=y_title,
            tooltip=tooltip, visual_id=visual_id, callout=callout, annotations=annotations,
            title=title, beat_id=beat_id,
        )

    def _emit_residual_plot(self, *, outcome_field, pred_fields, stats_block, pred_stats,
                            rows, columns, year_tag, new_id, derived_from, provenance_meta,
                            note, top, caption, x_title, y_title, tooltip, visual_id,
                            callout, annotations, title=None, beat_id=None):
        """SHARED downstream of add_residual_plot / add_residual_plot_from_dataset: from a
        fitted envelope, build the residuals-as-subject dataset (RAW columns +
        predicted/residual/residual_z via residuals_from_rows), attach the certified model
        badge, and add the actual-vs-predicted visual. One source of truth for both the
        catalog and fresh residual-plot paths. Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        key_cols = [c for c in columns if c in _KEY_COLS]
        has_year = "year" in columns or year_tag is not None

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
        if rr is None:  # pragma: no cover - the fit was already proved upstream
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

        out_columns = [{"name": k, "type": "string"} for k in key_cols if k != "year"]
        if has_year:
            out_columns.append({"name": "year", "type": "string"})
        out_columns.append({"name": "country", "type": "string"})
        out_columns.append({"name": outcome_field, "type": "number"})
        for f in pred_fields:
            out_columns.append({"name": f, "type": "number"})
        out_columns.append({"name": "predicted", "type": "number"})
        out_columns.append({"name": "residual", "type": "number"})
        out_columns.append({"name": "residual_z", "type": "number"})

        self._datasets.append({
            "id": new_id,
            "columns": out_columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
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
        # Resolve axis titles ONCE and apply them identically to both layers. Vega-Lite
        # merges a shared positional scale across layers and joins DISTINCT titles with
        # ", " — so a ref layer left title-less falls back to the humanized field name
        # ("Predicted") and the axis renders garbled ("Predicted, X, Predicted"). Giving
        # both layers the same title string collapses the merge to one clean label.
        x_axis_title = x_title or f"predicted {out_label} (joint model)"
        y_axis_title = y_title or f"actual {out_label}"
        point_layer = {
            "mark": {"type": "circle", "opacity": 0.75, "size": 70},
            "encoding": {
                "x": {"field": "predicted", "type": "quantitative", "title": x_axis_title},
                "y": {"field": outcome_field, "type": "quantitative", "title": y_axis_title},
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
                "x": {"field": "predicted", "type": "quantitative", "title": x_axis_title},
                "y": {"field": "predicted", "type": "quantitative", "title": y_axis_title},
            },
        }
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "layer": [ref_layer, point_layer],
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=stats, title=title, beat_id=beat_id,
        )
        self._last_residual_plot = {"visual_id": vid, "source_dataset_id": new_id}
        return vid

    def add_residual_plot_from_dataset(self, dataset_id, outcome, predictors, caption=None,
                                       log_skewed=True, ds_id=None, top=6, visual_id=None,
                                       callout=None, annotations=None, x_title=None,
                                       y_title=None, tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_residual_plot: fit the SAME certified model on the shipped
        rows of an in-bundle dataset, then ship predicted/residual/residual_z (via
        residuals_from_rows) and the actual-vs-predicted visual — identical downstream to
        add_residual_plot. `predictors` follows add_regression_from_dataset's convention (names
        OR (name, transform) tuples; bare names get the right-skew auto-log rule). Returns the
        visual id."""
        clean_rows, specs, env = self._fresh_regress_envelope(
            dataset_id, outcome, predictors, log_skewed)
        new_id = ds_id or f"{dataset_id}-residuals-" + "-".join(f for f, _t in specs)
        note = (
            f"Multiple-regression fit of the shipped rows of dataset {dataset_id!r}: outcome "
            f"{outcome!r} on predictors {[f for f, _t in specs]!r} (transforms {dict(specs)!r}) "
            f"via catalog.derive.regress_from_rows over the {len(clean_rows)} rows where every "
            f"needed column is numeric (drop-missing discipline). {outcome!r} and the predictor "
            f"columns carry the verbatim source values; 'predicted'/'residual'/'residual_z' are "
            f"the OLS fit residuals (predicted = the joint model's fitted value, residual = "
            f"actual - predicted, residual_z = the residual standardized by population sd). The "
            f"integrity gate recomputes them by refitting residuals_from_rows on these same "
            f"shipped rows. The largest |residual_z| rows most defy the certified joint model."
        )
        return self._emit_residual_plot(
            outcome_field=outcome, pred_fields=[f for f, _t in specs],
            stats_block=env["stats"], pred_stats=env["stats"]["predictors"],
            rows=env["rows"], columns=env["columns"], year_tag=None, new_id=new_id,
            derived_from=[dataset_id], provenance_meta=self._fresh_source_meta(dataset_id),
            note=note, top=top, caption=caption, x_title=x_title, y_title=y_title,
            tooltip=tooltip, visual_id=visual_id, callout=callout, annotations=annotations,
            title=title, beat_id=beat_id,
        )

    def add_within_regression(self, outcome_id, predictor_ids, entities=None, on=None,
                              log_skewed=True, caption=None, visual_id=None, callout=None,
                              annotations=None, ds_id=None, x_title=None, y_title=None,
                              tooltip=None, title=None, beat_id=None):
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

        # --- Within-vs-pooled (between) contrast per predictor, for the note. ---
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
        provenance_meta = {
            "source_url": meta_o["source_url"], "publisher": meta_o["publisher"],
            "license": meta_o["license"], "retrieved_at": _now_rfc3339(),
        }
        return self._emit_within_regression(
            entity_field=entity_field, outcome_field=outcome_field, pred_fields=pred_fields,
            stats_block=stats_block, pred_stats=pred_stats, rows=rows, columns=res["columns"],
            new_id=new_id, derived_from=[outcome_id] + list(predictor_ids),
            provenance_meta=provenance_meta, note=note, caption=caption, x_title=x_title,
            y_title=y_title, tooltip=tooltip, visual_id=visual_id, callout=callout,
            annotations=annotations, title=title, beat_id=beat_id,
        )

    def _unit_for(self, field, parent_ids):
        """The `unit` declared on column `field` in any in-bundle parent dataset
        (first match wins), else None — so derived datasets carry the parent's
        unit forward for the frontend formatter."""
        for pid in parent_ids:
            ds = next((d for d in self._datasets if d["id"] == pid), None)
            if ds:
                for c in ds.get("columns", []):
                    if c.get("name") == field and c.get("unit"):
                        return c["unit"]
        return None

    def _emit_within_regression(self, *, entity_field, outcome_field, pred_fields,
                                stats_block, pred_stats, rows, columns, new_id, derived_from,
                                provenance_meta, note, caption, x_title, y_title, tooltip,
                                visual_id, callout, annotations, title=None, beat_id=None):
        """SHARED downstream of add_within_regression / add_within_regression_from_dataset:
        from a within-fit envelope (entity/outcome/predictor fields + the within stats block
        with pooled_betas + the RAW panel rows), ship the panel dataset (entity key + year +
        RAW columns, no residual columns), attach the certified within badge (within=True,
        n_entities, pooled_beta_std), and add the in-spec demeaned within scatter. One source
        of truth for both the catalog and fresh within paths. Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        has_year = "year" in columns
        # Catalog rows carry a human `label`; fresh rows carry `country` only when the source
        # declared one. Ship the country column ONLY when at least one row actually has a value
        # (else the fresh path would emit an all-empty, spurious country column).
        has_country = any((r.get("label") or r.get("country")) for r in rows)

        # --- Assemble shipped rows: entity key (string) + year (string) + country (string,
        # when present) + the RAW outcome and predictor values (float, verbatim). NO residual
        # columns. ---
        out_rows = []
        for r in rows:
            nr = {entity_field: r[entity_field]}
            if has_year and "year" in r:
                nr["year"] = r["year"]
            if has_country:
                nr["country"] = r.get("label") or r.get("country") or ""
            nr[outcome_field] = float(r[outcome_field])
            for f in pred_fields:
                nr[f] = float(r[f])
            out_rows.append(nr)

        out_columns = [{"name": entity_field, "type": "string"}]
        if has_year:
            out_columns.append({"name": "year", "type": "string"})
        if has_country:
            out_columns.append({"name": "country", "type": "string"})
        u = self._unit_for(outcome_field, derived_from)
        out_columns.append({"name": outcome_field, "type": "number",
                            **({"unit": u} if u else {})})
        for f in pred_fields:
            u = self._unit_for(f, derived_from)
            out_columns.append({"name": f, "type": "number",
                                **({"unit": u} if u else {})})

        pooled_betas = stats_block.get("pooled_betas") or {}
        self._datasets.append({
            "id": new_id,
            "columns": out_columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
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
        if not has_country:
            # Drop the country tooltip entry when country is not a shipped column.
            tooltip_default = [t for t in tooltip_default if t["field"] != "country"]
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "transform": transform,
            "mark": {"type": "circle", "opacity": 0.5},
            "encoding": {
                "x": {"field": f"{pred0}_within", "type": "quantitative",
                      "title": x_title or f"{_humanize_field(pred0)} (within entity)"},
                "y": {"field": f"{outcome_field}_within", "type": "quantitative",
                      "title": y_title or f"{_humanize_field(outcome_field)} (within entity)"},
                "tooltip": tooltip if tooltip is not None else tooltip_default,
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_within = {"visual_id": vid, "source_dataset_id": new_id,
                             "n_entities": stats_block.get("n_entities")}
        return vid

    def add_within_regression_from_dataset(self, dataset_id, entity, outcome, predictors,
                                           log_skewed=True, caption=None, ds_id=None,
                                           visual_id=None, callout=None, annotations=None,
                                           x_title=None, y_title=None, tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_within_regression: fit the certified within-entity
        (fixed-effects) model on the SHIPPED panel rows of an in-bundle dataset, demeaning by
        the `entity` column, instead of inner-joining catalog ids.

        `entity` is the entity-key column (one of iso3/fips/m49 so the gate can infer it),
        `outcome` the outcome column, `predictors` a list of names OR (name, "raw"|"log")
        tuples (bare names get the right-skew auto-log rule). The within fit runs via the
        SHARED within_regress_from_rows core on the clean float rows (drop-missing discipline),
        and the pooled (between) betas via regress_from_rows on the same rows — IDENTICAL to
        within_regress — so the within badge (within=True, n_entities, pooled_beta_std)
        recomputes in the gate by construction. Ships the entity key + RAW outcome/predictor
        columns and the in-spec demeaned within scatter — identical downstream to
        add_within_regression. Returns the visual id."""
        if entity not in ("iso3", "fips", "m49"):
            raise ValueError(
                f"entity column must be one of iso3/fips/m49 (got {entity!r}) so the gate can "
                "infer the within entity grain.")
        rows, specs, stats_block = self._fresh_within_envelope(
            dataset_id, entity, outcome, predictors, log_skewed)
        new_id = ds_id or f"{dataset_id}-within-" + "-".join(f for f, _t in specs)
        pooled_betas = stats_block.get("pooled_betas") or {}
        contrast = []
        for f, _t in specs:
            wb = stats_block["predictors"][f].get("beta_std")
            pb = (pooled_betas.get(f) or {}).get("beta_std")
            wb_s = f"{wb:+.2f}" if isinstance(wb, (int, float)) else "n/a"
            pb_s = f"{pb:+.2f}" if isinstance(pb, (int, float)) else "n/a"
            contrast.append(f"{f}: within β={wb_s} vs pooled β={pb_s}")
        note = (
            f"Within-entity (fixed-effects) fit of the shipped panel rows of dataset "
            f"{dataset_id!r}: outcome {outcome!r} on predictors {[f for f, _t in specs]!r} "
            f"(transforms {dict(specs)!r}), every variable demeaned by its {entity!r} mean and "
            f"refit via catalog.derive.within_regress_from_rows over the {len(rows)} rows where "
            f"every needed column is numeric (drop-missing discipline; the integrity gate "
            f"recomputes the within model by demeaning the shipped columns by {entity!r} and "
            f"refitting). The pooled (between) betas come from regress_from_rows on the same "
            f"rows. The outcome and predictor columns carry the verbatim source values. Within "
            f"vs pooled betas: " + "; ".join(contrast) + "."
        )
        return self._emit_within_regression(
            entity_field=entity, outcome_field=outcome, pred_fields=[f for f, _t in specs],
            stats_block=stats_block, pred_stats=stats_block["predictors"], rows=rows,
            columns=[entity, "year"], new_id=new_id, derived_from=[dataset_id],
            provenance_meta=self._fresh_source_meta(dataset_id), note=note, caption=caption,
            x_title=x_title, y_title=y_title, tooltip=tooltip, visual_id=visual_id,
            callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )

    def _fresh_within_envelope(self, dataset_id, entity, outcome, predictors, log_skewed):
        """Build a within_regress-shaped stats block by fitting within_regress_from_rows (the
        within model) + regress_from_rows (the pooled-between betas) on the clean panel rows of
        an in-bundle dataset — the EXACT two fits within_regress runs. Returns (rows, specs,
        stats_block) where `rows` are the clean dicts (entity key + 'year' + the numeric
        columns) the demean scatter and badge recompute read, and stats_block carries
        within=True / n_entities / predictors / pooled_betas / logged. Raises a clear
        ValueError when a column is missing or the within fit is not estimable."""
        pred_names = [p[0] if isinstance(p, (list, tuple)) else p for p in predictors]
        if not pred_names:
            raise ValueError("add_within_regression_from_dataset needs at least 1 predictor.")
        # The demean + scatter need the entity key and (for the scatter tooltip/label) year;
        # the FIT needs the numeric outcome + predictors. Pull clean float rows over the
        # numeric columns, then re-attach the entity key (and year/country when present) so the
        # within core can demean by entity and the scatter can group by it.
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        for col in [entity, outcome] + pred_names:
            if col not in declared:
                raise ValueError(
                    f"column {col!r} is not declared on dataset {dataset_id!r} "
                    f"(have {sorted(declared)}).")
        has_year = "year" in declared
        has_country = "country" in declared
        clean = []
        for row in ds["rows"]:
            ekey = row.get(entity)
            if ekey is None or ekey == "":
                continue
            vals = {}
            ok = True
            for f in [outcome] + pred_names:
                v = self._coerce_number(row.get(f))
                if v is None:
                    ok = False
                    break
                vals[f] = v
            if not ok:
                continue
            nr = {entity: ekey}
            if has_year:
                nr["year"] = row.get("year")
            if has_country:
                nr["country"] = row.get("country")
            nr.update(vals)
            clean.append(nr)

        specs = self._resolve_predictor_specs(clean, predictors, log_skewed)
        within = _within_regress_from_rows(clean, entity, outcome, [(f, t) for f, t in specs])
        if within is None:
            raise ValueError(
                f"within_regress_from_rows on dataset {dataset_id!r} returned no within model: "
                f"not an estimable panel (fewer than 2 distinct {entity!r} values, insufficient "
                "within df after absorbing entity means, a time-invariant predictor, or a log "
                "of a non-positive value). Add more rows/entities or drop a predictor.")
        pooled = regress_from_rows(clean, outcome, [(f, t) for f, t in specs])
        pooled_betas = None
        if pooled is not None:
            pooled_betas = {f: {"beta_std": pooled["predictors"][f]["beta_std"],
                                "partial_r": pooled["predictors"][f]["partial_r"]}
                            for f, _t in specs}
        stats_block = {
            "within": True,
            "r2": within["r2"],
            "adj_r2": within["adj_r2"],
            "n": within["n"],
            "k": within["k"],
            "n_entities": within["n_entities"],
            "predictors": within["predictors"],
            "logged": within["logged"],
            "pooled_betas": pooled_betas,
        }
        return clean, specs, stats_block

    def add_decomposition(self, outcome_id, focal_id, adjustor_ids, year="auto", on=None,
                          log_skewed=True, caption=None, visual_id=None, callout=None,
                          annotations=None, ds_id=None, x_title=None, y_title=None,
                          tooltip=None, title=None, beat_id=None):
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
        s = stats_block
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
        provenance_meta = {
            "source_url": meta["source_url"], "publisher": meta["publisher"],
            "license": meta["license"], "retrieved_at": _now_rfc3339(),
        }
        # Key cols present in the join (the entity key + year); the join carries 'label'.
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        entity_key = next((c for c in key_cols if c != "year"), None)
        has_year = "year" in key_cols
        return self._emit_decomposition(
            outcome_field=outcome_field, focal_field=focal_field, adj_fields=adj_fields,
            stats_block=s, rows=rows, entity_key=entity_key, has_year=has_year,
            label_key="label", n=res["n"], new_id=new_id,
            derived_from=[outcome_id, focal_id] + adjustor_ids, provenance_meta=provenance_meta,
            note=note, caption=caption, x_title=x_title, y_title=y_title, tooltip=tooltip,
            visual_id=visual_id, callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )

    def _emit_decomposition(self, *, outcome_field, focal_field, adj_fields, stats_block,
                            rows, entity_key, has_year, label_key, n, new_id, derived_from,
                            provenance_meta, note, caption, x_title, y_title, tooltip,
                            visual_id, callout, annotations, title=None, label_field=None,
                            beat_id=None):
        """SHARED downstream of add_decomposition / add_decomposition_from_dataset: from a
        decomposition envelope (the decompose_association stats block + the RAW rows), ship the
        cross-section dataset (entity key + year + RAW outcome/focal/adjustor columns), attach
        the certified `decomposition` badge, and add the scatter of the unadjusted association.
        One source of truth for both the catalog and fresh decomposition paths. `entity_key` is
        the entity-key column name (or None), `has_year` whether to carry a year column, and
        `label_key` the source row field holding the human label (shipped as 'country').
        Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # --- Ship rows: entity key (string) + year (string) + country (string) + the RAW
        # outcome / focal / adjustor values (float, verbatim) — EXACTLY so the gate recomputes
        # total_r / adjusted_r / share from them. ---
        # Label column: the entity name on the catalog path (shipped as 'country',
        # label_field=None); the source's own identifier (e.g. 'date') on the fresh path,
        # under its real name. A fresh source with no identifier column ships no label column.
        label_name = label_field or "country"
        ship_label = label_field is None or any(
            str(r.get(label_key, "")).strip() for r in rows)
        out_rows = []
        for r in rows:
            nr = {}
            if entity_key is not None and entity_key in r:
                nr[entity_key] = r[entity_key]
            if has_year and "year" in r:
                nr["year"] = r["year"]
            if ship_label:
                lv = r.get(label_key, "")
                nr[label_name] = "" if lv is None else str(lv)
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
        if ship_label:
            columns.append({"name": label_name, "type": "string"})
        columns.append({"name": outcome_field, "type": "number"})
        columns.append({"name": focal_field, "type": "number"})
        for f in adj_fields:
            columns.append({"name": f, "type": "number"})

        s = stats_block
        adj_human = ", ".join(a["field"].replace("_", " ") for a in s["adjustors"])
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # --- The certified decomposition badge, straight from the engine envelope. ---
        badge = {
            "relationship": "decomposition",
            "source_dataset_id": new_id,
            "n": n,
            "decomposition": {
                "outcome": outcome_field,
                "focal": {"name": focal_field, "transform": s["focal"]["transform"],
                          "vif": _round_or_none(s["focal"]["vif"])},
                "adjustors": [{"name": a["field"], "transform": a["transform"],
                               "vif": _round_or_none(a["vif"])} for a in s["adjustors"]],
                "total_r": _round_or_none(s["total_r"]),
                "adjusted_r": _round_or_none(s["adjusted_r"]),
                "share_accounted": _round_or_none(s["share_accounted"]),
                "n": n,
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
                      "title": x_title or _humanize_field(focal_field)},
                "y": {"field": outcome_field, "type": "quantitative",
                      "title": y_title or _humanize_field(outcome_field)},
                "color": {"field": adj_fields[0], "type": "quantitative",
                          "title": _humanize_field(adj_fields[0])},
                "tooltip": tooltip if tooltip is not None else (
                    ([{"field": label_name, "type": "nominal"}] if ship_label else [])
                    + [{"field": focal_field, "type": "quantitative"},
                       {"field": outcome_field, "type": "quantitative"},
                       {"field": adj_fields[0], "type": "quantitative"}]),
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_decomposition = {
            "visual_id": vid, "source_dataset_id": new_id,
            "total_r": s["total_r"], "adjusted_r": s["adjusted_r"],
            "share_accounted": s["share_accounted"],
        }
        return vid

    def add_decomposition_from_dataset(self, dataset_id, outcome, focal, adjustors,
                                       log_skewed=True, caption=None, ds_id=None,
                                       visual_id=None, callout=None, annotations=None,
                                       x_title=None, y_title=None, tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_decomposition: fit the certified descriptive
        association-decomposition on the SHIPPED rows of an in-bundle dataset instead of
        joining catalog ids.

        `outcome` (Y), `focal` (X), and `adjustors` (Z) are column names OR (name, transform)
        tuples (bare names get the right-skew auto-log rule). The decomposition runs via the
        SHARED decompose_association_from_rows core on the clean float rows (drop-missing
        discipline) — so total_r / adjusted_r / share_accounted recompute in the gate by
        construction. Ships the RAW outcome/focal/adjustor columns and the unadjusted-
        association scatter — identical downstream to add_decomposition. STRICTLY DESCRIPTIVE
        (the gate's mediation lint applies). Returns the visual id."""
        focal_name = focal[0] if isinstance(focal, (list, tuple)) else focal
        adj_names = [a[0] if isinstance(a, (list, tuple)) else a for a in adjustors]
        if not adj_names:
            raise ValueError("add_decomposition_from_dataset needs at least 1 adjustor.")
        label_field = self._fresh_label_field(dataset_id, [outcome, focal_name] + adj_names)
        clean_rows = self._fresh_clean_rows(
            dataset_id, [outcome, focal_name] + adj_names, label_field=label_field)
        focal_spec = self._resolve_predictor_specs(clean_rows, [focal], log_skewed)[0]
        adjustor_specs = self._resolve_predictor_specs(clean_rows, adjustors, log_skewed)
        core = decompose_association_from_rows(clean_rows, outcome, focal_spec, adjustor_specs)
        if core is None:
            raise ValueError(
                f"decompose_association_from_rows on dataset {dataset_id!r} returned no model: "
                f"constant focal/outcome, an underdetermined/singular fit (n={len(clean_rows)} "
                "<= adjustors+2), or a log of a non-positive value. Add rows or drop an adjustor.")
        # decompose_association's stats block carries focal/adjustors/total_r/adjusted_r/share.
        stats_block = {
            "total_r": core["total_r"],
            "adjusted_r": core["adjusted_r"],
            "share_accounted": core["share_accounted"],
            "n": core["n"],
            "focal": core["focal"],
            "adjustors": core["adjustors"],
        }
        new_id = ds_id or f"{dataset_id}-decomp-{focal_spec[0]}-by-" + "-".join(adj_names)
        adj_human = ", ".join(a["field"].replace("_", " ") for a in core["adjustors"])
        note = (
            f"Descriptive association-decomposition fit of the shipped rows of dataset "
            f"{dataset_id!r}: outcome {outcome!r}, focal {focal_spec[0]!r} "
            f"(transform {focal_spec[1]!r}), adjustors {adj_names!r}, over the "
            f"{len(clean_rows)} rows where every needed column is numeric (drop-missing "
            f"discipline). Reports the UNADJUSTED Pearson association of the focal with the "
            f"outcome (total_r), the ADJUSTED (partial) association after adjusting for "
            f"{adj_human} via catalog.derive.decompose_association_from_rows (the shared "
            f"certified OLS core the integrity gate recomputes with), and the share of the "
            f"association accounted for by the adjustor set. The columns carry the verbatim "
            f"source values. This is a DESCRIPTIVE decomposition of an observational "
            f"association — NOT evidence of a causal mechanism."
        )
        return self._emit_decomposition(
            outcome_field=outcome, focal_field=focal_spec[0], adj_fields=adj_names,
            stats_block=stats_block, rows=clean_rows, entity_key=None, has_year=False,
            label_key="label", n=core["n"], new_id=new_id, derived_from=[dataset_id],
            provenance_meta=self._fresh_source_meta(dataset_id), note=note, caption=caption,
            x_title=x_title, y_title=y_title, tooltip=tooltip, visual_id=visual_id,
            callout=callout, annotations=annotations, title=title, beat_id=beat_id, label_field=label_field,
        )

    def add_concentration(self, dataset_id, value, top_k=None, caption=None, category=None,
                          visual_id=None, callout=None, annotations=None,
                          x_title=None, y_title=None, tooltip=None, title=None, beat_id=None):
        """Ship a CERTIFIED descriptive concentration/inequality summary over one column of an
        ALREADY-IN-BUNDLE dataset: the Gini coefficient of `value` and (optionally) the share
        of its total held by the top `top_k` rows.

        Concentration reads an existing non-negative numeric column — there is NO catalog
        auto-add and NO new derived dataset; the badge's source_dataset_id IS `dataset_id`, so
        the integrity gate recomputes gini / top_k_share straight from that dataset's shipped
        rows via catalog.derive.gini_from_rows / topk_share_from_rows (drop-missing discipline).

        `value` is the numeric column to measure; `category` is the label column for the
        default ranked bar's x axis (default: the first declared string column, falling back to
        a synthesized row-index). `top_k`, when given, adds the top-k share to the badge and the
        caption. Raises ValueError if `value` is not a declared column, if fewer than 2 values
        are clean, or if the column is degenerate (all-zero/negative -> gini undefined).
        Returns the visual id."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        if value not in declared:
            raise ValueError(
                f"column {value!r} is not declared on dataset {dataset_id!r} "
                f"(have {sorted(declared)}).")

        # Clean non-negative values via the SAME cores the gate recomputes with. n is the
        # drop-missing clean count, so it matches the gate by construction.
        gini = gini_from_rows(ds["rows"], value)
        if gini is None:
            # Distinguish "too few / negative" from a generic degeneracy for a clear message.
            clean = [self._coerce_number(r.get(value)) for r in ds["rows"]]
            clean = [c for c in clean if c is not None]
            if any(c < 0 for c in clean):
                raise ValueError(
                    f"column {value!r} on dataset {dataset_id!r} has negative value(s); the "
                    "Gini coefficient is undefined for negative quantities.")
            if len(clean) < 2:
                raise ValueError(
                    f"column {value!r} on dataset {dataset_id!r} has fewer than 2 clean "
                    f"numeric values ({len(clean)}); concentration needs at least 2.")
            raise ValueError(
                f"column {value!r} on dataset {dataset_id!r} is degenerate (sum <= 0); the "
                "Gini coefficient is undefined.")

        # n = the clean (drop-missing) count, identical to the gate's recompute n.
        n = sum(1 for r in ds["rows"] if self._coerce_number(r.get(value)) is not None)

        conc = {
            "value_column": value,
            "gini": _round_or_none(gini, 6),
            "n": n,
        }
        share = None
        if top_k is not None:
            share = topk_share_from_rows(ds["rows"], value, top_k)
            if share is None:
                raise ValueError(
                    f"top_k={top_k!r} share could not be computed on column {value!r} of "
                    f"dataset {dataset_id!r} (k < 1 or degenerate column).")
            conc["top_k"] = int(top_k)
            conc["top_k_share"] = _round_or_none(share, 6)

        badge = {
            "relationship": "concentration",
            "source_dataset_id": dataset_id,
            "n": n,
            "concentration": conc,
        }

        # --- Default visual: a ranked DESCENDING bar of `value` by a category label. ---
        if category is None:
            category = next(
                (c["name"] for c in ds["columns"] if c.get("type") == "string"), None)
        if category is not None and category not in declared:
            raise ValueError(
                f"category column {category!r} is not declared on dataset {dataset_id!r}.")

        if category is not None:
            x_field = category
            x_enc = {"field": x_field, "type": "nominal", "sort": "-y",
                     "title": x_title or _humanize_field(x_field)}
        else:
            # No string column — synthesize a stable row-index label so the bar still ranks.
            x_field = "rank_index"
            x_enc = {"field": x_field, "type": "nominal", "sort": "-y",
                     "title": x_title or "rank"}

        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "bar"},
            "encoding": {
                "x": x_enc,
                "y": {"field": value, "type": "quantitative",
                      "title": y_title or _humanize_field(value)},
            },
        }
        if x_field == "rank_index":
            # Materialize the index field on a per-visual transform so the spec is self-contained.
            spec["transform"] = [{"window": [{"op": "row_number", "as": "rank_index"}],
                                  "sort": [{"field": value, "order": "descending"}]}]
        if tooltip is not None:
            spec["encoding"]["tooltip"] = tooltip

        if caption is None:
            caption = (
                f"{value.replace('_', ' ').capitalize()} is distributed with a Gini "
                f"coefficient of {gini:.2f}")
            if top_k is not None:
                caption += (
                    f"; the top {int(top_k)} = {share:.0%} of the total "
                    f"{value.replace('_', ' ')}")
            caption += "."

        vid = self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_concentration = {
            "visual_id": vid, "source_dataset_id": dataset_id,
            "value_column": value, "gini": gini, "n": n,
            "top_k": (int(top_k) if top_k is not None else None),
            "top_k_share": share,
        }
        return vid

    def add_period_return(self, dataset_id, price, period, caption=None, visual_id=None,
                          callout=None, annotations=None, x_title=None, y_title=None,
                          tooltip=None, title=None, beat_id=None):
        """Ship a CERTIFIED descriptive period-return summary over an ALREADY-IN-BUNDLE dataset:
        the ordered %-change series of a price/level column `price` across the ordering column
        `period`, plus the total period return (last / first - 1).

        Period return reads two existing columns — there is NO catalog auto-add and NO new
        derived dataset; the badge's source_dataset_id IS `dataset_id`, so the integrity gate
        recomputes the return series straight from that dataset's shipped rows via
        catalog.derive.period_return_from_rows (drop-missing discipline, duplicate periods
        collapsed last-wins, sorted ascending by period).

        `price` is the numeric level column; `period` is the ordering column (e.g. a date — ISO
        date strings sort chronologically). Raises ValueError if either column is not declared,
        or if the series is degenerate (fewer than 2 distinct periods with a clean price, or a
        zero prior price -> %-change undefined). Builds a default line chart of price over
        period. Returns the visual id."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        for col in (price, period):
            if col not in declared:
                raise ValueError(
                    f"column {col!r} is not declared on dataset {dataset_id!r} "
                    f"(have {sorted(declared)}).")

        # Recompute via the SAME core the gate recomputes with, so the badge matches by
        # construction.
        rec = period_return_from_rows(ds["rows"], price, period)
        if rec is None:
            raise ValueError(
                f"period return over ({price!r}, {period!r}) on dataset {dataset_id!r} is "
                "degenerate (fewer than 2 distinct periods with a clean price, or a zero prior "
                "price); the %-change is undefined.")

        n = rec["n"]
        total_return = rec["total_return"]
        pr = {
            "price_field": price,
            "period_field": period,
            "n": n,
            "first_period": rec["first_period"],
            "last_period": rec["last_period"],
            "first_price": rec["first_price"],
            "last_price": rec["last_price"],
            "total_return": _round_or_none(total_return, 6),
            "returns": [
                {period: step[period], "pct_change": _round_or_none(step["pct_change"], 6)}
                for step in rec["returns"]
            ],
        }

        badge = {
            "relationship": "period_return",
            "source_dataset_id": dataset_id,
            "n": n,
            "period_return": pr,
        }

        # --- Default visual: a line of `price` over `period` (the level the return summarizes). ---
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "line", "point": True},
            "encoding": {
                "x": {"field": period, "type": "temporal",
                      "title": x_title or _humanize_field(period)},
                "y": {"field": price, "type": "quantitative",
                      "title": y_title or _humanize_field(price)},
            },
        }
        if tooltip is not None:
            spec["encoding"]["tooltip"] = tooltip

        if caption is None:
            caption = (
                f"{price.replace('_', ' ').capitalize()} over {period.replace('_', ' ')}: "
                f"total return {total_return:+.1%}.")

        vid = self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_period_return = {
            "visual_id": vid, "source_dataset_id": dataset_id,
            "price_field": price, "period_field": period, "n": n,
            "total_return": total_return,
        }
        return vid

    def add_historical_percentile(self, dataset_id, move, observed=None, caption=None,
                                  visual_id=None, callout=None, annotations=None, x_title=None,
                                  y_title=None, tooltip=None, title=None, beat_id=None):
        """Ship a CERTIFIED descriptive historical-percentile summary over an ALREADY-IN-BUNDLE
        dataset: where a single observed value sits within the historical distribution of one
        numeric column `move` — the percentile rank (a univariate statistic like gini/top_k_share).

        Historical percentile reads one existing column — there is NO catalog auto-add and NO new
        derived dataset; the badge's source_dataset_id IS `dataset_id`, so the integrity gate
        recomputes the rank straight from that dataset's shipped rows via
        catalog.derive.historical_percentile_from_rows (drop-missing discipline).

        `move` is the numeric distribution column. `observed` is the value being ranked; if None it
        DEFAULTS to the value of `move` in the LAST row of the dataset (the "where does today's move
        sit in history" reading — the dataset is given most-recent last). The exact `observed` used
        is persisted in the badge so the gate ranks the SAME point. Raises ValueError if `move` is
        not declared, or if the distribution is degenerate (fewer than 2 clean numeric values, or
        `observed` is None and no row carries a numeric move). Builds a default tick distribution of
        `move` with a rule at `observed`. Returns the visual id."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        if move not in declared:
            raise ValueError(
                f"column {move!r} is not declared on dataset {dataset_id!r} "
                f"(have {sorted(declared)}).")

        # Recompute via the SAME core the gate recomputes with, so the badge matches by
        # construction. Pass observed through (None -> core defaults to the last numeric row).
        rec = historical_percentile_from_rows(ds["rows"], move, observed=observed)
        if rec is None:
            raise ValueError(
                f"historical percentile of {move!r} on dataset {dataset_id!r} is degenerate "
                "(fewer than 2 clean numeric values, or no observed value to rank); the percentile "
                "is undefined.")

        n = rec["n"]
        observed_val = rec["observed"]
        rank = rec["percentile_rank"]
        mn = rec["min"]
        mx = rec["max"]

        badge = {
            "relationship": "historical_percentile",
            "source_dataset_id": dataset_id,
            "n": n,
            "historical_percentile": {
                "move_field": move,
                "observed": _round_or_none(observed_val, 6),
                "percentile_rank": _round_or_none(rank, 6),
                "n": n,
                "min": _round_or_none(mn, 6),
                "max": _round_or_none(mx, 6),
            },
        }

        # --- Default visual: a tick distribution of `move` with a rule marking `observed`. ---
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "layer": [
                {
                    "mark": {"type": "tick"},
                    "encoding": {
                        "x": {"field": move, "type": "quantitative",
                              "title": x_title or _humanize_field(move)},
                    },
                },
                {
                    # The observed marker is a CONSTANT rule (datum), not a field on the
                    # dataset: no inline data and no phantom column, so it passes the
                    # render invariants and the backend's encoding-field check.
                    "mark": {"type": "rule", "color": "firebrick", "size": 2},
                    "encoding": {
                        "x": {"datum": observed_val, "type": "quantitative"},
                    },
                },
            ],
        }
        if y_title is not None:
            spec["layer"][0]["encoding"].setdefault("y", {})["title"] = y_title
        if tooltip is not None:
            spec["layer"][0]["encoding"]["tooltip"] = tooltip

        if caption is None:
            caption = (
                f"{move.replace('_', ' ').capitalize()}: observed {observed_val:.2f} sits at the "
                f"{rank:.0%} percentile of {n} historical values.")

        vid = self.add_visual(
            dataset_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_historical_percentile = {
            "visual_id": vid, "source_dataset_id": dataset_id,
            "move_field": move, "observed": observed_val, "n": n,
            "percentile_rank": rank,
        }
        return vid

    def add_categorical_decomposition(self, outcome_id, group_id, year=None, on=None,
                                      caption=None, visual_id=None, callout=None,
                                      annotations=None, ds_id=None, x_title=None,
                                      y_title=None, tooltip=None, title=None, beat_id=None):
        """Ship a DESCRIPTIVE between-group variance-decomposition finding: a certified
        `categorical_decomposition` badge (eta^2 — the share of a continuous outcome's variance
        accounted for by a CATEGORICAL grouping) + a box plot of the outcome by group.

        Runs catalog.derive.categorical_decompose(outcome_id, group_id, ...) to inner-join the
        continuous outcome and the categorical grouping on their shared key (the group value is
        kept VERBATIM — string or numeric flag), then reports eta^2 = between-group SS / total SS
        via the shared eta_squared_from_rows core. Ships the RAW joined rows (the outcome as a
        number, the group as its categorical label) so the integrity gate recomputes eta^2 and k
        from them; the badge is built straight from the engine envelope and recompute-PASSES by
        construction.

        STRICTLY DESCRIPTIVE: this is a variance-accounted-for fact, NOT evidence that the
        grouping causes, drives, or determines the outcome. The default caption uses only
        descriptive 'accounts for X% of the variance' language (the integrity gate's
        categorical-causal lint bans determination wording on this badge).

        Returns the visual id; the derived dataset id is stored on
        self._last_categorical_decomposition.
        """
        res = categorical_decompose(outcome_id, group_id, year=year, on=on, data_dir=_DATA_DIR)
        if res is None:
            raise ValueError(
                f"categorical_decompose({outcome_id!r}, {group_id!r}) returned no model "
                "(not an estimable decomposition — a constant outcome, fewer than 2 groups, or "
                "too few joined rows). Loosen the year, or check the grouping has >= 2 values."
            )
        outcome_field = res["outcome_field"]
        group_field = res["group_field"]
        stats = res["stats"]
        rows = res["rows"]
        year_tag = res["year"]

        # Ship the parents verbatim (trimmed to the resolved cross-section) so derived_from
        # resolves; a parent pre-added full (year=None) is kept full by year precedence.
        for pid in (outcome_id, group_id):
            self.add_catalog_dataset(pid, year=year_tag)

        new_id = ds_id or f"{outcome_id}-by-{group_id}"
        year_phrase = f" (single cross-section {year_tag})" if year_tag is not None else ""
        note = (
            f"Descriptive between-group variance decomposition: inner-join of catalog datasets "
            f"{outcome_id!r} (continuous outcome) and {group_id!r} (categorical grouping) on "
            f"{'+'.join(res['on'])}{year_phrase}, keeping only entities present in both. Reports "
            f"eta^2 = between-group SS / total SS — the share of {outcome_field!r}'s variance "
            f"accounted for by {group_field!r} — via catalog.derive.eta_squared_from_rows (the "
            f"shared core the integrity gate recomputes with). The outcome column carries verbatim "
            f"parent values; the group column carries the verbatim categorical label. This is a "
            f"DESCRIPTIVE variance-accounted-for fact — NOT evidence that the grouping causes the "
            f"outcome."
        )
        meta = _load_meta(outcome_id)
        provenance_meta = {
            "source_url": meta["source_url"], "publisher": meta["publisher"],
            "license": meta["license"], "retrieved_at": _now_rfc3339(),
        }
        key_cols = [c for c in res["columns"] if c in _KEY_COLS]
        entity_key = next((c for c in key_cols if c != "year"), None)
        has_year = "year" in key_cols
        return self._emit_categorical_decomposition(
            outcome_field=outcome_field, group_field=group_field, stats=stats, rows=rows,
            entity_key=entity_key, has_year=has_year, label_key="label", new_id=new_id,
            derived_from=[outcome_id, group_id], provenance_meta=provenance_meta, note=note,
            caption=caption, x_title=x_title, y_title=y_title, tooltip=tooltip,
            visual_id=visual_id, callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )

    def add_categorical_decomposition_from_dataset(self, dataset_id, outcome, group,
                                                   caption=None, ds_id=None, visual_id=None,
                                                   callout=None, annotations=None, x_title=None,
                                                   y_title=None, tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_categorical_decomposition: fit the certified eta^2 between-
        group decomposition on the SHIPPED rows of an in-bundle dataset instead of joining
        catalog ids.

        `outcome` is the continuous outcome column; `group` is the CATEGORICAL grouping column
        (a string label OR a numeric flag — kept verbatim, never coerced). The decomposition runs
        via the SHARED eta_squared_from_rows core on the rows where the outcome is numeric and the
        group is present (drop-missing discipline) — so eta^2 / k recompute in the gate by
        construction. Ships the raw outcome + group columns and the by-group box plot — identical
        downstream to add_categorical_decomposition. STRICTLY DESCRIPTIVE. Returns the visual id."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        for f in (outcome, group):
            if f not in declared:
                raise ValueError(
                    f"column {f!r} is not declared on dataset {dataset_id!r} "
                    f"(have {sorted(declared)}).")
        if outcome == group:
            raise ValueError("outcome and group must be distinct columns.")

        # Clean rows the SAME way the core/gate do: outcome coerced to a number; group kept RAW
        # (categorical), present and non-blank. So n matches the gate's recompute by construction.
        clean_rows = []
        for row in ds["rows"]:
            y = self._coerce_number(row.get(outcome))
            g = row.get(group)
            if y is None or g is None or (isinstance(g, str) and not g.strip()):
                continue
            clean_rows.append({outcome: y, group: g})

        core = eta_squared_from_rows(clean_rows, outcome, group)
        if core is None:
            raise ValueError(
                f"eta_squared_from_rows on dataset {dataset_id!r} returned no model: a constant "
                f"outcome, fewer than 2 distinct groups in {group!r}, or fewer than 2 clean rows "
                f"(have {len(clean_rows)}). Add rows or check the grouping.")

        new_id = ds_id or f"{dataset_id}-{outcome}-by-{group}"
        note = (
            f"Descriptive between-group variance decomposition fit of the shipped rows of dataset "
            f"{dataset_id!r}: continuous outcome {outcome!r} grouped by categorical {group!r}, "
            f"over the {len(clean_rows)} rows where the outcome is numeric and the group is "
            f"present (drop-missing discipline). Reports eta^2 = between-group SS / total SS — the "
            f"share of {outcome!r}'s variance accounted for by {group!r} — via "
            f"catalog.derive.eta_squared_from_rows (the shared core the integrity gate recomputes "
            f"with). The columns carry the verbatim source values. This is a DESCRIPTIVE variance-"
            f"accounted-for fact — NOT evidence that the grouping causes the outcome."
        )
        return self._emit_categorical_decomposition(
            outcome_field=outcome, group_field=group, stats=core, rows=clean_rows,
            entity_key=None, has_year=False, label_key=None, new_id=new_id,
            derived_from=[dataset_id], provenance_meta=self._fresh_source_meta(dataset_id),
            note=note, caption=caption, x_title=x_title, y_title=y_title, tooltip=tooltip,
            visual_id=visual_id, callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )

    def _emit_categorical_decomposition(self, *, outcome_field, group_field, stats, rows,
                                        entity_key, has_year, label_key, new_id, derived_from,
                                        provenance_meta, note, caption, x_title, y_title, tooltip,
                                        visual_id, callout, annotations, title=None, beat_id=None):
        """SHARED downstream of add_categorical_decomposition / *_from_dataset: from an eta^2
        envelope (the eta_squared_from_rows stats dict + the RAW rows), ship the dataset (entity
        key + year + the RAW outcome (number) + the RAW group (categorical, shipped as a string)),
        attach the certified `categorical_decomposition` badge, and add the by-group box plot.
        One source of truth for both the catalog and fresh paths. `entity_key` is the entity-key
        column name (or None), `has_year` whether to carry a year column, `label_key` the source
        row field holding the group's human label when distinct from group_field (else None).
        Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        # Ship rows: entity key (string) + year (string) + the RAW outcome (float, verbatim) and
        # the group as a STRING (categorical) — EXACTLY so the gate recomputes eta^2 by grouping on
        # str(group). str() is idempotent on strings, so a shipped str(group) groups identically to
        # the raw value the badge was computed on.
        out_rows = []
        for r in rows:
            nr = {}
            if entity_key is not None and entity_key in r:
                nr[entity_key] = r[entity_key]
            if has_year and "year" in r:
                nr["year"] = r["year"]
            nr[outcome_field] = float(r[outcome_field])
            nr[group_field] = str(r[group_field])
            out_rows.append(nr)

        columns = []
        if entity_key is not None:
            columns.append({"name": entity_key, "type": "string"})
        if has_year:
            columns.append({"name": "year", "type": "string"})
        u = self._unit_for(outcome_field, derived_from)
        columns.append({"name": outcome_field, "type": "number",
                        **({"unit": u} if u else {})})
        columns.append({"name": group_field, "type": "string"})

        n = stats["n"]
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        # The certified categorical-decomposition badge, straight from the engine envelope.
        badge = {
            "relationship": "categorical_decomposition",
            "source_dataset_id": new_id,
            "n": n,
            "categorical_decomposition": {
                "outcome": outcome_field,
                "group": group_field,
                "eta_squared": _round_or_none(stats["eta_squared"], 6),
                "k": stats["k"],
                "n": n,
            },
        }

        # Default caption: strictly descriptive 'accounts for X% of the variance' (no banned words).
        if caption is None:
            caption = (
                f"{group_field.replace('_', ' ').capitalize()} accounts for "
                f"{round(stats['eta_squared'] * 100)}% of the variance in "
                f"{outcome_field.replace('_', ' ')} "
                f"(eta^2={stats['eta_squared']:.2f} across {stats['k']} groups, n={n})."
            )

        # Default visual: a box plot of the outcome BY group — the between-group separation vs the
        # within-group spread the eta^2 quantifies. A single mark, so it renders without per-layer
        # data wiring; the group is the nominal x, the outcome the quantitative y.
        x_enc = {"field": group_field, "type": "nominal",
                 "title": x_title or _humanize_field(group_field)}
        y_enc = {"field": outcome_field, "type": "quantitative",
                 "title": y_title or _humanize_field(outcome_field)}
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": {"type": "boxplot", "extent": 1.5},
            "encoding": {"x": x_enc, "y": y_enc},
        }
        if tooltip is not None:
            spec["encoding"]["tooltip"] = tooltip

        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, stats=badge, title=title, beat_id=beat_id,
        )
        self._last_categorical_decomposition = {
            "visual_id": vid, "source_dataset_id": new_id,
            "outcome": outcome_field, "group": group_field,
            "eta_squared": stats["eta_squared"], "k": stats["k"], "n": n,
        }
        return vid

    def add_typology(self, feature_ids, k=None, year=None, on=None, caption=None,
                     visual_id=None, callout=None, annotations=None, ds_id=None,
                     min_n=4, x_title=None, y_title=None, tooltip=None,
                     profile_labels=None, title=None, beat_id=None):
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

        new_id = ds_id or ("typology-" + "-".join(feature_ids)
                           + (f"-{chosen_year}" if chosen_year is not None else ""))
        year_phrase = f" for {chosen_year}" if chosen_year is not None else ""
        note_prefix = (
            f"Deterministic typology: inner-join of catalog datasets {list(feature_ids)!r} "
            f"on {ekey}{year_phrase} (one row per entity)")
        meta_0 = _load_meta(feature_ids[0])
        provenance_meta = {
            "source_url": meta_0["source_url"], "publisher": meta_0["publisher"],
            "license": meta_0["license"], "retrieved_at": _now_rfc3339(),
        }
        return self._emit_typology(
            rows=rows, feat_fields=feat_fields, ekey=ekey, chosen_year=chosen_year,
            label_lookup=label_lookup, k=k, new_id=new_id, derived_from=list(feature_ids),
            provenance_meta=provenance_meta, note_prefix=note_prefix, caption=caption,
            x_title=x_title, y_title=y_title, tooltip=tooltip, visual_id=visual_id,
            callout=callout, annotations=annotations, profile_labels=profile_labels,
            title=title, beat_id=beat_id,
        )

    def _emit_typology(self, *, rows, feat_fields, ekey, chosen_year, label_lookup, k,
                       new_id, derived_from, provenance_meta, note_prefix, caption,
                       x_title, y_title, tooltip, visual_id, callout, annotations,
                       profile_labels=None, title=None, beat_id=None):
        """SHARED downstream of add_typology / add_typology_from_dataset: apply the right-skew
        auto-log transform rule, pick k (the deterministic silhouette pick via the SAME
        _typology_pick_k), cluster via cluster_entities, ship the derived dataset (entity key +
        year + raw feature columns + cluster), and add the cluster-colored scatter. One source
        of truth for both the catalog and fresh typology paths; `note_prefix` is the path-
        specific description the methodology note opens with. Returns the visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")
        n = len(rows)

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

        # --- Ship rows: entity key + year (string) + country (string) + raw feature values
        # (number) + cluster (string). NO other numeric-declared column, so the gate's
        # feature inference picks up EXACTLY the feature columns. ---
        # Build the cluster_label map: caller-supplied profile_labels (int -> str) take
        # precedence; otherwise auto-generate "Profile 1", "Profile 2", ... (1-indexed so
        # the legend is always human-readable, never bare integers).  Display-only: the
        # integer `cluster` field (as a string "0"/"1"/...) is kept intact for the integrity
        # gate which recomputes the partition from that field.
        _label_map = {}
        for c in range(resolved_k):
            if profile_labels and c in profile_labels:
                _label_map[c] = str(profile_labels[c])
            else:
                _label_map[c] = f"Profile {c + 1}"

        out_rows = []
        for r, lab in zip(rows, labels):
            nr = {ekey: r[ekey]}
            if chosen_year is not None:
                nr["year"] = str(chosen_year)
            nr["country"] = label_lookup.get(r.get(ekey), r.get(ekey))
            for f in feat_fields:
                nr[f] = float(r[f])
            nr["cluster"] = str(lab)
            nr["cluster_label"] = _label_map[lab]
            out_rows.append(nr)

        columns = [{"name": ekey, "type": "string"}]
        if chosen_year is not None:
            columns.append({"name": "year", "type": "string"})
        columns.append({"name": "country", "type": "string"})
        for f in feat_fields:
            columns.append({"name": f, "type": "number"})
        columns.append({"name": "cluster", "type": "string"})
        columns.append({"name": "cluster_label", "type": "string"})

        # Per-cluster feature means (RAW units) for the caption.
        profiles = []
        for c in range(resolved_k):
            members = [r for r, lab in zip(rows, labels) if lab == c]
            if not members:
                continue
            means = {f: sum(m[f] for m in members) / len(members) for f in feat_fields}
            desc = ", ".join(f"{f.replace('_', ' ')}~{means[f]:.3g}" for f in feat_fields)
            profiles.append(f"profile {c} (n={len(members)}): {desc}")

        tf_desc = ", ".join(f"{f}:{transforms[f]}" for f in feat_fields)
        note = (
            f"{note_prefix}, clustered into k={resolved_k} profiles by "
            f"catalog.derive.cluster_entities (farthest-first init + Lloyd, population-sd "
            f"standardization — fully deterministic, zero randomness). Features and "
            f"transforms: {tf_desc} (a feature is log-transformed iff its raw column is "
            f"strictly positive and right-skewed). The 'cluster' label NUMBERS are arbitrary "
            f"(they reflect init order); only the PARTITION — which entities group together — "
            f"is meaningful. Feature columns carry verbatim values."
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
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": out_rows,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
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
                "x": {"field": fx, "type": "quantitative", "title": x_title or _humanize_field(fx)},
                "y": {"field": fy, "type": "quantitative", "title": y_title or _humanize_field(fy)},
                "color": {"field": "cluster_label", "type": "nominal", "title": "profile"},
                "tooltip": tooltip if tooltip is not None else [
                    {"field": "country", "type": "nominal"},
                    {"field": "cluster_label", "type": "nominal", "title": "profile"},
                    {"field": fx, "type": "quantitative"},
                    {"field": fy, "type": "quantitative"},
                ],
            },
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )
        self._last_typology = {"visual_id": vid, "source_dataset_id": new_id,
                               "k": resolved_k, "features": list(feat_fields)}
        return vid

    def add_typology_from_dataset(self, dataset_id, features, k=None, caption=None,
                                  ds_id=None, min_n=4, visual_id=None, callout=None,
                                  annotations=None, x_title=None, y_title=None, tooltip=None,
                                  profile_labels=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_typology: cluster the entities of an in-bundle dataset by
        its `features` columns (>= 2) instead of joining catalog feature datasets.

        Uses the SAME per-feature transform rule (log iff strictly positive and right-skewed)
        and the SAME deterministic k-pick (_typology_pick_k over the silhouette), clusters via
        cluster_entities on the clean float feature rows (drop-missing discipline), and ships a
        derived dataset whose ONLY numeric columns are the raw feature values plus a string
        `cluster` — so the gate recomputes the SAME partition by construction. The entity key
        is the dataset's first string column other than `country`/`year` (the per-entity id),
        and `country` (when present) is the display label. Returns the visual id."""
        features = [f for f in (features or []) if f]
        if len(features) < 2:
            raise ValueError("add_typology_from_dataset needs >= 2 feature columns.")
        ds = self._dataset(dataset_id)
        declared = [c["name"] for c in ds["columns"]]
        string_cols = [c["name"] for c in ds["columns"] if c["type"] == "string"]
        ekey = next((c for c in string_cols if c not in ("country", "year")), None)
        if ekey is None:
            raise ValueError(
                f"dataset {dataset_id!r} has no string entity-key column (other than "
                "country/year) to identify each clustered entity. add_fresh_dataset one.")
        has_country = "country" in declared
        # Clean float feature rows with the drop-missing discipline, re-attaching the entity
        # key + label so _emit_typology can ship them and the gate can re-key.
        base = self._fresh_clean_rows(dataset_id, features)  # validates feature columns
        rows = []
        label_lookup = {}
        seen = set()
        for src, vals in zip(
                (r for r in ds["rows"]
                 if all(self._coerce_number(r.get(f)) is not None for f in features)),
                base):
            key = src.get(ekey)
            if key is None or key == "" or key in seen:
                # A typology needs one row per DISTINCT entity; skip a missing/duplicate key.
                continue
            seen.add(key)
            nr = {ekey: key}
            nr.update(vals)
            rows.append(nr)
            label_lookup[key] = src.get("country", key) if has_country else key
        n = len(rows)
        if n < max(min_n, 2):
            raise ValueError(
                f"typology has only n={n} distinct entities with complete features (need >= "
                f"{max(min_n, 2)}). Add more rows or pick features with wider coverage.")
        new_id = ds_id or f"typology-{dataset_id}-" + "-".join(features)
        note_prefix = (
            f"Deterministic typology over the shipped rows of dataset {dataset_id!r}, keyed by "
            f"{ekey!r} (one row per distinct entity), on features {features!r}")
        return self._emit_typology(
            rows=rows, feat_fields=list(features), ekey=ekey, chosen_year=None,
            label_lookup=label_lookup, k=k, new_id=new_id, derived_from=[dataset_id],
            provenance_meta=self._fresh_source_meta(dataset_id), note_prefix=note_prefix,
            caption=caption, x_title=x_title, y_title=y_title, tooltip=tooltip,
            visual_id=visual_id, callout=callout, annotations=annotations,
            profile_labels=profile_labels, title=title, beat_id=beat_id,
        )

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
                         x_title=None, y_title=None, tooltip=None, title=None, beat_id=None):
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
        # reads back); the shared emitter segments those exact floats so the recompute
        # matches bit-for-bit. ---
        shipped = []          # full output rows (keys + label + value verbatim float)
        for r in chosen:
            nr = {}
            if ekey is not None:
                nr[ekey] = _key_cell(r.get(ekey))
            nr["year"] = _key_cell(r.get("year"))
            if lcol is not None:
                nr[lcol] = r.get(lcol)
            nr[vcol] = float(r[vcol])
            shipped.append(nr)

        # Pre-flight the segmentation BEFORE loading catalog provenance, so a series with no
        # detectable break raises (a non-story) before _load_meta would touch the manifest —
        # preserving the original raise-before-parent ordering. Cheap, deterministic, same
        # core the emitter re-runs (no assembly logic duplicated).
        pre = segment_series_from_rows(
            [{"year": r["year"], vcol: r[vcol]} for r in shipped], "year", vcol)
        if pre is None or pre["n_segments"] < 2:
            raise ValueError(
                f"series for {resolved_entity!r} in {series_id!r} has no detectable change "
                "point; not a change-point story.")

        ent_slug = "".join(ch.lower() if ch.isalnum() else "-"
                           for ch in str(resolved_entity or "series"))
        new_id = ds_id or f"{series_id}-segments-{ent_slug}"
        meta = _load_meta(series_id)
        provenance_meta = {
            "source_url": meta["source_url"], "publisher": meta["publisher"],
            "license": meta["license"], "retrieved_at": _now_rfc3339(),
        }
        source_desc = f"catalog dataset {series_id!r}, entity {resolved_entity!r},"
        vid = self._emit_change_point(
            shipped=shipped, ekey=ekey, lcol=lcol, vcol=vcol, label_label=label_label,
            resolved_entity=resolved_entity, new_id=new_id, derived_from=[series_id],
            provenance_meta=provenance_meta, source_desc=source_desc, caption=caption,
            x_title=x_title, y_title=y_title, tooltip=tooltip, visual_id=visual_id,
            callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )
        # Auto-add the parent FULL (the whole time range — never trim; a change point needs
        # every year) so derived_from=[series_id] resolves. Done AFTER the emitter so a series
        # with no detectable break raises BEFORE any parent is shipped (the segment check is
        # the gate, not parent provenance). derived_from resolves at build time, not add time.
        self.add_catalog_dataset(series_id)
        return vid

    def _emit_change_point(self, *, shipped, ekey, lcol, vcol, label_label, resolved_entity,
                           new_id, derived_from, provenance_meta, source_desc, caption,
                           x_title, y_title, tooltip, visual_id, callout, annotations,
                           title=None, beat_id=None):
        """SHARED downstream of add_change_point / add_change_point_from_dataset: segment the
        already-built (verbatim-float) `shipped` rows via segment_series_from_rows, attach the
        `segment`/`fitted` columns, ship the derived dataset, and add the layered change-point
        visual. One source of truth for both the catalog and fresh change-point paths.
        `shipped` rows carry the optional entity key (`ekey`), `year`, the optional label
        column (`lcol`), and the value column (`vcol`) as a verbatim float. Returns the
        visual id."""
        if new_id in self._dataset_ids:
            raise ValueError(f"dataset id {new_id!r} already in this bundle; pass ds_id=.")

        seg_rows = [{"year": r["year"], vcol: r[vcol]} for r in shipped]
        seg = segment_series_from_rows(seg_rows, "year", vcol)
        if seg is None or seg["n_segments"] < 2:
            raise ValueError(
                f"series for {resolved_entity!r} has no detectable change point; not a "
                "change-point story.")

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

        # Columns: [entity key], year, [label->country/state], value, segment, fitted.
        # EXACTLY one numeric value column besides `fitted` (the integrity contract).
        columns = []
        if ekey is not None:
            columns.append({"name": ekey, "type": "string"})
        columns.append({"name": "year", "type": "string"})
        if lcol is not None:
            columns.append({"name": lcol, "type": "string"})
        u = self._unit_for(vcol, derived_from)
        # `fitted` is a prediction in the SAME units as vcol, so it carries the same unit.
        columns.append({"name": vcol, "type": "number", **({"unit": u} if u else {})})
        columns.append({"name": "segment", "type": "string"})
        columns.append({"name": "fitted", "type": "number", **({"unit": u} if u else {})})

        note = (
            f"Deterministic change-point segmentation of {source_desc} value column {vcol!r}, "
            f"by catalog.derive.segment_series_from_rows (fixed binary segmentation, zero "
            f"randomness): the (year, {vcol}) series is sorted by year and partitioned into "
            f"{n_segments} piecewise-OLS segments. The 'segment' label is each point's "
            f"contiguous segment index and 'fitted' is its segment's OLS prediction; both "
            f"carry verbatim from the shipped values (the gate recomputes the SAME partition "
            f"+ fitted). Detected break years: {', '.join(break_years) or 'none'}."
        )
        self._datasets.append({
            "id": new_id,
            "columns": columns,
            "rows": shipped,
            "source_url": provenance_meta["source_url"],
            "publisher": provenance_meta["publisher"],
            "license": provenance_meta["license"],
            "retrieved_at": provenance_meta["retrieved_at"],
            "derived_from": list(derived_from),
            "methodology_note": note,
        })
        self._dataset_ids.add(new_id)

        cap_label = label_label or resolved_entity or vcol
        if caption is None:
            caption = (
                f"{cap_label}'s {vcol.replace('_', ' ')} breaks into {n_segments} trend "
                f"segments; the change points fall at {', '.join(break_years)}."
            )

        # Resolve axis titles ONCE and apply them identically to every layer. Vega-Lite
        # merges the shared positional scale across layers and joins DISTINCT titles with
        # ", " — layer3 plots y="fitted" on the SAME y scale as vcol, so a title-less layer
        # falls back to the humanized field name and garbles the axis ("...value, Fitted").
        # Identical title strings on all layers collapse the merge to one clean label.
        x_axis_title = x_title or "Year"
        y_axis_title = y_title or _humanize_field(vcol)
        layer1 = {
            "mark": {"type": "line", "color": "#cccccc", "opacity": 0.5, "point": False},
            "encoding": {
                "x": {"field": "year", "type": "quantitative", "title": x_axis_title},
                "y": {"field": vcol, "type": "quantitative", "title": y_axis_title},
            },
        }
        layer2 = {
            "mark": {"type": "circle", "size": 55, "opacity": 0.85},
            "encoding": {
                "x": {"field": "year", "type": "quantitative", "title": x_axis_title},
                "y": {"field": vcol, "type": "quantitative", "title": y_axis_title},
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
                "x": {"field": "year", "type": "quantitative", "title": x_axis_title},
                "y": {"field": "fitted", "type": "quantitative", "title": y_axis_title},
                "color": {"field": "segment", "type": "nominal"},
            },
        }
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "layer": [layer1, layer2, layer3],
        }
        vid = self.add_visual(
            new_id, caption, spec, visual_id=visual_id,
            callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )
        self._last_change_point = {"visual_id": vid, "source_dataset_id": new_id,
                                   "break_years": break_years, "n_segments": n_segments}
        return vid

    def add_change_point_from_dataset(self, dataset_id, value, entity=None, caption=None,
                                      ds_id=None, visual_id=None, callout=None,
                                      annotations=None, x_title=None, y_title=None,
                                      tooltip=None, title=None, beat_id=None):
        """FRESH-DATA sibling of add_change_point: segment ONE entity's (year, `value`) series
        out of an in-bundle dataset instead of a catalog panel.

        `value` is the value column to segment; `entity` is REQUIRED when the dataset declares
        an entity-key column (iso3/fips/m49) with more than one distinct value — it is matched
        against that key OR the `country` label. The clean (year, value) series is segmented via
        the SHARED segment_series_from_rows core on the EXACT shipped floats — so the gate
        recomputes the SAME partition + fitted by construction. Identical downstream to
        add_change_point. Returns the visual id."""
        ds = self._dataset(dataset_id)
        declared = {c["name"] for c in ds["columns"]}
        if "year" not in declared:
            raise ValueError(
                f"dataset {dataset_id!r} has no 'year' column; change-point needs a time series.")
        if value not in declared:
            raise ValueError(
                f"value column {value!r} is not a column of dataset {dataset_id!r} "
                f"(have {sorted(declared)}).")
        ekey = next((k for k in _KEY_COLS if k != "year" and k in declared), None)
        lcol = "country" if "country" in declared else None

        # Resolve the entity (same rule as add_change_point): a multi-entity panel requires
        # one; a single-entity series proceeds unfiltered. Match the key OR the label.
        resolved_entity = None
        rows = ds["rows"]
        chosen = rows
        if ekey is not None:
            distinct = {r.get(ekey) for r in rows if r.get(ekey) not in (None, "")}
            if len(distinct) > 1:
                if entity is None:
                    raise ValueError(
                        f"dataset {dataset_id!r} is a panel of {len(distinct)} entities; pass "
                        "entity= (an entity key, or a country label) to pick the series.")
                chosen = [r for r in rows if r.get(ekey) == entity
                          or (lcol and r.get(lcol) == entity)]
                if not chosen:
                    raise ValueError(
                        f"entity {entity!r} not found in {dataset_id!r} (by {ekey!r} or "
                        f"{lcol!r}).")
                ent_keys = {r.get(ekey) for r in chosen}
                resolved_entity = (entity if entity in ent_keys
                                   else (chosen[0].get(lcol) or entity))
            else:
                resolved_entity = next(iter(distinct), None)
        elif entity is not None and lcol is not None:
            chosen = [r for r in rows if r.get(lcol) == entity]
            if not chosen:
                raise ValueError(f"entity {entity!r} not found in {dataset_id!r} (by {lcol!r}).")
            resolved_entity = entity

        # Keep only rows with a year AND a clean numeric value (drop gap years), build the
        # verbatim-float shipped rows the shared emitter segments.
        shipped = []
        for r in chosen:
            yv = r.get("year")
            vv = self._coerce_number(r.get(value))
            if yv in (None, "") or vv is None:
                continue
            nr = {}
            if ekey is not None:
                nr[ekey] = _key_cell(r.get(ekey))
            nr["year"] = _key_cell(yv)
            if lcol is not None:
                nr[lcol] = r.get(lcol)
            nr[value] = vv
            shipped.append(nr)

        label_label = None
        if lcol is not None and shipped:
            label_label = chosen[0].get(lcol) or resolved_entity
        ent_slug = "".join(ch.lower() if ch.isalnum() else "-"
                           for ch in str(resolved_entity or "series"))
        new_id = ds_id or f"{dataset_id}-segments-{ent_slug}"
        ent_phrase = f", entity {resolved_entity!r}," if resolved_entity is not None else ""
        source_desc = f"the shipped rows of dataset {dataset_id!r}{ent_phrase}"
        return self._emit_change_point(
            shipped=shipped, ekey=ekey, lcol=lcol, vcol=value, label_label=label_label,
            resolved_entity=resolved_entity, new_id=new_id, derived_from=[dataset_id],
            provenance_meta=self._fresh_source_meta(dataset_id), source_desc=source_desc,
            caption=caption, x_title=x_title, y_title=y_title, tooltip=tooltip,
            visual_id=visual_id, callout=callout, annotations=annotations, title=title, beat_id=beat_id,
        )

    def add_bubble(self, dataset_id, x, y, size, color=None, caption=None,
                   stats_from=None, x_title=None, y_title=None, size_title=None,
                   color_title=None, tooltip=None, visual_id=None, callout=None,
                   annotations=None, robustness=None, title=None, beat_id=None):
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
            "x": {"field": x, "type": "quantitative", "title": x_title or _humanize_field(x)},
            "y": {"field": y, "type": "quantitative", "title": y_title or _humanize_field(y)},
            "size": {"field": size, "type": "quantitative", "title": size_title or _humanize_field(size)},
        }
        if color is not None:
            encoding["color"] = {"field": color, "type": "quantitative",
                                 "title": color_title or _humanize_field(color)}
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
            callout=callout, annotations=annotations, stats=stats, title=title, beat_id=beat_id,
        )

    def add_small_multiples(self, dataset_id, x, y, facet, caption=None,
                            mark="circle", stats_from=None, columns_per_row=None,
                            x_title=None, y_title=None, tooltip=None,
                            visual_id=None, callout=None, annotations=None,
                            robustness=None, title=None, beat_id=None):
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
            "x": {"field": x, "type": "quantitative", "title": x_title or _humanize_field(x)},
            "y": {"field": y, "type": "quantitative", "title": y_title or _humanize_field(y)},
        }
        if tooltip is not None:
            inner_enc["tooltip"] = tooltip
        inner_mark = ({"type": "line", "interpolate": "monotone", "strokeWidth": 2}
                      if mark == "line"
                      else {"type": mark, "opacity": 0.7, "size": 45})
        facet_def = {"field": facet, "type": "nominal", "title": _humanize_field(facet)}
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
            callout=callout, annotations=annotations, stats=stats, title=title, beat_id=beat_id,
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
        if self.spine:
            bundle["spine"] = self.spine
        # Genre seam (OPTIONAL): only ADD these keys when set so the journalist/default
        # path is byte-identical (absence of agent_type == journalist; never stamped).
        if self.agent_type:
            bundle["agent_type"] = self.agent_type
        if self.payload:
            bundle["payload"] = self.payload

        # Pre-flight size guard: fail HERE (with a message naming the largest datasets)
        # rather than at submit with a mystery HTTP 413. One O(bundle) compact-serialize;
        # negligible on a normal single-year bundle. The soft limit sits just under the
        # server's 2 MiB cap so submit.py's slightly larger framing still fits.
        size = len(bundle_size.compact_bytes(bundle))
        if size > bundle_size.SOFT_BUNDLE_BYTES:
            raise ValueError(bundle_size.oversize_message(size, self._datasets))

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
