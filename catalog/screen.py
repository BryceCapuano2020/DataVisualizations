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

  4. DEFIERS — "who breaks the rule?" Rank the ENTITIES whose outcome most defies the
     certified joint model (largest |residual_z| from the SAME multivariate fit mode 2
     runs); ships the top over- and under-performers, not one coefficient:
       python3 catalog/screen.py --defiers <id> [--predictors a,b,c|auto] \
           [--year auto|YYYY] [--min-n N] [--top K] [--json]

  5. TYPOLOGY — "the population falls into N distinct types." Deterministically cluster
     entities into k profiles from a set of feature datasets (one cross-section); k is an
     explicit --k or a silhouette pick over 2..6 (ties->smallest):
       python3 catalog/screen.py --typology --features a,b,c [--k N] \
           [--year auto|YYYY] [--min-n N] [--json]

  6. CHANGE-POINT — "the trend breaks into distinct segments." Deterministically segment
     ONE entity's time series (sliced from a panel) into piecewise-linear runs and report
     where the slope changes (catalog.derive.segment_series_from_rows; fixed binary
     segmentation, zero randomness). A panel REQUIRES --entity to pick the one series:
       python3 catalog/screen.py --change-point <id> --entity <key-or-label> \
           [--value <col>] [--min-n N] [--json]
       python3 catalog/screen.py --scan-change-points [--min-n N] [--top K] [--json]

  7. WITHIN — fixed-effects panel regression: "WITHIN an entity over time, does the
     predictor still move the outcome?" Inner-join on [entity, year], demean by entity,
     refit, and report each predictor's WITHIN beta against its POOLED beta (the within-
     vs-between contrast). Optionally restrict to a subset of entities:
       python3 catalog/screen.py --within <outcome_id> --predictors a,b,c \
           [--entities X,Y,Z] [--min-n N] [--json]

  8. DECOMPOSE — DESCRIPTIVE association-decomposition: "how much of the observed
     focal–outcome association does the adjustor set account for?" Inner-join the outcome,
     the focal, and the adjustors on the shared key (one cross-section), then report the
     UNADJUSTED association (total_r), the ADJUSTED association after adjusting for the
     adjustor set (adjusted_r), and the share of the association accounted for by it. This
     is a descriptive decomposition of an observational association — NOT a mediation,
     pathway, channel, or causal-mechanism claim:
       python3 catalog/screen.py --decompose <outcome_id> --focal <id> \
           --adjustors a,b [--year auto|YYYY] [--min-n N] [--json]

  9. WITHIN-SWEEP — Easterlin-gap discovery: scan EVERY pair of panel datasets that share an
     entity key and rank them by the standardized WITHIN-vs-POOLED beta gap. The pooled slope
     answers "across entities", the within slope "WITHIN an entity over time"; the pairs where
     they most disagree are the Easterlin-type within/between gaps worth a story. Reuses
     derive.within_regress (it returns BOTH betas, both standardized, on the same fit) so the
     journalist surfaces the gaps in one call instead of hand-testing pairs:
       python3 catalog/screen.py --within-sweep [--min-n N] [--top K] [--json]

  10. UNIVERSE SCAN (the default exploratory reach) — "scan the whole space, then find who
     breaks the rule." ONE pass over an outcome that UNIFIES three of the modes above: ranks
     every joinable candidate by partial strength net of the wealth/size control (mode 2),
     surfaces the top DEFIERS against that same joint fit (mode 4), AND flags any genuine
     Simpson's sign-REVERSAL touching the outcome (mode 3). One structured result the agent
     reads straight into Stage-2 candidate selection — so it stops cherry-picking a single
     relationship and reaches for the whole space by default:
       python3 catalog/screen.py --universe <id> [--predictors a,b,c|auto] \
           [--year auto|YYYY] [--min-n N] [--top K] [--json]

    --control     one or more catalog dataset ids to hold constant (comma-separated).
                  Aliases: 'loggdp'->gdp-per-capita (the log happens inside residualize),
                  'hdi'->the HDI series if present. Default: gdp-per-capita (then hdi).
    --outcome     the dependent series for the multivariate screen (mode 2).
    --predictors  explicit predictor ids (comma) or 'auto' (mode 2 default) = every other
                  joining catalog series, capped to keep n >> k.
    --reversals   run the Simpson's sign-reversal scan (mode 3).
    --defiers     the outcome id for the defiers scan (mode 4): rank the entities that
                  most defy the certified joint fit (|residual_z|).
    --universe    the outcome id for the unified universe scan (mode 10): ranked
                  candidates + defiers + reversals in one pass.
    --typology    run the typology clustering (mode 5).
    --features    comma-separated feature dataset ids for --typology.
    --k           explicit cluster count for --typology (else silhouette pick over 2..6).
    --decompose   the outcome id for the association-decomposition (mode 8).
    --focal       the focal series id whose association with the outcome is decomposed.
    --adjustors   comma-separated adjustor series ids to adjust the focal–outcome
                  association for (modes 2/8).
    --year        a fixed cross-section year, or 'auto' (default) = the single year that
                  maximizes joined coverage (n). (Modes 1-2.)
    --min-n       drop cross-sections / groups with fewer than N entities (default 20).
    --top         how many ranked rows to print (default 15). --json emits ALL records.

Stdlib only.
"""

import csv
import json
import math
import sys
import tempfile
from pathlib import Path

# Reuse the catalog's real I/O + the marquee partial-correlation primitive. Defensive
# import mirrors derive.py so this runs whether invoked as a module or a script.
try:
    from catalog.derive import (
        residualize, multi_regress, residuals_from_rows, cluster_entities,
        multi_join, _is_right_skewed, _sq_dist,
        segment_series_from_rows, within_regress, decompose_association,
    )
    from catalog.join import (
        _read_tidy, _pearson, _value_columns, KEY_COLS, LABEL_COLS, DEFAULT_DATA_DIR,
    )
    from catalog.classify import load_classifications, group_of, DIMENSIONS
except Exception:  # pragma: no cover - path/layout fallback
    HERE = Path(__file__).resolve().parent
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from catalog.derive import (
        residualize, multi_regress, residuals_from_rows, cluster_entities,
        multi_join, _is_right_skewed, _sq_dist,
        segment_series_from_rows, within_regress, decompose_association,
    )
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
    n_pairs_tested = 0  # actual unordered candidate pairs evaluated in the sweep.

    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            n_pairs_tested += 1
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
            "controls": list(controls), "n_candidates": len(candidates),
            "n_pairs_tested": n_pairs_tested}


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


def _resolve_outcome_predictors(outcome_id, predictor_ids, year, data_dir):
    """Shared front-end for the outcome-centric modes (screen_outcome, screen_defiers):
    read the catalog, detect the outcome's entity key, and resolve the predictor set
    (explicit list or 'auto' = the widest-overlap joining series, capped, GDP kept).

    Returns either an ``{"error": ...}`` dict (same messages screen_outcome emitted) or
    ``{"cache": {...}, "ekey": str, "predictor_ids": [...], "capped": bool,
       "n_candidates": int|None}``. Factored out so both modes resolve predictors
    IDENTICALLY — screen_outcome's behavior is unchanged (it calls this then proceeds)."""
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

    return {"cache": cache, "ekey": ekey, "predictor_ids": predictor_ids,
            "capped": capped, "n_candidates": n_candidates}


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
    resolved = _resolve_outcome_predictors(outcome_id, predictor_ids, year, data_dir)
    if "error" in resolved:
        return resolved
    cache = resolved["cache"]
    predictor_ids = resolved["predictor_ids"]
    capped = resolved["capped"]
    n_candidates = resolved["n_candidates"]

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
# Mode 2b: DEFIERS — the entities that most defy the certified joint model.
# ---------------------------------------------------------------------------
# screen_outcome asks "which PREDICTOR wins?"; screen_defiers asks "which ENTITIES break
# the rule?". It runs the SAME certified multi_regress fit (same join, same year slice,
# same per-predictor transforms), then hands the model's joined rows + predictor specs to
# derive.residuals_from_rows — which re-fits the IDENTICAL OLS and returns each entity's
# signed residual (actual minus model-predicted) and its residual_z. The entities with the
# largest |residual_z| are the ones the joint model misses hardest: a builder ships a
# residuals dataset + a caption naming the top over- and under-performers.

