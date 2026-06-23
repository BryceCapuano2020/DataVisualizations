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
        multi_join, per_capita, ratio, index_to_base, residualize,
        join_sources, control_for,   # one-call synthesis wrappers (multi-source / control-for)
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
import hashlib
import json
import math
import random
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
# Multiple regression (multivariate analogue of residualize).
# ---------------------------------------------------------------------------

def _solve_linear(A, b):
    """Solve A x = b for x by Gaussian elimination with partial pivoting. A is a list
    of rows (square, n x n); b is a length-n list. Returns the solution list, or None
    if the system is singular (a zero pivot survives pivoting). Pure stdlib."""
    n = len(A)
    if n == 0 or any(len(row) != n for row in A) or len(b) != n:
        return None
    # Work on an augmented copy so we don't mutate the caller's matrices.
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for col in range(n):
        # Partial pivot: pick the row (at/below col) with the largest |value| in `col`.
        pivot = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[pivot][col]) < 1e-12:
            return None  # singular (no usable pivot)
        M[col], M[pivot] = M[pivot], M[col]
        piv = M[col][col]
        # Eliminate `col` from every other row.
        for r in range(n):
            if r == col:
                continue
            factor = M[r][col] / piv
            if factor == 0.0:
                continue
            for c in range(col, n + 1):
                M[r][c] -= factor * M[col][c]
    return [M[i][n] / M[i][i] for i in range(n)]


def _ols_multi(X_rows, ys):
    """Multiple OLS of ys on the predictor rows in X_rows (each a length-k list, NO
    intercept column — an intercept is prepended here). Solves the normal equations
    (X'X) b = X'y via Gaussian elimination with partial pivoting. Returns a dict with
    `coef` (length k+1: [intercept, slope_1, ..., slope_k]), `sst`, `sse`, and `n`, or
    None if singular / underdetermined (n <= k+1). Pure stdlib."""
    n = len(ys)
    if n == 0 or not X_rows:
        return None
    k = len(X_rows[0])
    if any(len(row) != k for row in X_rows):
        return None
    if n <= k + 1:
        return None  # underdetermined / no residual degrees of freedom
    # Design matrix with leading intercept column of 1s.
    design = [[1.0] + [float(v) for v in row] for row in X_rows]
    p = k + 1  # number of coefficients (intercept + k slopes)
    # Normal equations: XtX (p x p), Xty (p).
    XtX = [[0.0] * p for _ in range(p)]
    Xty = [0.0] * p
    for i in range(n):
        di = design[i]
        yi = ys[i]
        for a in range(p):
            Xty[a] += di[a] * yi
            dia = di[a]
            row = XtX[a]
            for b in range(a, p):
                row[b] += dia * di[b]
    # Mirror the symmetric lower triangle.
    for a in range(p):
        for b in range(a):
            XtX[a][b] = XtX[b][a]
    coef = _solve_linear(XtX, Xty)
    if coef is None:
        return None
    my = sum(ys) / n
    sst = sum((y - my) ** 2 for y in ys)
    sse = 0.0
    for i in range(n):
        pred = sum(coef[a] * design[i][a] for a in range(p))
        sse += (ys[i] - pred) ** 2
    return {"coef": coef, "sst": sst, "sse": sse, "n": n}


def _zscore(xs):
    """Standardize to z-scores (mean 0, sample-population sd). Returns None if constant
    (zero variance), else the standardized list. Uses population sd to match _pearson's
    moment conventions so standardized betas relate cleanly to partial correlations."""
    n = len(xs)
    if n == 0:
        return None
    m = sum(xs) / n
    var = sum((x - m) ** 2 for x in xs) / n
    if var == 0:
        return None
    sd = math.sqrt(var)
    return [(x - m) / sd for x in xs]


def _r2_on_others(target_col, other_cols):
    """R^2 of regressing one predictor (target_col) on all the OTHER predictors. Used
    for the VIF. Returns None if singular / underdetermined. other_cols is a list of
    columns (each a list parallel to target_col)."""
    if not other_cols:
        return 0.0  # a single predictor cannot be collinear with anything
    X_rows = [list(vals) for vals in zip(*other_cols)]
    fit = _ols_multi(X_rows, target_col)
    if fit is None or fit["sst"] == 0:
        return None
    return 1.0 - fit["sse"] / fit["sst"]


def regress_from_rows(rows, outcome_field, predictor_specs):
    """PURE-COMPUTE core of multi_regress: given already-joined `rows` (list of dicts),
    an `outcome_field`, and an ordered list of `predictor_specs` = [(field, transform),
    ...] where transform is "raw" or "log", fit the OLS and return the `stats` dict
    EXACTLY as multi_regress emits it (minus pooled/n_years/n_entities/warnings, which
    depend on the join key and are added by multi_regress).

    The integrity gate calls THIS on the shipped bundle rows with the predictor order +
    transforms taken from the badge, so badge numbers match by construction. Returns the
    sub-dict { r2, adj_r2, n, k, predictors{field:{beta_std,partial_r,transform,vif}},
    logged } or None if underdetermined (n <= k+1) or the design is singular.

    DETERMINISM (must match multi_regress / the recompute):
      * a predictor's transform=="log" applies natural log to its RAW value in `rows`;
      * standardization uses POPULATION sd (÷n) via _zscore (matches _pearson moments);
      * partial_r residualizes x and y against ALL OTHER (transformed) predictors via
        multiple OLS, then Pearsons the residuals;
      * VIF = 1/(1 - R^2 of this predictor on the others).
    """
    f_preds = [f for f, _t in predictor_specs]
    transforms = {f: t for f, t in predictor_specs}

    # Build raw columns from the joined rows; bail if a column is missing/non-numeric on
    # any row (the caller's join already guarantees clean floats in normal use).
    n = len(rows)
    k = len(f_preds)
    if n <= k + 1:
        return None  # underdetermined — mirrors _ols_multi guard
    try:
        outcome = [float(r[outcome_field]) for r in rows]
        pred_cols_raw = {f: [float(r[f]) for r in rows] for f in f_preds}
    except (KeyError, TypeError, ValueError):
        return None

    # Apply the per-predictor transform recorded in the spec (RAW or natural log).
    pred_cols = {}
    logged = []
    for f in f_preds:
        col = pred_cols_raw[f]
        if transforms.get(f) == "log":
            if not all(v > 0 for v in col):
                return None  # log of a non-positive value is undefined
            pred_cols[f] = [math.log(v) for v in col]
            logged.append(f)
        else:
            transforms[f] = "raw"
            pred_cols[f] = list(col)

    # --- Fit the model on the (possibly log) predictors. ---
    X_rows = [[pred_cols[f][i] for f in f_preds] for i in range(n)]
    fit = _ols_multi(X_rows, outcome)
    if fit is None:
        return None  # singular design
    sst, sse = fit["sst"], fit["sse"]
    r2 = 1.0 - sse / sst if sst > 0 else None
    adj_r2 = None
    if r2 is not None and (n - k - 1) > 0:
        adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / (n - k - 1)

    # --- Standardized betas via a z-scored fit (comparable across predictors). ---
    zy = _zscore(outcome)
    z_pred = {f: _zscore(pred_cols[f]) for f in f_preds}
    beta_std = {f: None for f in f_preds}
    if zy is not None and all(z_pred[f] is not None for f in f_preds):
        zX = [[z_pred[f][i] for f in f_preds] for i in range(n)]
        zfit = _ols_multi(zX, zy)
        if zfit is not None:
            # zfit["coef"][0] is the (≈0) intercept; slopes are the standardized betas.
            for j, f in enumerate(f_preds):
                beta_std[f] = zfit["coef"][j + 1]

    # --- Per-predictor partial r (residual-of-x vs residual-of-y on the OTHERS) & VIF. ---
    partial_r = {f: None for f in f_preds}
    vif = {f: None for f in f_preds}
    for j, f in enumerate(f_preds):
        others = [pred_cols[g] for g in f_preds if g != f]
        # Partial correlation: residualize BOTH this predictor and the outcome on the
        # other predictors (multiple OLS), then Pearson the residuals.
        if others:
            other_rows = [list(v) for v in zip(*others)]
            fit_x = _ols_multi(other_rows, pred_cols[f])
            fit_y = _ols_multi(other_rows, outcome)
            if fit_x is not None and fit_y is not None:
                rx = [pred_cols[f][i] - (fit_x["coef"][0]
                      + sum(fit_x["coef"][a + 1] * other_rows[i][a]
                            for a in range(len(others)))) for i in range(n)]
                ry = [outcome[i] - (fit_y["coef"][0]
                      + sum(fit_y["coef"][a + 1] * other_rows[i][a]
                            for a in range(len(others)))) for i in range(n)]
                partial_r[f] = _pearson(rx, ry)
        else:
            # Single predictor: partial r == simple Pearson with the outcome.
            partial_r[f] = _pearson(pred_cols[f], outcome)
        # VIF: regress this predictor on the others; VIF = 1/(1 - R^2_j).
        r2_j = _r2_on_others(pred_cols[f], [pred_cols[g] for g in f_preds if g != f])
        if r2_j is not None and r2_j < 1.0:
            vif[f] = 1.0 / (1.0 - r2_j)

    # --- Per-predictor stats block, keyed by field name (matches `rows`). ---
    predictors = {}
    for f in f_preds:
        predictors[f] = {
            "beta_std": beta_std[f],
            "partial_r": partial_r[f],
            "transform": transforms[f],
            "vif": vif[f],
        }

    return {
        "r2": r2,
        "adj_r2": adj_r2,
        "n": n,
        "k": k,
        "predictors": predictors,
        "logged": logged,
    }


def residuals_from_rows(rows, outcome_field, predictor_specs):
    """RESIDUALS-AS-SUBJECT core: fit the SAME OLS regress_from_rows fits, then return
    each row's model residual so a story can headline "which entities defy the joint
    model" instead of one coefficient. The signed residual is the outcome an entity has
    over (or under) what its predictors jointly explain; the largest |residual_z| rows
    are the ones the model misses hardest — the real subject of a "who breaks the rule"
    story.

    `rows` is the list of already-joined dicts, `outcome_field` the dependent column, and
    `predictor_specs` an ordered list of [(field, transform), ...] (transform "raw" or
    "log"), IDENTICAL in meaning to regress_from_rows. The model itself is obtained by
    calling regress_from_rows internally (the model sub-dict is its return verbatim) so
    the betas the residuals are built on can never drift from the certified model.

    Returns, aligned to the input `rows` order::

        {
          "model": <regress_from_rows(rows, outcome_field, predictor_specs) result>,
          "residuals": [
            {"predicted": float, "residual": float, "residual_z": float},
            ...   # one entry per input row, same order
          ],
        }

    or None under the SAME guards regress_from_rows uses (underdetermined n <= k+1,
    singular design, or log of a non-positive value), so model and residuals appear or
    vanish together.

    DETERMINISM CONTRACT (the integrity gate recomputes these THIS exact way from the
    shipped (rows, outcome_field, predictor_specs) — keep it byte-reproducible):
      * the design is rebuilt from the per-predictor transform: "log" applies natural
        log (math.log) to the RAW value in `rows`, "raw" uses the value as-is — the same
        construction regress_from_rows uses to fit;
      * predicted[i] = coef[0] + Σ_j coef[j+1] · (transformed predictor j at row i),
        where coef comes from _ols_multi on that design (coef[0] = intercept, coef[j+1] =
        slope on transformed predictor j, in predictor_specs order);
      * residual[i] = actual_outcome[i] − predicted[i];
      * residual_z[i] = residual[i] / population sd(residuals), where population sd
        divides by n (matching _zscore / _pearson moment conventions); if the residual
        sd is 0 (e.g. a perfect fit), residual_z is 0.0 for every row;
      * nothing is rounded here — full float precision is kept so the recompute matches
        bit-for-bit; callers round for display.
    """
    f_preds = [f for f, _t in predictor_specs]
    transforms = {f: t for f, t in predictor_specs}

    # Fit the certified model first; reuse its result verbatim as the "model" sub-dict so
    # the residuals are built on the EXACT betas regress_from_rows reports (no drift).
    model = regress_from_rows(rows, outcome_field, predictor_specs)
    if model is None:
        return None  # underdetermined / singular / log-of-nonpositive — same guards.

    n = len(rows)

    # Rebuild the SAME design regress_from_rows fit on. The model guard above already
    # proved these conversions succeed (numeric columns, positive logs), so they cannot
    # raise here; we mirror the construction rather than trust that as a shortcut.
    try:
        outcome = [float(r[outcome_field]) for r in rows]
        pred_cols_raw = {f: [float(r[f]) for r in rows] for f in f_preds}
    except (KeyError, TypeError, ValueError):  # pragma: no cover - guarded by model
        return None
    pred_cols = {}
    for f in f_preds:
        col = pred_cols_raw[f]
        if transforms.get(f) == "log":
            pred_cols[f] = [math.log(v) for v in col]
        else:
            pred_cols[f] = list(col)

    X_rows = [[pred_cols[f][i] for f in f_preds] for i in range(n)]
    fit = _ols_multi(X_rows, outcome)
    if fit is None:  # pragma: no cover - regress_from_rows already proved it fits
        return None
    coef = fit["coef"]  # coef[0] = intercept, coef[j+1] = slope on transformed pred j.

    # Per-row predicted + signed residual (full precision, no rounding).
    predicted = [coef[0] + sum(coef[j + 1] * pred_cols[f][i]
                               for j, f in enumerate(f_preds))
                 for i in range(n)]
    residual = [outcome[i] - predicted[i] for i in range(n)]

    # Standardize by POPULATION sd (÷n) — matches _zscore's convention. Degenerate
    # (perfect-fit / zero-variance) residuals standardize to all-zeros.
    mr = sum(residual) / n
    var = sum((e - mr) ** 2 for e in residual) / n
    sd = math.sqrt(var)
    if sd == 0:
        residual_z = [0.0] * n
    else:
        residual_z = [e / sd for e in residual]

    residuals = [
        {"predicted": predicted[i], "residual": residual[i],
         "residual_z": residual_z[i]}
        for i in range(n)
    ]
    return {"model": model, "residuals": residuals}


