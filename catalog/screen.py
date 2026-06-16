#!/usr/bin/env python3
"""screen.py — sweep the whole catalog for findings that SURVIVE the wealth confound.

This is the agent's hardest move (Stage 2-3 of agent/PROMPT.md) promoted from a
hand-written throwaway harness to a first-class tool: across every pair of catalog
series, hold a development/wealth control (GDP per capita, HDI, ...) constant and ask
"which relationships are real and which were just GDP all along?" The ones that keep a
meaningful correlation AFTER controlling are the niche, non-obvious findings worth a
story; the ones that collapse to ~0 are confounds to skip.

It reuses the real math, not a reinvention:
  * catalog/derive.py::residualize — raw r, linear partial, AND the log-control partial
    for right-skewed positive controls (wealth), with `headline_partial_r` as the honest
    number. We never re-derive a partial correlation here.
  * catalog/join.py — single-year cross-section is done by filtering each series to one
    year and joining on the non-year entity key, so n is a true cross-section (one row
    per country) and never a pooled, autocorrelation-inflated panel.

The control is double-log-safe by construction: residualize already log-transforms a
right-skewed positive control internally, so passing `gdp-per-capita` (NOT a pre-logged
series) is correct — do not hand-log the control or you'll double-log it.

Three modes (all reuse derive.py's certified math — no OLS/Pearson reimplemented here):

  1. PAIR SWEEP (default) — which links survive the wealth confound:
       python3 catalog/screen.py --control gdp-per-capita[,<id>...] \
           [--year YYYY|auto] [--min-n N] [--top K] [--json]

  2. OUTCOME-CENTRIC MULTIVARIATE screen — the strongest INDEPENDENT driver of one
     outcome, and which candidates COLLAPSE once the others (+ wealth) are held constant
     (runs derive.multi_regress; ranks by |beta_std|, flags VIF/pooled):
       python3 catalog/screen.py --outcome <id> [--predictors a,b,c | auto] \
           [--year auto|YYYY] [--min-n N] [--top K] [--json]

  3. REVERSAL / SIMPSON'S scanner — pairs whose POOLED correlation sign disagrees with
     the consistent WITHIN-group sign, grouped by YEAR and by the categorical entity
     classifications REGION and INCOME GROUP (iso3 lookup in classifications.json):
       python3 catalog/screen.py --reversals [--min-n N] [--top K] [--json]

    --control     one or more catalog dataset ids to hold constant (comma-separated).
                  Aliases: 'loggdp'->gdp-per-capita (the log happens inside residualize),
                  'hdi'->the HDI series if present. Default: gdp-per-capita (then hdi).
    --outcome     the dependent series for the multivariate screen (mode 2).
    --predictors  explicit predictor ids (comma) or 'auto' (mode 2 default) = every other
                  joining catalog series, capped to keep n >> k.
    --reversals   run the Simpson's sign-reversal scan (mode 3).
    --year        a fixed cross-section year, or 'auto' (default) = the single year that
                  maximizes joined coverage (n). (Modes 1-2.)
    --min-n       drop cross-sections / groups with fewer than N entities (default 20).
    --top         how many ranked rows to print (default 15). --json emits ALL records.

Stdlib only.
"""

import csv
import json
import sys
import tempfile
from pathlib import Path

# Reuse the catalog's real I/O + the marquee partial-correlation primitive. Defensive
# import mirrors derive.py so this runs whether invoked as a module or a script.
try:
    from catalog.derive import residualize, multi_regress
    from catalog.join import (
        _read_tidy, _pearson, _value_columns, KEY_COLS, LABEL_COLS, DEFAULT_DATA_DIR,
    )
    from catalog.classify import load_classifications, group_of, DIMENSIONS
except Exception:  # pragma: no cover - path/layout fallback
    HERE = Path(__file__).resolve().parent
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from catalog.derive import residualize, multi_regress
    from catalog.join import (
        _read_tidy, _pearson, _value_columns, KEY_COLS, LABEL_COLS, DEFAULT_DATA_DIR,
    )
    from catalog.classify import load_classifications, group_of, DIMENSIONS

# The entity key of a cross-section is a key column that is neither 'year' nor a label
# (country/state spellings, m49 alias). For the country panels that's 'iso3'; for the
# US-state panels 'fips'. We detect it per dataset rather than hardcoding.
_ENTITY_KEYS = [k for k in KEY_COLS if k not in LABEL_COLS and k != "year"]

# Convenience aliases. NOTE: 'loggdp' resolves to the plain GDP series — the log
# transform happens INSIDE residualize for right-skewed positive controls, so the
# honest log-control partial is produced without (and must not be given) a pre-logged id.
_CONTROL_ALIASES = {"loggdp": "gdp-per-capita", "log-gdp": "gdp-per-capita", "hdi": "hdi"}

# Ranking / verdict thresholds. These mirror derive.py::_verdict so the language is
# identical across the two tools.
MEANINGFUL_R = 0.30   # |raw_r| this large is a relationship worth interrogating.
COLLAPSE_PARTIAL = 0.20   # |partial| below this (with a strong raw) = a confound.
COLLAPSE_RAW = 0.40       # the raw must have been this strong to call it a "collapse".
WEAKEN_SHRINK = 0.15      # |raw| - |partial| this large = "weakens but survives".


# ---------------------------------------------------------------------------
# Catalog discovery + cross-section helpers.
# ---------------------------------------------------------------------------