def _label_lookup(rows, ekey):
    """Map entity-key -> human label from the joined rows (the 'label' column multi_join
    attaches from a country/state column; falls back to the entity key itself)."""
    out = {}
    for r in rows:
        ent = r.get(ekey)
        if ent is None:
            continue
        out[ent] = r.get("label") or ent
    return out


def screen_defiers(outcome_id, predictor_ids=None, year="auto", min_n=20, top=15,
                   data_dir=None):
    """Rank the ENTITIES whose outcome most defies the certified joint model (largest
    |residual_z|). Reuses screen_outcome's resolve + the same multi_regress fit, then calls
    derive.residuals_from_rows on the model's OWN joined rows + predictor transforms so the
    residuals are built on the EXACT certified betas (no drift, no math re-implemented).

    Returns a dict:
      {mode, outcome, year, on, n, model {r2, adj_r2, k, predictors{field:{...}}},
       predictors_used, defiers: [{entity,label,actual,predicted,residual,residual_z},
       ...sorted by |residual_z| desc], over: [...top positive...],
       under: [...top negative...], warnings}
    or an {"error": ...} record under the same guards screen_outcome uses.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    resolved = _resolve_outcome_predictors(outcome_id, predictor_ids, year, data_dir)
    if "error" in resolved:
        return resolved
    ekey = resolved["ekey"]
    predictor_ids = resolved["predictor_ids"]
    capped = resolved["capped"]
    n_candidates = resolved["n_candidates"]

    # --- The certified fit (same path screen_outcome uses). ---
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

    rows = res["rows"]
    outcome_field = res["outcome_field"]
    # Predictor specs EXACTLY as the model fit them: field + the recorded transform.
    predictor_specs = [(f, s["predictors"][f]["transform"])
                       for f in res["predictor_fields"]]

    rr = residuals_from_rows(rows, outcome_field, predictor_specs)
    if rr is None:
        # residuals_from_rows shares multi_regress's guards; reaching here means the model
        # fit but the residual recompute could not (defensive — keep the message clear).
        return {"error": "could not compute residuals from the certified model "
                "(underdetermined/singular/log-of-nonpositive)",
                "outcome": outcome_id, "predictors": predictor_ids, "n": n}

    labels = _label_lookup(rows, ekey)
    defiers = []
    for r, res_row in zip(rows, rr["residuals"]):
        ent = r.get(ekey)
        defiers.append({
            "entity": ent,
            "label": labels.get(ent, ent),
            "actual": float(r[outcome_field]),
            "predicted": res_row["predicted"],
            "residual": res_row["residual"],
            "residual_z": res_row["residual_z"],
        })
    # Sort by |residual_z| desc; tie-break on entity for determinism.
    defiers.sort(key=lambda d: (-abs(d["residual_z"]), str(d["entity"])))
    over = sorted([d for d in defiers if d["residual"] > 0],
                  key=lambda d: (-d["residual_z"], str(d["entity"])))[:top]
    under = sorted([d for d in defiers if d["residual"] < 0],
                   key=lambda d: (d["residual_z"], str(d["entity"])))[:top]

    model = {"r2": s["r2"], "adj_r2": s["adj_r2"], "k": s["k"],
             "predictors": rr["model"]["predictors"]}
    warnings = list(s.get("warnings", []))
    if capped:
        warnings.append(
            f"auto-predictor cap: {n_candidates} candidates join the outcome but only "
            f"{len(predictor_ids)} were used (k>n risk). Pass an explicit --predictors "
            "list to choose a different set.")

    return {
        "mode": "defiers", "outcome": outcome_id, "year": res["year"],
        "on": res["on"], "n": n,
        "model": model,
        "predictors_used": list(predictor_ids),
        "defiers": defiers,
        "over": over, "under": under,
        "warnings": warnings,
        "n_candidates": n_candidates,
    }


# ---------------------------------------------------------------------------
# Mode U: UNIVERSE SCAN — the default exploratory reach (scan all, then break the rule).
# ---------------------------------------------------------------------------
# The agent's reflex was to cherry-pick ONE relationship; this makes "sweep the whole
# space, control the default confound, THEN find who breaks the rule" the single default
# move. It UNIFIES three existing modes around one outcome — it reimplements none of them:
#   * screen_outcome  -> ranked candidate drivers by partial strength net of wealth (which
#                        SURVIVE the control, which COLLAPSE).
#   * screen_defiers  -> the entities that most defy that SAME certified joint fit.
#   * screen_reversals_all -> any genuine Simpson's sign-reversal touching the outcome.
# One structured result the agent reads straight into Stage-2 candidate selection.

def screen_universe(outcome_id, predictor_ids=None, year="auto", min_n=20, top=15,
                    data_dir=None):
    """One-pass UNIVERSE SCAN for an outcome: rank every joinable candidate by partial
    strength after the wealth/size control, surface the top DEFIERS against the joint
    model, and flag any Simpson's sign-REVERSAL involving the outcome. Returns one dict
    the agent uses directly in Stage-2 selection.

    Composes (no math reimplemented — each sub-call runs derive.py's certified fits):
      candidates : screen_outcome's `ranked` (auto predictors = the widest-overlap joining
                   series, GDP kept) — each predictor's beta_std/partial_r net of the
                   others (incl. wealth), its simple_r 'before', and whether it COLLAPSES.
      over/under : screen_defiers on the SAME fit — top over/under |residual_z| entities.
      reversals  : screen_reversals_all records whose pair INCLUDES the outcome (the honest
                   sign-flips a single point estimate would hide).

    year/min_n/top thread to the sub-calls. Degrades gracefully: if the multivariate fit is
    not estimable (too few sources), `candidates`/`over`/`under` are empty with the sub-call
    error carried in `candidates_error`/`defiers_error`, and `reversals` still runs (it needs
    no fit). Returns an {"error": ...} record only when the outcome itself is unresolvable.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR

    # Fail fast on an unresolvable outcome (shared front-end's guards) so the whole scan
    # doesn't masquerade as "no findings" when the outcome id is simply wrong.
    resolved = _resolve_outcome_predictors(outcome_id, predictor_ids, year, data_dir)
    if "error" in resolved:
        return resolved

    outcome = screen_outcome(outcome_id, predictor_ids=predictor_ids, year=year,
                             min_n=min_n, data_dir=data_dir)
    defiers = screen_defiers(outcome_id, predictor_ids=predictor_ids, year=year,
                             min_n=min_n, top=top, data_dir=data_dir)

    # Reversals need no fit, so they run even when the multivariate model is underdetermined.
    # Keep only flips whose pair touches the outcome — the ones this scan is responsible for.
    rev_all = screen_reversals_all(min_n=min_n, data_dir=data_dir)
    reversals = []
    for dim, res in rev_all["by_dimension"].items():
        for rec in res["records"]:
            if outcome_id in rec["pair"]:
                reversals.append({"dimension": dim, **rec})
    reversals.sort(key=lambda r: r["starkness"], reverse=True)

    fit_ok = "error" not in outcome
    return {
        "mode": "universe",
        "outcome": outcome_id,
        "year": outcome.get("year") if fit_ok else year,
        "n": outcome.get("n") if fit_ok else None,
        "predictors_used": outcome.get("predictors_used", []) if fit_ok else [],
        "model": ({"r2": outcome["r2"], "adj_r2": outcome["adj_r2"], "k": outcome["k"]}
                  if fit_ok else None),
        "candidates": outcome["ranked"] if fit_ok else [],
        "candidates_error": None if fit_ok else outcome["error"],
        "over": defiers["over"][:top] if "error" not in defiers else [],
        "under": defiers["under"][:top] if "error" not in defiers else [],
        "defiers_error": defiers.get("error"),
        "reversals": reversals[:top],
        "reversal_dimensions": rev_all["dimensions"],
        "warnings": outcome.get("warnings", []) if fit_ok else [],
        "note": rev_all.get("note"),
    }


# ---------------------------------------------------------------------------
# Mode 2c: TYPOLOGY — cluster entities into k distinct profiles (deterministic).
# ---------------------------------------------------------------------------
# Instead of one coefficient, answer "the population falls into N distinct types." Inner-
# join the feature datasets on the shared key for one cross-section, then hand the rows +
# per-feature transforms to derive.cluster_entities (fully deterministic farthest-first
# init + Lloyd; the integrity gate recomputes the SAME partition via same_partition). The
# transform per feature reuses derive's right-skew auto-log rule (_is_right_skewed on the
# raw column, positive only); k defaults to a deterministic silhouette pick over 2..6 when
# --k is not given, ties -> smallest k.

