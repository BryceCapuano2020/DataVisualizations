#!/usr/bin/env python3
"""derive.py — first-class SYNTHESIS primitives for the story agent.

join.py answers "do A and B move together?" (one pairwise Pearson r). This module is
the next analytic layer: the moves the agent kept improvising by hand in throwaway
scripts — multi-way joins, normalized/derived metrics, and the marquee one,
**controlling for a confounder** — turned into named operations that print
copy-paste-ready numbers and emit a *derived dataset* (rows + columns) the agent can
ship straight into a bundle. It is stdlib-only and reuses catalog/join.py's pure-Python
Pearson and its duplicate-key guard so the integrity gate recomputes identical numbers.

Importable API (other agents reuse this):

    from catalog.derive import (
        multi_join, per_capita, ratio, index_to_base, residualize
    )

Each builder returns a dict with at least:
    {
      "on":     [str, ...],     # join keys used (multi_join) / key cols carried (derived)
      "columns":[str, ...],     # column names of the derived rows, in order
      "rows":   [ {col: value, ...}, ... ],   # the derived dataset (ship these)
      "n":      int,            # number of derived rows
      ...op-specific fields (e.g. "stats" for residualize)...
    }

CLI (consistent with join.py's ergonomics; numbers print copy-paste-ready):

    python3 catalog/derive.py multi-join  <id_a> <id_b> <id_c> [...]  [--on k1,k2]
    python3 catalog/derive.py per-capita  <id_x> <id_pop>            [--value-x col]
    python3 catalog/derive.py ratio       <id_x> <id_y>             [--label name]
    python3 catalog/derive.py index-to-base <id_x> --base-year 1965 [--by iso3]
    python3 catalog/derive.py residualize <id_outcome> <id_predictor> <id_control>

Add --json to any subcommand for the full derived dataset as JSON.

Stdlib only.
"""

import csv
import json
import math
import sys
from pathlib import Path

# Reuse join.py's catalog I/O, key detection, and the EXACT Pearson the integrity
# gate recomputes against. Falls back to a local copy only if the import layout
# differs in the scheduled env (mirrors integrity.py's defensive import).
try:
    from catalog.join import (
        _read_tidy, _value_columns, _join_keys, _pearson, KEY_COLS, LABEL_COLS,
        DEFAULT_DATA_DIR,
    )
except Exception:  # pragma: no cover - path/layout fallback
    HERE = Path(__file__).resolve().parent
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from catalog.join import (
        _read_tidy, _value_columns, _join_keys, _pearson, KEY_COLS, LABEL_COLS,
        DEFAULT_DATA_DIR,
    )


# ---------------------------------------------------------------------------
# Shared helpers.
# ---------------------------------------------------------------------------

def _resolve_value(headers, eid, requested):
    """Pick the value column for a dataset: the requested one (validated) or the
    first non-key column. Raises a clear ValueError on a bad request."""
    vals = _value_columns(headers)
    if requested:
        if requested not in headers:
            raise ValueError(
                f"value column {requested!r} not in {eid!r} (columns: {headers})"
            )
        return requested
    if not vals:
        raise ValueError(f"{eid!r} has no value column (only key columns: {headers})")
    return vals[0]


def _index_unique(eid, rows, keys, value_col):
    """Index a dataset's rows by their join-key tuple, mapping to the float value of
    `value_col`. Raises on a duplicate join key (same guard as join.py: a non-unique
    CSV silently collapses to last-write-wins and yields a confident-but-wrong stat)."""
    out = {}
    dupes = []
    for r in rows:
        try:
            kt = tuple(r[k] for k in keys)
            val = float(r[value_col])
        except (ValueError, TypeError, KeyError):
            continue
        if kt in out:
            dupes.append(kt)
        out[kt] = val
    if dupes:
        raise ValueError(
            f"Dataset {eid!r} has {len(dupes)} duplicate join key(s) "
            f"(e.g. {dupes[:5]!r}). A non-unique CSV produces a wrong derived value — "
            "deduplicate the source before deriving."
        )
    return out


def _label_for(headers, rows_by_key, keys):
    """Best-effort human label per key tuple from a country/state column, for plotting."""
    return None  # labels are attached by the caller when it has the row dicts