# ---------------------------------------------------------------------------
# Within-entity / fixed-effects panel regression (the "honest time-series" primitive).
# ---------------------------------------------------------------------------

def within_regress_from_rows(rows, entity_field, outcome_field, predictor_specs):
    """WITHIN-ENTITY (fixed-effects) recompute core: the honest panel estimator. Given
    already-joined panel `rows` (entity x time), an `entity_field` naming the entity-key
    column, an `outcome_field`, and an ordered `predictor_specs` = [(field, transform), ...]
    where transform is "raw" or "log", this:

      1. applies each predictor's transform to its RAW value (and leaves the outcome raw) —
         the IDENTICAL transform step regress_from_rows uses;
      2. DEMEANS every working column (outcome + predictors) by its ENTITY mean — the within
         transform that absorbs all time-invariant entity differences (the entity fixed
         effects), so the fit answers "WITHIN an entity, when a predictor moves does the
         outcome move?" rather than the pooled "across entities" question;
      3. fits OLS on the pooled demeaned columns via regress_from_rows (transforms already
         applied, so it is handed "raw" specs on the demeaned data), yielding the within-R^2,
         standardized within betas, within partial_r, and VIF.

    Returns the regress_from_rows stats sub-dict (r2 / adj_r2 / n / k / predictors / logged)
    with each predictor's `transform` re-stamped to its ORIGINAL functional form, PLUS
    "within": True and "n_entities". Returns None under any of: missing entity/columns, a
    non-numeric value, a "log" of a non-positive value, fewer than 2 entities, insufficient
    within degrees of freedom (n - n_entities <= k + 1 — the entity means eat the df), or a
    singular demeaned design (e.g. a time-INVARIANT predictor, which fixed effects cannot
    estimate — correctly returns None rather than a spurious coefficient).

    DETERMINISM CONTRACT (the integrity gate recomputes this EXACT way from the shipped raw
    rows + the entity-key column + the per-predictor transform recorded in the badge):
      * transform "log" => math.log of the RAW value, "raw" => as-is, applied BEFORE demean;
      * demean: subtract the entity's mean of the (transformed) column from each row's value
        (population mean of that entity's rows);
      * the demeaned columns are fit by regress_from_rows with "raw" specs (the transform is
        already applied), so standardized betas / partial_r / VIF follow its exact moment
        conventions (population sd, etc.). adj_r2 is recomputed with the FE residual df
        (n - k - n_entities) so it honestly penalizes the absorbed entity means.
    """
    f_preds = [f for f, _t in predictor_specs]
    transforms = {f: t for f, t in predictor_specs}
    n = len(rows)
    k = len(f_preds)

    # --- Pull the entity key + raw numeric columns; bail on any non-numeric/missing. ---
    try:
        entities = [r[entity_field] for r in rows]
        outcome_raw = [float(r[outcome_field]) for r in rows]
        pred_raw = {f: [float(r[f]) for r in rows] for f in f_preds}
    except (KeyError, TypeError, ValueError):
        return None
    if any(e is None for e in entities):
        return None

    # --- Apply each predictor's transform (log BEFORE demean); outcome stays raw. ---
    working = {outcome_field: list(outcome_raw)}
    for f in f_preds:
        col = pred_raw[f]
        if transforms.get(f) == "log":
            if not all(v > 0 for v in col):
                return None  # log of a non-positive value is undefined
            working[f] = [math.log(v) for v in col]
        else:
            transforms[f] = "raw"
            working[f] = list(col)

    # --- Within-df guards: need >= 2 entities and residual df after absorbing the means. ---
    n_entities = len({e for e in entities})
    if n_entities < 2:
        return None
    if (n - n_entities) <= (k + 1):
        return None  # entity means absorb too many df; no usable within estimate

    # --- Demean each working column by its entity mean (the fixed-effects transform). ---
    cols_to_demean = [outcome_field] + f_preds
    sums = {f: {} for f in cols_to_demean}
    counts = {}
    for i, e in enumerate(entities):
        counts[e] = counts.get(e, 0) + 1
        for f in cols_to_demean:
            sums[f][e] = sums[f].get(e, 0.0) + working[f][i]
    demeaned_rows = []
    for i, e in enumerate(entities):
        nr = {}
        for f in cols_to_demean:
            nr[f] = working[f][i] - sums[f][e] / counts[e]
        demeaned_rows.append(nr)

    # --- Fit on the demeaned data (transforms already applied => "raw" specs). ---
    core = regress_from_rows(demeaned_rows, outcome_field, [(f, "raw") for f in f_preds])
    if core is None:
        return None  # singular demeaned design (e.g. a time-invariant predictor)

    out = dict(core)
    # Re-stamp each predictor's transform to its ORIGINAL functional form (the demeaned fit
    # recorded "raw"; the badge must report the true log/raw form so the gate reproduces it).
    preds_out = {}
    for f in f_preds:
        p = dict(core["predictors"][f])
        p["transform"] = transforms[f]
        preds_out[f] = p
    out["predictors"] = preds_out
    out["within"] = True
    out["n_entities"] = n_entities
    out["logged"] = [f for f in f_preds if transforms[f] == "log"]
    # Honest within adjusted R^2: the entity means cost n_entities df.
    r2 = out["r2"]
    if r2 is not None and (n - k - n_entities) > 0:
        out["adj_r2"] = 1.0 - (1.0 - r2) * (n - 1) / (n - k - n_entities)
    else:
        out["adj_r2"] = None
    return out


# ---------------------------------------------------------------------------
# Descriptive association-decomposition (the "how much of the X–Y association does the
# adjustor set account for?" primitive). STRICTLY DESCRIPTIVE — it decomposes an observed
# association under adjustment; it makes NO claim of mediation, pathway, or causal mechanism.
# ---------------------------------------------------------------------------

def decompose_association_from_rows(rows, outcome_field, focal_spec, adjustor_specs):
    """DESCRIPTIVE association-decomposition recompute core (the integrity-gate target).

    Given already-joined `rows`, an `outcome_field` (Y), a `focal_spec` = (field, transform)
    for the focal variable (X), and `adjustor_specs` = [(field, transform), ...] for the
    adjustor set (Z), it reports how the OBSERVED X–Y association attenuates after adjusting
    for Z — a descriptive decomposition, NOT evidence that anything is mediated/channelled:

      * total_r         = Pearson(focal_transformed, outcome) — the UNADJUSTED association.
      * adjusted_r      = the focal's partial r with the outcome AFTER adjusting for the
                          adjustor set, taken from regress_from_rows(outcome ~ focal +
                          adjustors) (the shared, certified OLS core) — the ADJUSTED
                          association. Using the SAME focal transform for both keeps the
                          attenuation on one scale.
      * share_accounted = (|total_r| - |adjusted_r|) / |total_r| — the share of the
                          focal–outcome association statistically accounted for by Z (a
                          descriptive attenuation proportion, NOT a 'proportion mediated').

    Returns a dict (None under the guards below)::

        {
          "total_r": float, "adjusted_r": float, "share_accounted": float|None, "n": int,
          "focal":     {"field": str, "transform": "raw"|"log", "vif": float|None},
          "adjustors": [{"field": str, "transform": "raw"|"log", "vif": float|None}, ...],
        }

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way from the shipped rows
    + the badge's focal/adjustor fields & transforms, so a clean badge matches):
      * the adjusted fit is regress_from_rows(rows, outcome_field, [focal_spec]+adjustor_specs)
        — focal first; the focal's partial_r is the adjusted association and its VIF is the
        collinearity diagnostic;
      * total_r applies the focal transform ("log" => math.log of the RAW focal, else raw)
        then Pearsons against the raw outcome (full float precision, no rounding).

    Guards (return None): missing/non-numeric columns, a "log" of a non-positive value, an
    underdetermined/singular fit (n <= k+1), a constant focal or outcome (total_r undefined),
    or an undefined adjusted partial.
    """
    f_focal, t_focal = focal_spec
    specs = [focal_spec] + list(adjustor_specs)

    # The adjusted fit (validates every transform, n<=k+1, singular design) via the core.
    core = regress_from_rows(rows, outcome_field, specs)
    if core is None:
        return None
    fp = core["predictors"].get(f_focal)
    if not isinstance(fp, dict) or fp.get("partial_r") is None:
        return None
    adjusted_r = fp["partial_r"]

    # The unadjusted association on the SAME focal scale. The core already proved these
    # coerce (and a "log" focal is strictly positive), so this cannot raise.
    try:
        outcome = [float(r[outcome_field]) for r in rows]
        focal_raw = [float(r[f_focal]) for r in rows]
    except (KeyError, TypeError, ValueError):  # pragma: no cover - guarded by core
        return None
    focal_t = [math.log(v) for v in focal_raw] if t_focal == "log" else list(focal_raw)
    total_r = _pearson(focal_t, outcome)
    if total_r is None:
        return None  # constant focal or outcome — no association to decompose

    share = None
    if abs(total_r) > 0:
        share = (abs(total_r) - abs(adjusted_r)) / abs(total_r)

    adjustors = [{"field": f, "transform": (t if t == "log" else "raw"),
                  "vif": core["predictors"][f]["vif"]}
                 for f, t in adjustor_specs]
    return {
        "total_r": total_r,
        "adjusted_r": adjusted_r,
        "share_accounted": share,
        "n": len(rows),
        "focal": {"field": f_focal, "transform": (t_focal if t_focal == "log" else "raw"),
                  "vif": fp.get("vif")},
        "adjustors": adjustors,
    }


# ---------------------------------------------------------------------------
# Adversarial confound screen (the "does a variable ALREADY in this dataset dissolve the
# headline X–Y association?" primitive). STRICTLY DESCRIPTIVE — for each candidate it reuses
# decompose_association_from_rows to report the SHARE of the focal X–Y association that
# candidate statistically accounts for; it asserts NO mechanism, pathway, or cause. It is the
# anti-confirmation editor in code: surface an unconsidered covariate before a human sees it.
# ---------------------------------------------------------------------------

def screen_confounds_from_rows(rows, outcome_field, focal_field, candidate_fields,
                               focal_transform="raw"):
    """ADVERSARIAL CONFOUND SCREEN (deterministic, stdlib-only): given already-joined `rows`,
    an `outcome_field` (Y) and a `focal_field` (X) whose bivariate-ish association is the
    headline, test — one at a time — whether EACH covariate already present in the data
    (`candidate_fields`) substantially dissolves the X–Y association. Each candidate is run as
    the SINGLE adjustor of decompose_association_from_rows(Y, X, [candidate]) (the shared,
    certified decomposition core — no new math), so its `share_accounted` is the fraction of
    the focal association that controlling for that one covariate statistically accounts for.

    STRICTLY DESCRIPTIVE. A high share means "this covariate statistically accounts for much of
    the observed X–Y association"; it is NOT evidence the covariate is the cause or that X→Y is
    mediated/spurious. The screen exists to SURFACE an unconsidered covariate, not to adjudicate.

    Returns a dict (None under the empty/degenerate contract below)::

        {
          "outcome_field": str, "focal_field": str,
          "focal_transform": "raw"|"log",
          "total_r": float,                 # the UNADJUSTED Pearson(focal_t, outcome)
          "n": int,                         # rows the decomposition fit on (== len(rows))
          "candidates": [                   # one per SCREENABLE candidate, ranked (see below)
            {"field": str, "share_accounted": float|None, "adjusted_r": float,
             "vif": float|None},
            ...
          ],
          "strongest": {<the candidates[0] entry>} | None,   # the single strongest dissolver
        }

    RANKING / TIE-BREAK (deterministic, order-independent): `candidates` is sorted by
    share_accounted DESCENDING (the biggest dissolver first), with a None share sorted LAST;
    ties (equal share, e.g. two identical covariates) break by field name ASCENDING. `strongest`
    is candidates[0] when it has a numeric share_accounted, else None. Because the order depends
    only on (share, field name) — never on candidate_fields' input order — the result is stable.

    None / EMPTY contract (return None): no candidate_fields, OR every candidate is unscreenable
    (the decomposition core returns None for ALL of them — too few rows n<=k+1, a constant/
    degenerate focal or outcome, a singular adjusted fit, or a non-positive log focal). A
    candidate equal to the outcome or focal field is skipped (self-adjustment is meaningless).
    total_r itself is taken from the first candidate that screens (every candidate shares the
    same Y, focal, and focal_transform, so total_r is identical across them).
    """
    if not candidate_fields:
        return None
    focal_spec = (focal_field, focal_transform)

    results = []
    total_r = None
    for cand in candidate_fields:
        if cand == outcome_field or cand == focal_field:
            continue  # self-adjustment is meaningless — skip.
        core = decompose_association_from_rows(rows, outcome_field, focal_spec, [(cand, "raw")])
        if core is None:
            continue  # this candidate is unscreenable (degenerate fit) — drop it.
        if total_r is None:
            total_r = core["total_r"]  # identical across candidates (same Y/X/transform).
        adj = core["adjustors"][0] if core["adjustors"] else {}
        results.append({
            "field": cand,
            "share_accounted": core["share_accounted"],
            "adjusted_r": core["adjusted_r"],
            "vif": adj.get("vif"),
        })

    if not results:
        return None  # no candidate could be screened.

    # Rank: share DESC (None last), ties broken by field name ASC. The first element of the
    # sort key keeps numeric shares ahead of None; the negation orders larger shares first.
    def _key(c):
        s = c["share_accounted"]
        return (0, -s, c["field"]) if isinstance(s, (int, float)) else (1, 0.0, c["field"])

    results.sort(key=_key)
    strongest = results[0] if isinstance(results[0]["share_accounted"], (int, float)) else None
    return {
        "outcome_field": outcome_field,
        "focal_field": focal_field,
        "focal_transform": (focal_transform if focal_transform == "log" else "raw"),
        "total_r": total_r,
        "n": len(rows),
        "candidates": results,
        "strongest": strongest,
    }