TYPOLOGY_K_RANGE = range(2, 7)   # the k values the auto-pick scans (2..6 inclusive).

# A real typology has at least this many distinct types; a bare k=2 split is usually the
# trivial rich/poor (or one-outlier-vs-rest) axis, not a population structure. Tunable.
TYPOLOGY_MIN_K_NONTRIVIAL = 3
# ...and no degenerate tiny-outlier cluster: the smallest cluster must hold at least this
# FRACTION of the n entities. A 109-vs-11 split (11/120 ~= 9%) is a tiny-outlier clump,
# not a type. Tunable.
TYPOLOGY_MIN_CLUSTER_FRAC = 0.10


def _cluster_sizes(cl, k):
    """Count members per cluster label for a partition `cl` ({"labels": [...]}) over `k`
    clusters. Returns a list of length k where index == cluster id (0..k-1); a cluster with
    no members has count 0. Deterministic."""
    sizes = [0] * k
    for lab in cl["labels"]:
        sizes[lab] += 1
    return sizes


def _is_nontrivial_partition(cl, k, n):
    """Whether partition `cl` over `k` clusters of `n` entities is a REAL population
    typology rather than a trivial/degenerate split.

    Trivial: k < TYPOLOGY_MIN_K_NONTRIVIAL — a bare 2-split is the rich/poor (or
    one-outlier-vs-rest) axis, not a population structure.
    Degenerate: the smallest cluster holds fewer than TYPOLOGY_MIN_CLUSTER_FRAC * n
    entities — a tiny-outlier clump (e.g. a 109-vs-11 split), not a type.
    Otherwise non-trivial -> True."""
    if k < TYPOLOGY_MIN_K_NONTRIVIAL:
        return False
    if min(_cluster_sizes(cl, k)) < TYPOLOGY_MIN_CLUSTER_FRAC * n:
        return False
    return True


def _trivial_reason(k, sizes_desc):
    """Human phrase for WHY a global-best partition is trivial: a bare 2-split, or a
    tiny-outlier clump named by its sorted sizes (e.g. "109-vs-11 tiny-outlier")."""
    if k < TYPOLOGY_MIN_K_NONTRIVIAL:
        return f"trivial ({k}-split)"
    return f"{'-vs-'.join(str(s) for s in sizes_desc)} tiny-outlier"


def _build_auto_k(candidates, best_k, n):
    """Additive auto-k report from the scanned `candidates` [(k, silhouette, sizes), ...]:
    the GLOBAL best (== the chosen `best_k`) and the best NON-TRIVIAL partition (highest
    silhouette where _is_nontrivial_partition holds; ties -> smallest k). Cluster sizes are
    reported sorted descending. Returns a plain (JSON-serializable) dict."""
    by_k = {cand_k: (sil, sizes) for cand_k, sil, sizes in candidates}
    g_sil, g_sizes = by_k[best_k]
    g_sizes_desc = sorted(g_sizes, reverse=True)
    g_trivial = not _is_nontrivial_partition({"labels": _labels_from_sizes(g_sizes)},
                                             best_k, n)
    global_block = {"k": best_k, "silhouette": g_sil,
                    "cluster_sizes": g_sizes_desc, "trivial": g_trivial}

    # Best non-trivial candidate: scan k ascending so ties keep the smallest k.
    nontrivial_block = None
    best_nt_sil = None
    for cand_k, sil, sizes in candidates:
        if not _is_nontrivial_partition({"labels": _labels_from_sizes(sizes)},
                                        cand_k, n):
            continue
        if best_nt_sil is None or sil > best_nt_sil:
            best_nt_sil = sil
            nontrivial_block = {"k": cand_k, "silhouette": sil,
                                "cluster_sizes": sorted(sizes, reverse=True)}

    summary = _auto_k_summary(global_block, nontrivial_block)
    return {"global": global_block, "nontrivial": nontrivial_block, "summary": summary}


def _labels_from_sizes(sizes):
    """Synthesize a labels list consistent with per-cluster `sizes` (cluster id i repeated
    sizes[i] times), so _is_nontrivial_partition can be reused without re-clustering."""
    labels = []
    for cid, size in enumerate(sizes):
        labels.extend([cid] * size)
    return labels


def _auto_k_summary(global_block, nontrivial_block):
    """Human one-liner mirroring the owner's phrasing for the auto-k report."""
    g_k, g_sil = global_block["k"], global_block["silhouette"]
    head = f"best k={g_k} @ {g_sil:+.2f}"
    if not global_block["trivial"]:
        return f"{head} (non-trivial)"
    reason = _trivial_reason(g_k, global_block["cluster_sizes"])
    if nontrivial_block is not None:
        nt_k, nt_sil = nontrivial_block["k"], nontrivial_block["silhouette"]
        return (f"{head} but {reason}; best non-trivial k={nt_k} @ {nt_sil:+.2f}")
    return (f"{head} but {reason}; no non-trivial "
            f"(k>={TYPOLOGY_MIN_K_NONTRIVIAL}, no tiny cluster) partition found")


def _silhouette(points, labels, k):
    """Mean silhouette score of a labeling over standardized `points`, using TRUE
    Euclidean distances (sqrt of _sq_dist at each pairwise call) so the reported
    coefficient is on the same scale as the Kaufman–Rousseeuw verbal bands. The
    relative k-pick ordering is preserved (it would survive squared distance too).
    Returns None if any cluster is a singleton or empty (silhouette undefined there).
    Deterministic."""
    n = len(points)
    members = [[] for _ in range(k)]
    for i, lab in enumerate(labels):
        members[lab].append(i)
    if any(len(m) < 2 for m in members):
        return None  # a singleton/empty cluster has no well-defined silhouette
    total = 0.0
    for i in range(n):
        ci = labels[i]
        # a(i): mean distance to other points in the same cluster.
        a = sum(_sq_dist(points[i], points[j]) ** 0.5 for j in members[ci] if j != i) \
            / (len(members[ci]) - 1)
        # b(i): the smallest mean distance to points in any OTHER cluster.
        b = None
        for c in range(k):
            if c == ci:
                continue
            mean_c = sum(_sq_dist(points[i], points[j]) ** 0.5 for j in members[c]) \
                / len(members[c])
            if b is None or mean_c < b:
                b = mean_c
        denom = max(a, b)
        total += 0.0 if denom == 0 else (b - a) / denom
    return total / n


def silhouette_verdict(silhouette, k_method=None):
    """Map a mean silhouette score (or None) + k_method to a short separation verdict,
    using the standard Kaufman–Rousseeuw bands. Pure, shared by the CLI printer and the
    build_bundle typology methodology_note so the wording is identical everywhere.

      >= 0.50                          -> "clear separation"
      0.25 <= s < 0.50                 -> "moderate separation"
      s < 0.25 (incl. ~0)              -> "weak separation — may be a trivial split
                                          (e.g. rich/poor), reconsider"
      None silhouette / fallback(3)    -> "no valid silhouette — the partition is
                                          degenerate (a singleton cluster at every k);
                                          treat as NOT a real typology"
    """
    if silhouette is None or k_method == "fallback(3)":
        return ("no valid silhouette — the partition is degenerate (a singleton cluster "
                "at every k); treat as NOT a real typology")
    if silhouette >= 0.50:
        return "clear separation"
    if silhouette >= 0.25:
        return "moderate separation"
    return ("weak separation — may be a trivial split (e.g. rich/poor), reconsider")


