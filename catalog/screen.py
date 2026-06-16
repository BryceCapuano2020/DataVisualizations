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

CLI:
    python3 catalog/screen.py --control gdp-per-capita[,<id>...] \
        [--year YYYY|auto] [--min-n N] [--top K] [--json]

    --control  one or more catalog dataset ids to hold constant (comma-separated).
               Aliases: 'loggdp'->gdp-per-capita (the log happens inside residualize),
               'hdi'->the HDI series if present. Default: gdp-per-capita (then hdi).
    --year     a fixed cross-section year, or 'auto' (default) = per pair+control, the
               single year that maximizes joined coverage (n).
    --min-n    drop pairs whose cross-section has fewer than N countries (default 20).
    --top      how many ranked rows to print (default 15). --json emits ALL records.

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
    from catalog.derive import residualize
    from catalog.join import _read_tidy, KEY_COLS, LABEL_COLS, DEFAULT_DATA_DIR
except Exception:  # pragma: no cover - path/layout fallback
    HERE = Path(__file__).resolve().parent
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from catalog.derive import residualize
    from catalog.join import _read_tidy, KEY_COLS, LABEL_COLS, DEFAULT_DATA_DIR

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


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]

    raw_controls = None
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