# ---------------------------------------------------------------------------
# Multi-way inner join (3+ datasets on a shared key).
# ---------------------------------------------------------------------------

def multi_join(ids, on=None, values=None, data_dir=None):
    """Inner-join 3+ catalog datasets on a shared key. Preserves join.py's duplicate-key
    guard on every input. Returns a derived dataset whose rows each carry one value
    column per input dataset (named by dataset id, '-'->'_' so they are valid field
    names), plus the join-key columns and a 'label'.

    ids:    list of >= 2 catalog dataset ids (>= 3 is the intended use; 2 is allowed and
            mirrors join.py).
    on:     explicit join keys; default = auto shared key across ALL inputs.
    values: optional list parallel to ids giving the value column for each; default each
            dataset's first value column.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    if not isinstance(ids, (list, tuple)) or len(ids) < 2:
        raise ValueError("multi_join needs at least 2 dataset ids")
    if values is not None and len(values) != len(ids):
        raise ValueError("--values must have one entry per dataset id")

    loaded = []  # (id, headers, rows)
    for eid in ids:
        headers, rows = _read_tidy(eid, data_dir)
        loaded.append((eid, headers, rows))

    # Determine the shared join key. If not given, auto-detect across ALL inputs:
    # the intersection of each pair's key set is the key columns common to all.
    if on:
        keys = on
    else:
        keys = _join_keys(loaded[0][1], loaded[1][1])
        for _, h, _r in loaded[2:]:
            keys = [k for k in keys if k in h]
        if not keys:
            raise ValueError(
                "No shared join key across all datasets: "
                + "; ".join(f"{eid}:{h}" for eid, h, _ in loaded)
            )
    for eid, headers, _ in loaded:
        for k in keys:
            if k not in headers:
                raise ValueError(f"join key {k!r} missing from {eid!r}")

    # Resolve and validate a value column per input (with dup-key guard per input).
    field_names = []  # output column name per input
    indices = []      # key-tuple -> float, per input
    for i, (eid, headers, rows) in enumerate(loaded):
        vcol = _resolve_value(headers, eid, values[i] if values else None)
        idx = _index_unique(eid, rows, keys, vcol)
        indices.append(idx)
        field_names.append(_safe_field(eid))

    # Capture a label column from the first input that has one.
    label_col = None
    label_lookup = {}
    for eid, headers, rows in loaded:
        lc = next((c for c in ("country", "state") if c in headers), None)
        if lc:
            label_col = lc
            for r in rows:
                try:
                    label_lookup[tuple(r[k] for k in keys)] = r.get(lc, "")
                except (KeyError, TypeError):
                    continue
            break

    # Inner-join: keep only keys present in EVERY input.
    common = set(indices[0])
    for idx in indices[1:]:
        common &= set(idx)

    out_rows = []
    for kt in sorted(common):
        row = {k: v for k, v in zip(keys, kt)}
        for fn, idx in zip(field_names, indices):
            row[fn] = idx[kt]
        row["label"] = label_lookup.get(kt, "")
        out_rows.append(row)

    columns = list(keys) + field_names + (["label"] if label_col else [])
    return {
        "ids": list(ids),
        "on": keys,
        "value_fields": field_names,
        "columns": columns,
        "rows": out_rows,
        "n": len(out_rows),
    }


def _safe_field(eid):
    """A catalog id -> a valid, stable column/field name (hyphens to underscores)."""
    return eid.replace("-", "_")


# ---------------------------------------------------------------------------
# Derived metrics: per_capita, ratio/per_dollar, index_to_base.
# ---------------------------------------------------------------------------

def per_capita(id_x, id_pop, value_x=None, value_pop=None, on=None, data_dir=None,
               out_field="per_capita"):
    """Derive X per person: X / population, inner-joined on the shared key.

    Returns a derived dataset with the join keys, the raw X and pop values, and the
    `out_field` = X/pop. Skips rows where population is zero (undefined)."""
    res = multi_join([id_x, id_pop], on=on,
                     values=[value_x, value_pop] if (value_x or value_pop) else None,
                     data_dir=data_dir)
    fx, fp = res["value_fields"]
    rows = []
    for r in res["rows"]:
        pop = r[fp]
        if pop == 0:
            continue
        nr = dict(r)
        nr[out_field] = r[fx] / pop
        rows.append(nr)
    cols = res["on"] + [fx, fp, out_field] + (["label"] if "label" in res["columns"] else [])
    return {
        "op": "per_capita", "ids": [id_x, id_pop], "on": res["on"],
        "numerator_field": fx, "denominator_field": fp, "out_field": out_field,
        "columns": cols, "rows": rows, "n": len(rows),
    }


def ratio(id_x, id_y, value_x=None, value_y=None, on=None, data_dir=None,
          out_field="ratio"):
    """Derive X / Y (e.g. oil per $ GDP — an 'oil intensity'), inner-joined on the
    shared key. Skips rows where Y is zero (undefined)."""
    res = multi_join([id_x, id_y], on=on,
                     values=[value_x, value_y] if (value_x or value_y) else None,
                     data_dir=data_dir)
    fx, fy = res["value_fields"]
    rows = []
    for r in res["rows"]:
        y = r[fy]
        if y == 0:
            continue
        nr = dict(r)
        nr[out_field] = r[fx] / y
        rows.append(nr)
    cols = res["on"] + [fx, fy, out_field] + (["label"] if "label" in res["columns"] else [])
    return {
        "op": "ratio", "ids": [id_x, id_y], "on": res["on"],
        "numerator_field": fx, "denominator_field": fy, "out_field": out_field,
        "columns": cols, "rows": rows, "n": len(rows),
    }


# per_dollar is just a named ratio (X per $ of Y) — alias for caption clarity.
def per_dollar(id_x, id_dollars, value_x=None, value_dollars=None, on=None,
               data_dir=None, out_field="per_dollar"):
    """X per dollar of Y — a normalized 'intensity' (e.g. CO2 per $ GDP). Alias of
    ratio() with a clearer out_field name for captions."""
    res = ratio(id_x, id_dollars, value_x=value_x, value_y=value_dollars, on=on,
                data_dir=data_dir, out_field=out_field)
    res["op"] = "per_dollar"
    return res


def index_to_base(id_x, base_year, value_x=None, by=None, data_dir=None,
                  out_field="index"):
    """Rebase a series to base_year = 100 (e.g. 1965 = 100). For panel data (entity x
    year) pass `by` (the entity key, e.g. 'iso3') so each entity is indexed to its own
    base-year value; for a single series omit `by`.

    Requires a 'year' column. Returns a derived dataset adding `out_field` = 100 *
    value / value_at_base_year. Entities missing the base year are dropped (cannot
    rebase). base_year is matched as a string (years are string-typed in catalog CSVs).
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    headers, all_rows = _read_tidy(id_x, data_dir)
    if "year" not in headers:
        raise ValueError(f"index_to_base needs a 'year' column; {id_x!r} has {headers}")
    vcol = _resolve_value(headers, id_x, value_x)
    base_year = str(base_year)

    group_keys = [by] if by else []
    for k in group_keys:
        if k not in headers:
            raise ValueError(f"--by {k!r} not a column in {id_x!r} ({headers})")

    label_col = next((c for c in ("country", "state") if c in headers), None)

    # Parse rows to (group_tuple, year, value, label), dropping non-numeric.
    parsed = []
    for r in all_rows:
        try:
            v = float(r[vcol])
        except (ValueError, TypeError, KeyError):
            continue
        gt = tuple(r[k] for k in group_keys)
        parsed.append((gt, r["year"], v, r.get(label_col, "") if label_col else ""))

    # Base value per group.
    base = {}
    for gt, year, v, _ in parsed:
        if year == base_year:
            base[gt] = v

    rows = []
    for gt, year, v, label in parsed:
        b = base.get(gt)
        if b is None or b == 0:
            continue  # no base value to rebase against
        nr = {}
        for k, val in zip(group_keys, gt):
            nr[k] = val
        nr["year"] = year
        nr[vcol] = v
        nr[out_field] = 100.0 * v / b
        if label_col:
            nr["label"] = label
        rows.append(nr)

    cols = group_keys + ["year", vcol, out_field] + (["label"] if label_col else [])
    return {
        "op": "index_to_base", "id": id_x, "base_year": base_year, "by": by,
        "value_field": vcol, "out_field": out_field,
        "columns": cols, "rows": rows, "n": len(rows),
    }