def discover_ids(data_dir):
    """Every materialized catalog dataset id = each <id>.csv in the data dir (no meta/
    raw siblings). Sorted for stable sweep order. Operates on what's on disk so the
    sweep adapts to whatever is fetched, never a hardcoded list."""
    data_dir = Path(data_dir)
    return sorted(p.stem for p in data_dir.glob("*.csv"))


def _entity_key(headers):
    """The non-year, non-label entity key for a dataset's cross-section (e.g. 'iso3').
    Returns None if the dataset has no such key (not cross-sectionable)."""
    for k in _ENTITY_KEYS:
        if k in headers:
            return k
    return None


def _years_of(headers, rows):
    """The set of distinct year strings present in a dataset (empty if no 'year')."""
    if "year" not in headers:
        return set()
    return {r["year"] for r in rows if r.get("year")}


def _entities_in_year(headers, rows, ekey, year):
    """Entity keys present in a dataset for one year (for coverage scanning)."""
    if "year" not in headers or ekey not in headers:
        return set()
    return {r[ekey] for r in rows if r.get("year") == year and r.get(ekey)}


def _best_year(loaded, ekey):
    """--year auto: the single year maximizing the count of entities shared by ALL three
    series (the two of the pair + the control). That's the cross-section size n the
    partial correlation will actually run on. Ties resolve to the most recent year."""
    common_years = None
    for headers, rows in loaded:
        ys = _years_of(headers, rows)
        common_years = ys if common_years is None else (common_years & ys)
    if not common_years:
        return None, 0
    best_year, best_n = None, -1
    for y in common_years:
        shared = None
        for headers, rows in loaded:
            ents = _entities_in_year(headers, rows, ekey, y)
            shared = ents if shared is None else (shared & ents)
        n = len(shared or set())
        # Prefer larger coverage; break ties toward the more recent year.
        if n > best_n or (n == best_n and best_year is not None and y > best_year):
            best_year, best_n = y, n
    return best_year, best_n


def _write_year_slice(td, eid, headers, rows, ekey, year):
    """Materialize a single-year slice of one dataset (only [entity, value] columns,
    one row per entity) so residualize() can join on the entity key alone — a true
    cross-section, not a pooled panel. Returns the value column name carried through."""
    value_cols = [h for h in headers if h not in KEY_COLS]
    vcol = value_cols[0] if value_cols else None
    out_headers = [ekey] + ([vcol] if vcol else [])
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(out_headers)
        for r in rows:
            if r.get("year") != year:
                continue
            row = [r.get(ekey, "")] + ([r.get(vcol, "")] if vcol else [])
            w.writerow(row)
    return vcol


# ---------------------------------------------------------------------------
# Verdict (mirrors derive.py::_verdict / _verdict_class language).
# ---------------------------------------------------------------------------

def _verdict(raw, par):
    """survives / weakens-but-survives / collapses — same thresholds as derive.py so
    the two tools speak the same language."""
    if raw is None or par is None:
        return "n/a"
    if abs(par) < COLLAPSE_PARTIAL and abs(raw) >= COLLAPSE_RAW:
        return "collapses"
    if abs(raw) - abs(par) >= WEAKEN_SHRINK:
        return "weakens-but-survives"
    return "survives"


def _rank_key(rec):
    """Sort so the most interesting SURVIVING findings float up: a real raw link whose
    honest partial stays meaningful. We rank primarily by the surviving partial strength
    (a relationship that endured the wealth control), require the raw to have been
    meaningful to begin with, and de-prioritize confounds (large shrink to ~0).

    Returns a tuple sorted DESCENDING (bigger = more interesting):
      (survives_and_meaningful, |partial| if survived else penalized, -shrink, n)
    """
    raw = rec["raw_r"]
    par = rec["headline_partial_r"]
    if raw is None or par is None:
        return (-1, -1.0, -1.0, rec["n"])
    verdict = rec["verdict"]
    shrink = rec["shrink"]
    meaningful_raw = abs(raw) >= MEANINGFUL_R
    survives = verdict in ("survives", "weakens-but-survives")
    # Tier 1: meaningful raw that survived the control -> the real, non-confound finding.
    if meaningful_raw and survives:
        return (2, abs(par), -shrink, rec["n"])
    # Tier 0: survived but the raw was modest (still real, just less striking).
    if survives:
        return (1, abs(par), -shrink, rec["n"])
    # Tier -1: collapsed / confound -> sink to the bottom, least-collapsed first.
    return (0, abs(par), -shrink, rec["n"])


# ---------------------------------------------------------------------------
# The sweep.
# ---------------------------------------------------------------------------