def control_swap_candidate_fields(columns, outcome_field, focal_field, base_adjustors):
    """The deterministic LEFTOVER-covariate candidate set for a control-swap screen — the SINGLE
    SOURCE OF TRUTH shared by the bundle builder (which stamps stats.control_swap) and the
    integrity gate (which recomputes & certifies it), so the two agree on WHICH covariates are
    screened by construction.

    A candidate is every declared NUMBER column satisfying ALL of:
      1. Not a headline-model field (outcome_field / focal_field / base_adjustors).
      2. Name is NOT a regression fit artifact: it must not start with "resid_" (resid_<field>)
         or "residual" (residual, residual_z, residual_outcome, residual_predictor). Residual
         columns are mechanically correlated with the outcome by construction; offering them as
         candidates would inflate the partial r above the unadjusted r, producing junk results.
         (Genuine covariates like "residential_*" / "resident_*" are NOT artifacts and stay.)

    Order follows `columns` (stable). `columns` is the dataset's column dicts ({"name", "type"})."""
    model_fields = {outcome_field, focal_field} | set(base_adjustors)
    def _is_residual_artifact(name):
        nm = name.lower()
        return nm.startswith("resid_") or nm.startswith("residual")
    return [c["name"] for c in columns
            if isinstance(c, dict)
            and c.get("type") == "number"
            and c.get("name") not in model_fields
            and not _is_residual_artifact(c.get("name", ""))]


# ---------------------------------------------------------------------------
# Descriptive between-group variance decomposition (the "how much of the spread in a
# continuous outcome does a CATEGORICAL grouping account for?" primitive). STRICTLY
# DESCRIPTIVE — it is the correlation-ratio eta-squared (share of variance accounted for),
# a variance-accounted-for FACT, NOT a claim that the grouping causes/drives/determines Y.
# ---------------------------------------------------------------------------

def _coerce_number(v):
    """Coerce v to a float iff it is cleanly numeric (int/float or a numeric string), else
    None. Byte-identical to integrity._coerce_number (and build_bundle._coerce_number) so the
    drop-missing row set this primitive fits on is EXACTLY the row set the gate recomputes on.
    Rejects bools and blank strings."""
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


def eta_squared_from_rows(rows, outcome_field, group_field):
    """DESCRIPTIVE between-group variance decomposition recompute core (the integrity-gate
    target): how much of the variation in a CONTINUOUS outcome Y is accounted for by a
    CATEGORICAL grouping G — the correlation-ratio eta-squared (eta^2), i.e. the share of Y's
    total sum of squares that lies BETWEEN the group means rather than WITHIN the groups.

    Given already-joined `rows`, a continuous `outcome_field` (Y) and a categorical
    `group_field` (G), it partitions Y's variation about its grand mean::

        between_ss = Σ_g n_g · (mean_g − grand_mean)^2     (variation BETWEEN group means)
        within_ss  = Σ_g Σ_{i∈g} (y_i − mean_g)^2          (variation WITHIN groups)
        total_ss   = Σ_i (y_i − grand_mean)^2 = between_ss + within_ss
        eta_squared = between_ss / total_ss ∈ [0, 1]

    eta^2 is the share of Y's spread accounted for by G — equivalently the R^2 of a one-way
    ANOVA (Y regressed on group indicators). STRICTLY DESCRIPTIVE: a variance-accounted-for
    fact, NOT a claim that G causes, drives, or determines Y.

    The grouping is CATEGORICAL: rows are grouped by the RAW value of `group_field` compared
    as a string (str(value)), so a numeric 0/1 flag and a "Has quota"/"No quota" label both
    work and group identically to how they ship. The outcome is coerced with the module's
    drop-missing discipline: a row whose outcome is missing/non-numeric, or whose group is
    None / a blank string, is SKIPPED, so n is the clean count.

    Returns a dict (None under the guards below)::

        {
          "outcome_field": str, "group_field": str,
          "n": int, "k": int,                       # clean rows; number of distinct groups
          "grand_mean": float,
          "between_ss": float, "within_ss": float, "total_ss": float,
          "eta_squared": float,
          "groups": [ {"group": <raw value>, "n": int, "mean": float}, ... ],  # sorted by str(group)
        }

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way from the shipped rows +
    the badge's outcome/group columns, so a clean badge matches): rows are grouped by
    str(group value); the outcome is pulled with the module's numeric coercion (_coerce_number);
    every sum is full float precision (no rounding); the `groups` list is sorted by str(group)
    so display order is stable (eta^2 itself is order-independent).

    Guards (return None): fewer than 2 clean rows, fewer than 2 distinct groups (no between-
    group contrast to measure), or a constant outcome (total_ss == 0 — eta^2 undefined)."""
    # Group the clean (outcome-numeric, group-present) rows by str(group value). The first raw
    # value seen for a key is kept for display; grouping/ordering use its string form.
    sums = {}     # str(group) -> running sum of y
    counts = {}   # str(group) -> n
    raw = {}      # str(group) -> first raw group value seen (for display)
    ys = []       # all clean outcomes (for the grand-mean total_ss)
    for r in rows:
        g = r.get(group_field)
        if g is None or (isinstance(g, str) and not g.strip()):
            continue
        y = _coerce_number(r.get(outcome_field))
        if y is None:
            continue
        gk = str(g)
        sums[gk] = sums.get(gk, 0.0) + y
        counts[gk] = counts.get(gk, 0) + 1
        if gk not in raw:
            raw[gk] = g
        ys.append(y)

    n = len(ys)
    k = len(counts)
    if n < 2 or k < 2:
        return None  # need >= 2 rows and >= 2 groups for a between-group contrast.

    grand_mean = sum(ys) / n
    total_ss = sum((y - grand_mean) ** 2 for y in ys)
    if total_ss == 0:
        return None  # constant outcome — eta^2 undefined (nothing to apportion).

    between_ss = 0.0
    group_means = {}
    for gk in counts:
        mean_g = sums[gk] / counts[gk]
        group_means[gk] = mean_g
        between_ss += counts[gk] * (mean_g - grand_mean) ** 2
    within_ss = total_ss - between_ss
    eta_squared = between_ss / total_ss

    groups = [
        {"group": raw[gk], "n": counts[gk], "mean": group_means[gk]}
        for gk in sorted(counts)
    ]
    return {
        "outcome_field": outcome_field,
        "group_field": group_field,
        "n": n,
        "k": k,
        "grand_mean": grand_mean,
        "between_ss": between_ss,
        "within_ss": within_ss,
        "total_ss": total_ss,
        "eta_squared": eta_squared,
        "groups": groups,
    }


# ---------------------------------------------------------------------------
# Deterministic concentration / inequality (the "how unevenly distributed" primitive).
# ---------------------------------------------------------------------------