# ---------------------------------------------------------------------------
# Residualize / control-for-confounder (the marquee primitive).
# ---------------------------------------------------------------------------

def _ols_simple(xs, ys):
    """Ordinary least squares of y on x (single predictor + intercept). Returns
    (slope, intercept) or None if undefined (n<2 or x constant). Pure stdlib."""
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    return slope, intercept


def _residual_partial(xs, predictor, outcome):
    """Partial correlation of (predictor, outcome) controlling for the series `xs`:
    residualize BOTH against xs via simple OLS, then Pearson the residuals. Returns
    None if xs is constant (cannot residualize). Pure stdlib."""
    fit_p = _ols_simple(xs, predictor)
    fit_o = _ols_simple(xs, outcome)
    if fit_p is None or fit_o is None:
        return None
    sp, ip = fit_p
    so, io = fit_o
    rp = [x - (sp * c + ip) for x, c in zip(predictor, xs)]
    ro = [y - (so * c + io) for y, c in zip(outcome, xs)]
    return _pearson(rp, ro), rp, ro


def _sample_skewness(xs):
    """Fisher-Pearson sample skewness (third standardized moment). Returns None for
    n<3 or zero variance. Positive => right-skewed (a long upper tail, the signature
    of wealth/income-like quantities that behave LOG-linearly)."""
    n = len(xs)
    if n < 3:
        return None
    m = sum(xs) / n
    var = sum((x - m) ** 2 for x in xs) / n
    if var == 0:
        return None
    sd = math.sqrt(var)
    return (sum((x - m) ** 3 for x in xs) / n) / (sd ** 3)