def screen(controls, year="auto", min_n=20, data_dir=None):
    """Sweep every unordered pair of non-control series against each control and return
    a ranked list of candidate-finding records. A single bad pair never aborts the
    sweep — it is caught, noted, and skipped.

    Each record:
      {pair: (a, b), control, year, n, raw_r, headline_partial_r, shrink, verdict,
       partial_r_linear, control_right_skewed, error?}
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)

    # Preload every dataset once (headers + rows) so the auto-year scan is cheap.
    cache = {}
    for eid in ids:
        try:
            cache[eid] = _read_tidy(eid, data_dir)
        except Exception:  # pragma: no cover - unreadable file, skip it
            continue

    control_set = set(controls)
    candidates = [eid for eid in ids if eid in cache and eid not in control_set]

    records = []
    skipped = []  # (pair, control, reason) for the footer note.

    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            a, b = candidates[i], candidates[j]
            ha, ra = cache[a]
            hb, rb = cache[b]
            for ctrl in controls:
                if ctrl not in cache:
                    skipped.append(((a, b), ctrl, "control not materialized"))
                    continue
                hc, rc = cache[ctrl]
                try:
                    rec = _screen_one(a, ha, ra, b, hb, rb, ctrl, hc, rc,
                                      year=year, min_n=min_n)
                except Exception as e:  # one bad pair must never kill the sweep
                    skipped.append(((a, b), ctrl, f"{type(e).__name__}: {e}"))
                    continue
                if rec is None:
                    continue
                if rec.get("error"):
                    skipped.append(((a, b), ctrl, rec["error"]))
                    continue
                records.append(rec)

    records.sort(key=_rank_key, reverse=True)
    return {"records": records, "skipped": skipped,
            "controls": list(controls), "n_candidates": len(candidates)}


def _screen_one(a, ha, ra, b, hb, rb, ctrl, hc, rc, year, min_n):
    """Screen ONE (pair, control): pick the cross-section year, build single-year slices,
    run residualize, and emit a record (or None / an error-tagged record). Outcome and
    predictor are symmetric for the partial correlation, so the pair is unordered: we
    fix a deterministic order (a=outcome, b=predictor)."""
    ekey = _entity_key(ha)
    # All three must share the same entity key to cross-section join.
    if ekey is None or _entity_key(hb) != ekey or _entity_key(hc) != ekey:
        return {"pair": (a, b), "control": ctrl, "error": "no shared entity key",
                "n": 0}

    loaded = [(ha, ra), (hb, rb), (hc, rc)]
    if year == "auto":
        chosen_year, cov = _best_year(loaded, ekey)
        if chosen_year is None:
            return {"pair": (a, b), "control": ctrl, "error": "no common year", "n": 0}
    else:
        chosen_year = str(year)
        cov = None

    with tempfile.TemporaryDirectory() as td:
        _write_year_slice(td, a, ha, ra, ekey, chosen_year)
        _write_year_slice(td, b, hb, rb, ekey, chosen_year)
        _write_year_slice(td, ctrl, hc, rc, ekey, chosen_year)
        # residualize joins all three on the entity key alone (one row per entity) ->
        # a genuine single-year cross-section, and applies its own log-control honesty
        # guard internally for a right-skewed positive control like GDP.
        res = residualize(a, b, ctrl, on=[ekey], data_dir=td)

    s = res["stats"]
    n = s["n"]
    if n < min_n:
        return {"pair": (a, b), "control": ctrl, "year": chosen_year, "n": n,
                "error": f"n={n} < min_n={min_n}"}

    raw = s["raw_r"]
    par = s["headline_partial_r"]
    # A None raw r means a degenerate series (a constant outcome/predictor -> zero
    # variance, no defined correlation). Skip it rather than rank a junk record.
    if raw is None or par is None:
        return {"pair": (a, b), "control": ctrl, "year": chosen_year, "n": n,
                "error": "degenerate series (undefined correlation)"}
    shrink = abs(raw) - abs(par)
    return {
        "pair": (a, b),
        "control": ctrl,
        "year": chosen_year,
        "n": n,
        "raw_r": raw,
        "headline_partial_r": par,
        "partial_r_linear": s["partial_r"],
        "control_right_skewed": s["control_right_skewed"],
        "shrink": shrink,
        "verdict": _verdict(raw, par),
    }


# ---------------------------------------------------------------------------
# Mode 2: outcome-centric MULTIVARIATE screen.
# ---------------------------------------------------------------------------
# Instead of "is THIS pair real net of wealth?", ask the multivariate question the
# Phase-1 engine exists for: "among several plausible drivers of one OUTCOME, which one
# STILL predicts it once the others (+ wealth) are held constant, and which COLLAPSE?"
# We do NOT reimplement OLS — multi_regress() runs the certified pure-stdlib fit and
# returns the standardized betas / partial_r / VIF / r2 we rank and explain.

# A sane cap on the predictor count: k predictors need n >> k rows, and too-wide a model
# overfits the cross-section. Warn (don't abort) past this; the user can pass an explicit
# --predictors list to go wider deliberately.
MAX_AUTO_PREDICTORS = 8
SEVERE_VIF = 10.0   # mirrors derive.multi_regress: a predictor ~ a combo of the others.
COLLAPSE_BETA = 0.15  # |beta_std| below this (with a real simple link) = "collapses".


def _simple_r_to_outcome(outcome_id, pred_id, cache, year, data_dir):
    """The UNCONTROLLED single-year cross-section Pearson r of one predictor vs the
    outcome — the 'before' number against which a collapsing beta is judged. Reuses the
    same year-slice cross-section machinery as the pair sweep (no pooled panel)."""
    if outcome_id not in cache or pred_id not in cache:
        return None, 0
    ho, ro = cache[outcome_id]
    hp, rp = cache[pred_id]
    ekey = _entity_key(ho)
    if ekey is None or _entity_key(hp) != ekey:
        return None, 0
    if year == "auto":
        chosen, _ = _best_year([(ho, ro), (hp, rp)], ekey)
        if chosen is None:
            return None, 0
    else:
        chosen = str(year)
    ov = {h for h in ho if h not in KEY_COLS}
    pv = {h for h in hp if h not in KEY_COLS}
    ocol = next(iter(_value_columns(ho)), None)
    pcol = next(iter(_value_columns(hp)), None)
    if ocol is None or pcol is None:
        return None, 0
    o_by = {}
    for r in ro:
        if r.get("year") == chosen and r.get(ekey):
            try:
                o_by[r[ekey]] = float(r[ocol])
            except (ValueError, TypeError):
                pass
    xs, ys = [], []
    for r in rp:
        if r.get("year") == chosen and r.get(ekey) in o_by:
            try:
                xs.append(float(r[pcol]))
                ys.append(o_by[r[ekey]])
            except (ValueError, TypeError):
                pass
    return _pearson(xs, ys), len(xs)


def screen_outcome(outcome_id, predictor_ids=None, year="auto", min_n=20,
                   data_dir=None):
    """Regress `outcome_id` on a candidate predictor set and rank the predictors by how
    much each INDEPENDENTLY predicts the outcome (|beta_std|) once the others are held
    constant. Returns a dict the CLI/JSON both render.

    predictor_ids:
        an explicit list, or None/"auto" = every OTHER catalog dataset that cross-section
        joins with the outcome (capped to MAX_AUTO_PREDICTORS, warned if more candidates
        exist). GDP is always included if present (it is THE confound to hold constant).
    year: "auto" (max joined coverage) | YYYY — single-year cross-section, never pooled.

    The model itself (betas, partial_r, VIF, r2/adj_r2, transforms, warnings) is computed
    entirely by derive.multi_regress — we add only the ranking + the simple-r 'before'
    context that tells the agent which candidate COLLAPSED once the others were in.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    if outcome_id not in ids:
        return {"error": f"outcome {outcome_id!r} not in catalog", "outcome": outcome_id}

    cache = {}
    for eid in ids:
        try:
            cache[eid] = _read_tidy(eid, data_dir)
        except Exception:  # pragma: no cover - unreadable file
            continue
    if outcome_id not in cache:
        return {"error": f"outcome {outcome_id!r} unreadable", "outcome": outcome_id}

    ho, _ = cache[outcome_id]
    ekey = _entity_key(ho)
    if ekey is None:
        return {"error": f"outcome {outcome_id!r} has no entity key (not cross-section"
                "able)", "outcome": outcome_id}

    # --- Resolve the candidate predictor set. ---
    auto = predictor_ids in (None, "auto", ["auto"])
    capped = False
    n_candidates = None
    if auto:
        # Every other dataset that shares the outcome's entity key + a common year.
        cands = []
        for eid in ids:
            if eid == outcome_id or eid not in cache:
                continue
            he, _r = cache[eid]
            if _entity_key(he) != ekey:
                continue
            _r0, cov = _simple_r_to_outcome(outcome_id, eid, cache, year, data_dir)
            if cov >= 3:  # joins at all in the chosen cross-section
                cands.append((eid, cov))
        # Rank candidates by joined coverage so the cap keeps the widest-overlap ones,
        # but always keep gdp-per-capita (the confound the question is built around).
        cands.sort(key=lambda t: (t[0] != "gdp-per-capita", -t[1], t[0]))
        n_candidates = len(cands)
        chosen = [eid for eid, _ in cands[:MAX_AUTO_PREDICTORS]]
        if "gdp-per-capita" in cache and "gdp-per-capita" not in chosen \
                and "gdp-per-capita" != outcome_id \
                and _entity_key(cache["gdp-per-capita"][0]) == ekey:
            chosen = chosen[:MAX_AUTO_PREDICTORS - 1] + ["gdp-per-capita"]
        capped = n_candidates > len(chosen)
        predictor_ids = chosen
    else:
        predictor_ids = [p for p in predictor_ids if p and p != outcome_id]

    if not predictor_ids:
        return {"error": "no usable predictors join with the outcome",
                "outcome": outcome_id}

    # --- The certified fit (no math reimplemented here). ---
    res = multi_regress(outcome_id, predictor_ids, year=year, data_dir=data_dir)
    if res is None:
        return {"error": f"underdetermined/singular: n <= k+1 for {len(predictor_ids)} "
                "predictors — pass fewer --predictors or a year with more coverage",
                "outcome": outcome_id, "predictors": predictor_ids}
    s = res["stats"]
    n = s["n"]
    if n < min_n:
        return {"error": f"n={n} < min_n={min_n}", "outcome": outcome_id,
                "predictors": predictor_ids, "n": n}

    # Map each predictor FIELD (multi_regress keys by column name) back to its dataset id.
    field_to_id = {f: pid for f, pid in zip(res["predictor_fields"], predictor_ids)}

    # --- Per-predictor ranking record (the model number + the 'before' simple r). ---
    ranked = []
    for f in res["predictor_fields"]:
        p = s["predictors"][f]
        pid = field_to_id[f]
        simple_r, _cov = _simple_r_to_outcome(outcome_id, pid, cache, res["year"] or year,
                                              data_dir)
        beta = p["beta_std"]
        vif = p["vif"]
        severe_vif = vif is not None and vif > SEVERE_VIF
        # "collapses" = it HAD a real simple link but its independent beta is ~0 (and it
        # isn't merely a VIF artifact — a severe-VIF beta is unstable, flagged separately).
        collapses = (simple_r is not None and abs(simple_r) >= MEANINGFUL_R
                     and beta is not None and abs(beta) < COLLAPSE_BETA
                     and not severe_vif)
        ranked.append({
            "predictor_id": pid, "field": f,
            "beta_std": beta, "partial_r": p["partial_r"],
            "transform": p["transform"], "vif": vif,
            "simple_r": simple_r,
            "severe_vif": severe_vif,
            "collapses": collapses,
        })
    ranked.sort(key=lambda r: (abs(r["beta_std"]) if r["beta_std"] is not None
                               else -1.0), reverse=True)

    survivors = [r for r in ranked if not r["collapses"] and not r["severe_vif"]]
    headline = survivors[0] if survivors else None
    collapsed = [r for r in ranked if r["collapses"]]

    warnings = list(s.get("warnings", []))
    if capped:
        warnings.append(
            f"auto-predictor cap: {n_candidates} candidates join the outcome but only "
            f"{len(predictor_ids)} were used (k>n risk). Pass an explicit --predictors "
            "list to choose a different set.")

    return {
        "mode": "outcome", "outcome": outcome_id, "year": res["year"],
        "on": res["on"], "n": n, "k": s["k"],
        "r2": s["r2"], "adj_r2": s["adj_r2"],
        "predictors_used": list(predictor_ids),
        "ranked": ranked,
        "headline": headline, "collapsed": collapsed,
        "warnings": warnings,
        "pooled": s.get("pooled", False),
        "n_candidates": n_candidates,
    }


