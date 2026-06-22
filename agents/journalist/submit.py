#!/usr/bin/env python3
"""submit.py — Validate a Story bundle and POST it to the DataViz API.

Usage:
    python3 agents/journalist/submit.py [--dry-run] [--strict] [--api-base URL] <bundle.json>

The gate, in order: schema/structural -> statistical-integrity (fatal blocks) -> red-team
editorial critic (always runs, ADVISORY/non-fatal: surfaced but never blocks) -> narrative-arc
advisories (non-fatal) -> size cap. Only schema/integrity/size can block a submission.

Options:
    --dry-run    Validate only; skip the POST. Exits nonzero on validation failure.
    --strict     Promote integrity WARNINGS to fatal (they will block submission). Does NOT
                 promote the red-team critic — it stays advisory in submit regardless.
    --beat       Fragment self-certify (implies validate-only): run ONLY numeric integrity +
                 structural coherence on a single-beat (partial) bundle, skipping every story-
                 level check (schema envelope, genre editorial, arc-length, red-team critique).
                 For a fanned-out researcher to certify one beat's numbers before handoff.
    --api-base URL  Override the API_BASE env var. When an api base is known (flag or env),
                 dry-run fetches GET {api_base}/api/schema and validates against the RUNNING
                 binary's embedded schema — so a green dry-run can't disagree with the live
                 POST. Falls back to the repo schema file if the fetch fails (server down /
                 old binary without the route). The live POST uses this same base.

Environment variables:
    API_BASE     Base URL of the API server  (default: http://localhost:8080)
    AUTH_TOKEN   Bearer token for the API    (required unless --dry-run)

Exit codes:
    0  Validation passed (and POST succeeded unless --dry-run).
    1  Validation failed or POST returned a non-2xx status.
"""

import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Attempt to import jsonschema; fall back to structural checks if unavailable.
# ---------------------------------------------------------------------------
try:
    import jsonschema
    _HAS_JSONSCHEMA = True
except ImportError:
    _HAS_JSONSCHEMA = False

# Make the repo root importable so `from core import ...` / `from agents.journalist import ...`
# resolve when this entrypoint is run as `python3 agents/journalist/submit.py` (which puts
# agents/journalist/, not the repo root, on sys.path).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Statistical-integrity gate (stdlib-only). Numeric-integrity layer (genre-neutral, now under
# core/): recompute/badge-match, provenance, n-consistency, transforms. Called DIRECTLY and
# stays genre-blind — only the editorial layer below is routed through the genre seam.
from core import integrity
from core import coherence

# Genre-neutral registry (core/) + the journalist's self-registration (agents/journalist/).
# Importing agents.journalist.genre registers the journalist Genre on import, so resolve()
# below can return it. The genre owns BOTH the required-top-level envelope and the editorial-
# checks hook (causation-language, hypothesis-before-correlation, robustness-nudge); submit.py
# no longer hard-codes either. The journalist's total gate is the UNION of integrity (numeric,
# called directly) + the genre's editorial checks — composed in run_integrity_report below so no
# finding is dropped, and byte-identical to the prior direct editorial_journalist call.
from core import genre as genre_core
# Register the known genres so resolve() finds them in the submit path. Each genre
# package self-registers its Genre on import (journalist is the default; market-research
# is a sibling genre whose payload_validator runs in structural_validate). Importing both
# here keeps resolve("market-research") working locally — key-free, no POST needed.
import agents.journalist.genre  # noqa: F401 — import for the self-registration side effect
import agents.market_research.genre  # noqa: F401 — register the market-research genre too
import agents.industry_forecaster.genre  # noqa: F401 — register the industry-forecaster genre

# Red-team editorial critic — the "hostile editor" sibling to the integrity gate. WIRED IN
# below so it ALWAYS runs as part of submit (it used to be opt-in: only the agent voluntarily
# running the CLI / the tests invoked it, so a forgetful agent shipped with ZERO red-team
# gating). Its findings are SURFACED on every submit but are warn-tier ADVISORY here: the critic
# is a guide, not a hard wall (the integrity gate is what blocks fabrication), so a legitimate
# story is never hard-failed by an editorial nudge. Journalist-genre only (its checks read the
# journalist envelope); for other genres we skip it.
from agents.journalist import critique

# Shared POST-size guard (single source of truth; genre-neutral, now under core/).
from core import bundle_size

# Genre-neutral per-report workspace sidecar (core/). After a successful POST we copy
# the certified bundle into reports/<slug>/ and finalize its manifest — best-effort, so
# a sidecar hiccup never undoes a submission that already reached the API.
from core import report_workspace


# ---------------------------------------------------------------------------
# Schema path (relative to the repo root)
# ---------------------------------------------------------------------------
_SCHEMA_PATH = Path(__file__).parent.parent.parent / "schema" / "story.schema.json"

# ---------------------------------------------------------------------------
# POST size cap. The API server rejects a body over 2 MiB
# (internal/api/api.go: http.MaxBytesReader(... 2<<20)) with HTTP 413. We check
# the serialized size BEFORE the POST — and in --dry-run — so the agent catches
# an oversized bundle during self-validation, with a friendly message naming the
# largest datasets, instead of a mystery 413. The constants, sizing, serialized-
# size measure, and over-cap message all live in the shared bundle_size leaf
# module imported above — the single source of truth, also used by build_bundle.py.
# ---------------------------------------------------------------------------


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Structural / cross-field validators
# (These run regardless of whether jsonschema is available.)
# ---------------------------------------------------------------------------

# Top-level required fields are now GENRE-DRIVEN: resolved from the bundle's
# `agent_type` via core's registry (absent => journalist). The canonical journalist
# list lives ONCE in agents/journalist/genre.JOURNALIST_REQUIRED_TOP_LEVEL — this is
# the single source of truth. `articles` is intentionally NOT in it: the journalism-
# specific narrative field is OPTIONAL (a non-journalist bundle can omit it), while
# every data-integrity / cross-field rule below stays strict.
#
# REQUIRED_TOP_LEVEL is kept as a backward-compatible alias (some tests reference
# submit.REQUIRED_TOP_LEVEL) bound to the registered journalist genre's list, so the
# definition lives in exactly one place. structural_validate resolves per-bundle.
REQUIRED_TOP_LEVEL = list(genre_core.resolve(genre_core.DEFAULT_AGENT_TYPE).required_top_level)