def screen_typology(feature_ids, k=None, year="auto", min_n=20, data_dir=None):
    """Cluster entities into k distinct profiles from a set of FEATURE datasets, so a
    builder can ship a dataset with a `cluster` column + a per-profile caption.

    feature_ids : >= 2 catalog dataset ids whose shared cross-section defines each
                  entity's feature vector.
    k           : explicit cluster count (>= 2), or None = deterministic silhouette pick
                  over 2..6 (ties -> smallest k). Falls back to k=3 if no k in the range
                  yields a valid silhouette (every candidate had a singleton cluster).
    year        : "auto" (max joined coverage) | YYYY — a single cross-section.

    Transform per feature: derive's right-skew auto-log rule — a feature whose raw column
    is strictly positive AND right-skewed (_is_right_skewed) is logged, else "raw". This is
    the SAME rule multi_regress uses for predictors, kept so wealth-like features cluster on
    their log scale rather than letting one heavy tail dominate the Euclidean distance.

    Returns:
      {mode, features, year, on, n, k, transforms, k_method, silhouette,
       clusters: [{cluster, size, members:[labels...], centroid_summary{feature: raw mean}}],
       labels_by_entity: {entity: cluster}}
    or an {"error": ...} record under the guards (n < k, fewer than k distinct points,
    log-of-nonpositive feature, < 2 features, no shared key/year).
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    feature_ids = [f for f in (feature_ids or []) if f]
    if len(feature_ids) < 2:
        return {"error": "typology needs >= 2 feature datasets (--features a,b,...)",
                "features": feature_ids}
    if k is not None and k < 2:
        return {"error": "k must be >= 2", "features": feature_ids}

    ids = discover_ids(data_dir)
    missing = [f for f in feature_ids if f not in ids]
    if missing:
        return {"error": f"feature dataset(s) not in catalog: {missing}",
                "features": feature_ids}

    # --- Inner-join the features on the shared key, sliced to one cross-section. ---
    # Reuse multi_regress's join+year-slice machinery indirectly via multi_join, then slice
    # by the auto/explicit year exactly like screen_outcome (best-coverage year).
    cache = {}
    for fid in feature_ids:
        try:
            cache[fid] = _read_tidy(fid, data_dir)
        except Exception:  # pragma: no cover - unreadable file
            return {"error": f"feature {fid!r} unreadable", "features": feature_ids}

    h0 = cache[feature_ids[0]][0]
    ekey = _entity_key(h0)
    if ekey is None or any(_entity_key(cache[f][0]) != ekey for f in feature_ids):
        return {"error": "features do not share an entity key (not cross-sectionable)",
                "features": feature_ids}

    loaded = [cache[f] for f in feature_ids]
    has_year = all("year" in h for h, _ in loaded)
    chosen_year = None
    if has_year:
        if year == "auto":
            chosen_year, _cov = _best_year(loaded, ekey)
            if chosen_year is None:
                return {"error": "no common year across the features",
                        "features": feature_ids}
        else:
            chosen_year = str(year)

    # Materialize single-year slices and inner-join via multi_join (its duplicate-key
    # guard + label capture come for free; one value column per feature).
    with tempfile.TemporaryDirectory() as td:
        if has_year:
            for fid in feature_ids:
                h, r = cache[fid]
                _write_year_slice(td, fid, h, r, ekey, chosen_year)
        else:
            # No year column: copy through as-is (already a cross-section).
            for fid in feature_ids:
                h, r = cache[fid]
                value_cols = [c for c in h if c not in KEY_COLS]
                vcol = value_cols[0] if value_cols else None
                out_headers = [ekey] + ([vcol] if vcol else [])
                with open(Path(td) / f"{fid}.csv", "w", newline="",
                          encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(out_headers)
                    for row in r:
                        w.writerow([row.get(ekey, "")]
                                   + ([row.get(vcol, "")] if vcol else []))
        try:
            joined = multi_join(feature_ids, on=[ekey], data_dir=td)
        except Exception as e:
            return {"error": f"feature join failed: {e}", "features": feature_ids}

    rows = joined["rows"]
    feat_fields = joined["value_fields"]  # parallel to feature_ids order
    n = len(rows)
    if n < min_n:
        return {"error": f"n={n} < min_n={min_n}", "features": feature_ids, "n": n}

    # --- Per-feature transform: derive's right-skew auto-log rule (positive only). ---
    transforms = {}
    for f in feat_fields:
        col = [r[f] for r in rows]
        positive = all(v > 0 for v in col)
        transforms[f] = "log" if (positive and _is_right_skewed(col)) else "raw"
    feature_specs = [(f, transforms[f]) for f in feat_fields]

    # --- Resolve k: explicit, else deterministic silhouette pick over 2..6. ---
    k_method = "explicit"
    silhouette = None
    auto_k = None  # additive reporting; only populated on a real silhouette auto-pick.
    if k is None:
        if n < 2:
            return {"error": f"n={n} too small to cluster", "features": feature_ids,
                    "n": n}
        best_k, best_sil = None, None
        # Record every valid candidate so we can additionally surface the best NON-TRIVIAL
        # partition alongside the global best (without changing which k is chosen).
        candidates = []  # list of (cand_k, sil, cluster_sizes)
        for cand_k in TYPOLOGY_K_RANGE:
            if cand_k > n:
                break
            cl = cluster_entities(rows, feature_specs, cand_k)
            if cl is None:
                continue
            pts = _standardized_points(rows, cl)
            sil = _silhouette(pts, cl["labels"], cand_k)
            if sil is None:
                continue
            candidates.append((cand_k, sil, _cluster_sizes(cl, cand_k)))
            # Strict > keeps the SMALLEST k on a tie (we scan k ascending).
            if best_sil is None or sil > best_sil:
                best_sil, best_k = sil, cand_k
        if best_k is None:
            best_k = 3  # documented fallback when no k yields a valid silhouette
            k_method = "fallback(3)"
        else:
            k_method = "silhouette"
            silhouette = best_sil
            auto_k = _build_auto_k(candidates, best_k, n)
        k = best_k

    if n < k:
        return {"error": f"n={n} < k={k} — cannot form k non-empty clusters",
                "features": feature_ids, "n": n, "k": k}

    cl = cluster_entities(rows, feature_specs, k)
    if cl is None:
        return {"error": f"cannot cluster into k={k}: fewer than k distinct feature "
                "points, or a log-of-nonpositive feature", "features": feature_ids,
                "n": n, "k": k}

    if silhouette is None:
        # Report the silhouette for the final k too (best-effort; None if undefined).
        silhouette = _silhouette(_standardized_points(rows, cl), cl["labels"], k)

    # --- Assemble per-cluster summaries: size, member labels, RAW-unit centroid means. ---
    labels = cl["labels"]
    label_lookup = _label_lookup(rows, ekey)
    clusters = []
    for c in range(k):
        idxs = [i for i, lab in enumerate(labels) if lab == c]
        members = sorted(label_lookup.get(rows[i].get(ekey), rows[i].get(ekey))
                         for i in idxs)
        # Centroid summary in RAW units: per-feature mean of the cluster's members.
        centroid_summary = {}
        for f in feat_fields:
            vals = [rows[i][f] for i in idxs]
            centroid_summary[f] = (sum(vals) / len(vals)) if vals else None
        clusters.append({
            "cluster": c, "size": len(idxs), "members": members,
            "centroid_summary": centroid_summary,
        })

    labels_by_entity = {rows[i].get(ekey): labels[i] for i in range(n)}

    return {
        "mode": "typology", "features": list(feature_ids),
        "year": chosen_year, "on": [ekey], "n": n, "k": k,
        "transforms": transforms, "k_method": k_method, "silhouette": silhouette,
        "auto_k": auto_k,
        "clusters": clusters, "labels_by_entity": labels_by_entity,
    }


def _standardized_points(rows, cl):
    """Reconstruct the standardized point matrix cluster_entities clustered on, so the
    silhouette is computed in the SAME space. cluster_entities returns `features` (in
    spec order), `transforms`, and `standardization` {field:{mean,sd}}; the z-coordinate
    for a feature is (transform(raw value) - mean) / sd (0 when sd == 0, matching its
    zero-variance handling). Aligned to `rows` order."""
    fields = cl["features"]
    transforms = cl["transforms"]
    std = cl["standardization"]
    points = []
    for r in rows:
        pt = []
        for f in fields:
            v = float(r[f])
            if transforms.get(f) == "log":
                v = math.log(v)
            mean = std[f]["mean"]
            sd = std[f]["sd"]
            pt.append(0.0 if sd == 0 else (v - mean) / sd)
        points.append(pt)
    return points


# ---------------------------------------------------------------------------
# Mode 6: CHANGE-POINT — segment ONE entity's time series (deterministic).
# ---------------------------------------------------------------------------
# Instead of a cross-section, ask "when did this ONE series change trend?". Catalog
# datasets are entity x year panels, so change-point operates on a single entity sliced
# from a panel: pick the entity, sort by year, hand (year, value) to derive's fixed binary
# segmentation (segment_series_from_rows — zero randomness; the integrity gate recomputes
# the SAME partition + fitted from the shipped columns). The breakpoints are the years the
# slope inflects (recessions, regime shifts, convergence/divergence).


def _label_col(headers):
    """The human-label column of a panel (first of 'country'/'state' present), or None."""
    for c in ("country", "state"):
        if c in headers:
            return c
    return None


def screen_change_point(series_id, entity=None, value=None, min_n=20, data_dir=None):
    """Segment ONE entity's time series from a catalog panel into piecewise-linear runs.

    series_id : a catalog dataset id (an entity x year panel, or a single-entity series).
    entity    : REQUIRED on a multi-entity panel — matched against the entity-key column
                (iso3/fips) OR the human-label column (country/state). Ignored (no filter)
                when the dataset holds a single entity.
    value     : the value column to segment (validated), or None = the first non-key,
                non-label, non-year column.
    min_n     : require at least this many years in the entity's series, else an error dict.

    Returns a dict the CLI/JSON both render (mode 'change-point', the resolved entity, the
    value column, n, n_segments, breakpoints as sorted-order indices + the year strings they
    fall at, per-segment year ranges/slopes, and labels_by_year). n_segments==1 is a valid
    'no detectable change point' result — returned, not an error. An {"error": ...} dict on a
    catalog miss, a panel with no --entity, an unknown entity/value, or n < min_n.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    if series_id not in ids:
        return {"error": f"series {series_id!r} not in catalog", "series": series_id}

    headers, rows = _read_tidy(series_id, data_dir)
    if "year" not in headers:
        return {"error": f"series {series_id!r} has no 'year' column (not a time series)",
                "series": series_id}
    ekey = _entity_key(headers)
    lcol = _label_col(headers)

    # Resolve the entity. On a multi-entity panel --entity is required; on a single-entity
    # series (one distinct entity value, or no entity key at all) proceed without filtering.
    resolved_entity = None
    chosen_rows = rows
    if ekey is not None:
        distinct = {r.get(ekey) for r in rows if r.get(ekey)}
        if len(distinct) > 1:
            if entity is None:
                return {"error": f"series {series_id!r} is a panel of {len(distinct)} "
                        "entities; pass --entity <key-or-label>", "series": series_id}
            # Match against the entity key OR the label column.
            matched = [r for r in rows if r.get(ekey) == entity
                       or (lcol and r.get(lcol) == entity)]
            if not matched:
                return {"error": f"entity {entity!r} not found in {series_id!r} (by "
                        f"{ekey!r} or {lcol!r})", "series": series_id}
            chosen_rows = matched
            ent_keys = {r.get(ekey) for r in matched}
            resolved_entity = (entity if entity in ent_keys
                               else (matched[0].get(lcol) or entity))
        else:
            resolved_entity = next(iter(distinct), None)
    elif entity is not None:
        # No entity key but a label column may still distinguish series.
        if lcol is not None:
            matched = [r for r in rows if r.get(lcol) == entity]
            if not matched:
                return {"error": f"entity {entity!r} not found in {series_id!r} (by "
                        f"{lcol!r})", "series": series_id}
            chosen_rows = matched
            resolved_entity = entity

    # Resolve the value column: explicit (validated) or the first non-key, non-label, non-
    # year column.
    if value is not None:
        if value not in headers:
            return {"error": f"value column {value!r} not in {series_id!r} "
                    f"(have {headers})", "series": series_id}
        vcol = value
    else:
        candidates = [h for h in headers if h not in KEY_COLS and h != lcol
                      and h != "year"]
        if not candidates:
            return {"error": f"series {series_id!r} has no value column to segment",
                    "series": series_id}
        vcol = candidates[0]

    chosen_rows = [r for r in chosen_rows if r.get("year")]
    n = len(chosen_rows)
    if n < min_n:
        return {"error": f"n={n} < min_n={min_n} for entity {resolved_entity!r} in "
                f"{series_id!r}", "series": series_id, "entity": resolved_entity, "n": n}

    seg = segment_series_from_rows(chosen_rows, "year", vcol)
    if seg is None:
        return {"error": f"series for {resolved_entity!r} in {series_id!r} could not be "
                "segmented (missing/non-numeric year or value)", "series": series_id,
                "entity": resolved_entity, "n": n}

    order = seg["order"]                       # chosen-row indices in time-sorted order
    years_sorted = [str(chosen_rows[order[j]]["year"]) for j in range(len(order))]
    break_years = [years_sorted[b] for b in seg["breakpoints"]]
    labels = seg["labels"]
    segments = []
    for s in seg["segments"]:
        segments.append({
            "start": s["start"], "end": s["end"],
            "start_year": years_sorted[s["start"]],
            "end_year": years_sorted[s["end"] - 1],
            "slope": s["slope"], "n": s["n"],
        })
    labels_by_year = {years_sorted[j]: labels[j] for j in range(len(order))}

    return {
        "mode": "change-point", "series": series_id, "entity": resolved_entity,
        "value": vcol, "n": n, "n_segments": seg["n_segments"],
        "breakpoints": list(seg["breakpoints"]), "break_years": break_years,
        "segments": segments, "labels_by_year": labels_by_year,
    }