# ---------------------------------------------------------------------------
# Mode 3: Simpson's / sign-reversal scanner.
# ---------------------------------------------------------------------------
# A pooled correlation whose sign DISAGREES with the consistent within-subgroup sign is a
# genuine Simpson's reversal — a premium surprise. We group along three dimensions: YEAR
# (always available, a column on every panel) and the categorical entity classifications
# REGION and INCOME GROUP (iso3 -> group via catalog/classify.py over classifications.json,
# the Phase-5 lookup). For each pair we compute the pooled r, then the within-group r for
# every group, and flag pairs whose pooled sign is opposite to a CONSISTENT within-group
# sign. The entity dimensions are what surface cross-country development reversals that a
# year-only scan structurally cannot see.

REVERSAL_MIN_GROUP_R = 0.15   # ignore near-zero within-group r's (no real sign to flip).


def _pair_xy_by_group(a, ha, ra, b, hb, rb, ekey, group_key="year", group_fn=None):
    """Inner-join two series and bucket the (x, y) value pairs BY a grouping dimension.

    Two grouping modes:
      * COLUMN grouping (group_fn None): the group is a column present in BOTH series
        (e.g. 'year'); rows are joined on (entity, group) so each (entity, year) point
        lands in its own year bucket.
      * ENTITY grouping (group_fn given): the group is a function of the ENTITY KEY
        (e.g. region/income via the iso3 classification lookup). Rows are joined on the
        entity key alone — so within a cross-sectional grouping like region we still get
        one point per (entity, year) it appears in — and bucketed by group_fn(entity).
        A None group (ungrouped entity) is dropped.

    Returns {group_value: [(xa, yb), ...]} plus the pooled [(xa, yb), ...]. Pure indexing;
    the correlations themselves use join.py's _pearson."""
    acol = next(iter(_value_columns(ha)), None)
    bcol = next(iter(_value_columns(hb)), None)
    if acol is None or bcol is None:
        return {}, []

    if group_fn is None:
        # Column grouping: join on (entity, group_key).
        b_idx = {}
        for r in rb:
            ent, grp = r.get(ekey), r.get(group_key)
            if ent is None or grp is None:
                continue
            try:
                b_idx[(ent, grp)] = float(r[bcol])
            except (ValueError, TypeError):
                continue
        by_group = {}
        pooled = []
        for r in ra:
            ent, grp = r.get(ekey), r.get(group_key)
            key = (ent, grp)
            if key not in b_idx:
                continue
            try:
                xa = float(r[acol])
            except (ValueError, TypeError):
                continue
            yb = b_idx[key]
            by_group.setdefault(grp, []).append((xa, yb))
            pooled.append((xa, yb))
        return by_group, pooled

    # Entity grouping: join on (entity, year-if-present) to keep distinct points, then
    # bucket by the entity's classification group. Using year in the join key (when
    # present) avoids collapsing a multi-year panel to one point per entity.
    join_extra = "year" if ("year" in ha and "year" in hb) else None

    def jkey(r):
        ent = r.get(ekey)
        if ent is None:
            return None
        return (ent, r.get(join_extra)) if join_extra else (ent,)

    b_idx = {}
    for r in rb:
        k = jkey(r)
        if k is None:
            continue
        try:
            b_idx[k] = float(r[bcol])
        except (ValueError, TypeError):
            continue
    by_group = {}
    pooled = []
    for r in ra:
        k = jkey(r)
        if k is None or k not in b_idx:
            continue
        grp = group_fn(r.get(ekey))
        if grp is None:
            continue  # ungrouped entity (unknown region/income) — skip cleanly
        try:
            xa = float(r[acol])
        except (ValueError, TypeError):
            continue
        yb = b_idx[k]
        by_group.setdefault(grp, []).append((xa, yb))
        pooled.append((xa, yb))
    return by_group, pooled