REQUIRED_DATASET_FIELDS = ["id", "columns", "rows", "source_url", "publisher", "license", "retrieved_at"]
REQUIRED_COLUMN_FIELDS  = ["name", "type"]
REQUIRED_VISUAL_FIELDS  = ["id", "dataset_id", "caption", "vega_lite", "title", "provenance"]
REQUIRED_ARTICLE_FIELDS = ["title", "url", "publisher", "published_at"]

VALID_COLUMN_TYPES = {"number", "string", "date"}
VALID_STATUSES     = {"draft", "published"}
SLUG_PATTERN_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-")

# Annotation type -> required keys. Mirrors schema rule (5) in schema/story.schema.json
# (sync with the Annotation oneOf there and internal/validate/validate.go). Structural
# fallback so the annotation-enum contract is enforced even when jsonschema is absent.
ANNOTATION_REQUIRED_KEYS = {
    "point": ("x", "y", "text"),
    "x-threshold": ("value",),
    "y-threshold": ("value",),
    "x-band": ("start", "end"),
    "y-band": ("start", "end"),
}


def _is_rfc3339(s) -> bool:
    """Accept any string that Python's fromisoformat can parse as a datetime."""
    if not isinstance(s, str):
        return False
    # Normalise trailing Z
    s = s.replace("Z", "+00:00")
    try:
        datetime.fromisoformat(s)
        return True
    except ValueError:
        return False


def _collect_encoding_fields(node, out: list) -> None:
    """Walk a vega_lite spec collecting every encoding 'field' (recursively across
    layer/facet/concat/spec). Mirrors the Go validator. Skips transform blocks."""
    if isinstance(node, dict):
        for key, val in node.items():
            if key == "transform":
                continue
            if key in ("encoding", "facet"):
                _collect_channel_fields(val, out)
            else:
                _collect_encoding_fields(val, out)
    elif isinstance(node, list):
        for item in node:
            _collect_encoding_fields(item, out)


def _collect_channel_fields(node, out: list) -> None:
    if isinstance(node, dict):
        f = node.get("field")
        if isinstance(f, str) and f:
            out.append(f)
        for key, val in node.items():
            if key == "field":
                continue
            _collect_channel_fields(val, out)
    elif isinstance(node, list):
        for item in node:
            _collect_channel_fields(item, out)


def _collect_transform_outputs(node, out: set) -> None:
    """Collect field names synthesized by vega_lite transforms (calculate/fold/
    aggregate/joinaggregate/window 'as', fold defaults, lookup from.fields)."""
    if isinstance(node, dict):
        steps = node.get("transform")
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict):
                    continue
                as_val = step.get("as")
                if isinstance(as_val, str) and as_val:
                    out.add(as_val)
                elif isinstance(as_val, list):
                    out.update(a for a in as_val if isinstance(a, str) and a)
                for op_key in ("aggregate", "joinaggregate", "window"):
                    ops = step.get(op_key)
                    if isinstance(ops, list):
                        for op in ops:
                            if isinstance(op, dict) and isinstance(op.get("as"), str) and op["as"]:
                                out.add(op["as"])
                if "fold" in step and "as" not in step:
                    out.update(("key", "value"))
                frm = step.get("from")
                if isinstance(frm, dict) and isinstance(frm.get("fields"), list):
                    out.update(f for f in frm["fields"] if isinstance(f, str) and f)
        for val in node.values():
            _collect_transform_outputs(val, out)
    elif isinstance(node, list):
        for item in node:
            _collect_transform_outputs(item, out)


VALID_MODEL_TRANSFORMS = {"raw", "log"}


def _validate_stats_model(stats, prefix: str) -> list[str]:
    """Structural validation of the regression (model) badge on a Visual's stats.

    Mirrors the existing bivariate stats discipline (the schema permits; structural +
    integrity layers enforce cross-field rules). Rules:
      * relationship=='regression'  => 'model' object is REQUIRED;
      * model.predictors            => non-empty array; each item needs a non-empty
                                       'name', a numeric 'beta_std', and a 'transform' in
                                       {raw, log};
      * model.n (when present)      => must equal stats.n (the badge-level n) when both
                                       are present.
    The integrity gate recomputes the numbers; this only checks shape/consistency so a
    malformed badge fails fast with a clear message. Returns a list of error strings."""
    errors: list[str] = []
    if not isinstance(stats, dict):
        return errors  # no stats badge -> nothing to validate here

    relationship = stats.get("relationship")
    model = stats.get("model")

    if relationship == "regression" and not isinstance(model, dict):
        errors.append(
            f"{prefix}: relationship=='regression' requires a 'model' object "
            "(outcome + predictors + r2 + n)."
        )
    if model is None:
        return errors
    if not isinstance(model, dict):
        errors.append(f"{prefix}.model must be an object.")
        return errors

    outcome = model.get("outcome")
    if not isinstance(outcome, str) or not outcome.strip():
        errors.append(f"{prefix}.model.outcome must be a non-empty column name.")

    if not isinstance(model.get("r2"), (int, float)) or isinstance(model.get("r2"), bool):
        errors.append(f"{prefix}.model.r2 must be a number.")

    preds = model.get("predictors")
    if not isinstance(preds, list) or len(preds) < 1:
        errors.append(f"{prefix}.model.predictors must be a non-empty array.")
    else:
        for j, p in enumerate(preds):
            pprefix = f"{prefix}.model.predictors[{j}]"
            if not isinstance(p, dict):
                errors.append(f"{pprefix} is not an object.")
                continue
            pname = p.get("name")
            if not isinstance(pname, str) or not pname.strip():
                errors.append(f"{pprefix}.name must be a non-empty column name.")
            beta = p.get("beta_std")
            if not isinstance(beta, (int, float)) or isinstance(beta, bool):
                errors.append(f"{pprefix}.beta_std must be a number.")
            transform = p.get("transform")
            if transform not in VALID_MODEL_TRANSFORMS:
                errors.append(
                    f"{pprefix}.transform must be one of "
                    f"{sorted(VALID_MODEL_TRANSFORMS)}, got {transform!r}."
                )

    model_n = model.get("n")
    if not isinstance(model_n, int) or isinstance(model_n, bool) or model_n < 1:
        errors.append(f"{prefix}.model.n must be a positive integer.")
    else:
        badge_n = stats.get("n")
        if (isinstance(badge_n, int) and not isinstance(badge_n, bool)
                and badge_n != model_n):
            errors.append(
                f"{prefix}.model.n={model_n} does not match stats.n={badge_n}; the "
                "regression's observation count must equal the badge n."
            )

    return errors