def _is_right_skewed(xs):
    """Defensible, simple right-skew rule for a control series: flag it as right-skewed
    when sample skewness > 1 (a common 'substantial skew' threshold) OR, as a robust
    backstop insensitive to outliers, when mean/median > 1.2 (the mean dragged well
    above the median by an upper tail). Either trips the log-control treatment."""
    skew = _sample_skewness(xs)
    if skew is not None and skew > 1.0:
        return True
    srt = sorted(xs)
    n = len(srt)
    if n == 0:
        return False
    median = srt[n // 2] if n % 2 else 0.5 * (srt[n // 2 - 1] + srt[n // 2])
    if median <= 0:
        return False
    mean = sum(xs) / n
    return (mean / median) > 1.2


def residualize(id_outcome, id_predictor, id_control,
                value_outcome=None, value_predictor=None, value_control=None,
                on=None, data_dir=None):
    """Control for a confounder by partialling it out of BOTH the outcome and the
    predictor, then correlating the residuals — the honest 'does the link survive?'
    test.

    Steps (all pure-Python, on the inner-join of all three on the shared key):
      1. raw r        = Pearson(predictor, outcome).
      2. residual_outcome    = outcome    - OLS(outcome ~ control).
      3. residual_predictor  = predictor  - OLS(predictor ~ control).
      4. partial r    = Pearson(residual_predictor, residual_outcome).
         (Partialling the control out of BOTH series is the textbook partial
         correlation; it equals Pearson(predictor, residual_outcome) only when the
         predictor is uncorrelated with the control, so we residualize both to be
         correct in general.)

    A high raw r that collapses to a partial r near 0 is the confound — the link was
    the control all along. Returns the joined rows with both residual columns plus a
    `stats` dict carrying raw_r, partial_r, n, and the control's grip on each series.

    Two honesty guards beyond the textbook math (both real bugs found in production):
      * LOG-CONTROL. Right-skewed positive controls (wealth, income, GDP) relate to
        nearly everything LOG-linearly. Residualizing on the RAW control underfits the
        log effect and leaves wealth variance in the residuals -> partial_r too high
        ("survives" when the honest answer is "collapses"). When the control is
        right-skewed AND strictly positive we ALSO partial out ln(control) and report
        it as `partial_r_logcontrol`; the headline verdict uses THAT (the correct form).
      * POOLED PANELS. If the join key includes 'year' and the rows span >1 year, the
        inner-join POOLS every year: n is inflated and within-entity autocorrelation
        inflates r. We flag `pooled`/`n_years`/`n_entities` so the caller can restrict
        to a single cross-section before trusting the number.
    """
    res = multi_join([id_outcome, id_predictor, id_control], on=on,
                     values=([value_outcome, value_predictor, value_control]
                             if (value_outcome or value_predictor or value_control)
                             else None),
                     data_dir=data_dir)
    f_out, f_pred, f_ctrl = res["value_fields"]
    rows = res["rows"]
    n = len(rows)
    if n < 3:
        raise ValueError(
            f"residualize needs >= 3 joined rows; only {n} matched across "
            f"{id_outcome}, {id_predictor}, {id_control} on {res['on']}."
        )

    outcome = [r[f_out] for r in rows]
    predictor = [r[f_pred] for r in rows]
    control = [r[f_ctrl] for r in rows]

    raw_r = _pearson(predictor, outcome)

    # --- Linear partial (existing behaviour; residualize both on the RAW control). ---
    lin = _residual_partial(control, predictor, outcome)
    if lin is None:
        raise ValueError(
            "control column is constant (zero variance) — cannot residualize on it."
        )
    partial_r, resid_pred, resid_out = lin

    # --- Log-control partial: only when the control is right-skewed AND all > 0. ---
    control_right_skewed = _is_right_skewed(control)
    control_positive = all(c > 0 for c in control)
    partial_r_logcontrol = None
    resid_pred_log = resid_out_log = None
    if control_right_skewed and control_positive:
        log_ctrl = [math.log(c) for c in control]
        logfit = _residual_partial(log_ctrl, predictor, outcome)
        if logfit is not None:
            partial_r_logcontrol, resid_pred_log, resid_out_log = logfit

    # The headline partial uses the log-control form when that's the correct functional
    # form (right-skewed positive control), else the linear one.
    use_log = partial_r_logcontrol is not None
    headline_partial = partial_r_logcontrol if use_log else partial_r

    # How strongly the control alone explains each series (Pearson with the control).
    r_ctrl_outcome = _pearson(control, outcome)
    r_ctrl_predictor = _pearson(control, predictor)

    # --- Pooled-panel detection: 'year' in the join key spanning >1 distinct year. ---
    on_keys = res["on"]
    pooled = False
    n_years = None
    n_entities = None
    if "year" in on_keys:
        years = {r["year"] for r in rows}
        n_years = len(years)
        entity_keys = [k for k in on_keys if k != "year"]
        if entity_keys:
            n_entities = len({tuple(r[k] for k in entity_keys) for r in rows})
        pooled = n_years > 1

    out_rows = []
    for i, (r, ro, rp) in enumerate(zip(rows, resid_out, resid_pred)):
        nr = dict(r)
        nr["resid_outcome"] = ro
        nr["resid_predictor"] = rp
        if resid_out_log is not None:
            nr["resid_outcome_logcontrol"] = resid_out_log[i]
            nr["resid_predictor_logcontrol"] = resid_pred_log[i]
        out_rows.append(nr)

    columns = list(res["columns"]) + ["resid_outcome", "resid_predictor"]
    if resid_out_log is not None:
        columns += ["resid_outcome_logcontrol", "resid_predictor_logcontrol"]
    return {
        "op": "residualize",
        "ids": [id_outcome, id_predictor, id_control],
        "outcome_field": f_out, "predictor_field": f_pred, "control_field": f_ctrl,
        "on": res["on"],
        "columns": columns, "rows": out_rows, "n": n,
        "stats": {
            "raw_r": raw_r,
            "partial_r": partial_r,
            "partial_r_logcontrol": partial_r_logcontrol,
            "headline_partial_r": headline_partial,
            "control_right_skewed": control_right_skewed,
            "control_positive": control_positive,
            "n": n,
            "r_control_outcome": r_ctrl_outcome,
            "r_control_predictor": r_ctrl_predictor,
            "pooled": pooled,
            "n_years": n_years,
            "n_entities": n_entities,
        },
    }


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------

def _fmt(x):
    return "None" if x is None else f"{x:+.4f}"


def _pop_opt(args, name, has_value=True):
    """Remove and return an option from args; returns None if absent."""
    if name in args:
        i = args.index(name)
        if has_value:
            val = args[i + 1]
            del args[i:i + 2]
            return val
        del args[i]
        return True
    return None


def _emit(res, as_json):
    if as_json:
        print(json.dumps(res, indent=2))


def _cmd_multi_join(args, as_json):
    on = _pop_opt(args, "--on")
    on = on.split(",") if on else None
    vals = _pop_opt(args, "--values")
    vals = vals.split(",") if vals else None
    ids = args
    if len(ids) < 2:
        raise ValueError("multi-join needs >= 2 dataset ids")
    res = multi_join(ids, on=on, values=vals)
    print(f"multi-join: {' x '.join(res['ids'])}")
    print(f"  on keys:   {res['on']}")
    print(f"  value cols: {res['value_fields']}")
    print(f"  n (joined): {res['n']}")
    if res["n"]:
        print(f"  caption-ready: \"inner join on {res['on']}; n = {res['n']} "
              f"({', '.join(res['ids'])})\"")
    _emit(res, as_json)


def _cmd_per_capita(args, as_json):
    vx = _pop_opt(args, "--value-x")
    vp = _pop_opt(args, "--value-pop")
    if len(args) != 2:
        raise ValueError("per-capita needs <id_x> <id_pop>")
    res = per_capita(args[0], args[1], value_x=vx, value_pop=vp)
    vals = [r[res["out_field"]] for r in res["rows"]]
    print(f"per-capita: {args[0]} / {args[1]}  ->  {res['out_field']}")
    print(f"  on keys:   {res['on']}")
    print(f"  n:         {res['n']}")
    if vals:
        print(f"  range:     {min(vals):.6g} .. {max(vals):.6g}")
        print(f"  caption-ready: \"{res['out_field']} = {res['numerator_field']} / "
              f"{res['denominator_field']}; n = {res['n']}\"")
    _emit(res, as_json)


def _cmd_ratio(args, as_json, per_dollar_mode=False):
    label = _pop_opt(args, "--label")
    vx = _pop_opt(args, "--value-x")
    vy = _pop_opt(args, "--value-y")
    if len(args) != 2:
        raise ValueError("ratio needs <id_x> <id_y>")
    out_field = label or ("per_dollar" if per_dollar_mode else "ratio")
    fn = per_dollar if per_dollar_mode else ratio
    res = fn(args[0], args[1], value_x=vx, value_y=vy, out_field=out_field) \
        if not per_dollar_mode else \
        per_dollar(args[0], args[1], value_x=vx, value_dollars=vy, out_field=out_field)
    vals = [r[res["out_field"]] for r in res["rows"]]
    op = res["op"]
    print(f"{op}: {args[0]} / {args[1]}  ->  {res['out_field']}")
    print(f"  on keys:   {res['on']}")
    print(f"  n:         {res['n']}")
    if vals:
        print(f"  range:     {min(vals):.6g} .. {max(vals):.6g}")
        print(f"  caption-ready: \"{res['out_field']} = {res['numerator_field']} / "
              f"{res['denominator_field']}; n = {res['n']}\"")
    _emit(res, as_json)


def _cmd_index(args, as_json):
    base = _pop_opt(args, "--base-year")
    by = _pop_opt(args, "--by")
    vx = _pop_opt(args, "--value-x")
    if base is None or len(args) != 1:
        raise ValueError("index-to-base needs <id_x> --base-year YYYY [--by key]")
    res = index_to_base(args[0], base, value_x=vx, by=by)
    print(f"index-to-base: {args[0]}  ({res['value_field']}), {res['base_year']} = 100"
          + (f", per {by}" if by else ""))
    print(f"  n:         {res['n']}")
    if res["rows"]:
        vals = [r[res["out_field"]] for r in res["rows"]]
        print(f"  index range: {min(vals):.4g} .. {max(vals):.4g}")
        print(f"  caption-ready: \"{res['value_field']} indexed to "
              f"{res['base_year']} = 100; n = {res['n']}\"")
    _emit(res, as_json)


def _verdict(raw, par):
    """One-line survives/weakens/collapses verdict in join.py's voice. None-safe."""
    if raw is None or par is None:
        return None
    shrink = abs(raw) - abs(par)
    if abs(par) < 0.2 and abs(raw) >= 0.4:
        return ("the link is the control confound — it collapses once the "
                "control is held constant")
    if shrink >= 0.15:
        return "the link weakens but survives once the control is held constant"
    return "the link survives controlling for the confounder"


def _verdict_class(raw, par):
    """Coarse 3-way class (collapses / weakens / survives) to compare linear vs log."""
    if raw is None or par is None:
        return None
    if abs(par) < 0.2 and abs(raw) >= 0.4:
        return "collapses"
    if abs(raw) - abs(par) >= 0.15:
        return "weakens"
    return "survives"


def _cmd_residualize(args, as_json):
    vo = _pop_opt(args, "--value-outcome")
    vp = _pop_opt(args, "--value-predictor")
    vc = _pop_opt(args, "--value-control")
    on = _pop_opt(args, "--on")
    on = on.split(",") if on else None
    if len(args) != 3:
        raise ValueError(
            "residualize needs <id_outcome> <id_predictor> <id_control>")
    res = residualize(args[0], args[1], args[2],
                      value_outcome=vo, value_predictor=vp, value_control=vc, on=on)
    s = res["stats"]
    print(f"residualize: {args[1]} (predictor) ~ {args[0]} (outcome), "
          f"controlling for {args[2]}")
    print(f"  on keys:        {res['on']}")
    print(f"  n:              {s['n']}")
    print(f"  raw   r(predictor, outcome):           {_fmt(s['raw_r'])}")
    print(f"  partial r (linear control, both):      {_fmt(s['partial_r'])}")
    print(f"  partial r (LOG control, both):         {_fmt(s['partial_r_logcontrol'])}"
          + ("" if s["partial_r_logcontrol"] is not None
             else "   (control not right-skewed & positive)"))
    print(f"  control right-skewed:                  {s['control_right_skewed']}")
    print(f"  r(control, outcome):                   {_fmt(s['r_control_outcome'])}")
    print(f"  r(control, predictor):                 {_fmt(s['r_control_predictor'])}")

    # Pooled-panel warning: 'year' in the key spanning >1 year inflates n and r.
    if s.get("pooled"):
        print(f"\n  WARNING: pooled panel — the join key {res['on']} includes 'year' "
              f"and spans {s['n_years']} years across {s['n_entities']} entities.")
        print(f"           n={s['n']} double-counts each entity; within-entity "
              f"autocorrelation inflates r. Restrict to a single cross-section "
              f"(one --year) before trusting this number.")

    # Headline uses the log-control partial when the control is right-skewed & positive
    # (the correct functional form), else the linear one.
    raw = s["raw_r"]
    use_log = s["partial_r_logcontrol"] is not None
    headline = s["headline_partial_r"]
    verdict = _verdict(raw, headline)

    # Warn when linear and log forms disagree materially (e.g. linear "survives" but
    # log "collapses") — the exact fertility×satisfaction / GDP bug class.
    if use_log:
        lin_cls = _verdict_class(raw, s["partial_r"])
        log_cls = _verdict_class(raw, s["partial_r_logcontrol"])
        if lin_cls != log_cls:
            print(f"\n  WARNING: linear vs log control DISAGREE — linear partial "
                  f"{_fmt(s['partial_r'])} ({lin_cls}) but log partial "
                  f"{_fmt(s['partial_r_logcontrol'])} ({log_cls}). {args[2]} is "
                  f"right-skewed, so the LOG-control number is the honest one; the "
                  f"linear partial leaves wealth variance in the residuals.")

    if verdict is not None:
        which = "log-control" if use_log else "linear"
        print(f"\n  caption-ready: \"raw r({args[1]}, {args[0]}) = {raw:+.2f}; after "
              f"controlling for {args[2]} ({which}), partial r = {headline:+.2f} "
              f"({verdict})\"")
    _emit(res, as_json)


_COMMANDS = {
    "multi-join": _cmd_multi_join,
    "per-capita": _cmd_per_capita,
    "ratio": lambda a, j: _cmd_ratio(a, j, per_dollar_mode=False),
    "per-dollar": lambda a, j: _cmd_ratio(a, j, per_dollar_mode=True),
    "index-to-base": _cmd_index,
    "residualize": _cmd_residualize,
}


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0 if args else 1)

    cmd = args[0]
    rest = args[1:]
    fn = _COMMANDS.get(cmd)
    if fn is None:
        print(f"ERROR: unknown subcommand {cmd!r}. "
              f"One of: {', '.join(_COMMANDS)}", file=sys.stderr)
        sys.exit(1)
    try:
        fn(rest, as_json)
    except (FileNotFoundError, ValueError, IndexError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