def _sign(x):
    return 0 if x is None or abs(x) < 1e-12 else (1 if x > 0 else -1)


def screen_reversals(min_n=20, data_dir=None, group_key="year", group_fn=None):
    """Scan every catalog pair for a Simpson's sign-reversal: pooled r sign vs the
    within-group r sign. Surface pairs whose pooled sign disagrees with a CONSISTENT
    within-group sign, ranked by how stark the flip is (pooled |r| + min within-group |r|).

    Grouping (two modes):
      * COLUMN (group_fn None): group by `group_key` (default 'year') — a column present
        in both series. The always-available dimension.
      * ENTITY (group_fn given): group by a function of the ENTITY KEY (iso3) — region or
        income group via the classification lookup. `group_key` is then just a label
        ('region'|'income_group'); the pair only needs a shared entity key, NOT a shared
        group column. (This is the Phase-5 region/income wiring.)

    Returns {"records": [...], "group_key": ..., "skipped": [...]} where each surviving
    record is:
      {pair, pooled_r, pooled_n, within: [{group, r, n}, ...], within_sign,
       n_groups_checked, starkness}
    A single bad pair never aborts the scan (caught + skipped).
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    cache = {}
    for eid in ids:
        try:
            cache[eid] = _read_tidy(eid, data_dir)
        except Exception:  # pragma: no cover
            continue

    records = []
    skipped = []
    cand = [e for e in ids if e in cache]
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            a, b = cand[i], cand[j]
            ha, ra = cache[a]
            hb, rb = cache[b]
            ekey = _entity_key(ha)
            if ekey is None or _entity_key(hb) != ekey:
                continue  # needs a shared entity key
            if group_fn is None and (group_key not in ha or group_key not in hb):
                continue  # column grouping needs the grouping column in both series
            try:
                by_group, pooled = _pair_xy_by_group(a, ha, ra, b, hb, rb, ekey,
                                                      group_key, group_fn=group_fn)
            except Exception as e:  # pragma: no cover - one bad pair never aborts
                skipped.append(((a, b), f"{type(e).__name__}: {e}"))
                continue
            rec = _reversal_record(a, b, by_group, pooled, min_n)
            if rec is not None:
                records.append(rec)

    # Rank by starkness (clearest flips first).
    records.sort(key=lambda r: r["starkness"], reverse=True)
    return {"mode": "reversals", "group_key": group_key,
            "records": records, "skipped": skipped, "n_candidates": len(cand)}


# Grouping dimensions the reversal scanner runs: 'year' (column) plus the categorical
# entity classifications (region, income_group) via the iso3 lookup — the Phase-5
# follow-up that turns "year only" into a real Simpson's search.
def _entity_group_fns(data_dir=None):
    """Return {dimension: group_fn(iso3)->group|None} for the classification dimensions,
    or {} (with a note) if classifications.json is not materialized. Loads the lookup
    once and closes over it so each group_fn is a cheap dict hit."""
    cls = load_classifications(data_dir=data_dir, required=False)
    if not cls:
        return {}, ("classifications.json not materialized — region/income grouping "
                    "skipped. Run `python3 catalog/fetch.py classifications`.")
    fns = {}
    for dim in DIMENSIONS:
        fns[dim] = (lambda iso3, d=dim: group_of(iso3, d, cls=cls))
    return fns, None


def screen_reversals_all(min_n=20, data_dir=None, dimensions=None):
    """Run the reversal scan across MULTIPLE grouping dimensions: 'year' (column) plus the
    categorical entity classifications ('region','income_group') when the lookup is
    materialized. Returns {"by_dimension": {dim: <screen_reversals result>}, "note": ...}.
    This is what the CLI / tests call to get a real Simpson's search, not year-only."""
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    want = list(dimensions) if dimensions else ["year"] + list(DIMENSIONS)
    entity_fns, note = _entity_group_fns(data_dir)
    out = {}
    for dim in want:
        if dim == "year":
            out[dim] = screen_reversals(min_n=min_n, data_dir=data_dir, group_key="year")
        elif dim in entity_fns:
            out[dim] = screen_reversals(min_n=min_n, data_dir=data_dir,
                                        group_key=dim, group_fn=entity_fns[dim])
        # else: classifications absent -> dimension silently skipped (note explains).
    return {"by_dimension": out, "note": note,
            "dimensions": [d for d in want if d == "year" or d in entity_fns]}