def structural_validate(bundle: dict) -> list[str]:
    """Run structural and cross-field checks. Returns a list of error strings."""
    errors = []

    # --- top-level required fields (genre-driven) ---
    # Resolve the genre from the bundle's agent_type (absent => journalist) and use
    # ITS required-top-level set. Same fields as before for journalist/absent bundles,
    # so behavior is byte-identical; a future genre supplies its own envelope.
    genre = genre_core.resolve(bundle.get("agent_type") if isinstance(bundle, dict) else None)
    for field in genre.required_top_level:
        if field not in bundle:
            errors.append(f"Missing top-level field: '{field}'")

    # --- genre-specific structural payload checks (genre-driven) ---
    # If the resolved genre declares a payload_validator (e.g. market-research's
    # validate_market_research_payload), run it on the bundle and fold ITS error
    # strings into the structural error list — this makes the genre's payload shape
    # authoritative in the local (key-free) submit path. The journalist genre has no
    # payload_validator (None => no-op), so journalist behavior is byte-identical.
    if genre.payload_validator is not None:
        errors.extend(genre.payload_validator(bundle))

    if errors:
        # Can't safely continue without the basics
        return errors

    # --- slug ---
    slug = bundle.get("slug", "")
    if not isinstance(slug, str) or not slug:
        errors.append("'slug' must be a non-empty string.")
    else:
        if not all(c in SLUG_PATTERN_CHARS for c in slug):
            errors.append(f"'slug' contains invalid characters (must match ^[a-z0-9]+(-[a-z0-9]+)*$): {slug!r}")
        if slug.startswith("-") or slug.endswith("-") or "--" in slug:
            errors.append(f"'slug' has invalid hyphen placement: {slug!r}")

    # --- title, dek ---
    for field in ("title", "dek"):
        v = bundle.get(field)
        if not isinstance(v, str) or not v.strip():
            errors.append(f"'{field}' must be a non-empty string.")

    # --- topic_tags ---
    tags = bundle.get("topic_tags")
    if not isinstance(tags, list):
        errors.append("'topic_tags' must be an array.")

    # --- status ---
    status = bundle.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}.")

    # --- published_at ---
    pat = bundle.get("published_at")
    if pat is not None and not _is_rfc3339(pat):
        errors.append(f"'published_at' must be an RFC3339 string or null, got {pat!r}.")

    # --- datasets ---
    datasets = bundle.get("datasets")
    if not isinstance(datasets, list) or len(datasets) < 1:
        errors.append("'datasets' must be a non-empty array.")
        datasets = []

    dataset_ids = set()
    dataset_column_names: dict[str, set] = {}

    for i, ds in enumerate(datasets):
        prefix = f"datasets[{i}]"
        if not isinstance(ds, dict):
            errors.append(f"{prefix} is not an object.")
            continue

        for field in REQUIRED_DATASET_FIELDS:
            if field not in ds or ds[field] is None:
                errors.append(f"{prefix}: missing or null required field '{field}'.")
            elif field in ("source_url", "publisher", "license") and (not isinstance(ds[field], str) or not ds[field].strip()):
                errors.append(f"{prefix}.{field} must be a non-empty string.")

        ds_id = ds.get("id")
        if not isinstance(ds_id, str) or not ds_id:
            errors.append(f"{prefix}: 'id' must be a non-empty string.")
        elif ds_id in dataset_ids:
            errors.append(f"{prefix}: duplicate dataset id {ds_id!r}.")
        else:
            dataset_ids.add(ds_id)

        # retrieved_at must be RFC3339
        rat = ds.get("retrieved_at")
        if rat is not None and not _is_rfc3339(rat):
            errors.append(f"{prefix}: 'retrieved_at' must be an RFC3339 string, got {rat!r}.")

        # source_url basic check
        src = ds.get("source_url", "")
        if isinstance(src, str) and src and not (src.startswith("http://") or src.startswith("https://")):
            errors.append(f"{prefix}: 'source_url' does not look like an http/https URL: {src!r}.")

        # columns
        cols = ds.get("columns")
        col_names: set[str] = set()
        if not isinstance(cols, list) or len(cols) < 1:
            errors.append(f"{prefix}: 'columns' must be a non-empty array.")
        else:
            for j, col in enumerate(cols):
                cprefix = f"{prefix}.columns[{j}]"
                if not isinstance(col, dict):
                    errors.append(f"{cprefix} is not an object.")
                    continue
                for cf in REQUIRED_COLUMN_FIELDS:
                    if cf not in col:
                        errors.append(f"{cprefix}: missing field '{cf}'.")
                ctype = col.get("type")
                if ctype not in VALID_COLUMN_TYPES:
                    errors.append(f"{cprefix}: 'type' must be one of {sorted(VALID_COLUMN_TYPES)}, got {ctype!r}.")
                cname = col.get("name")
                if isinstance(cname, str) and cname:
                    if cname in col_names:
                        errors.append(f"{cprefix}: duplicate column name {cname!r}.")
                    col_names.add(cname)

        if ds_id:
            dataset_column_names[ds_id] = col_names

        # rows must be a list
        rows = ds.get("rows")
        if not isinstance(rows, list):
            errors.append(f"{prefix}: 'rows' must be an array.")

    # --- derived_from cross-field: ids must resolve to other datasets (not self),
    #     and a derived dataset must carry a methodology_note. ---
    for i, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            continue
        derived = ds.get("derived_from")
        if not derived:
            continue
        prefix = f"datasets[{i}]"
        if not isinstance(derived, list):
            errors.append(f"{prefix}: 'derived_from' must be an array.")
            continue
        note = ds.get("methodology_note")
        if not isinstance(note, str) or not note.strip():
            errors.append(f"{prefix}: 'derived_from' is set but 'methodology_note' is missing/empty.")
        for parent in derived:
            if parent == ds.get("id"):
                errors.append(f"{prefix}: 'derived_from' lists the dataset itself ({parent!r}).")
            elif parent not in dataset_ids:
                errors.append(
                    f"{prefix}: 'derived_from' references {parent!r} which is not a "
                    f"dataset id in this story (available: {sorted(dataset_ids)})."
                )

    # --- visuals ---
    visuals = bundle.get("visuals")
    if not isinstance(visuals, list) or len(visuals) < 1:
        errors.append("'visuals' must be a non-empty array.")
        visuals = []

    visual_ids = set()
    for i, vis in enumerate(visuals):
        vprefix = f"visuals[{i}]"
        if not isinstance(vis, dict):
            errors.append(f"{vprefix} is not an object.")
            continue

        for field in REQUIRED_VISUAL_FIELDS:
            if field not in vis:
                errors.append(f"{vprefix}: missing required field '{field}'.")

        vis_id = vis.get("id")
        if not isinstance(vis_id, str) or not vis_id:
            errors.append(f"{vprefix}: 'id' must be a non-empty string.")
        elif vis_id in visual_ids:
            errors.append(f"{vprefix}: duplicate visual id {vis_id!r}.")
        else:
            visual_ids.add(vis_id)

        # Cross-field: dataset_id must resolve
        ds_id = vis.get("dataset_id")
        if isinstance(ds_id, str) and ds_id:
            if ds_id not in dataset_ids:
                errors.append(
                    f"{vprefix}: 'dataset_id' {ds_id!r} does not match any dataset id "
                    f"in this story (available: {sorted(dataset_ids)})."
                )
            else:
                # Cross-field: every encoding field (recursively, across layers/
                # facets/concats) must be a dataset column OR a transform output.
                vl = vis.get("vega_lite")
                if isinstance(vl, dict):
                    col_names = dataset_column_names.get(ds_id, set())
                    transform_outputs: set = set()
                    _collect_transform_outputs(vl, transform_outputs)
                    allowed = col_names | transform_outputs
                    enc_fields: list = []
                    _collect_encoding_fields(vl, enc_fields)
                    for field_name in enc_fields:
                        if field_name not in allowed:
                            errors.append(
                                f"{vprefix}.vega_lite encoding: field {field_name!r} not "
                                f"found in dataset {ds_id!r} columns nor produced by a "
                                f"transform (columns: {sorted(col_names)})."
                            )

        # caption
        cap = vis.get("caption")
        if not isinstance(cap, str) or not cap.strip():
            errors.append(f"{vprefix}: 'caption' must be a non-empty string.")

        # vega_lite must be an object
        vl = vis.get("vega_lite")
        if not isinstance(vl, dict):
            errors.append(f"{vprefix}: 'vega_lite' must be an object.")

        # stats.model structural checks (cross-field rules the integrity gate then
        # recomputes). Bivariate (pearson_r) validation is unchanged; this only adds the
        # regression badge contract: relationship=='regression' requires a model;
        # predictors must be a non-empty array of {name,beta_std,transform(enum)}; and
        # model.n (when present) must equal the badge-level stats.n.
        errors += _validate_stats_model(vis.get("stats"), f"{vprefix}.stats")

        # annotations (OPTIONAL): when present, each must carry a known type and the
        # required keys for that type. Structural fallback for schema rule (5) so the
        # annotation-enum contract holds even when jsonschema is absent.
        anns = vis.get("annotations")
        if isinstance(anns, list):
            for k, ann in enumerate(anns):
                aprefix = f"{vprefix}.annotations[{k}]"
                if not isinstance(ann, dict):
                    continue  # skip non-dict annotations gracefully
                atype = ann.get("type")
                if atype not in ANNOTATION_REQUIRED_KEYS:
                    errors.append(
                        f"{aprefix}: 'type' must be one of "
                        f"{sorted(ANNOTATION_REQUIRED_KEYS)}, got {atype!r}."
                    )
                    continue
                missing = [
                    key for key in ANNOTATION_REQUIRED_KEYS[atype]
                    if ann.get(key) is None
                ]
                if missing:
                    errors.append(
                        f"{aprefix}: annotation type {atype!r} requires "
                        f"{list(ANNOTATION_REQUIRED_KEYS[atype])}; missing/null key(s): {missing}."
                    )

    # --- articles (OPTIONAL: journalism-specific narrative envelope) ---
    # Absent is fine (a non-journalist bundle omits it). When PRESENT it must be
    # a well-formed array of articles — the data-shape rules stay strict.
    articles = bundle.get("articles")
    if articles is None:
        articles = []
    if not isinstance(articles, list):
        errors.append("'articles' must be an array.")
    else:
        for i, art in enumerate(articles):
            aprefix = f"articles[{i}]"
            if not isinstance(art, dict):
                errors.append(f"{aprefix} is not an object.")
                continue
            for field in REQUIRED_ARTICLE_FIELDS:
                if field not in art or (isinstance(art[field], str) and not art[field].strip()):
                    errors.append(f"{aprefix}: missing or empty required field '{field}'.")
            pub_at = art.get("published_at")
            if pub_at is not None and not _is_rfc3339(pub_at):
                errors.append(f"{aprefix}: 'published_at' must be an RFC3339 string, got {pub_at!r}.")

    return errors