def screen_change_points_all(min_n=30, top=15, data_dir=None):
    """Scan EVERY catalog dataset's every entity time series for a multi-segment trend, and
    return the top `top` ranked by relative SSE reduction (how much the piecewise fit beats
    a single line over the whole series). A lightweight surface for "which series have the
    starkest trend breaks?".

    For each dataset with a 'year' column, group rows by entity (the entity key if present,
    else the label column, else the whole dataset as one series), segment any entity with
    >= min_n years, and keep those with n_segments >= 2. sse_reduction = (sum of single-line
    SSE over the whole series - sum of the per-segment SSEs) / whole-series SSE. Stdlib only.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    out = []
    for sid in ids:
        try:
            headers, rows = _read_tidy(sid, data_dir)
        except Exception:  # pragma: no cover - unreadable file, skip it
            continue
        if "year" not in headers:
            continue
        ekey = _entity_key(headers)
        lcol = _label_col(headers)
        gkey = ekey or lcol
        vcols = [h for h in headers if h not in KEY_COLS and h != lcol and h != "year"]
        if not vcols:
            continue
        vcol = vcols[0]
        # Group rows into one series per entity (or the whole dataset if no grouping key).
        groups = {}
        for r in rows:
            if not r.get("year"):
                continue
            g = r.get(gkey) if gkey else "__all__"
            groups.setdefault(g, []).append(r)
        for g, grows in groups.items():
            if len(grows) < min_n:
                continue
            seg = segment_series_from_rows(grows, "year", vcol)
            if seg is None or seg["n_segments"] < 2:
                continue
            whole_sse = _whole_line_sse(grows, vcol)
            seg_sse = sum(s["sse"] for s in seg["segments"])
            if whole_sse is None or whole_sse <= 0:
                continue
            reduction = (whole_sse - seg_sse) / whole_sse
            order = seg["order"]
            years_sorted = [str(grows[order[j]]["year"]) for j in range(len(order))]
            break_years = [years_sorted[b] for b in seg["breakpoints"]]
            # The resolved entity label: prefer the label column value of the first member.
            label = (grows[0].get(lcol) if lcol else None) or g
            out.append({
                "series": sid, "entity": label, "n": len(grows),
                "n_segments": seg["n_segments"], "break_years": break_years,
                "sse_reduction": reduction,
            })
    out.sort(key=lambda d: (-d["sse_reduction"], d["series"], str(d["entity"])))
    return out[:top]


def _whole_line_sse(rows, value_field):
    """The single-line OLS SSE of one entity's (year, value) series — the 'before' against
    which a piecewise fit's SSE reduction is measured. None if the series is unfittable."""
    xs, ys = [], []
    for r in rows:
        try:
            xs.append(float(r["year"]))
            ys.append(float(r[value_field]))
        except (KeyError, TypeError, ValueError):
            return None
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    slope = sxy / sxx
    intercept = my - slope * mx
    return sum((ys[i] - (slope * xs[i] + intercept)) ** 2 for i in range(n))