def _reversal_record(a, b, by_group, pooled, min_n):
    """Build a reversal record for one pair, or None if there is no genuine flip. A flip
    requires: a pooled r with a definite sign over >= min_n points, AND >= 2 within-group
    r's that are (i) all the SAME sign as each other, (ii) the OPPOSITE sign to pooled,
    each over >= min_n points and |r| >= REVERSAL_MIN_GROUP_R."""
    pxs = [p[0] for p in pooled]
    pys = [p[1] for p in pooled]
    pooled_n = len(pxs)
    if pooled_n < min_n:
        return None
    pooled_r = _pearson(pxs, pys)
    psign = _sign(pooled_r)
    if psign == 0:
        return None

    within = []
    for grp, pairs in by_group.items():
        if len(pairs) < min_n:
            continue
        gr = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
        if gr is None or abs(gr) < REVERSAL_MIN_GROUP_R:
            continue
        within.append({"group": grp, "r": gr, "n": len(pairs)})
    if len(within) < 2:
        return None

    within_signs = {_sign(w["r"]) for w in within}
    # All within-group signs must agree with each other and oppose the pooled sign.
    if len(within_signs) != 1:
        return None
    wsign = next(iter(within_signs))
    if wsign == psign:
        return None  # same direction — no reversal

    min_within_abs = min(abs(w["r"]) for w in within)
    starkness = abs(pooled_r) + min_within_abs
    within.sort(key=lambda w: w["group"])
    return {
        "pair": (a, b),
        "pooled_r": pooled_r, "pooled_n": pooled_n,
        "within": within, "within_sign": wsign,
        "n_groups_checked": len(within),
        "starkness": starkness,
    }


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------