def _coerce_nonneg(v):
    """Coerce v to a non-negative float, else None. Accepts int/float and numeric strings
    (mirrors integrity._coerce_number — bools and blanks rejected); a successfully-coerced
    NEGATIVE value returns the sentinel float('-inf') so a caller can distinguish 'missing /
    non-numeric -> drop' from 'present but negative -> Gini undefined, bail'."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
    else:
        return None
    return f if f >= 0 else float("-inf")


def _clean_nonneg_values(rows, value_field):
    """Extract the clean non-negative float list for `value_field` across `rows`, applying
    the module's drop-missing discipline: a row whose value_field is missing/non-numeric is
    SKIPPED (so n is the clean count). Returns (values, ok): ok is False if ANY present value
    is negative (concentration/Gini is undefined for negatives — the caller must bail with
    None). Shared by gini_from_rows and topk_share_from_rows so the extraction is identical."""
    values = []
    for r in rows:
        c = _coerce_nonneg(r.get(value_field))
        if c is None:
            continue  # missing / non-numeric -> drop
        if c == float("-inf"):
            return [], False  # a present negative -> undefined
        values.append(c)
    return values, True


def gini_from_rows(rows, value_field):
    """DESCRIPTIVE concentration recompute core (the integrity-gate target): the Gini
    coefficient of one non-negative numeric column `value_field` across `rows`.

    Sort the clean values ascending as x_(1..n) and apply the exact sorted-rank formula::

        G = (2 * Σ_{i=1}^n i·x_(i)) / (n · Σx) − (n+1)/n        (i is the 1-based rank)

    G lies in [0, 1): 0 = perfectly even (a constant column), higher = more concentrated.

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way from the shipped rows
    + the badge's value_column, so a clean badge matches): values are pulled with the module's
    drop-missing coercion (a row whose value_field is missing/non-numeric is skipped, so n is
    the clean count), then sorted ascending in full float precision (no rounding).

    Returns None when n < 2, Σx <= 0, or ANY present value is negative (Gini is undefined for
    negatives) — degenerate inputs the caller treats as 'nothing to certify'."""
    values, ok = _clean_nonneg_values(rows, value_field)
    if not ok:
        return None  # a negative value — Gini undefined
    n = len(values)
    if n < 2:
        return None
    total = sum(values)
    if total <= 0:
        return None
    values.sort()  # ascending: x_(1) .. x_(n)
    weighted = sum((i + 1) * x for i, x in enumerate(values))  # Σ i·x_(i), i 1-based
    return (2.0 * weighted) / (n * total) - (n + 1.0) / n


def topk_share_from_rows(rows, value_field, k):
    """DESCRIPTIVE concentration recompute core: the share of `value_field`'s column total
    held by the top `k` rows — sort the clean values DESCENDING, return sum(top k) / sum(all).

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way): values are pulled
    with the module's drop-missing coercion (missing/non-numeric rows skipped), then sorted
    descending in full float precision; if k >= n the share is exactly 1.0.

    Returns None when n < 1, k < 1, Σ <= 0, or ANY present value is negative."""
    if k < 1:
        return None
    values, ok = _clean_nonneg_values(rows, value_field)
    if not ok:
        return None  # a negative value — share undefined
    n = len(values)
    if n < 1:
        return None
    total = sum(values)
    if total <= 0:
        return None
    if k >= n:
        return 1.0
    values.sort(reverse=True)  # descending: top first
    return sum(values[:k]) / total


def period_return_from_rows(rows, price_field, period_field):
    """DESCRIPTIVE period-return recompute core (the integrity-gate target): the ordered
    %-change series of a price/level column `price_field` over the ordering column
    `period_field`, plus the total period return.

    The returns list has one entry per consecutive period pair:
    pct_change_t = p_t / p_{t-1} - 1.0. The total return is p_last / p_first - 1.0.

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way from the shipped rows
    + the badge's price_field/period_field, so a clean badge matches): rows are kept only when
    BOTH price_field is numeric (coerced to float via the module's drop-missing discipline) and
    period_field is present and non-empty (a missing/blank either side -> the row is dropped).
    If a period_field value REPEATS, the duplicate is collapsed to ONE price per period keeping
    the LAST occurrence in input order (last-wins), so the return series is well-defined. The
    surviving (period, price) pairs are then sorted ascending by period_field (string ISO dates
    sort chronologically; numeric/string periods sort naturally) — a STABLE sort, in full float
    precision (no rounding).

    Returns a dict::

        {"price_field":..., "period_field":..., "n": <periods kept>,
         "first_period":..., "last_period":..., "first_price":..., "last_price":...,
         "total_return": float,
         "returns": [ {period_field: <p>, "pct_change": float}, ... ]}   # n-1 entries

    Returns None when fewer than 2 distinct periods survive (n < 2 — need two points for a
    return), or on the zero-prior-price degeneracy (any p_{t-1} == 0 makes its %-change
    undefined) — degenerate inputs the caller treats as 'nothing to certify'."""
    # Clean: keep rows with a numeric price AND a non-empty period; collapse duplicate periods
    # keeping the LAST price (last-wins). A plain dict preserves first-seen insertion order, and
    # reassigning an existing key keeps that original position — exactly last-wins-at-first-slot,
    # which we do not rely on because we sort by period below.
    by_period = {}
    for r in rows:
        period = r.get(period_field)
        if period is None:
            continue
        if isinstance(period, str) and not period.strip():
            continue
        price = _coerce_number(r.get(price_field))
        if price is None:
            continue
        by_period[period] = price  # last occurrence wins

    if len(by_period) < 2:
        return None

    ordered = sorted(by_period.items(), key=lambda kv: kv[0])  # ascending by period
    periods = [p for p, _ in ordered]
    prices = [v for _, v in ordered]

    returns = []
    for i in range(1, len(prices)):
        prev = prices[i - 1]
        if prev == 0:
            return None  # zero prior price -> %-change undefined
        returns.append({period_field: periods[i], "pct_change": prices[i] / prev - 1.0})

    if prices[0] == 0:
        return None  # total return undefined against a zero first price
    total_return = prices[-1] / prices[0] - 1.0

    return {
        "price_field": price_field,
        "period_field": period_field,
        "n": len(prices),
        "first_period": periods[0],
        "last_period": periods[-1],
        "first_price": prices[0],
        "last_price": prices[-1],
        "total_return": total_return,
        "returns": returns,
    }


def historical_percentile_from_rows(rows, move_field, observed=None):
    """DESCRIPTIVE percentile-rank recompute core (the integrity-gate target): where a single
    observed value sits within the historical distribution of one numeric column `move_field`
    across `rows` — a univariate statistic like gini/top_k_share.

    The historical distribution is the clean numeric column `move_field`. The `observed` value
    is the one point being ranked against it. If `observed` is None it DEFAULTS to the value of
    `move_field` in the LAST row of `rows` (in input order) that carries a numeric move_field —
    the "where does today's move sit in history" reading (the dataset is given most-recent last).
    If `observed` is supplied it is coerced to float and ranked as-is.

    Percentile rank (the midrank / Hazen-style definition, which splits ties symmetrically)::

        percentile_rank = (#{v < observed} + 0.5 · #{v == observed}) / N

    where v ranges over the N clean historical values and N is the clean count. The result lies
    in [0, 1].

    DETERMINISM CONTRACT (the integrity gate recomputes THIS exact way from the shipped rows +
    the badge's move_field and the badge's persisted `observed`, so a clean badge matches):
    historical values are pulled with the module's drop-missing coercion (a row whose move_field
    is missing/non-numeric is skipped, so N is the clean count); comparisons use full float
    precision (no rounding); the strict-less + half-equal counts above are computed exactly.

    Returns a dict::

        {"move_field":..., "observed": float, "n": N,
         "percentile_rank": float (in [0,1]), "min": float, "max": float}

    Returns None when N < 2 (a percentile needs a distribution), or when `observed` is None and
    no row carries a numeric move_field (nothing to rank) — degeneracies the caller treats as
    'nothing to certify'."""
    vals = []
    last_numeric = None
    for r in rows:
        c = _coerce_number(r.get(move_field))
        if c is None:
            continue  # missing / non-numeric -> drop
        vals.append(c)
        last_numeric = c  # track the last clean value for the observed default

    n = len(vals)
    if n < 2:
        return None  # a percentile needs a distribution

    if observed is None:
        if last_numeric is None:
            return None  # nothing to rank
        observed = last_numeric
    else:
        observed = float(observed)

    below = sum(1 for v in vals if v < observed)
    equal = sum(1 for v in vals if v == observed)
    percentile_rank = (below + 0.5 * equal) / n

    return {
        "move_field": move_field,
        "observed": observed,
        "n": n,
        "percentile_rank": percentile_rank,
        "min": min(vals),
        "max": max(vals),
    }


# ---------------------------------------------------------------------------
# Deterministic clustering / typology (the "N distinct profiles" primitive).
# ---------------------------------------------------------------------------

def same_partition(labels_a, labels_b):
    """Do two labelings induce the SAME grouping of indices, ignoring the label NAMES?

    Clustering label numbers are arbitrary (cluster "0" in one run can be cluster "2" in
    another) — what is meaningful, and what the integrity gate certifies, is the
    PARTITION: which indices fall together. Two labelings are the same partition iff
    there is a bijection between their label sets that maps one to the other; equivalently
    (and how this checks it) for every pair of indices (i, j), they share a label in `a`
    iff they share a label in `b`. Implemented as a label->label consistency check in both
    directions, which is O(n). Returns False if the lengths differ.
    """
    if len(labels_a) != len(labels_b):
        return False
    fwd = {}  # label in a -> label in b
    bwd = {}  # label in b -> label in a
    for la, lb in zip(labels_a, labels_b):
        if la in fwd:
            if fwd[la] != lb:
                return False
        else:
            fwd[la] = lb
        if lb in bwd:
            if bwd[lb] != la:
                return False
        else:
            bwd[lb] = la
    return True


def _sq_dist(p, q):
    """Squared Euclidean distance between two equal-length coordinate lists. Squared (no
    sqrt) because every comparison this module makes — nearest centroid, farthest point —
    is monotonic in distance, so the sqrt is wasted work AND a needless rounding step that
    could perturb a tie. Pure stdlib."""
    return sum((a - b) ** 2 for a, b in zip(p, q))


def cluster_entities(rows, feature_specs, k):
    """FULLY DETERMINISTIC clustering: partition entities (one per row) into `k` profiles
    by their standardized feature vectors, so a story can headline "the population falls
    into k distinct types" instead of one coefficient.

    `rows`          : list of joined dicts, one per entity (order is the canonical index).
    `feature_specs` : ordered list of (field, transform) with transform "raw" or "log"
                      (natural log of the RAW value — same convention as
                      regress_from_rows / residuals_from_rows). These columns define an
                      entity's profile.
    `k`             : number of clusters, k >= 2.

    Returns a dict (None under the guards below)::

        {
          "labels": [int per row, 0..k-1, aligned to `rows` order],
          "k": k,
          "features": [field, ...],                 # in feature_specs order
          "transforms": {field: "raw"|"log"},
          "centroids": [[coord, ...] per cluster],   # in STANDARDIZED feature space
          "standardization": {field: {"mean": .., "sd": ..}},  # raw->z (per feature)
          "iterations": int,                          # Lloyd iterations actually run
        }

    DETERMINISM CONTRACT (the certification contract — the integrity gate recomputes the
    assignment from the shipped feature columns + these specs and requires
    `same_partition(shipped_labels, recomputed_labels)` to be True; there is ZERO
    randomness, so k-means++/random init would NOT certify):

      1. Feature matrix. Each feature column is built by applying its transform ("log" =>
         math.log of the RAW value; "raw" => value as-is), then STANDARDIZED to z-scores
         by POPULATION sd (÷n) — the exact convention of `_zscore` / `_pearson` moments —
         so features on different scales are comparable and no single big-scale feature
         dominates the Euclidean distance. A zero-variance feature contributes 0 to every
         distance (its standardized column is all zeros), handled gracefully rather than
         dropped, so the feature list/centroid widths stay aligned to `feature_specs`.

      2. Deterministic init — farthest-first traversal:
         * The FIRST centroid is the standardized point CLOSEST to the global mean (the
           most central point); ties -> LOWEST input row index.
         * Each NEXT centroid is the point with the MAXIMUM distance to its nearest
           already-chosen centroid; ties -> LOWEST input row index. Repeat until k chosen.

      3. Lloyd iterations (max 100):
         * Assign each point to its NEAREST centroid (squared Euclidean in standardized
           space); ties -> LOWEST centroid index.
         * Recompute each centroid as the mean of its assigned points. An EMPTY cluster
           keeps its previous centroid (deterministic — no random reseed).
         * Stop when assignments stop changing or max-iter is hit.

    Note: the LABEL NUMBERS are arbitrary (they reflect init order, not anything intrinsic)
    — only the PARTITION (which entities group together) is the deterministic, certified
    object. Compare two runs with `same_partition`, never by equality of the label lists.

    Guards (return None): n < k; fewer than k DISTINCT standardized points (cannot seed k
    separate centroids); a "log" feature with a non-positive raw value (log undefined).
    """
    if k < 2:
        raise ValueError("cluster_entities needs k >= 2")
    fields = [f for f, _t in feature_specs]
    transforms = {f: (t if t == "log" else "raw") for f, t in feature_specs}
    n = len(rows)
    if n < k:
        return None  # cannot form k non-empty clusters from < k entities

    # --- Build raw feature columns; bail on missing/non-numeric or log-of-nonpositive. ---
    try:
        raw_cols = {f: [float(r[f]) for r in rows] for f in fields}
    except (KeyError, TypeError, ValueError):
        return None
    cols = {}
    for f in fields:
        col = raw_cols[f]
        if transforms[f] == "log":
            if not all(v > 0 for v in col):
                return None  # log of a non-positive value is undefined
            cols[f] = [math.log(v) for v in col]
        else:
            cols[f] = list(col)

    # --- Standardize each column by POPULATION sd (÷n), matching _zscore conventions. A
    # zero-variance column standardizes to all-zeros (contributes 0 distance). ---
    standardization = {}
    z_cols = {}
    for f in fields:
        col = cols[f]
        m = sum(col) / n
        var = sum((x - m) ** 2 for x in col) / n
        sd = math.sqrt(var)
        standardization[f] = {"mean": m, "sd": sd}
        if sd == 0:
            z_cols[f] = [0.0] * n
        else:
            z_cols[f] = [(x - m) / sd for x in col]

    # Standardized points aligned to `rows` order (the canonical index space).
    points = [[z_cols[f][i] for f in fields] for i in range(n)]

    # Need at least k DISTINCT points to seed k separate centroids.
    distinct = {tuple(p) for p in points}
    if len(distinct) < k:
        return None

    # --- Deterministic init: farthest-first traversal. ---
    dim = len(fields)
    mean_point = [sum(z_cols[f]) / n for f in fields]
    # First centroid: closest to the global mean; ties -> lowest index.
    best_i = 0
    best_d = _sq_dist(points[0], mean_point)
    for i in range(1, n):
        d = _sq_dist(points[i], mean_point)
        if d < best_d:  # strict < keeps the LOWEST index on a tie
            best_d = d
            best_i = i
    chosen = [best_i]
    # nearest_d[i] = squared distance from point i to its nearest chosen centroid.
    nearest_d = [_sq_dist(points[i], points[chosen[0]]) for i in range(n)]
    while len(chosen) < k:
        # Next centroid: the point farthest from its nearest chosen centroid; ties ->
        # lowest index. (Already-chosen points have nearest_d == 0, so they never win.)
        far_i = 0
        far_d = nearest_d[0]
        for i in range(1, n):
            if nearest_d[i] > far_d:  # strict > keeps the LOWEST index on a tie
                far_d = nearest_d[i]
                far_i = i
        chosen.append(far_i)
        # Refresh nearest_d against the newly added centroid.
        cpt = points[far_i]
        for i in range(n):
            d = _sq_dist(points[i], cpt)
            if d < nearest_d[i]:
                nearest_d[i] = d
    centroids = [list(points[c]) for c in chosen]

    # --- Lloyd iterations (deterministic assignment + mean update). ---
    def _assign(cents):
        labs = []
        for p in points:
            best_c = 0
            best_cd = _sq_dist(p, cents[0])
            for c in range(1, k):
                d = _sq_dist(p, cents[c])
                if d < best_cd:  # strict < keeps the LOWEST centroid index on a tie
                    best_cd = d
                    best_c = c
            labs.append(best_c)
        return labs

    labels = _assign(centroids)
    max_iter = 100
    iterations = 0
    for _ in range(max_iter):
        iterations += 1
        # Recompute centroids as the mean of assigned points; empty cluster keeps its
        # previous centroid (deterministic — no random reseed).
        sums = [[0.0] * dim for _ in range(k)]
        counts = [0] * k
        for lab, p in zip(labels, points):
            counts[lab] += 1
            srow = sums[lab]
            for d in range(dim):
                srow[d] += p[d]
        new_centroids = []
        for c in range(k):
            if counts[c] == 0:
                new_centroids.append(list(centroids[c]))  # keep previous
            else:
                new_centroids.append([sums[c][d] / counts[c] for d in range(dim)])
        centroids = new_centroids
        new_labels = _assign(centroids)
        if new_labels == labels:
            labels = new_labels
            break
        labels = new_labels

    return {
        "labels": labels,
        "k": k,
        "features": list(fields),
        "transforms": transforms,
        "centroids": centroids,
        "standardization": standardization,
        "iterations": iterations,
    }


# ---------------------------------------------------------------------------
# Deterministic change-point / segmentation (the "where did the trend break?" primitive).
# ---------------------------------------------------------------------------

# Fixed algorithm parameters. They are CONSTANTS (not arguments the caller tunes) so the
# integrity gate recomputes the IDENTICAL segmentation from the shipped (year, value)
# columns without needing to know any per-story knob — exactly like cluster_entities'
# fixed init/Lloyd rules. Changing any of these changes the certified partition for every
# change-point story, so they live in ONE place and are imported by the gate.
CHANGE_POINT_MIN_SEG = 3            # min points per segment (>=3 so a line keeps residual df)
CHANGE_POINT_MIN_DROP_FRAC = 0.05   # a split must cut SSE by >= 5% of the whole-series SST
CHANGE_POINT_MAX_SEGMENTS = 5       # cap on segments (bounds the recursion)


def _line_fit_sse(xs, ys):
    """OLS line of y on x over the given points; return (slope, intercept, sse) or None if
    undefined (n<2 or x constant). Reuses _ols_simple so the fit matches the rest of this
    module's regression math. Pure stdlib."""
    fit = _ols_simple(xs, ys)
    if fit is None:
        return None
    slope, intercept = fit
    sse = 0.0
    for x, y in zip(xs, ys):
        e = y - (slope * x + intercept)
        sse += e * e
    return slope, intercept, sse


def segment_points(xs, ys):
    """FULLY DETERMINISTIC piecewise-linear segmentation (binary segmentation) of a SINGLE
    time series: given paired (xs, ys) in TIME ORDER (xs is the time axis, e.g. year as
    float), partition the index range into contiguous segments — each an OLS line of y on x
    — splitting only where a break cuts the sum of squared errors enough to be worth it. The
    detected breakpoints are the trend's convergence/divergence inflection points.

    Returns a dict, or None only if the whole series cannot be fit (n < 2, or x constant)::

        {
          "labels":      [int per point, 0..S-1, CONTIGUOUS in time order],
          "breakpoints": [index, ...],     # start index of each segment AFTER the first
          "segments":    [{"start","end","slope","intercept","sse","n"}, ...],
          "n_segments":  S,
          "fitted":      [float per point, its segment's OLS prediction at xs[i]],
        }

    DETERMINISM CONTRACT (the integrity gate recomputes this from the shipped year+value
    columns, sorted by year, and requires same_partition(shipped_segment, recomputed) AND
    element-wise fitted match — there is ZERO randomness anywhere):

      * The acceptance reference SST is the total sum of squares of the WHOLE series about
        its mean, computed ONCE. A candidate split at index s (lo < s < hi) is scored by
        SSE_left([lo,s)) + SSE_right([s,hi)); the best (lowest combined SSE; ties -> LOWEST
        s) is accepted iff (SSE_subrange - best_combined) >= CHANGE_POINT_MIN_DROP_FRAC * SST.
      * Binary segmentation: accept the best split of a range, then recurse into the LEFT
        sub-range, then the RIGHT (depth-first, left-first). A range is not split when it
        has < 2*CHANGE_POINT_MIN_SEG points, when no candidate clears the threshold, or when
        CHANGE_POINT_MAX_SEGMENTS segments already exist (the cap is applied in this DFS
        order — documented because it makes the result reproducible, not arbitrary).
      * Each FINAL segment's (slope, intercept) is refit by OLS over its own points and
        fitted[i] = slope*xs[i] + intercept for i in that segment. Full float precision —
        no rounding — so the recompute matches bit-for-bit; callers round for display.
    """
    n = len(xs)
    if n != len(ys):
        return None
    whole = _line_fit_sse(xs, ys)
    if whole is None:
        return None
    my = sum(ys) / n
    sst = sum((y - my) ** 2 for y in ys)

    breaks = []  # accepted split indices (kept sorted)

    def recurse(lo, hi):
        if (hi - lo) < 2 * CHANGE_POINT_MIN_SEG:
            return
        if (len(breaks) + 1) >= CHANGE_POINT_MAX_SEGMENTS:
            return  # cap reached (in DFS order); leave this range whole
        sub = _line_fit_sse(xs[lo:hi], ys[lo:hi])
        if sub is None:
            return
        sub_sse = sub[2]
        best = None  # (combined_sse, split_index)
        for s in range(lo + CHANGE_POINT_MIN_SEG, hi - CHANGE_POINT_MIN_SEG + 1):
            left = _line_fit_sse(xs[lo:s], ys[lo:s])
            right = _line_fit_sse(xs[s:hi], ys[s:hi])
            if left is None or right is None:
                continue
            comb = left[2] + right[2]
            if best is None or comb < best[0]:  # strict < keeps the LOWEST s on a tie
                best = (comb, s)
        if best is None:
            return
        if (sub_sse - best[0]) < CHANGE_POINT_MIN_DROP_FRAC * sst:
            return  # not enough SSE reduction to justify a break
        s = best[1]
        breaks.append(s)
        breaks.sort()
        recurse(lo, s)
        recurse(s, hi)

    recurse(0, n)
    breaks.sort()

    # Contiguous labels from the accepted breakpoints (a new label at each breakpoint).
    labels = [0] * n
    bset = set(breaks)
    cur = 0
    for i in range(n):
        if i in bset:
            cur += 1
        labels[i] = cur

    # Segment boundaries (start, end-exclusive) in time order; refit each + fitted values.
    bounds = []
    start = 0
    for b in breaks:
        bounds.append((start, b))
        start = b
    bounds.append((start, n))

    segments = []
    fitted = [0.0] * n
    for (lo, hi) in bounds:
        fit = _line_fit_sse(xs[lo:hi], ys[lo:hi])
        if fit is None:
            # Degenerate segment (constant x within it) — fitted = the segment's mean y.
            # (Cannot arise for a series with strictly increasing time, but kept exact so
            # the gate's recompute matches this branch too.)
            m = sum(ys[lo:hi]) / (hi - lo)
            slope = intercept = None
            for i in range(lo, hi):
                fitted[i] = m
            sse = sum((ys[i] - m) ** 2 for i in range(lo, hi))
        else:
            slope, intercept, sse = fit
            for i in range(lo, hi):
                fitted[i] = slope * xs[i] + intercept
        segments.append({"start": lo, "end": hi, "slope": slope,
                         "intercept": intercept, "sse": sse, "n": hi - lo})

    return {
        "labels": labels,
        "breakpoints": list(breaks),
        "segments": segments,
        "n_segments": len(bounds),
        "fitted": fitted,
    }


def segment_series_from_rows(rows, time_field, value_field):
    """Single-entity convenience wrapper over segment_points: sort `rows` by float(time_
    field), pull float(value_field), and segment. Returns the segment_points dict PLUS
    "order" (the input-row indices in time-sorted order, so a caller can map labels/fitted
    back to original row order). None if any time/value is missing/non-numeric or the series
    cannot be fit.

    The integrity gate calls THIS to recompute a change-point dataset: it rebuilds the
    (time, value) rows from the shipped columns and requires same_partition on the segment
    labels plus an element-wise fitted match. Sorting here (ties -> lowest input index) makes
    the certification independent of the order rows happen to be shipped in.
    """
    try:
        keyed = []
        for i, r in enumerate(rows):
            t = float(r[time_field])
            v = float(r[value_field])
            keyed.append((t, i, v))
    except (KeyError, TypeError, ValueError):
        return None
    keyed.sort(key=lambda tiv: (tiv[0], tiv[1]))  # ties -> lowest original index
    order = [i for _t, i, _v in keyed]
    xs = [t for t, _i, _v in keyed]
    ys = [v for _t, _i, v in keyed]
    res = segment_points(xs, ys)
    if res is None:
        return None
    res = dict(res)
    res["order"] = order
    return res


def multi_regress(id_outcome, predictor_ids, year=None, on=None, standardize=True,
                  log_skewed=True, values=None, value_outcome=None, data_dir=None):
    """Multiple regression: the multivariate analogue of residualize(). Inner-joins the
    outcome dataset and ALL predictor datasets on their shared key, optionally filters
    to a single-year cross-section, log-transforms right-skewed positive predictors
    (reusing residualize's exact skew rule), and fits a pure-stdlib OLS.

    Parameters mirror residualize/inner_join conventions:
      id_outcome      : catalog id of the outcome (dependent) series.
      predictor_ids   : list of catalog ids for the predictors (independent vars).
      year            : None (POOLED panel — emits the same pooled-panel warning
                        residualize does), a concrete YYYY (single-year cross-section,
                        joined on the non-year key only — the panel-autocorrelation-free
                        number), or "auto" (the year maximizing joined n).
      standardize     : report standardized betas (z-scored predictors & outcome) as the
                        headline "which matters most" coefficient. (Always computed; the
                        flag is kept for parity / future raw-coef toggling.)
      log_skewed      : log-transform right-skewed positive predictors (default True).

    Returns the residualize-shaped envelope ("op": "multi_regress"): ids / columns /
    rows / n / stats. CRITICAL: the shipped `rows` carry the RAW joined values; the
    per-predictor `transform` ("raw"|"log") in stats tells a downstream program how to
    re-derive every number deterministically (z-scoring shipped columns; logging the
    recorded columns), so the integrity gate recomputes identical stats.
    """
    if not isinstance(predictor_ids, (list, tuple)) or len(predictor_ids) < 1:
        raise ValueError("multi_regress needs at least 1 predictor id")
    ids = [id_outcome] + list(predictor_ids)
    if values is not None and len(values) != len(predictor_ids):
        raise ValueError("--values must have one entry per predictor id")
    join_values = None
    if value_outcome or values:
        join_values = [value_outcome] + list(values or [None] * len(predictor_ids))

    res = multi_join(ids, on=on, values=join_values, data_dir=data_dir)
    on_keys = res["on"]
    f_out = res["value_fields"][0]
    f_preds = res["value_fields"][1:]
    rows = res["rows"]

    # --- Optional single-year cross-section (avoids panel-autocorrelation inflation). ---
    has_year = "year" in on_keys
    resolved_year = None
    if year is not None:
        if not has_year:
            raise ValueError(
                f"--year requested but the join key {on_keys} has no 'year' column; "
                "these datasets are not a year panel."
            )
        if str(year) == "auto":
            # Pick the year maximizing joined n (string-typed years, like join.py).
            counts = {}
            for r in rows:
                counts[r["year"]] = counts.get(r["year"], 0) + 1
            if not counts:
                raise ValueError("no rows to choose an --auto year from")
            resolved_year = max(counts, key=lambda y: (counts[y], y))
        else:
            resolved_year = str(year)
        rows = [r for r in rows if r.get("year") == resolved_year]

    n = len(rows)
    k = len(f_preds)
    if n <= k + 1:
        return None  # underdetermined — gracefully no model (mirrors _ols_multi guard)

    pred_cols_raw = {f: [r[f] for r in rows] for f in f_preds}

    # --- Per-predictor transform decision (residualize's exact skew rule, positive). ---
    # The decision lives HERE (it needs the raw columns + log_skewed flag); the actual
    # fit/standardization/partial-r/VIF math is delegated to regress_from_rows so the
    # integrity gate recomputes byte-identical numbers from the shipped rows + the
    # per-predictor transform recorded below.
    predictor_specs = []
    for f in f_preds:
        col = pred_cols_raw[f]
        positive = all(v > 0 for v in col)
        if log_skewed and positive and _is_right_skewed(col):
            predictor_specs.append((f, "log"))
        else:
            predictor_specs.append((f, "raw"))

    core = regress_from_rows(rows, f_out, predictor_specs)
    if core is None:
        return None  # underdetermined / singular design
    r2 = core["r2"]
    adj_r2 = core["adj_r2"]
    predictors = core["predictors"]
    logged = core["logged"]
    vif = {f: predictors[f]["vif"] for f in f_preds}

    # --- Pooled-panel detection (identical to residualize). ---
    pooled = False
    n_years = None
    n_entities = None
    if has_year:
        years = {r["year"] for r in rows}
        n_years = len(years)
        entity_keys = [kk for kk in on_keys if kk != "year"]
        if entity_keys:
            n_entities = len({tuple(r[kk] for kk in entity_keys) for r in rows})
        pooled = n_years > 1

    # --- Warnings (human-readable, residualize's voice). ---
    warnings = []
    if pooled:
        warnings.append(
            f"pooled panel: the join key {on_keys} includes 'year' and spans "
            f"{n_years} years across {n_entities} entities; n={n} double-counts each "
            "entity and within-entity autocorrelation inflates the fit. Restrict to a "
            "single cross-section (--year YYYY|auto) before trusting these numbers."
        )
    high_vif = sorted((f for f in f_preds if vif[f] is not None and vif[f] > 10),
                      key=lambda f: -vif[f])
    mid_vif = sorted((f for f in f_preds
                      if vif[f] is not None and 5 < vif[f] <= 10),
                     key=lambda f: -vif[f])
    if high_vif:
        warnings.append(
            "SEVERE collinearity: " + ", ".join(
                f"{f} (VIF={vif[f]:.1f})" for f in high_vif)
            + " — VIF>10 means this predictor is nearly a linear combination of the "
            "others; its standardized beta is unstable and not separately interpretable."
        )
    if mid_vif:
        warnings.append(
            "moderate collinearity: " + ", ".join(
                f"{f} (VIF={vif[f]:.1f})" for f in mid_vif)
            + " — VIF>5; interpret these betas with caution."
        )
    if logged:
        warnings.append(
            "log-transformed (right-skewed positive predictors): "
            + ", ".join(logged)
            + " — model coefficients/betas for these are per unit of ln(value)."
        )

    # `predictors`/`r2`/`adj_r2`/`logged` already came from regress_from_rows above —
    # keyed by field name, matching `rows`.

    # --- Ship RAW joined rows (self-describing year carried in cross-section mode). ---
    out_rows = []
    for r in rows:
        nr = dict(r)
        if resolved_year is not None and "year" not in nr:
            nr["year"] = resolved_year
        out_rows.append(nr)

    return {
        "op": "multi_regress",
        "ids": list(ids),
        "outcome_id": id_outcome,
        "predictor_ids": list(predictor_ids),
        "outcome_field": f_out,
        "predictor_fields": list(f_preds),
        "on": on_keys,
        "year": resolved_year,
        "columns": list(res["columns"]),
        "rows": out_rows,
        "n": n,
        "stats": {
            "r2": r2,
            "adj_r2": adj_r2,
            "n": n,
            "k": k,
            "predictors": predictors,
            "pooled": pooled,
            "n_years": n_years,
            "n_entities": n_entities,
            "logged": logged,
            "warnings": warnings,
        },
    }


def within_regress(id_outcome, predictor_ids, entities=None, on=None, log_skewed=True,
                   values=None, value_outcome=None, data_dir=None):
    """Fixed-effects (within-entity) multiple regression over a PANEL — the honest answer to
    multi_regress's pooled-panel warning. Inner-joins the outcome + predictor datasets on
    their shared [entity, year] key, then estimates the WITHIN model (every variable demeaned
    by its entity mean, so time-invariant entity differences are absorbed) via
    within_regress_from_rows. Also reports the POOLED betas (regress_from_rows on the same raw
    rows) for contrast: pooled answers "across entities", within answers "within an entity
    over time", and they routinely disagree — that gap is the story.

    entities: optional list/set of entity keys (e.g. iso3) OR human labels (country/state)
              to restrict the panel to, applied to the joined rows BEFORE the within/pooled
              fit (a row is kept if its entity-key value OR its 'label' value is in the set).
              None (the default) keeps every joined entity; a focused subset lets a caller
              fit the within model on just the entities a story features.

    Returns a multi_regress-shaped envelope ("op":"within_regress") whose `stats` carry the
    WITHIN model (within=True, n_entities) plus a `pooled_betas` sub-block for the contrast,
    and whose shipped `rows` are the RAW joined panel rows (carrying the entity key + year)
    so the integrity gate demeans + refits from them. None if the join is not a panel (no
    'year' key, or not exactly one entity key), < 2 entities, insufficient within df, or a
    singular within design (e.g. a time-invariant predictor).
    """
    if not isinstance(predictor_ids, (list, tuple)) or len(predictor_ids) < 1:
        raise ValueError("within_regress needs at least 1 predictor id")
    ids = [id_outcome] + list(predictor_ids)
    if values is not None and len(values) != len(predictor_ids):
        raise ValueError("--values must have one entry per predictor id")
    join_values = None
    if value_outcome or values:
        join_values = [value_outcome] + list(values or [None] * len(predictor_ids))

    res = multi_join(ids, on=on, values=join_values, data_dir=data_dir)
    on_keys = res["on"]
    if "year" not in on_keys:
        return None  # not a year panel — within/FE is undefined without a time dimension
    entity_keys = [kk for kk in on_keys if kk != "year"]
    if len(entity_keys) != 1:
        return None  # need exactly one entity key to demean by
    entity_field = entity_keys[0]

    f_out = res["value_fields"][0]
    f_preds = res["value_fields"][1:]
    rows = res["rows"]

    # Optional entity subset: keep only the rows whose entity-key value OR human label is in
    # `entities`, applied BEFORE the within/pooled fit so a story can focus on its own set.
    if entities:
        wanted = set(entities)
        rows = [r for r in rows
                if r.get(entity_field) in wanted or r.get("label") in wanted]

    # Per-predictor transform decision: multi_regress's exact right-skew auto-log rule.
    predictor_specs = []
    for f in f_preds:
        col = [r[f] for r in rows]
        positive = all(v > 0 for v in col)
        if log_skewed and positive and _is_right_skewed(col):
            predictor_specs.append((f, "log"))
        else:
            predictor_specs.append((f, "raw"))

    within = within_regress_from_rows(rows, entity_field, f_out, predictor_specs)
    if within is None:
        return None
    # Pooled fit on the SAME raw rows + specs, for the within-vs-between contrast.
    pooled = regress_from_rows(rows, f_out, predictor_specs)

    years = {r["year"] for r in rows}
    n = len(rows)

    pooled_betas = None
    if pooled is not None:
        pooled_betas = {f: {"beta_std": pooled["predictors"][f]["beta_std"],
                            "partial_r": pooled["predictors"][f]["partial_r"]}
                        for f in f_preds}

    warnings = []
    # Flag predictors whose within and pooled betas flip sign or collapse — the headline.
    if pooled_betas is not None:
        for f in f_preds:
            wb = within["predictors"][f]["beta_std"]
            pb = pooled_betas[f]["beta_std"]
            if wb is not None and pb is not None and (wb * pb) < 0:
                warnings.append(
                    f"{f}: the within-entity beta ({wb:+.2f}) FLIPS SIGN versus the pooled "
                    f"beta ({pb:+.2f}) — the cross-entity association reverses once each "
                    "entity is its own control (a within-vs-between reversal).")
    if within["logged"]:
        warnings.append(
            "log-transformed (right-skewed positive predictors): "
            + ", ".join(within["logged"])
            + " — within coefficients are per unit of ln(value), demeaned by entity.")

    return {
        "op": "within_regress",
        "ids": list(ids),
        "outcome_id": id_outcome,
        "predictor_ids": list(predictor_ids),
        "outcome_field": f_out,
        "predictor_fields": list(f_preds),
        "entity_field": entity_field,
        "on": on_keys,
        "columns": list(res["columns"]),
        "rows": rows,
        "n": n,
        "n_years": len(years),
        "stats": {
            "within": True,
            "r2": within["r2"],
            "adj_r2": within["adj_r2"],
            "n": n,
            "k": within["k"],
            "n_entities": within["n_entities"],
            "predictors": within["predictors"],
            "logged": within["logged"],
            "pooled_betas": pooled_betas,
            "warnings": warnings,
        },
    }


# Collinearity bands (mirrors agents/journalist/critique.py's single-winner gate + multi_regress): a
# decomposition on a severely collinear adjustor set is an unstable artifact, not a finding.
DECOMP_VIF_SEVERE = 10.0
DECOMP_VIF_MODERATE = 5.0
# A decomposition needs a non-trivial unadjusted association to decompose; below this floor
# the share is numerically unstable and meaningless.
DECOMP_MIN_TOTAL_R = 0.1


def decompose_association(id_outcome, id_focal, adjustor_ids, year="auto", on=None,
                          log_skewed=True, values=None, value_outcome=None,
                          value_focal=None, data_dir=None):
    """DESCRIPTIVE association-decomposition over catalog datasets: inner-join the outcome,
    the focal, and the adjustor datasets on their shared key, optionally slice to a single
    cross-section, pick each variable's transform (the right-skew auto-log rule), and report
    how the observed focal–outcome association attenuates after adjusting for the adjustor
    set. STRICTLY DESCRIPTIVE — no mediation/pathway/channel claim.

    year: "auto" (default — when the join key has 'year', pick the single cross-section
          maximizing n, avoiding pooled-panel inflation), a concrete YYYY, or None (keep all
          joined rows as-is). With no 'year' in the key the rows are already a cross-section
          and year is ignored.

    Returns an envelope ("op":"decompose_association") with ids / columns / rows (the RAW
    joined rows the integrity gate recomputes from) / n / stats {total_r, adjusted_r,
    share_accounted, focal{field,transform,vif}, adjustors[{field,transform,vif}], n,
    warnings}. None if the decomposition is undefined (constant series, singular fit, or
    n <= k+1)."""
    if not isinstance(adjustor_ids, (list, tuple)) or len(adjustor_ids) < 1:
        raise ValueError("decompose_association needs at least 1 adjustor id")
    ids = [id_outcome, id_focal] + list(adjustor_ids)
    if values is not None and len(values) != len(adjustor_ids):
        raise ValueError("--values must have one entry per adjustor id")
    join_values = None
    if value_outcome or value_focal or values:
        join_values = ([value_outcome, value_focal]
                       + list(values or [None] * len(adjustor_ids)))

    res = multi_join(ids, on=on, values=join_values, data_dir=data_dir)
    on_keys = res["on"]
    f_out = res["value_fields"][0]
    f_focal = res["value_fields"][1]
    f_adj = res["value_fields"][2:]
    rows = res["rows"]

    # Optional single-year cross-section (avoids pooled-panel autocorrelation inflation).
    resolved_year = None
    if year is not None and "year" in on_keys:
        if str(year) == "auto":
            counts = {}
            for r in rows:
                counts[r["year"]] = counts.get(r["year"], 0) + 1
            if counts:
                resolved_year = max(counts, key=lambda y: (counts[y], y))
        else:
            resolved_year = str(year)
        if resolved_year is not None:
            rows = [r for r in rows if r.get("year") == resolved_year]

    # Per-variable transform: the right-skew auto-log rule (positive only), as elsewhere.
    def _spec(field):
        col = [r[field] for r in rows]
        positive = all(v > 0 for v in col)
        return (field, "log") if (log_skewed and positive and _is_right_skewed(col)) \
            else (field, "raw")

    focal_spec = _spec(f_focal)
    adjustor_specs = [_spec(f) for f in f_adj]

    core = decompose_association_from_rows(rows, f_out, focal_spec, adjustor_specs)
    if core is None:
        return None

    # Human-readable warnings (descriptive voice; never causal).
    warnings = []
    total_r = core["total_r"]
    if abs(total_r) < DECOMP_MIN_TOTAL_R:
        warnings.append(
            f"the unadjusted association is weak (|r|={abs(total_r):.2f} < "
            f"{DECOMP_MIN_TOTAL_R}); there is little association to decompose and the share "
            "is numerically unstable.")
    vifs = [("focal " + core["focal"]["field"], core["focal"]["vif"])] + \
           [(a["field"], a["vif"]) for a in core["adjustors"]]
    severe = [f for f, v in vifs if v is not None and v > DECOMP_VIF_SEVERE]
    moderate = [f for f, v in vifs if v is not None and DECOMP_VIF_MODERATE < v <= DECOMP_VIF_SEVERE]
    if severe:
        warnings.append(
            "SEVERE collinearity (VIF>10): " + ", ".join(severe)
            + " — the adjusted association is unstable and the decomposition is an artifact, "
            "not a finding.")
    if moderate:
        warnings.append("moderate collinearity (VIF>5): " + ", ".join(moderate)
                        + " — interpret the share with caution.")

    return {
        "op": "decompose_association",
        "ids": list(ids),
        "outcome_id": id_outcome,
        "focal_id": id_focal,
        "adjustor_ids": list(adjustor_ids),
        "outcome_field": f_out,
        "focal_field": f_focal,
        "adjustor_fields": list(f_adj),
        "on": on_keys,
        "year": resolved_year,
        "columns": list(res["columns"]),
        "rows": rows,
        "n": core["n"],
        "stats": {
            "total_r": core["total_r"],
            "adjusted_r": core["adjusted_r"],
            "share_accounted": core["share_accounted"],
            "n": core["n"],
            "focal": core["focal"],
            "adjustors": core["adjustors"],
            "warnings": warnings,
        },
    }


def categorical_decompose(id_outcome, id_group, value_outcome=None, value_group=None,
                          year=None, on=None, data_dir=None):
    """DESCRIPTIVE between-group variance decomposition over catalog datasets: inner-join a
    continuous outcome dataset and a CATEGORICAL grouping dataset on their shared key, then
    report eta^2 — the share of the outcome's variance accounted for by the grouping — via the
    shared eta_squared_from_rows core. STRICTLY DESCRIPTIVE (a variance-accounted-for fact, not
    a causal claim).

    Unlike the regression-family ops this does NOT route through multi_join: multi_join float-
    coerces every value column (its duplicate-key guard floats each value), which would reject a
    string group label like "Has quota". Instead the inner-join is built HERE, keeping the GROUP
    value VERBATIM (string or numeric) and coercing only the OUTCOME — both inputs still get
    multi_join's duplicate-join-key guard so a non-unique source can't silently collapse.

    year: with a 'year' in the shared key, "auto" picks the cross-section maximizing n, a
    concrete YYYY slices to it, None keeps all joined rows. Ignored when there is no 'year' key.

    Returns an envelope ("op":"categorical_decompose") with ids / columns / rows (the RAW joined
    rows the gate recomputes from) / n / stats (the eta_squared_from_rows dict). None if not
    estimable (constant outcome, fewer than 2 groups, or fewer than 2 rows)."""
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ho, ro = _read_tidy(id_outcome, data_dir)
    hg, rg = _read_tidy(id_group, data_dir)
    keys = on if on else _join_keys(ho, hg)
    if not keys:
        raise ValueError(
            f"no shared join key between {id_outcome!r} ({ho}) and {id_group!r} ({hg})")
    for eid, h in ((id_outcome, ho), (id_group, hg)):
        for kcol in keys:
            if kcol not in h:
                raise ValueError(f"join key {kcol!r} missing from {eid!r}")

    f_out = _resolve_value(ho, id_outcome, value_outcome)
    f_grp = _resolve_value(hg, id_group, value_group)
    # Distinct output column names even if both datasets' value column share a name.
    f_grp_out = f_grp if f_grp != f_out else f_grp + "_group"

    out_idx = _index_unique(id_outcome, ro, keys, f_out)  # key-tuple -> float (dup-guarded)

    # Group index: the RAW value (NOT floated), with multi_join's duplicate-join-key guard.
    grp_idx = {}
    dupes = []
    for r in rg:
        try:
            kt = tuple(r[kcol] for kcol in keys)
        except KeyError:
            continue
        gv = r.get(f_grp)
        if gv is None or (isinstance(gv, str) and not gv.strip()):
            continue
        if kt in grp_idx:
            dupes.append(kt)
        grp_idx[kt] = gv
    if dupes:
        raise ValueError(
            f"Dataset {id_group!r} has {len(dupes)} duplicate join key(s) "
            f"(e.g. {dupes[:5]!r}). A non-unique CSV produces a wrong group assignment — "
            "deduplicate the source before deriving.")

    # Human label per key (from whichever input carries a country/state column).
    label_col = None
    label_lookup = {}
    for h, rws in ((ho, ro), (hg, rg)):
        lc = next((c for c in ("country", "state") if c in h), None)
        if lc:
            label_col = lc
            for r in rws:
                try:
                    label_lookup[tuple(r[kcol] for kcol in keys)] = r.get(lc, "")
                except (KeyError, TypeError):
                    continue
            break

    common = sorted(set(out_idx) & set(grp_idx))
    rows = []
    for kt in common:
        nr = {kcol: v for kcol, v in zip(keys, kt)}
        nr[f_out] = out_idx[kt]
        nr[f_grp_out] = grp_idx[kt]
        if label_col:
            nr["label"] = label_lookup.get(kt, "")
        rows.append(nr)

    # Optional single-year cross-section (avoids pooling a panel across years).
    resolved_year = None
    if year is not None and "year" in keys:
        if str(year) == "auto":
            counts = {}
            for r in rows:
                counts[r["year"]] = counts.get(r["year"], 0) + 1
            if counts:
                resolved_year = max(counts, key=lambda y: (counts[y], y))
        else:
            resolved_year = str(year)
        if resolved_year is not None:
            rows = [r for r in rows if r.get("year") == resolved_year]

    stats = eta_squared_from_rows(rows, f_out, f_grp_out)
    if stats is None:
        return None

    columns = list(keys) + [f_out, f_grp_out] + (["label"] if label_col else [])
    return {
        "op": "categorical_decompose",
        "ids": [id_outcome, id_group],
        "outcome_id": id_outcome,
        "group_id": id_group,
        "outcome_field": f_out,
        "group_field": f_grp_out,
        "on": list(keys),
        "year": resolved_year,
        "columns": columns,
        "rows": rows,
        "n": stats["n"],
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# One-call synthesis wrappers. These collapse the multi-step dances above into a
# single call so multi-source synthesis and mechanism-decomposition are the path of
# LEAST resistance, not a hand-improvised script. They add NO new math — each wraps a
# certified core verbatim — and emit a derived dataset carrying full lineage
# (derived_from = the root source ids) ready to hand straight to BundleBuilder.
# ---------------------------------------------------------------------------

def _slice_year(rows, on_keys, year):
    """Optionally narrow joined `rows` to a single cross-section, matching the
    decompose_association/multi_regress convention exactly. Returns (rows, resolved_year).

    year: None keeps every row; "auto" picks the year maximizing n (only when 'year' is a
    join key); a concrete YYYY slices to it (string match — years are string-typed in the
    CSVs). With no 'year' in the key the rows are already a cross-section and year is ignored.
    """
    if year is None or "year" not in on_keys:
        return rows, None
    if str(year) == "auto":
        counts = {}
        for r in rows:
            counts[r["year"]] = counts.get(r["year"], 0) + 1
        if not counts:
            return rows, None
        resolved = max(counts, key=lambda y: (counts[y], y))
    else:
        resolved = str(year)
    return [r for r in rows if r.get("year") == resolved], resolved


def join_sources(ids, on=None, year=None, normalize_by=None, values=None,
                 out_field=None, data_dir=None):
    """Inner-join N catalog sources on their shared key in ONE call, with optional
    single-year cross-section and optional auto-normalization — the synthesis move the
    agent kept improvising as a multi_join + slice + per_capita/ratio dance.

    ids:          >= 2 catalog dataset ids. The shared join key is auto-detected as the
                  key columns common to ALL inputs (e.g. [iso3, year] or [fips, year]);
                  pass `on` to override.
    year:         None (pooled, all rows), "auto" (the cross-section maximizing n), or a
                  concrete YYYY — same convention as decompose_association/multi_regress.
                  Ignored when 'year' is not in the join key.
    normalize_by: optional dataset id (which MUST be one of `ids`) to use as a denominator,
                  auto-deriving a normalized metric `out_field` = first_value / denominator
                  per row (per-capita when it's a population, an intensity/ratio otherwise).
                  Rows where the denominator is zero are dropped (undefined). The first id
                  in `ids` is the numerator.
    values:       optional list parallel to `ids` giving each source's value column; default
                  each dataset's first value column.
    out_field:    name for the normalized column (default "per_<denominator_field>").

    Returns a badge-ready derived dataset envelope::

        {
          "op": "join_sources",
          "ids": [...], "derived_from": [...root source ids...],
          "on": [str, ...],            # string-typed join keys carried on every row
          "value_fields": [str, ...],  # one column per input (named by id, '-'->'_')
          "normalized_field": str|None,
          "year": str|None,            # resolved cross-section year (or None if pooled)
          "columns": [...], "rows": [...], "n": int,
        }

    The math is multi_join (+ the per_capita/ratio core when normalizing) verbatim, so the
    integrity gate recomputes identical numbers from the shipped rows.
    """
    res = multi_join(ids, on=on, values=values, data_dir=data_dir)
    rows, resolved_year = _slice_year(res["rows"], res["on"], year)
    field_names = list(res["value_fields"])

    normalized_field = None
    if normalize_by is not None:
        if normalize_by not in ids:
            raise ValueError(
                f"normalize_by={normalize_by!r} must be one of the joined ids {list(ids)}")
        if normalize_by == ids[0]:
            raise ValueError(
                "normalize_by names the numerator (the first id); pick a denominator source")
        num_field = field_names[0]                  # the first source is the numerator
        den_field = _safe_field(normalize_by)       # multi_join names columns by safe id
        normalized_field = out_field or f"per_{den_field}"
        kept = []
        for r in rows:
            den = r[den_field]
            if den == 0:
                continue  # division undefined — drop (mirrors per_capita/ratio)
            nr = dict(r)
            nr[normalized_field] = r[num_field] / den
            kept.append(nr)
        rows = kept

    columns = list(res["on"]) + field_names
    if normalized_field:
        columns.append(normalized_field)
    if "label" in res["columns"]:
        columns.append("label")
    return {
        "op": "join_sources",
        "ids": list(ids),
        "derived_from": list(ids),
        "on": res["on"],
        "value_fields": field_names,
        "normalize_by": normalize_by,
        "normalized_field": normalized_field,
        "year": resolved_year,
        "columns": columns,
        "rows": rows,
        "n": len(rows),
    }


def control_for(id_outcome, id_predictor, confound_ids, year="auto", on=None,
                log_skewed=True, values=None, value_outcome=None, value_predictor=None,
                data_dir=None):
    """Control a focal predictor's association with an outcome for one or more confounds in
    ONE call: the decomposition badge (total_r, adjusted_r, share, partial_r) PLUS a
    badge-ready derived dataset carrying lineage — the mechanism-decomposition move the
    agent kept improvising as a multi_join + transform + residualize dance.

    Thin wrapper over decompose_association (the certified, STRICTLY DESCRIPTIVE
    association-decomposition core — no mediation/pathway/causal claim): renames the
    arguments to the outcome / focal-predictor / confound vocabulary, surfaces the focal's
    adjusted partial r as `partial_r`, and attaches `derived_from` so the dataset is ready
    to hand straight to BundleBuilder.

    confound_ids: >= 1 catalog ids to adjust for (the adjustor set Z).
    year:         "auto" (default — the cross-section maximizing n, avoiding pooled-panel
                  inflation), a concrete YYYY, or None (keep all joined rows).
    log_skewed:   auto-log right-skewed positive variables (the shared skew rule).

    Returns an envelope ("op":"control_for") with ids / derived_from / outcome+focal+confound
    fields / on / year / columns / rows (the RAW joined rows the gate recomputes from) / n /
    stats {total_r, adjusted_r, partial_r, share_accounted, focal, adjustors, n, warnings}.
    None when the decomposition is undefined (constant series, singular fit, or n <= k+1).
    """
    if not isinstance(confound_ids, (list, tuple)) or len(confound_ids) < 1:
        raise ValueError("control_for needs at least 1 confound id")
    res = decompose_association(
        id_outcome, id_predictor, confound_ids, year=year, on=on, log_skewed=log_skewed,
        values=values, value_outcome=value_outcome, value_focal=value_predictor,
        data_dir=data_dir)
    if res is None:
        return None
    ids = res["ids"]
    stats = dict(res["stats"])
    # partial_r is the focal's adjusted partial — the headline "does the link survive?".
    stats["partial_r"] = stats["adjusted_r"]
    return {
        "op": "control_for",
        "ids": ids,
        "derived_from": list(ids),
        "outcome_id": id_outcome,
        "predictor_id": id_predictor,
        "confound_ids": list(confound_ids),
        "outcome_field": res["outcome_field"],
        "predictor_field": res["focal_field"],
        "confound_fields": res["adjustor_fields"],
        "on": res["on"],
        "year": res["year"],
        "columns": res["columns"],
        "rows": res["rows"],
        "n": res["n"],
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# Deterministic bootstrap confidence interval (the "how sure are we of THAT number?"
# primitive). A generic, gate-recomputable percentile-bootstrap wrapper around ANY of the
# certified *_from_rows statistics: it resamples the shipped rows with replacement, re-runs
# the statistic, and returns the percentile CI of its HEADLINE scalar. STRICTLY DESCRIPTIVE
# — a sampling-variability fact about the statistic, not a significance test or causal claim.
# ---------------------------------------------------------------------------

# Fixed algorithm constants. They are CONSTANTS (defaults the gate uses verbatim), not knobs
# the caller tunes per story, so the integrity gate recomputes the IDENTICAL interval from the
# shipped rows + the statistic + (level, iterations) without needing a per-story seed — exactly
# like change-point's fixed thresholds. Changing any of these changes every certified interval.
BOOTSTRAP_ITERATIONS = 1000        # resamples (fixed default; exposed so the gate matches it)
BOOTSTRAP_LEVEL = 0.95             # central confidence level -> 2.5/97.5 percentiles
BOOTSTRAP_SEED_SALT = "derive.bootstrap.v1"  # fixed salt folded into the data-derived seed


def _bootstrap_seed(rows, level, iterations):
    """Derive a STABLE integer seed from the input — a SHA-256 of the canonically-serialized
    rows plus the (level, iterations) knobs and a fixed salt. Identical inputs => identical
    seed => byte-identical resamples => byte-identical interval, which is what lets the gate
    reproduce it. json.dumps(sort_keys) canonicalizes dict order so row key order can't
    perturb the seed. Pure stdlib (hashlib); never touches a nondeterministic source."""
    payload = json.dumps(
        {"rows": rows, "level": level, "iterations": iterations,
         "salt": BOOTSTRAP_SEED_SALT},
        sort_keys=True, separators=(",", ":"), default=str,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")  # 64-bit seed for random.Random


def _percentile(sorted_vals, q):
    """The q-quantile (q in [0,1]) of an already-ASCENDING-sorted list by LINEAR interpolation
    between order statistics (the type-7 / NumPy-default convention). Pure stdlib; the list
    must be sorted and non-empty."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)            # 0-based fractional rank
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_ci(rows, statistic, level=BOOTSTRAP_LEVEL, iterations=BOOTSTRAP_ITERATIONS):
    """DETERMINISTIC percentile-bootstrap confidence interval recompute core (the integrity-
    gate target): a generic wrapper that puts a CI around the HEADLINE scalar of ANY certified
    statistic. `statistic` is a callable mapping a list of rows -> that scalar (or None when a
    resample degenerates), e.g.::

        bootstrap_ci(rows, lambda rs: (lambda c: c and c["eta_squared"])(
            eta_squared_from_rows(rs, "y", "g")))

    It resamples `rows` WITH REPLACEMENT n times (n = len(rows)) for `iterations` resamples,
    re-runs `statistic` on each, collects the non-None scalars, and returns the central
    `level` percentile interval of that bootstrap distribution.

    DETERMINISM CONTRACT (the whole point — the gate recomputes THIS exact interval from the
    shipped rows + the same statistic + (level, iterations), so a clean badge matches):
      * the resampler is `random.Random(seed)` seeded SOLELY by `_bootstrap_seed(rows, level,
        iterations)` — a SHA-256 of the canonically-serialized rows + knobs + a fixed salt;
        NEVER the global `random` and NEVER a clock/OS source. Two calls on identical rows
        return byte-identical intervals;
      * each resample is `[rows[rnd.randrange(n)] for _ in range(n)]` — n draws with
        replacement, in that exact order, so the draw sequence is fixed by the seed;
      * the point estimate is `statistic(rows)` on the FULL sample (no resampling);
      * the interval is the (1-level)/2 and (1+level)/2 percentiles of the sorted ok-scalar
        list via `_percentile` (linear-interpolation / type-7), full float precision.

    Returns a dict carrying the interval AND its provenance so a badge can render it
    (None under the guards below)::

        {
          "point": float,                 # statistic(rows) on the full sample
          "low": float, "high": float,    # the percentile interval (low <= high)
          "level": float,                 # the confidence level used (e.g. 0.95)
          "iterations": int,              # resamples requested
          "n_resamples_ok": int,          # resamples whose statistic was non-None
          "n": int,                       # sample size resampled (len(rows))
          "method": "percentile_bootstrap",
        }

    Guards (return None — 'nothing to certify'): fewer than 3 rows (a bootstrap needs a
    distribution to resample), a non-positive `iterations`, `level` not in (0, 1), a point
    estimate that is None (the statistic is undefined on the full sample), or FEWER THAN HALF
    the resamples yielding a finite scalar (the statistic degenerates too often for a stable
    interval). A non-finite point/percentile (inf/nan) is also rejected."""
    n = len(rows)
    if n < 3 or iterations < 1 or not (0.0 < level < 1.0):
        return None

    point = statistic(rows)
    if point is None or not math.isfinite(point):
        return None

    seed = _bootstrap_seed(rows, level, iterations)
    rnd = random.Random(seed)

    stats = []
    for _ in range(iterations):
        resample = [rows[rnd.randrange(n)] for _ in range(n)]
        s = statistic(resample)
        if s is not None and math.isfinite(s):
            stats.append(s)

    # Need a usable majority of finite resamples for a stable interval.
    if len(stats) < (iterations + 1) // 2:
        return None

    stats.sort()
    tail = (1.0 - level) / 2.0
    low = _percentile(stats, tail)
    high = _percentile(stats, 1.0 - tail)
    if not (math.isfinite(low) and math.isfinite(high)):
        return None
    if low > high:  # numerical safety — keep the contract low <= high.
        low, high = high, low

    return {
        "point": point,
        "low": low,
        "high": high,
        "level": level,
        "iterations": iterations,
        "n_resamples_ok": len(stats),
        "n": n,
        "method": "percentile_bootstrap",
    }


# ---------------------------------------------------------------------------
# Deterministic leave-one-out (jackknife) influence (the "does it hinge on ONE point?"
# primitive). The sibling of bootstrap_ci: same generic `statistic: rows -> scalar|None`
# contract, but instead of resampling it recomputes the headline scalar with each single
# observation (or entity) removed and characterizes ROBUSTNESS — the worst-case shift, which
# point caused it, and whether the SIGN survives dropping any one observation. Exhaustive and
# order-independent => no seed needed; pure stdlib. STRICTLY DESCRIPTIVE — a sensitivity fact,
# never a causal or significance claim. Project precedent: a cross-country correlation that
# REVERSED on the >1M-population subset — findings really do flip on one point.
# ---------------------------------------------------------------------------

def _leave_out_units(rows, entity_key=None):
    """The ONE drift-prone piece shared by the leave-one-out summary and table cores: the
    ordered list of leave-out UNITS, each a ``(unit_id, drop_positions_tuple)`` pair.

    Per-row (``entity_key is None``) each unit is a single 0-based position, in natural order::
        [(0, (0,)), (1, (1,)), ...]
    Per-entity each unit is ALL positions sharing an entity id, and units are emitted in
    SORTED entity-id order so iteration (and thus any tie-break that consumes it) is
    order-independent::
        [(gid, (i, j, ...)), ...] for gid in sorted(groups)

    Both the influence SUMMARY and the per-unit TABLE consume this so their vectors align to the
    SAME units in the SAME order — they must never re-derive units independently."""
    if entity_key is None:
        return [(i, (i,)) for i in range(len(rows))]
    groups = {}
    for i, r in enumerate(rows):
        groups.setdefault(entity_key(r), []).append(i)
    return [(gid, tuple(groups[gid])) for gid in sorted(groups)]


def leave_one_out_influence(rows, statistic, entity_key=None):
    """DETERMINISTIC leave-one-out (jackknife) influence recompute core (the integrity-gate
    target): a generic wrapper that measures how much the HEADLINE scalar of ANY certified
    statistic depends on a single observation. `statistic` is the SAME callable bootstrap_ci
    takes — a list of rows -> that scalar (or None when the subset degenerates), e.g.::

        leave_one_out_influence(rows, lambda rs: (lambda c: c and c["eta_squared"])(
            eta_squared_from_rows(rs, "y", "g")))

    It recomputes `statistic` on the full sample (the POINT estimate) and then once per
    leave-out UNIT with that unit's rows removed, then summarizes:
      * max_abs_shift          — the largest |loo - point| over all valid leave-outs;
      * most_influential_index — the leave-out unit that produced it (see the index rule below);
      * sign_stable            — True iff EVERY valid loo recompute keeps point's sign (the
                                 direction-survives-dropping-any-one-point signal);
      * loo_min / loo_max      — the range the scalar spans across the leave-outs.

    LEAVE-OUT UNIT (`entity_key`): by default each UNIT is a single row (drop row i). For
    within-entity / panel statistics, dropping one of an entity's many rows is not the
    meaningful unit — pass `entity_key` (a callable row -> hashable group id) to instead drop a
    whole ENTITY at a time. The reported `most_influential_index` is then that ENTITY's id, and
    `n_units` is the entity count; otherwise it is the row's 0-based position. The number of
    leave-out recomputes is `n_units`, not `n` rows.

    DETERMINISM CONTRACT (the whole point — the gate recomputes THIS exact summary): the
    jackknife is EXHAUSTIVE (every unit left out once) and order-independent, so NO seed/RNG is
    involved. To keep the result invariant to row order, ties on max_abs_shift break toward the
    SMALLEST unit identifier: per-entity that is the smallest entity id (sorted), per-row the
    smallest 0-based position (stable, since positions are fixed within a call). Same rows + same
    statistic => byte-identical summary.

    WHICH FIELDS ARE MEANINGFUL PER STATISTIC KIND:
      * SIGNED statistics (pearson r, a regression beta — can be + or -): `sign_stable` is the
        headline robustness signal (does the DIRECTION survive?), and max_abs_shift quantifies
        the worst wobble.
      * MAGNITUDE-ONLY statistics (gini, eta^2, r^2, a percentile rank — always >= 0):
        `sign_stable` is trivially True and NOT meaningful; read max_abs_shift /
        most_influential_index / loo range instead (how much does the magnitude move, and on
        which point). The returned `sign_meaningful` flag records this DATA-DRIVENLY: it is True
        iff a NEGATIVE value is actually reachable for this statistic — i.e. the point estimate or
        any leave-out came out negative. A magnitude-only statistic never goes negative, so the
        flag is False; for it, sign_stable is uninformative. (We can't know the statistic's domain
        a priori, so we report what the recomputes revealed rather than guessing.)

    Returns a dict (None under the guards):

        {
          "point": float,                 # statistic(rows) on the full sample
          "n": int,                       # row count
          "n_units": int,                 # leave-out units (entities if entity_key else rows)
          "n_loo_ok": int,                # leave-outs whose statistic was non-None & finite
          "max_abs_shift": float,         # max |loo - point| over valid leave-outs
          "most_influential_index": int|hashable,  # row position, or entity id if entity_key
          "loo_min": float, "loo_max": float,      # range of the loo recomputes
          "sign_stable": bool,            # every loo keeps point's sign (meaningful iff signed)
          "sign_meaningful": bool,        # a negative value was reached => sign_stable informs
          "method": "leave_one_out",
        }

    Guards (return None — 'nothing to certify'): fewer than 3 rows / fewer than 3 leave-out
    units (with <3 units a single drop is too coarse to characterize influence), a point
    estimate that is None or non-finite, or FEWER THAN TWO valid leave-out recomputes (can't
    summarize a range from one)."""
    n = len(rows)
    if n < 3:
        return None

    point = statistic(rows)
    if point is None or not math.isfinite(point):
        return None

    # Build the leave-out units via the shared helper so this summary and leave_one_out_table
    # align to the SAME units in the SAME order: per-row positions, or per-entity sorted-id
    # groups (sorting keeps iteration and tie-breaking order-independent).
    units = _leave_out_units(rows, entity_key)

    if len(units) < 3:
        return None

    point_pos = point > 0
    point_neg = point < 0

    best_shift = -1.0
    best_unit = None
    loo_vals = []
    any_neg = point_neg          # was a negative value ever observed? (point or any loo)
    sign_stable = True
    n_ok = 0
    for unit_id, drop in units:
        drop_set = set(drop)
        subset = [r for j, r in enumerate(rows) if j not in drop_set]
        s = statistic(subset)
        if s is None or not math.isfinite(s):
            continue
        n_ok += 1
        loo_vals.append(s)
        if s < 0:
            any_neg = True
        # Sign survives iff this loo shares point's sign (zero never matches a non-zero point).
        if (point_pos and s <= 0) or (point_neg and s >= 0):
            sign_stable = False
        shift = abs(s - point)
        # Strictly-greater keeps the FIRST (smallest-id, since units are sorted) unit on ties.
        if shift > best_shift:
            best_shift = shift
            best_unit = unit_id

    if n_ok < 2:
        return None

    return {
        "point": point,
        "n": n,
        "n_units": len(units),
        "n_loo_ok": n_ok,
        "max_abs_shift": best_shift,
        "most_influential_index": best_unit,
        "loo_min": min(loo_vals),
        "loo_max": max(loo_vals),
        "sign_stable": sign_stable,
        # sign_stable carries information only when a negative value is actually reachable for
        # this statistic — i.e. the point or some loo recompute came out negative. An
        # always-non-negative magnitude (gini/eta^2/r^2/percentile) never trips this, so its
        # trivially-True sign_stable is correctly flagged uninformative.
        "sign_meaningful": any_neg,
        "method": "leave_one_out",
    }


def leave_one_out_table(rows, statistic, entity_key=None):
    """The full PER-DROPPED-UNIT point-stat VECTOR behind the leave_one_out_influence SUMMARY:
    the same deterministic jackknife, but returning every leave-out recompute aligned to its
    unit rather than collapsing them into a range/worst-case. Same `statistic: rows -> scalar|
    None` contract as leave_one_out_influence and bootstrap_ci.

    It recomputes `statistic` on the full sample (the POINT estimate) and once per leave-out
    UNIT with that unit's rows removed (`entity_key` controls per-row vs per-entity units, exactly
    as in leave_one_out_influence), returning the recomputes IN UNIT ORDER.

    DETERMINISM / ALIGNMENT CONTRACT (the whole point — the integrity gate recomputes THIS exact
    vector element-wise by position): units come from the SHARED `_leave_out_units` helper, so the
    vector aligns to the SAME units in the SAME order as the summary — per-row 0-based positions,
    per-entity SORTED ids. The jackknife is exhaustive and order-independent (no seed/RNG), so the
    same rows + same statistic give a byte-identical table.

    CRITICAL — NULLS PRESERVE ALIGNMENT: `loo_values[k]` is the recompute for `units[k]`. When a
    drop degenerates (statistic returns None or a non-finite value) the entry is `None` AT THAT
    POSITION — never dropped — so index<->unit alignment holds and the gate's element-wise check
    stays valid. Full float precision, no rounding.

    Returns a dict (None under the SAME guards as leave_one_out_influence, so the summary and the
    table appear or vanish TOGETHER — the builder attaches both off one call path):

        {
          "point": float,                     # statistic(rows) on the full sample
          "n": int,                           # row count
          "n_units": int,                     # leave-out units (entities if entity_key else rows)
          "units": [unit_id, ...],            # ordered: row positions, or sorted entity ids
          "loo_values": [float | None, ...],  # ALIGNED to units; None where a drop degenerates
          "method": "leave_one_out",
        }

    Guards (return None): fewer than 3 rows, a point estimate that is None or non-finite, fewer
    than 3 leave-out units, or FEWER THAN TWO finite leave-out recomputes."""
    n = len(rows)
    if n < 3:
        return None

    point = statistic(rows)
    if point is None or not math.isfinite(point):
        return None

    units = _leave_out_units(rows, entity_key)
    if len(units) < 3:
        return None

    unit_ids = []
    loo_values = []
    n_ok = 0
    for unit_id, drop in units:
        drop_set = set(drop)
        subset = [r for j, r in enumerate(rows) if j not in drop_set]
        s = statistic(subset)
        unit_ids.append(unit_id)
        if s is None or not math.isfinite(s):
            loo_values.append(None)          # keep the slot so index<->unit alignment holds
        else:
            loo_values.append(s)
            n_ok += 1

    if n_ok < 2:
        return None

    return {
        "point": point,
        "n": n,
        "n_units": len(units),
        "units": unit_ids,
        "loo_values": loo_values,
        "method": "leave_one_out",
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


def _cmd_multi_regress(args, as_json):
    outcome = _pop_opt(args, "--outcome")
    preds = _pop_opt(args, "--predictors")
    year = _pop_opt(args, "--year")
    on = _pop_opt(args, "--on")
    on = on.split(",") if on else None
    if not outcome or not preds:
        raise ValueError(
            "multi_regress needs --outcome <id> --predictors a,b,c "
            "[--year YYYY|auto]")
    predictor_ids = [p for p in preds.split(",") if p]
    res = multi_regress(outcome, predictor_ids, year=year, on=on)
    if res is None:
        print(f"multi_regress: {outcome} ~ {', '.join(predictor_ids)}")
        print("  no model: underdetermined (n <= k+1) or singular design.")
        if as_json:
            print(json.dumps(None))
        return
    s = res["stats"]
    print(f"multi_regress: {res['outcome_id']} ~ {', '.join(res['predictor_ids'])}")
    print(f"  on keys:        {res['on']}")
    if res["year"] is not None:
        print(f"  mode:           single-year cross-section (year={res['year']})")
    print(f"  n:              {s['n']}   (k={s['k']} predictors)")
    print()
    # Predictors ranked by |beta_std| (the headline "which matters most").
    ranked = sorted(
        res["predictor_fields"],
        key=lambda f: (abs(s["predictors"][f]["beta_std"])
                       if s["predictors"][f]["beta_std"] is not None else -1.0),
        reverse=True)
    print(f"  {'predictor':<28} {'beta_std':>9} {'partial_r':>10} "
          f"{'transform':>10} {'VIF':>7}")
    for f in ranked:
        p = s["predictors"][f]
        vif_s = "None" if p["vif"] is None else f"{p['vif']:.2f}"
        print(f"  {f:<28} {_fmt(p['beta_std']):>9} {_fmt(p['partial_r']):>10} "
              f"{p['transform']:>10} {vif_s:>7}")
    print()
    r2_s = "None" if s["r2"] is None else f"{s['r2']:.4f}"
    adj_s = "None" if s["adj_r2"] is None else f"{s['adj_r2']:.4f}"
    print(f"  R^2:            {r2_s}")
    print(f"  adj R^2:        {adj_s}")
    for w in s["warnings"]:
        print(f"\n  WARNING: {w}")
    _emit(res, as_json)


def _cmd_categorical_decompose(args, as_json):
    vg = _pop_opt(args, "--value-group")
    vo = _pop_opt(args, "--value-outcome")
    year = _pop_opt(args, "--year")
    on = _pop_opt(args, "--on")
    on = on.split(",") if on else None
    if len(args) != 2:
        raise ValueError(
            "categorical-decompose needs <id_outcome> <id_group> "
            "[--year YYYY|auto] [--value-outcome col] [--value-group col]")
    res = categorical_decompose(args[0], args[1], value_outcome=vo, value_group=vg,
                                year=year, on=on)
    if res is None:
        print(f"categorical-decompose: {args[0]} by {args[1]}")
        print("  no decomposition: constant outcome, < 2 groups, or < 2 joined rows.")
        if as_json:
            print(json.dumps(None))
        return
    s = res["stats"]
    print(f"categorical-decompose: {res['outcome_field']} by {res['group_field']}")
    print(f"  on keys:   {res['on']}")
    if res["year"] is not None:
        print(f"  mode:      single-year cross-section (year={res['year']})")
    print(f"  n:         {s['n']}   (k={s['k']} groups)")
    print(f"  eta^2:     {s['eta_squared']:.4f}   "
          f"({round(s['eta_squared'] * 100)}% of the variance in "
          f"{res['outcome_field']} is accounted for by {res['group_field']})")
    print(f"  between SS / within SS / total SS: "
          f"{s['between_ss']:.4g} / {s['within_ss']:.4g} / {s['total_ss']:.4g}")
    for g in s["groups"]:
        print(f"    group {g['group']!r:<18} n={g['n']:<5} mean={g['mean']:.4g}")
    if s["groups"]:
        print(f"\n  caption-ready: \"{round(s['eta_squared'] * 100)}% of the variation in "
              f"{res['outcome_field']} is accounted for by {res['group_field']} "
              f"(eta^2={s['eta_squared']:.2f}, n={s['n']}, {s['k']} groups)\"")
    _emit(res, as_json)


_COMMANDS = {
    "multi-join": _cmd_multi_join,
    "multi_regress": _cmd_multi_regress,
    "multi-regress": _cmd_multi_regress,
    "per-capita": _cmd_per_capita,
    "ratio": lambda a, j: _cmd_ratio(a, j, per_dollar_mode=False),
    "per-dollar": lambda a, j: _cmd_ratio(a, j, per_dollar_mode=True),
    "index-to-base": _cmd_index,
    "residualize": _cmd_residualize,
    "categorical-decompose": _cmd_categorical_decompose,
    "eta-squared": _cmd_categorical_decompose,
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