# ---------------------------------------------------------------------------
# Mode 7: WITHIN — fixed-effects panel regression (within vs between).
# ---------------------------------------------------------------------------
# multi_regress's pooled fit answers "across entities"; this asks the honest panel
# question "WITHIN an entity over time, does the predictor still move the outcome?". It
# runs derive.within_regress (inner-join on [entity, year], demean each variable by its
# entity mean, refit) and reports the within betas alongside the POOLED betas for the
# within-vs-between contrast — they routinely disagree, and that gap is the finding. No
# math is reimplemented here; within_regress runs the certified within/pooled fits.

def screen_within(outcome_id, predictor_ids, entities=None, min_n=20, data_dir=None):
    """Fit the within-entity (fixed-effects) panel model of `outcome_id` on `predictor_ids`
    and report each predictor's WITHIN beta against its POOLED beta — the within-vs-between
    contrast. Optionally restrict to a subset of `entities` (entity keys or labels).

    Runs catalog.derive.within_regress (inner-join on [entity, year], demean by entity, refit;
    no math reimplemented here). Returns a dict the CLI/JSON both render, or an {"error": ...}
    record when the join is not an estimable within panel.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    predictor_ids = list(predictor_ids)
    res = within_regress(outcome_id, predictor_ids, entities=entities, data_dir=data_dir)
    if res is None:
        return {"error": f"{outcome_id} ~ {','.join(predictor_ids)} is not an estimable "
                "within panel (no [entity,year] key, <2 entities, or insufficient within "
                "df)", "outcome": outcome_id}
    s = res["stats"]
    pooled_betas = s.get("pooled_betas") or {}
    predictors_stats = {}
    for f in res["predictor_fields"]:
        p = s["predictors"][f]
        pb = pooled_betas.get(f) or {}
        predictors_stats[f] = {
            "within_beta": p["beta_std"],
            "within_partial_r": p["partial_r"],
            "pooled_beta": pb.get("beta_std"),
            "transform": p["transform"],
            "vif": p["vif"],
        }
    return {
        "mode": "within",
        "outcome": outcome_id,
        "predictors": predictor_ids,
        "entity_field": res["entity_field"],
        "n": res["n"],
        "n_entities": s["n_entities"],
        "n_years": res["n_years"],
        "r2": s["r2"],
        "predictors_stats": predictors_stats,
        "warnings": list(s.get("warnings", [])),
    }


def _print_within(res):
    """Render the within-entity (fixed-effects) panel screen (mode 7)."""
    if res.get("error"):
        print(f"ERROR: {res['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"WITHIN SCREEN — fixed-effects panel of {res['outcome']} (within an entity "
          "over time)")
    print(f"  entity key: {res['entity_field']}    n: {res['n']}    "
          f"n_entities: {res['n_entities']}    n_years: {res['n_years']}")
    r2 = res["r2"]
    print(f"  within R^2: {('None' if r2 is None else f'{r2:.3f}')}")
    print(f"  predictors: {', '.join(res['predictors'])}")
    print("  within_beta = standardized slope after demeaning by entity (each entity its "
          "own control);")
    print("  pooled_beta = the cross-entity slope. They routinely DISAGREE — that gap is "
          "the finding.")
    print("=" * 78)

    pid_w = max([len("predictor")]
                + [len(f) for f in res["predictors_stats"]] + [16])
    header = (f"{'predictor':<{pid_w}}  {'within_beta':>11}  {'pooled_beta':>11}  "
              f"{'tf':>3}  {'VIF':>6}")
    print(header)
    print("-" * len(header))
    for f, p in res["predictors_stats"].items():
        vif = p["vif"]
        vif_s = "  None" if vif is None else f"{vif:6.2f}"
        print(f"{f:<{pid_w}}  {_fmt(p['within_beta'])}  {_fmt(p['pooled_beta'])}  "
              f"{p['transform'][:3]:>3}  {vif_s}")
    print("-" * len(header))
    for w in res["warnings"]:
        print(f"\n  WARNING: {w}")


# ---------------------------------------------------------------------------
# Mode 9: WITHIN-SWEEP — Easterlin-gap discovery across the whole panel catalog.
# ---------------------------------------------------------------------------
# Mode 7 answers the within-vs-between question for ONE hand-picked outcome+predictor; this
# scans EVERY pair of panel datasets that share an entity key and ranks them by the size of
# that within-vs-pooled gap, so the journalist finds Easterlin-type within/between splits in
# one call. It reuses derive.within_regress (which returns BOTH the within and the pooled
# standardized betas on the same join/specs) — no math is reimplemented here.

def screen_within_sweep(min_n=30, top=15, data_dir=None):
    """Scan every UNORDERED PAIR of panel datasets that share an entity key and return the top
    `top` ranked by the standardized WITHIN-vs-POOLED beta gap (|within_beta - pooled_beta|) —
    the Easterlin-type within/between gap. A panel is a dataset with a 'year' column, a lone
    entity key (_entity_key), and >= 1 value column; only same-entity-key datasets are paired
    (within_regress needs exactly one shared entity key).

    For a SINGLE predictor the standardized within/pooled betas equal the within/pooled
    correlations, which are symmetric in the two variables — so each unordered pair is
    evaluated ONCE (we never emit both A~B and B~A). For each pair we run within_regress and
    read the predictor's within and pooled standardized betas; no math is reimplemented here.

    Performance is O(P^2) within_regress calls (each re-reads CSVs); the catalog is small and
    this is an occasional discovery tool, so no caching is added.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    ids = discover_ids(data_dir)
    # Bucket panel datasets by their shared entity key (only same-key datasets are pairable).
    panels_by_key = {}
    for sid in ids:
        try:
            headers, _ = _read_tidy(sid, data_dir)
        except Exception:  # pragma: no cover - unreadable file, skip it
            continue
        if "year" not in headers:
            continue
        ekey = _entity_key(headers)
        if ekey is None:
            continue
        if not _value_columns(headers):
            continue
        panels_by_key.setdefault(ekey, []).append(sid)

    out = []
    for ekey, sids in panels_by_key.items():
        sids = sorted(sids)
        for ai in range(len(sids)):
            for bi in range(ai + 1, len(sids)):  # unordered pairs only (a < b)
                a_id, b_id = sids[ai], sids[bi]
                res = within_regress(a_id, [b_id], data_dir=data_dir)
                if res is None:
                    continue
                field = res["predictor_fields"][0]
                p = res["stats"]["predictors"][field]
                pb = (res["stats"].get("pooled_betas") or {}).get(field) or {}
                within = p["beta_std"]
                pooled = pb.get("beta_std")
                if within is None or pooled is None:
                    continue
                n = res["n"]
                if n < min_n:
                    continue
                out.append({
                    "outcome": a_id,
                    "predictor": b_id,
                    "entity_field": res["entity_field"],
                    "n": n,
                    "n_entities": res["stats"]["n_entities"],
                    "within_beta": within,
                    "pooled_beta": pooled,
                    "gap": abs(within - pooled),
                    "transform": p["transform"],
                })
    out.sort(key=lambda d: (-d["gap"], d["outcome"], d["predictor"]))
    return out[:top]


def _print_within_sweep(rows, top):
    """Render the catalog-wide within-sweep: the starkest within-vs-pooled beta gaps."""
    print("=" * 78)
    print("WITHIN-SWEEP — the panel pairs with the starkest within-vs-pooled beta gap")
    print(f"  ranked by the standardized within-vs-pooled beta gap (the Easterlin-type "
          f"gap); top {top}.")
    print("=" * 78)
    if not rows:
        print("  (no same-entity-key panel pair cleared min-n — fetch more panels or try "
              "a lower --min-n.)")
        return
    out_w = max([len("outcome")] + [len(r["outcome"]) for r in rows] + [12])
    pred_w = max([len("predictor")] + [len(r["predictor"]) for r in rows] + [12])
    header = (f"{'#':>2}  {'outcome':<{out_w}}  {'predictor':<{pred_w}}  {'n':>4}  "
              f"{'ents':>4}  {'within':>7}  {'pooled':>7}  {'gap':>7}")
    print(header)
    print("-" * len(header))
    for rank, r in enumerate(rows[:top], 1):
        print(f"{rank:>2}  {r['outcome']:<{out_w}}  {r['predictor']:<{pred_w}}  "
              f"{r['n']:>4}  {r['n_entities']:>4}  {_fmt(r['within_beta'])}  "
              f"{_fmt(r['pooled_beta'])}  {_fmt(r['gap'])}")