def _fmt(x):
    return "  None " if x is None else f"{x:+.3f}"


def _resolve_controls(raw_controls, ids):
    """Apply aliases and validate that each requested control exists in the catalog.
    'hdi' alias only resolves if an HDI series is actually materialized."""
    out = []
    for c in raw_controls:
        cid = _CONTROL_ALIASES.get(c, c)
        if cid not in ids:
            # An unresolved alias (e.g. 'hdi' with no hdi.csv) is silently dropped with
            # a stderr note rather than aborting — the sweep can run on the rest.
            print(f"note: control {c!r} -> {cid!r} not in catalog; skipping it.",
                  file=sys.stderr)
            continue
        if cid not in out:
            out.append(cid)
    return out


def _default_controls(ids):
    """A sensible default: GDP per capita (the wealth confound) then HDI if present."""
    defaults = [c for c in ("gdp-per-capita", "hdi") if c in ids]
    return defaults or (["gdp-per-capita"] if ids else [])


def _print_outcome(result, top):
    """Render the outcome-centric multivariate screen (mode 2)."""
    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"OUTCOME SCREEN — the strongest INDEPENDENT driver of "
          f"{result['outcome']}")
    yr = result["year"] if result["year"] is not None else "(pooled — see warning)"
    print(f"  cross-section year:  {yr}    n: {result['n']}    k: {result['k']} "
          "predictors")
    r2 = result["r2"]; adj = result["adj_r2"]
    print(f"  model R^2: {('None' if r2 is None else f'{r2:.3f}')}   adj R^2: "
          f"{('None' if adj is None else f'{adj:.3f}')}")
    print(f"  predictors: {', '.join(result['predictors_used'])}")
    print("  HEADLINE: which predictor still predicts the outcome once the OTHERS "
          "(incl. wealth) are held")
    print("            constant (top |beta_std|); which had a real simple link but "
          "COLLAPSE once they are.")
    print("=" * 78)

    pid_w = max([len("predictor")]
                + [len(r["predictor_id"]) for r in result["ranked"]] + [16])
    header = (f"{'#':>2}  {'predictor':<{pid_w}}  {'beta_std':>8}  {'partial':>7}  "
              f"{'simple_r':>8}  {'tf':>3}  {'VIF':>6}  note")
    print(header)
    print("-" * len(header))
    for rank, r in enumerate(result["ranked"][:top], 1):
        vif_s = "  None" if r["vif"] is None else f"{r['vif']:6.2f}"
        note = ("COLLAPSES" if r["collapses"]
                else ("severe-VIF (beta unstable)" if r["severe_vif"] else ""))
        print(f"{rank:>2}  {r['predictor_id']:<{pid_w}}  {_fmt(r['beta_std'])}  "
              f"{_fmt(r['partial_r'])}  {_fmt(r['simple_r'])}  "
              f"{r['transform'][:3]:>3}  {vif_s}  {note}")
    print("-" * len(header))
    if result["headline"]:
        h = result["headline"]
        print(f"strongest independent driver: {h['predictor_id']} "
              f"(beta_std={_fmt(h['beta_std']).strip()}, partial_r="
              f"{_fmt(h['partial_r']).strip()}).")
    else:
        print("no clean independent driver survived (all collapse or are collinear).")
    if result["collapsed"]:
        print("collapse once others held constant: "
              + ", ".join(c["predictor_id"] for c in result["collapsed"])
              + " (real simple link, ~0 independent beta).")
    print("beta_std = standardized partial slope (which matters most); simple_r = the "
          "uncontrolled link;")
    print("VIF>10 = collinear (its beta is not separately interpretable). tf = raw|log "
          "transform.")
    for w in result["warnings"]:
        print(f"\n  WARNING: {w}")


def _print_reversals_one(result, top):
    """Render ONE dimension's Simpson's / sign-reversal result."""
    gk = result["group_key"]
    print("=" * 78)
    print(f"REVERSAL SCAN — pooled correlation sign vs WITHIN-{gk} sign (Simpson's)")
    print(f"  grouping dimension: {gk}")
    print(f"  pairs scanned: {result['n_candidates']} series -> "
          f"{len(result['records'])} genuine reversals")
    print("  a reversal: pooled says one sign, but WITHIN every group it is the OTHER "
          "sign.")
    print("=" * 78)
    recs = result["records"]
    if not recs:
        print("  (no genuine sign-reversals found at this min-n — the pooled and "
              "within-group")
        print("   signs agree, or no pair has >=2 well-populated groups.)")
        return
    for rank, r in enumerate(recs[:top], 1):
        a, b = r["pair"]
        psign = "+" if r["pooled_r"] > 0 else "-"
        wsign = "+" if r["within_sign"] > 0 else "-"
        print(f"\n{rank:>2}. {a} x {b}")
        print(f"     pooled r = {_fmt(r['pooled_r']).strip()} (n={r['pooled_n']}) "
              f"says {psign}, but within EVERY {gk} it is {wsign}:")
        shown = r["within"][:6]
        cells = "  ".join(f"{w['group']}:{_fmt(w['r']).strip()}(n={w['n']})"
                          for w in shown)
        more = "" if len(r["within"]) <= 6 else f"  …+{len(r['within']) - 6} more"
        print(f"     {cells}{more}")
        print(f"     -> pooled says {psign}, but within every {gk} it's {wsign} "
              f"(starkness {r['starkness']:.2f}).")
    if result["skipped"]:
        print(f"\n({len(result['skipped'])} pairs skipped: failed join.)")