def _mark_type(vega_lite: dict) -> str:
    """Best-effort extraction of a spec's top-level mark type (string or {type})."""
    if not isinstance(vega_lite, dict):
        return ""
    mark = vega_lite.get("mark")
    if isinstance(mark, str):
        return mark
    if isinstance(mark, dict) and isinstance(mark.get("type"), str):
        return mark["type"]
    # Layered/concat specs have no top-level mark; peek at the first child mark.
    for key in ("layer", "concat", "hconcat", "vconcat"):
        children = vega_lite.get(key)
        if isinstance(children, list):
            for child in children:
                mt = _mark_type(child)
                if mt:
                    return mt
    spec = vega_lite.get("spec")
    if isinstance(spec, dict):
        return _mark_type(spec)
    return ""


def advisory_notes(bundle: dict) -> list[str]:
    """Non-fatal narrative-arc nudges. These NEVER affect the exit code — a valid
    bundle stays valid. They coach the agent toward a coherent story (directive 7 in
    agents/journalist/PROMPT.md): an ordered 3-5 beat arc on one throughline, not a chart dump."""
    notes: list[str] = []
    if not isinstance(bundle, dict):
        return notes

    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []

    # --- arc length: 3-5 ordered beats ---
    n_vis = len(visuals)
    if n_vis < 3:
        notes.append(
            f"Only {n_vis} visual(s). A story is an ordered 3-5 beat arc "
            "(establish -> decompose -> relate -> consequence), not one or two charts. "
            "Add beats that each introduce a NEW dimension, or drop the topic if the "
            "data can't sustain an arc."
        )
    # A 3-7 beat arc is acceptable; only 8+ visuals reads as padding. Raw visual
    # count alone is a weak signal, so set the bar high to avoid crying wolf on a
    # legitimately structured 6- or 7-beat arc.
    elif n_vis > 7:
        notes.append(
            f"{n_vis} visuals — likely padded. A tight arc beats a ramble; cut any beat "
            "that doesn't advance the single throughline."
        )

    # --- the 'relate' beat usually needs a cross-dataset join ---
    has_derived = any(
        isinstance(ds, dict) and ds.get("derived_from") for ds in datasets
    )
    # A non-derived dataset carrying a non-empty methodology_note is documented
    # in-bundle synthesis (e.g. a fresh join shipped as a single table via
    # core/bundle_builder.add_fresh_dataset). Such a story already did real
    # synthesis, so the derived_from nudge would be redundant bloat — only fire
    # when there's neither a derived_from dataset NOR a documented one.
    has_documented_synthesis = has_derived or any(
        isinstance(ds, dict) and isinstance(ds.get("methodology_note"), str)
        and ds.get("methodology_note").strip()
        for ds in datasets
    )
    if len(datasets) < 2:
        notes.append(
            f"Only {len(datasets)} dataset(s). An arc that 'relates' two metrics needs a "
            "second independently-sourced series and a derived_from join. Single-dataset "
            "stories rarely clear the throughline bar."
        )
    elif not has_documented_synthesis:
        notes.append(
            "No dataset has 'derived_from'. The highest-value beat relates two metrics on "
            "a shared key via a derived (inner-join) dataset plotted as a scatter — "
            "consider adding it."
        )

    # --- chart variety / visual rhythm across beats ---
    mark_types = [_mark_type(v.get("vega_lite", {})) for v in visuals if isinstance(v, dict)]
    concrete = [m for m in mark_types if m]
    if len(concrete) >= 3 and len(set(concrete)) == 1:
        notes.append(
            f"All {len(concrete)} visuals use the same mark ('{concrete[0]}'). Vary chart "
            "types across beats (line/map/heatmap/scatter) so the page has rhythm and each "
            "beat reads as a distinct step."
        )

    # --- captions as the prose-free spine ---
    captions = [
        v.get("caption", "") for v in visuals
        if isinstance(v, dict) and isinstance(v.get("caption"), str)
    ]
    thin = [c for c in captions if len(c.strip()) < 15]
    if thin:
        notes.append(
            f"{len(thin)} caption(s) are very short. Each caption is a beat's factual "
            "spine — state the computed number or named extreme it shows (still no prose, "
            "no causation)."
        )
    nonempty = [c.strip() for c in captions if c.strip()]
    if len(nonempty) != len(set(nonempty)):
        notes.append(
            "Duplicate captions detected. Each beat should report a DIFFERENT fact; "
            "repeating a caption signals two beats showing the same thing."
        )

    # --- unused datasets: flag any dataset not reachable from a visual ---
    # Build the set of dataset ids directly referenced by visuals.
    directly_visualized: set[str] = set()
    for v in visuals:
        if isinstance(v, dict) and isinstance(v.get("dataset_id"), str):
            directly_visualized.add(v["dataset_id"])

    # Expand transitively via derived_from: any dataset whose id appears in the
    # derived_from list of a *reachable* dataset is also reachable (it feeds a
    # visualized derived dataset and therefore earns its place in the bundle).
    # Iterate to a fixed point so multi-hop chains resolve correctly.
    reachable: set[str] = set(directly_visualized)
    changed = True
    while changed:
        changed = False
        for ds in datasets:
            if not isinstance(ds, dict):
                continue
            ds_id = ds.get("id")
            if ds_id in reachable:
                for parent in (ds.get("derived_from") or []):
                    if isinstance(parent, str) and parent not in reachable:
                        reachable.add(parent)
                        changed = True

    all_dataset_ids = [
        ds.get("id") for ds in datasets
        if isinstance(ds, dict) and isinstance(ds.get("id"), str)
    ]
    unused = [did for did in all_dataset_ids if did not in reachable]
    if unused:
        listed = ", ".join(f"'{d}'" for d in unused)
        notes.append(
            f"Unused dataset(s) {listed} are not referenced by any visual (directly or "
            "via derived_from). Remove them or wire them into a visual — unused datasets "
            "are dead weight and can be phantom sources for caption figures that never "
            "appear in any rendered chart."
        )

    return notes