# ---------------------------------------------------------------------------
# Mode 8: DECOMPOSE — descriptive association-decomposition (attenuation under adjustment).
# ---------------------------------------------------------------------------
# Instead of "which predictor wins?" or "does the link survive a single control?", this asks
# the descriptive accounting question: "how much of the OBSERVED focal–outcome association
# does the adjustor set account for?" It runs derive.decompose_association (the shared,
# certified OLS core), which inner-joins the outcome + focal + adjustors on the shared key,
# slices one cross-section, and reports the UNADJUSTED association (total_r), the ADJUSTED
# association after adjusting for the adjustor set (adjusted_r), and the share of the
# association accounted for by it. STRICTLY DESCRIPTIVE: it decomposes an observed
# association under adjustment — never a mediation, pathway, channel, or causal claim. No
# math is reimplemented here.

def screen_decomposition(outcome_id, focal_id, adjustor_ids, year="auto", min_n=20,
                         data_dir=None):
    """Decompose the OBSERVED association between `focal_id` and `outcome_id` after adjusting
    for the `adjustor_ids` set, via derive.decompose_association (the certified core; no math
    reimplemented here). Reports the unadjusted association, the adjusted association after
    adjusting for the adjustor set, and the share of the association accounted for by it.

    STRICTLY DESCRIPTIVE — this is an attenuation of an observed association under adjustment,
    not a mediation/pathway/channel or causal-mechanism claim. Returns a dict the CLI/JSON
    both render, or an {"error": ...} record when the decomposition is not estimable.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    adjustor_ids = list(adjustor_ids)
    res = decompose_association(outcome_id, focal_id, adjustor_ids, year=year,
                                data_dir=data_dir)
    if res is None:
        return {"error": f"{focal_id} ~ {outcome_id} | {','.join(adjustor_ids)} is not an "
                "estimable decomposition (constant series, singular fit, or too few rows)",
                "outcome": outcome_id}
    s = res["stats"]
    n = s["n"]
    transforms = {s["focal"]["field"]: s["focal"]["transform"]}
    for a in s["adjustors"]:
        transforms[a["field"]] = a["transform"]
    return {
        "mode": "decomposition",
        "outcome": outcome_id,
        "focal": focal_id,
        "adjustors": list(adjustor_ids),
        "year": res["year"],
        "n": n,
        "total_r": s["total_r"],
        "adjusted_r": s["adjusted_r"],
        "share_accounted": s["share_accounted"],
        "focal_vif": s["focal"]["vif"],
        "adjustor_vifs": {a["field"]: a["vif"] for a in s["adjustors"]},
        "transforms": transforms,
        "warnings": s["warnings"],
    }


def _print_decomposition(res):
    """Render the descriptive association-decomposition (mode 8)."""
    if res.get("error"):
        print(f"ERROR: {res['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"DECOMPOSE — the {res['focal']}–{res['outcome']} association after adjusting for "
          f"the adjustor set")
    yr = res["year"] if res["year"] is not None else "(no year column / pooled)"
    print(f"  cross-section year:  {yr}    n: {res['n']}")
    print(f"  adjustors: {', '.join(res['adjustors'])}")
    print("  DESCRIPTIVE: this is the attenuation of an OBSERVED association under "
          "adjustment —")
    print("  not a mediation/pathway/channel or any causal-mechanism claim.")
    print("=" * 78)
    total = res["total_r"]; adj = res["adjusted_r"]; share = res["share_accounted"]
    share_s = "None" if share is None else f"{share * 100:.1f}%"
    print(f"  unadjusted association r={_fmt(total).strip()}, adjusted association "
          f"r={_fmt(adj).strip()}, share accounted for by the adjustor set = {share_s}")
    print(f"  focal {res['focal']} VIF: "
          f"{'None' if res['focal_vif'] is None else f'{res['focal_vif']:.2f}'}")
    for f, v in res["adjustor_vifs"].items():
        print(f"  adjustor {f} VIF: {'None' if v is None else f'{v:.2f}'}")
    for w in res["warnings"]:
        print(f"\n  WARNING: {w}")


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


def _print_defiers(result, top):
    """Render the defiers scan (mode 4): the entities that most defy the joint model."""
    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"DEFIERS SCAN — which ENTITIES most defy the joint model of "
          f"{result['outcome']}?")
    yr = result["year"] if result["year"] is not None else "(pooled — see warning)"
    m = result["model"]
    r2 = m["r2"]
    print(f"  cross-section year:  {yr}    n: {result['n']}    k: {m['k']} predictors")
    print(f"  model R^2: {('None' if r2 is None else f'{r2:.3f}')}    "
          f"predictors: {', '.join(result['predictors_used'])}")
    print("  residual_z = (actual - model-predicted) outcome, standardized. Large +z = "
          "over-performs")
    print("  what the joint model predicts; large -z = under-performs. These are the "
          "rule-breakers.")
    print("=" * 78)

    def _block(recs):
        if not recs:
            print("  (none — the model fits these entities exactly)")
            return
        lab_w = max([len("entity")] + [len(str(r["label"])) for r in recs] + [16])
        header = (f"  {'entity':<{lab_w}}  {'actual':>10}  {'predicted':>10}  "
                  f"{'residual':>10}  {'resid_z':>8}")
        print(header)
        for r in recs:
            print(f"  {str(r['label']):<{lab_w}}  {r['actual']:>10.3f}  "
                  f"{r['predicted']:>10.3f}  {r['residual']:>+10.3f}  "
                  f"{r['residual_z']:>+8.2f}")

    print("\nTOP OVER-PERFORMERS (actual >> model-predicted):")
    _block(result["over"][:top])
    print("\nTOP UNDER-PERFORMERS (actual << model-predicted):")
    _block(result["under"][:top])
    for w in result["warnings"]:
        print(f"\n  WARNING: {w}")


def _print_universe(result, top):
    """Render the unified universe scan (mode U): ranked candidates, defiers, reversals."""
    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        sys.exit(1)
    print("#" * 78)
    print(f"UNIVERSE SCAN — sweep the whole space against {result['outcome']}, then break "
          "the rule")
    m = result["model"]
    if m is not None:
        r2 = m["r2"]
        yr = result["year"] if result["year"] is not None else "(pooled)"
        print(f"  cross-section year: {yr}    n: {result['n']}    k: {m['k']}    "
              f"R^2: {('None' if r2 is None else f'{r2:.3f}')}")
        print(f"  predictors swept: {', '.join(result['predictors_used'])}")
    else:
        print(f"  (multivariate fit not estimable: {result['candidates_error']})")
    print("#" * 78)

    # 1) Ranked candidates by partial strength net of the wealth/size control.
    print("\nCANDIDATES — ranked by independent strength once the others (incl. wealth) "
          "are held constant:")
    cands = result["candidates"][:top]
    if not cands:
        print("  (none)")
    else:
        pid_w = max([len("predictor")] + [len(r["predictor_id"]) for r in cands] + [16])
        header = (f"  {'#':>2}  {'predictor':<{pid_w}}  {'beta_std':>8}  {'partial':>7}  "
                  f"{'simple_r':>8}  note")
        print(header)
        for rank, r in enumerate(cands, 1):
            note = ("COLLAPSES" if r["collapses"]
                    else ("severe-VIF" if r["severe_vif"] else ""))
            print(f"  {rank:>2}  {r['predictor_id']:<{pid_w}}  {_fmt(r['beta_std'])}  "
                  f"{_fmt(r['partial_r'])}  {_fmt(r['simple_r'])}  {note}")

    # 2) The entities that most defy the joint model.
    print("\nDEFIERS — entities that most break the joint model (largest |residual_z|):")
    if result["defiers_error"]:
        print(f"  (unavailable: {result['defiers_error']})")
    else:
        def _row(r):
            print(f"    {str(r['label'])}  (resid_z {r['residual_z']:+.2f})")
        print("  over-performers:")
        for r in result["over"][:top] or []:
            _row(r)
        print("  under-performers:")
        for r in result["under"][:top] or []:
            _row(r)

    # 3) Genuine Simpson's sign-reversals touching the outcome.
    print(f"\nREVERSALS — Simpson's sign-flips involving {result['outcome']} "
          f"(dims: {', '.join(result['reversal_dimensions'])}):")
    revs = result["reversals"]
    if not revs:
        print("  (none — no pooled-vs-within sign reversal touches this outcome)")
    else:
        for r in revs:
            a, b = r["pair"]
            ps = "+" if r["pooled_r"] > 0 else "-"
            ws = "+" if r["within_sign"] > 0 else "-"
            print(f"  [{r['dimension']}] {a} x {b}: pooled {ps} but within every group "
                  f"{ws} (starkness {r['starkness']:.2f})")

    if result.get("note"):
        print(f"\n  note: {result['note']}")
    for w in result["warnings"]:
        print(f"  WARNING: {w}")


def _print_typology(result):
    """Render the typology clustering (mode 5): the k distinct entity profiles."""
    if result.get("error"):
        print(f"ERROR: {result['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"TYPOLOGY — the population falls into {result['k']} distinct profile(s)")
    yr = result["year"] if result["year"] is not None else "(no year column)"
    print(f"  cross-section year:  {yr}    n: {result['n']}    "
          f"k: {result['k']} ({result['k_method']})")
    sil = result["silhouette"]
    print(f"  features: {', '.join(result['features'])}")
    print(f"  transforms: " + ", ".join(f"{f}:{t}"
                                         for f, t in result["transforms"].items()))
    verdict = silhouette_verdict(sil, result.get("k_method"))
    if sil is not None and result.get("k_method") != "fallback(3)":
        print(f"  mean silhouette: {sil:+.3f}  ({verdict})")
    else:
        print(f"  silhouette: none — degenerate partition ({verdict})")
    auto_k = result.get("auto_k")
    if auto_k:
        print(f"  auto-k: {auto_k['summary']}")
        nt = auto_k.get("nontrivial")
        if nt and nt["k"] != result["k"]:
            print(f"  -> the auto-picked k={result['k']} looks trivial; "
                  f"consider --k {nt['k']} for a real typology.")
    print("  each cluster's centroid_summary is the per-feature mean in RAW units.")
    print("=" * 78)
    for c in result["clusters"]:
        print(f"\nCLUSTER {c['cluster']}  (size {c['size']}):")
        cs = "  ".join(f"{f}={'None' if v is None else f'{v:.4g}'}"
                       for f, v in c["centroid_summary"].items())
        print(f"  profile (raw means): {cs}")
        members = c["members"]
        shown = ", ".join(str(m) for m in members[:12])
        more = "" if len(members) <= 12 else f"  …+{len(members) - 12} more"
        print(f"  members: {shown}{more}")


def _print_change_point(res):
    """Render the change-point segmentation (mode 6): the entity's trend segments."""
    if res.get("error"):
        print(f"ERROR: {res['error']}", file=sys.stderr)
        sys.exit(1)
    print("=" * 78)
    print(f"CHANGE-POINT — {res['entity']}'s {res['value']} breaks into "
          f"{res['n_segments']} trend segment(s)")
    print(f"  series: {res['series']}    n years: {res['n']}    "
          f"value: {res['value']}")
    if res["break_years"]:
        print(f"  break years: {', '.join(res['break_years'])} "
              f"(where the slope inflects)")
    else:
        print("  break years: none — a single straight-line trend (no change point).")
    print("=" * 78)
    for i, s in enumerate(res["segments"]):
        slope = s["slope"]
        slope_s = "None" if slope is None else f"{slope:+.4g}"
        print(f"\nSEGMENT {i}  ({s['start_year']}..{s['end_year']}, n={s['n']}):")
        print(f"  slope (per year): {slope_s}")