def _print_reversals(all_result, top):
    """Render the multi-dimension Simpson's scanner (year + region + income)."""
    note = all_result.get("note")
    dims = all_result["by_dimension"]
    total = sum(len(r["records"]) for r in dims.values())
    print("#" * 78)
    print(f"SIMPSON'S REVERSAL SEARCH across {len(dims)} grouping dimension(s): "
          f"{', '.join(dims)}")
    print(f"  {total} genuine reversal(s) found in total.")
    if note:
        print(f"  note: {note}")
    print("#" * 78)
    for dim, result in dims.items():
        print()
        _print_reversals_one(result, top)


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]

    raw_controls = None
    outcome = None
    raw_predictors = None
    reversals = False
    year = "auto"
    min_n = 20
    top = 15
    i = 0
    pos = []
    while i < len(args):
        a = args[i]
        if a in ("-h", "--help"):
            print(__doc__)
            sys.exit(0)
        elif a == "--control":
            raw_controls = args[i + 1].split(","); i += 2
        elif a == "--outcome":
            outcome = args[i + 1]; i += 2
        elif a == "--predictors":
            raw_predictors = args[i + 1]; i += 2
        elif a == "--reversals":
            reversals = True; i += 1
        elif a == "--year":
            year = args[i + 1]; i += 2
        elif a == "--min-n":
            min_n = int(args[i + 1]); i += 2
        elif a == "--top":
            top = int(args[i + 1]); i += 2
        else:
            pos.append(a); i += 1
    if pos:
        print(f"ERROR: unexpected argument(s): {pos}", file=sys.stderr)
        sys.exit(1)

    data_dir = DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    if not ids:
        print(f"ERROR: no datasets in {data_dir} — fetch some first.", file=sys.stderr)
        sys.exit(1)

    # --- Mode dispatch (additive: --outcome and --reversals; else the pair sweep). ---
    if outcome is not None:
        predictors = None
        if raw_predictors and raw_predictors != "auto":
            predictors = [p for p in raw_predictors.split(",") if p]
        result = screen_outcome(outcome, predictor_ids=predictors, year=year,
                                min_n=min_n, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_outcome(result, top)
        return

    if reversals:
        result = screen_reversals_all(min_n=min_n, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_reversals(result, top)
        return

    controls = (_resolve_controls(raw_controls, ids) if raw_controls
                else _default_controls(ids))
    if not controls:
        print("ERROR: no usable control series. Pass --control <catalog id>.",
              file=sys.stderr)
        sys.exit(1)

    result = screen(controls, year=year, min_n=min_n, data_dir=data_dir)
    records = result["records"]

    if as_json:
        print(json.dumps(result, indent=2))
        return

    # --- Header ---
    yr_label = "auto (max-coverage year per pair)" if year == "auto" else year
    print("=" * 78)
    print("CATALOG SCREEN — which links survive the wealth/development confound?")
    print(f"  controls held constant: {', '.join(controls)}")
    print(f"  cross-section year:     {yr_label}     min n: {min_n}")
    print(f"  pairs swept:            {result['n_candidates']} series -> "
          f"{len(records)} scored records ({len(result['skipped'])} skipped)")
    print("  ranking: real raw link (|r|>=%.1f) that KEEPS a meaningful partial after "
          "the control" % MEANINGFUL_R)
    print("           floats to the top; GDP-confounds (collapse to ~0) sink.")
    print("=" * 78)

    # --- Table ---
    pair_w = max([len("pair")] + [len(f"{r['pair'][0]} x {r['pair'][1]}")
                                  for r in records[:top]] + [20])
    ctrl_w = max([len("control")] + [len(r["control"]) for r in records[:top]] + [10])
    header = (f"{'#':>2}  {'pair':<{pair_w}}  {'control':<{ctrl_w}}  {'year':>4}  "
              f"{'n':>3}  {'raw_r':>7}  {'partial':>7}  verdict")
    print(header)
    print("-" * len(header))
    if not records:
        print("  (no records cleared min_n — try a lower --min-n or a fixed --year)")
    for rank, r in enumerate(records[:top], 1):
        pair = f"{r['pair'][0]} x {r['pair'][1]}"
        print(f"{rank:>2}  {pair:<{pair_w}}  {r['control']:<{ctrl_w}}  "
              f"{r['year']:>4}  {r['n']:>3}  {_fmt(r['raw_r'])}  "
              f"{_fmt(r['headline_partial_r'])}  {r['verdict']}")

    # --- Footer ---
    print("-" * len(header))
    survivors = [r for r in records
                 if r["verdict"] in ("survives", "weakens-but-survives")
                 and abs(r["raw_r"]) >= MEANINGFUL_R]
    print(f"{len(survivors)} of {len(records)} scored relationships are real findings "
          f"(meaningful link that survived the control).")
    print("raw_r = uncontrolled Pearson r; partial = honest partial after the control "
          "(log-control when the")
    print("control is right-skewed & positive, e.g. GDP). 'collapses' = the link WAS "
          "the confound.")
    if result["skipped"]:
        print(f"({len(result['skipped'])} pair/control combos skipped: thin n, no "
              "shared key/year, or a failed join.)")


if __name__ == "__main__":
    main()