def run_integrity_report(bundle: dict, strict: bool) -> bool:
    """Run the statistical-integrity gate and print a readable report section.

    Returns True if the bundle passes the gate (no fatal findings), False otherwise.
    Schema/structural validation is expected to have already passed — this is the
    correctness layer that sits on top of it. With strict=True, warnings are promoted
    to fatal. A bad bundle never reaches the API: fatal findings block submit.

    The journalist's total gate is the UNION of the numeric-integrity layer (integrity, now
    genre-neutral, called directly) and the resolved genre's editorial layer (for the journalist:
    causation-language, hypothesis-before-correlation, robustness-nudge). Both produce
    integrity.Finding instances (the editorial hook via the supplied factory), so they report and
    block identically — preserving the exact set of findings the single integrity gate raised
    before those checks were split out. The editorial layer is routed through genre.editorial_checks
    so a non-journalist genre supplies its own (or none); for journalist/absent agent_type this is
    byte-identical to the prior direct editorial_journalist call."""
    findings = integrity.run_integrity_checks(bundle)
    findings += coherence.run_coherence_checks(bundle)
    genre = genre_core.resolve(bundle.get("agent_type") if isinstance(bundle, dict) else None)
    if genre.editorial_checks is not None:
        findings += genre.editorial_checks(bundle, integrity.Finding)

    fatal = [f for f in findings if f.is_fatal(strict)]
    warn  = [f for f in findings if not f.is_fatal(strict)]

    print("\nINTEGRITY CHECKS")
    print(f"  pearson math: {integrity.pearson_source()}")
    print(f"  model recompute: {integrity.model_core_source()}")
    if not findings:
        print("  Clean — no statistical-integrity findings.")
        return True

    if fatal:
        print(f"\n  INTEGRITY FAILED — {len(fatal)} fatal finding(s):\n")
        for f in fatal:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    x [{f.check}]{loc}: {f.message}")
    if warn:
        label = "warning(s)" + (" (use --strict to promote to fatal)" if not strict else "")
        print(f"\n  {len(warn)} {label}:\n")
        for f in warn:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ~ [{f.check}]{loc}: {f.message}")

    return len(fatal) == 0