def _print_change_points_scan(rows, top):
    """Render the catalog-wide change-point scan: the starkest multi-segment series."""
    print("=" * 78)
    print("CHANGE-POINT SCAN — the entity time series with the starkest trend breaks")
    print(f"  ranked by relative SSE reduction (piecewise fit vs a single line); "
          f"top {top}.")
    print("=" * 78)
    if not rows:
        print("  (no entity series cleared min-n with >= 2 segments — try a lower "
              "--min-n.)")
        return
    sid_w = max([len("series")] + [len(r["series"]) for r in rows] + [12])
    ent_w = max([len("entity")] + [len(str(r["entity"])) for r in rows] + [10])
    header = (f"{'#':>2}  {'series':<{sid_w}}  {'entity':<{ent_w}}  {'n':>3}  "
              f"{'segs':>4}  {'sse_red':>7}  break years")
    print(header)
    print("-" * len(header))
    for rank, r in enumerate(rows[:top], 1):
        print(f"{rank:>2}  {r['series']:<{sid_w}}  {str(r['entity']):<{ent_w}}  "
              f"{r['n']:>3}  {r['n_segments']:>4}  {r['sse_reduction']:>7.3f}  "
              f"{', '.join(r['break_years'])}")


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]

    raw_controls = None
    outcome = None
    within = None
    within_sweep = False
    decompose = None
    focal = None
    raw_adjustors = None
    raw_entities = None
    raw_predictors = None
    reversals = False
    defiers = None
    universe = None
    typology = False
    raw_features = None
    change_point = None
    scan_change_points = False
    entity = None
    value = None
    k = None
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
        elif a == "--within":
            within = args[i + 1]; i += 2
        elif a == "--within-sweep":
            within_sweep = True; i += 1
        elif a == "--decompose":
            decompose = args[i + 1]; i += 2
        elif a == "--focal":
            focal = args[i + 1]; i += 2
        elif a == "--adjustors":
            raw_adjustors = args[i + 1]; i += 2
        elif a == "--entities":
            raw_entities = args[i + 1]; i += 2
        elif a == "--predictors":
            raw_predictors = args[i + 1]; i += 2
        elif a == "--reversals":
            reversals = True; i += 1
        elif a == "--defiers":
            defiers = args[i + 1]; i += 2
        elif a == "--universe":
            universe = args[i + 1]; i += 2
        elif a == "--typology":
            typology = True; i += 1
        elif a == "--features":
            raw_features = args[i + 1]; i += 2
        elif a == "--change-point":
            change_point = args[i + 1]; i += 2
        elif a == "--scan-change-points":
            scan_change_points = True; i += 1
        elif a == "--entity":
            entity = args[i + 1]; i += 2
        elif a == "--value":
            value = args[i + 1]; i += 2
        elif a == "--k":
            k = int(args[i + 1]); i += 2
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

    # --- Mode dispatch (additive: --outcome/--defiers/--typology/--reversals; else the
    # pair sweep). ---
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

    if within is not None:
        predictors = [p for p in (raw_predictors.split(",") if raw_predictors else []) if p]
        entities = ([e for e in raw_entities.split(",") if e] if raw_entities else None)
        result = screen_within(within, predictors, entities=entities, min_n=min_n,
                               data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_within(result)
        return

    if within_sweep:
        result = screen_within_sweep(min_n=min_n, top=top, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_within_sweep(result, top)
        return

    if decompose is not None:
        adjustors = [a for a in (raw_adjustors.split(",") if raw_adjustors else []) if a]
        if focal is None or not adjustors:
            print("ERROR: --decompose needs --focal <id> and --adjustors a,b",
                  file=sys.stderr)
            sys.exit(1)
        result = screen_decomposition(decompose, focal, adjustors, year=year,
                                      min_n=min_n, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_decomposition(result)
        return

    if defiers is not None:
        predictors = None
        if raw_predictors and raw_predictors != "auto":
            predictors = [p for p in raw_predictors.split(",") if p]
        result = screen_defiers(defiers, predictor_ids=predictors, year=year,
                                min_n=min_n, top=top, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_defiers(result, top)
        return

    if universe is not None:
        predictors = None
        if raw_predictors and raw_predictors != "auto":
            predictors = [p for p in raw_predictors.split(",") if p]
        result = screen_universe(universe, predictor_ids=predictors, year=year,
                                 min_n=min_n, top=top, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_universe(result, top)
        return

    if typology:
        features = [f for f in (raw_features.split(",") if raw_features else []) if f]
        result = screen_typology(features, k=k, year=year, min_n=min_n,
                                 data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_typology(result)
        return

    if change_point is not None:
        result = screen_change_point(change_point, entity=entity, value=value,
                                     min_n=min_n, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_change_point(result)
        return

    if scan_change_points:
        result = screen_change_points_all(min_n=min_n, top=top, data_dir=data_dir)
        if as_json:
            print(json.dumps(result, indent=2))
            return
        _print_change_points_scan(result, top)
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
    print(f"  pairs swept:            {result['n_candidates']} series "
          f"({result['n_pairs_tested']} pairs tested) -> "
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