def verify_beat(bundle: dict, strict: bool = False) -> tuple[bool, list]:
    """Self-certify a SINGLE BEAT's evidence as a FRAGMENT, not a full story.

    A fanned-out researcher subagent runs this on its one-beat (partial) bundle BEFORE
    handing it to the orchestrator, so the numbers are certified at the source. The mode
    runs ONLY the two layers that make sense for a fragment:

      * numeric INTEGRITY (integrity.run_integrity_checks) — badge recompute/match,
        per-visual provenance, n-consistency: the "a number you did not compute is prose"
        gate, identical to full submit.
      * structural COHERENCE (coherence.run_coherence_checks) — a strict no-op unless the
        fragment carries a one-beat `spine`, in which case a dangling visual.beat_id is fatal.

    It deliberately SKIPS every story-level requirement that only makes sense for a complete
    story: the genre editorial checks, the 3-5 beat arc-length advisories, the red-team
    critique, and any hard need for finding/expectation/articles/full-arc schema. A fragment
    legitimately has one visual and no articles.

    Returns (ok, findings): ok is True iff no FATAL finding under `strict` (integrity fatals;
    coherence dangling-beat). Warnings never fail unless --strict, reusing the same
    Finding.is_fatal(strict) strict-promotion semantics as run_integrity_report."""
    findings = integrity.run_integrity_checks(bundle)
    findings += coherence.run_coherence_checks(bundle)
    fatal = [f for f in findings if f.is_fatal(strict)]
    return len(fatal) == 0, findings


def run_beat_report(bundle: dict, strict: bool) -> bool:
    """Validate-only fragment self-check: run verify_beat and print its findings in the
    EXISTING integrity-report style (reuse the formatter — do not duplicate it). Returns
    True if the fragment passes (no fatal findings)."""
    ok, findings = verify_beat(bundle, strict)
    fatal = [f for f in findings if f.is_fatal(strict)]
    warn  = [f for f in findings if not f.is_fatal(strict)]

    print("\nBEAT SELF-CERTIFY (fragment: integrity + coherence; story-level checks skipped)")
    print(f"  pearson math: {integrity.pearson_source()}")
    print(f"  model recompute: {integrity.model_core_source()}")
    if not findings:
        print("  Clean — no fragment-integrity findings.")
        return True

    if fatal:
        print(f"\n  BEAT FAILED — {len(fatal)} fatal finding(s):\n")
        for f in fatal:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    x [{f.check}]{loc}: {f.message}")
    if warn:
        label = "warning(s)" + (" (use --strict to promote to fatal)" if not strict else "")
        print(f"\n  {len(warn)} {label}:\n")
        for f in warn:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ~ [{f.check}]{loc}: {f.message}")

    return ok


def run_critique_report(bundle: dict) -> None:
    """Run the red-team "hostile editor" critic and print its findings — NON-FATAL.

    This is the wiring that makes critique.run_critique_checks part of EVERY submit instead
    of an opt-in CLI the agent had to remember to run. The critic attacks the scoring.md axes
    (Novelty / Timeliness / Non-circularity / Synthesis) and emits severity-tagged Findings.
    Here every critique finding is treated as a WARN-tier ADVISORY: it is SURFACED loudly so
    the agent sees it on every run, but it does NOT block submission — mirroring the narrative-
    arc advisories. Rationale: the critic is a guide, not a hard wall (the integrity gate is the
    thing that hard-blocks fabrication), and wiring it as fatal would risk blocking legitimate
    stories. The critic's own --strict CLI flag still exists for an agent that wants the strict
    self-check; submit deliberately keeps it advisory. Returns None — never affects exit status.

    Journalist-genre only: the checks read the journalist envelope (finding/dek/visuals), so for
    a non-journalist genre we skip the pass rather than emit spurious findings.
    """
    agent_type = bundle.get("agent_type") if isinstance(bundle, dict) else None
    # Default/absent agent_type == journalist (see core/genre.resolve). Only run the critic
    # for the journalist genre; other genres have no scoring.md axes to attack.
    if agent_type not in (None, "journalist"):
        return

    findings = critique.run_critique_checks(bundle)

    print("\nRED-TEAM CRITIQUE (hostile editor — advisory, non-fatal)")
    print("  Attacks the scoring.md axes: Novelty / Timeliness / Non-circularity / Synthesis.")
    if not findings:
        print("  Clean — the finding survived the red-team pass. No editorial findings.")
        return

    # Group by severity for readable output, but NONE of these block: the whole pass is advisory
    # in submit. (--strict at the critique CLI is the opt-in path that promotes warns to fatal.)
    strong = [f for f in findings if f.severity in ("fatal", "warn")]
    soft   = [f for f in findings if f.severity == "advisory"]
    print(f"\n  {len(findings)} editorial finding(s) (advisory; do NOT block submission):\n")
    for f in strong:
        loc = f" @ {f.where}" if f.where else ""
        print(f"    ! [{f.check}]{loc}: {f.message}")
    for f in soft:
        loc = f" @ {f.where}" if f.where else ""
        print(f"    ~ [{f.check}]{loc}: {f.message}")
    print("\n  These do not block submission. Address them so the finding survives a hostile editor.")


def jsonschema_validate(bundle: dict, schema: dict) -> list[str]:
    """Validate bundle against the JSON Schema using the jsonschema library."""
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)
    validator = validator_cls(schema)
    errs = []
    for error in validator.iter_errors(bundle):
        path = " -> ".join(str(p) for p in error.absolute_path) if error.absolute_path else "(root)"
        errs.append(f"[schema] {path}: {error.message}")
    return errs


def validate(bundle: dict, schema: dict, schema_source: str = "") -> tuple[bool, list[str]]:
    """Run all validations. Returns (passed, list_of_errors)."""
    errors = []

    if _HAS_JSONSCHEMA:
        against = f" against {schema_source}" if schema_source else ""
        print(f"  jsonschema library available — running full JSON Schema validation{against}.")
        errors += jsonschema_validate(bundle, schema)
    else:
        print("  jsonschema library not available — running structural + genre payload checks only.")
        print("  ⚠ SCHEMA NOT VALIDATED (jsonschema not installed) — structural + genre payload checks only; exit 0 here does NOT mean full-schema-validated.")

    print("  Running cross-field / structural checks.")
    errors += structural_validate(bundle)

    return (len(errors) == 0), errors


def fetch_live_schema(api_base: str) -> dict | None:
    """GET {api_base}/api/schema — the JSON Schema the running binary actually enforces.

    "Green means green": validating dry-run against THIS (not just the repo file) catches a
    stale-binary skew where the repo schema changed but the deployed binary embeds an older
    snapshot — so a green dry-run can't disagree with the live POST. Best-effort: any failure
    (server down, or an old binary with no /api/schema route → 404) returns None so the caller
    falls back to the repo-file schema. Never raises — dry-run must not hard-crash on this.
    """
    url = f"{api_base.rstrip('/')}/api/schema"
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"  ⚠ live schema fetch {url} → HTTP {e.code} {e.reason} "
              "(old binary without /api/schema?) — falling back to repo schema file.")
    except (urllib.error.URLError, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        print(f"  ⚠ could not reach {url} ({reason}) — falling back to repo schema file.")
    except (ValueError, json.JSONDecodeError) as e:
        print(f"  ⚠ live schema at {url} was not valid JSON ({e}) — falling back to repo schema file.")
    return None


def post_bundle(bundle_json: str, api_base: str, auth_token: str) -> None:
    url = f"{api_base.rstrip('/')}/api/stories"
    data = bundle_json.encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {auth_token}",
        },
    )
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read().decode("utf-8")
            print(f"\nPOST {url}")
            print(f"Status: {resp.status} {resp.reason}")
            print(f"Response: {body}")
            if resp.status not in (200, 201):
                sys.exit(1)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"\nPOST {url}")
        print(f"Status: {e.code} {e.reason}")
        print(f"Response: {body}")
        if e.code == 413:
            # The body exceeded the server's 2 MiB cap. Re-parse what we sent so we can
            # name the largest datasets and point at the single-year fix (no mystery 413).
            print("\nPOST BODY TOO LARGE (HTTP 413):")
            try:
                print(bundle_size.oversize_message(len(data), json.loads(bundle_json).get("datasets", [])))
            except (ValueError, TypeError):
                print(
                    "  ship a single-year cross-section: pass year= to the builder helper, "
                    "or add_catalog_dataset(id, year=YYYY)."
                )
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"\nFailed to connect to {url}: {e.reason}")
        sys.exit(1)


def finalize_workspace(bundle: dict, reports_root: str | None = None) -> None:
    """Best-effort: record a just-submitted bundle in its reports/<slug>/ workspace.

    Genre-neutral — works for any agent_type (the helper reads slug/title/agent_type
    off the bundle). Wrapped so a sidecar failure prints a warning but never changes
    submit's exit status: the bundle already reached the API, and losing the workspace
    record must not look like a failed submission.
    """
    try:
        root = report_workspace.finalize_on_submit(bundle, reports_root=reports_root)
        print(f"\nWorkspace finalized: {root}")
    except Exception as e:  # noqa: BLE001 — sidecar is best-effort; submit already succeeded
        print(f"\n[warn] could not finalize report workspace: {e}", file=sys.stderr)


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    strict = "--strict" in args
    beat = "--beat" in args

    # --api-base <url>: explicit API base, overriding the API_BASE env var. Used for the
    # live POST AND (in --dry-run) to fetch the running binary's embedded schema so dry-run
    # validates against exactly what the binary enforces. Parse + strip it from args.
    api_base_flag = None
    if "--api-base" in args:
        i = args.index("--api-base")
        if i + 1 >= len(args):
            print("ERROR: --api-base requires a URL argument", file=sys.stderr)
            sys.exit(1)
        api_base_flag = args[i + 1]
        del args[i:i + 2]

    args = [a for a in args if a not in ("--dry-run", "--strict", "--beat")]

    if not args:
        print(__doc__)
        sys.exit(1)

    bundle_path = args[0]

    # Load bundle
    try:
        bundle = load_json(bundle_path)
    except FileNotFoundError:
        print(f"ERROR: bundle file not found: {bundle_path}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: invalid JSON in {bundle_path}: {e}", file=sys.stderr)
        sys.exit(1)

    # --beat: fragment self-certification. Implies validate-only (never POST), and runs ONLY
    # the integrity + coherence layers that make sense for a single-beat FRAGMENT — no schema/
    # structural story envelope, no genre editorial, no arc-length, no red-team critique. Lets
    # a fanned-out researcher subagent certify its beat's numbers before handing off.
    if beat:
        print(f"Verifying beat fragment: {bundle_path}\n")
        ok = run_beat_report(bundle, strict)
        if not ok:
            print("\nBEAT GATE BLOCKED — fix the fatal finding(s) above before handoff.")
            sys.exit(1)
        print("\n[beat] Fragment self-certified. Done.")
        sys.exit(0)

    # Resolve the API base (flag overrides env). Used for the live POST below and — when an
    # api base is known — to fetch the running binary's schema so dry-run can validate against
    # exactly what the binary enforces ("green means green").
    api_base = api_base_flag or os.environ.get("API_BASE", "http://localhost:8080")

    # Schema source: prefer the LIVE binary's embedded schema (so a green dry-run can't
    # disagree with the live POST over a stale-binary skew); fall back to the repo file.
    schema = None
    schema_source = None
    if api_base:
        live = fetch_live_schema(api_base)
        if live is not None:
            schema = live
            schema_source = f"LIVE binary schema at {api_base.rstrip('/')}/api/schema"
    if schema is None:
        try:
            schema = load_json(str(_SCHEMA_PATH))
            schema_source = f"repo schema file ({_SCHEMA_PATH})"
        except FileNotFoundError:
            print(f"ERROR: schema not found at {_SCHEMA_PATH}", file=sys.stderr)
            sys.exit(1)

    print(f"Validating: {bundle_path}")
    print(f"Schema:     {schema_source}")
    if _HAS_JSONSCHEMA:
        print(f"jsonschema: {jsonschema.__version__}")
    print()

    passed, errors = validate(bundle, schema, schema_source)

    if errors:
        print(f"\nVALIDATION FAILED — {len(errors)} error(s):\n")
        for err in errors:
            print(f"  - {err}")
        print()
        sys.exit(1)

    print("\nVALIDATION PASSED")
    print(f"  slug:    {bundle.get('slug')}")
    print(f"  title:   {bundle.get('title')}")
    print(f"  status:  {bundle.get('status')}")
    print(f"  datasets: {len(bundle.get('datasets', []))}")
    print(f"  visuals:  {len(bundle.get('visuals', []))}")
    print(f"  articles: {len(bundle.get('articles', []))}")

    # Statistical-integrity gate — runs AFTER schema/structural validation, on both
    # --dry-run and live submit. Fatal findings block submit exactly like a schema
    # failure ("a bad bundle never reaches the API"). --strict promotes warnings.
    integrity_ok = run_integrity_report(bundle, strict)
    if not integrity_ok:
        print("\nINTEGRITY GATE BLOCKED SUBMISSION — fix the fatal finding(s) above.")
        sys.exit(1)

    # Red-team editorial critic — ALWAYS runs as part of submit (no longer opt-in). Surfaced
    # but advisory: it never blocks, so a legitimate story is not hard-failed by an editorial
    # nudge. Runs on both --dry-run and live submit, after the integrity gate.
    run_critique_report(bundle)

    # Narrative-arc advisories — non-fatal coaching, never blocks a valid bundle.
    notes = advisory_notes(bundle)
    if notes:
        print(f"\nNARRATIVE ADVISORIES — {len(notes)} note(s) (non-fatal; bundle is still valid):\n")
        for note in notes:
            print(f"  ~ {note}")
        print("\n  These do not block submission. Address them to strengthen the story arc.")

    # Size gate — runs on --dry-run too, so the agent catches an oversized bundle during
    # self-validation rather than only at submit (mystery HTTP 413). Treated as a validation
    # failure: a bundle over the server's 2 MiB cap can never be POSTed successfully.
    body_size = bundle_size.serialized_post_bytes(bundle)
    if body_size > bundle_size.SOFT_BUNDLE_BYTES:
        print(f"\nSIZE GATE BLOCKED SUBMISSION — bundle exceeds the {bundle_size.MAX_BUNDLE_BYTES / (1 << 20):.0f} MiB API POST cap:\n")
        print(bundle_size.oversize_message(body_size, bundle.get("datasets", [])))
        sys.exit(1)

    if dry_run:
        print("\n[dry-run] Skipping POST. Done.")
        sys.exit(0)

    # Live submit. Reuse the already-resolved api_base (--api-base flag, else API_BASE env)
    # so the POST hits exactly the binary whose schema we validated against above.
    auth_token = os.environ.get("AUTH_TOKEN", "")

    if not auth_token:
        print(
            "\nERROR: AUTH_TOKEN environment variable is not set.\n"
            "Set it to the bearer token configured on the server, or use --dry-run to skip the POST.",
            file=sys.stderr,
        )
        sys.exit(1)

    # POST the in-memory bundle that was actually validated — NOT bytes re-read
    # from disk. Re-reading would reopen a TOCTOU gap where the file could change
    # (or be swapped) between validation and submission, letting an unvalidated
    # payload reach the API. Serializing the parsed object guarantees the bytes we
    # send are exactly what passed schema + integrity above.
    bundle_json = json.dumps(bundle)

    post_bundle(bundle_json, api_base, auth_token)

    # POST succeeded (post_bundle exits non-zero otherwise). Persist the certified
    # bundle + manifest into the report's workspace sidecar. Best-effort by design.
    finalize_workspace(bundle)


if __name__ == "__main__":
    main()
