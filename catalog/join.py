#!/usr/bin/env python3
"""join.py — Inner-join two fetched catalog datasets on their shared key and compute
correlation statistics with robustness checks.

This is the engine for the 'relate' beat of a story AND the integrity layer: it never
estimates a statistic by eye — every number comes from the actual joined rows.

Importable API (other agents reuse this):

    from catalog.join import inner_join

    result = inner_join(
        id_a, id_b,                 # catalog dataset ids (must be fetched: data/<id>.csv exists)
        on=None,                    # list[str] join keys; default = auto (shared key cols)
        value_a=None, value_b=None, # value column to take from each side; default = first value col
        data_dir=None,              # override catalog/data
    )

    result is a dict:
    {
      "id_a": str, "id_b": str,
      "on": [str, ...],             # the join keys actually used
      "value_a": str, "value_b": str,
      "n": int,                     # number of joined rows used in the stats
      "rows": [                     # the joined rows (for plotting the scatter)
          {"<key>": ..., "value_a": float, "value_b": float, "label": str}, ...
      ],
      "stats": {
          "pearson_r": float | None,        # r over all n joined points
          "n": int,
          "pearson_r_drop_extreme": float | None,  # r after dropping the single most
                                                   # influential point (max |z_a*z_b|)
          "dropped_point": {... } | None,   # the row that was dropped
          "pearson_r_log": float | None,    # r on log10(a) vs log10(b); None unless
                                            # BOTH columns are strictly positive
          "log_applicable": bool,
      }
    }

CLI:
    python3 catalog/join.py <id_a> <id_b> [--on k1,k2] [--value-a col] [--value-b col]
    -> prints the join keys, n, and r / robustness stats.

Stdlib only.
"""

import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = HERE / "data"

# Key columns that identify an entity/period (used for auto join-key detection).
# Value columns are everything else.
KEY_COLS = {"iso3", "m49", "fips", "year", "country", "state"}
# Columns kept on rows but excluded from the auto join-key-of-record:
#  - country/state are labels whose spelling varies between sources.
#  - m49 is functionally determined by iso3 (a derived geo alias for choropleths),
#    so joining on it as well is redundant and would drop rows lacking an m49 map.
LABEL_COLS = {"country", "state", "m49"}


def _read_tidy(eid: str, data_dir: Path):
    path = data_dir / f"{eid}.csv"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found — fetch it first: python3 catalog/fetch.py {eid}"
        )
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        rows = list(reader)
    return headers, rows


def _value_columns(headers):
    return [h for h in headers if h not in KEY_COLS]


def _join_keys(headers_a, headers_b):
    """Shared identifier columns, excluding label-only columns. Prefer a geo+period
    key (iso3+year or fips+year) when present."""
    shared = [h for h in headers_a if h in headers_b and h in KEY_COLS]
    # Drop label columns from the key-of-record (country/state names differ in spelling)
    keyset = [h for h in shared if h not in LABEL_COLS]
    if not keyset:
        raise ValueError(
            f"No shared join key. A columns: {headers_a}; B columns: {headers_b}. "
            "These datasets are not joinable on a common key."
        )
    # Stable preferred order
    order = {"iso3": 0, "fips": 1, "year": 2, "m49": 3}
    keyset.sort(key=lambda k: order.get(k, 99))
    return keyset


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / (sx * sy)


def _most_influential_index(xs, ys):
    """Index of the point with the largest |z_x * z_y| (a leverage-on-correlation
    heuristic): dropping it tests whether r hinges on one extreme observation."""
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs) / n) or 1.0
    sy = math.sqrt(sum((y - my) ** 2 for y in ys) / n) or 1.0
    influence = [abs(((x - mx) / sx) * ((y - my) / sy)) for x, y in zip(xs, ys)]
    return max(range(n), key=lambda i: influence[i])


def inner_join(id_a, id_b, on=None, value_a=None, value_b=None, data_dir=None,
               year=None):
    """Inner-join two catalog datasets and compute correlation stats.

    Default (year=None): pooled join on the shared key (which for country-year
    panels INCLUDES 'year', pooling every year into one r).

    year=YYYY (single-year cross-section mode): filter BOTH datasets to that year
    FIRST (years are string-typed in the CSVs, so the match is on str(year)), join
    on the NON-year key(s) only, and compute Pearson over exactly those cross-section
    rows. This is the number that ends up on a one-year scatter's badge — the
    integrity gate recomputes _pearson on these same emitted rows, so it matches by
    construction. Requesting a year on a dataset that has no 'year' column is an error.
    """
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    headers_a, rows_a = _read_tidy(id_a, data_dir)
    headers_b, rows_b = _read_tidy(id_b, data_dir)

    if year is not None:
        year_str = str(year)
        for eid, headers in ((id_a, headers_a), (id_b, headers_b)):
            if "year" not in headers:
                raise ValueError(
                    f"--year requested but dataset {eid!r} has no 'year' column "
                    f"(columns: {headers}); it is not a year panel."
                )
        # Filter BOTH sides to the requested year (string match) before joining.
        rows_a = [r for r in rows_a if r.get("year") == year_str]
        rows_b = [r for r in rows_b if r.get("year") == year_str]

    keys = on if on else _join_keys(headers_a, headers_b)
    if year is not None and on is None:
        # Cross-section: join on the non-year key(s) only (rows are already one year).
        keys = [k for k in keys if k != "year"]
        if not keys:
            raise ValueError(
                "single-year cross-section needs a non-year join key (e.g. iso3); "
                f"the only shared key is 'year' for {id_a!r} x {id_b!r}."
            )
    for k in keys:
        if k not in headers_a or k not in headers_b:
            raise ValueError(f"join key {k!r} missing from one side")

    val_a = value_a or (_value_columns(headers_a) or [None])[0]
    val_b = value_b or (_value_columns(headers_b) or [None])[0]
    if val_a is None or val_b is None:
        raise ValueError("could not determine a value column on one side")

    def key_tuple(row):
        return tuple(row[k] for k in keys)

    # Index B by key, detecting duplicates.  Tidy catalog data should be unique per
    # key; a non-unique CSV yields a confident-but-wrong r (last-write-wins silently
    # collapses duplicates).  Warn loudly — callers can decide whether to proceed.
    b_index = {}
    b_dupes = []
    for r in rows_b:
        try:
            kt = key_tuple(r)
            val = float(r[val_b])
        except (ValueError, TypeError):
            continue
        if kt in b_index:
            b_dupes.append(kt)
        b_index[kt] = val
    if b_dupes:
        dupe_sample = b_dupes[:5]
        raise ValueError(
            f"Dataset {id_b!r} has {len(b_dupes)} duplicate join key(s) "
            f"(e.g. {dupe_sample!r}). A non-unique CSV produces a wrong r — "
            "deduplicate the source data before joining."
        )

    label_col = next((c for c in ("country", "state") if c in headers_a), None)

    joined = []
    for r in rows_a:
        kt = key_tuple(r)
        if kt not in b_index:
            continue
        try:
            a_val = float(r[val_a])
        except (ValueError, TypeError):
            continue
        b_val = b_index[kt]
        row = {k: r[k] for k in keys}
        # In single-year cross-section mode 'year' is not a join key, but the emitted
        # rows still carry it so the shipped cross-section is self-describing.
        if year is not None and "year" not in row:
            row["year"] = str(year)
        row["value_a"] = a_val
        row["value_b"] = b_val
        row["label"] = r.get(label_col, "") if label_col else ""
        joined.append(row)

    xs = [j["value_a"] for j in joined]
    ys = [j["value_b"] for j in joined]
    n = len(joined)

    pearson_r = _pearson(xs, ys)

    # Robustness 1: drop the single most influential point.
    r_drop = None
    dropped = None
    if n >= 4:
        idx = _most_influential_index(xs, ys)
        dropped = joined[idx]
        xs2 = xs[:idx] + xs[idx + 1:]
        ys2 = ys[:idx] + ys[idx + 1:]
        r_drop = _pearson(xs2, ys2)

    # Robustness 2: log-log correlation when both axes are strictly positive.
    log_applicable = all(x > 0 for x in xs) and all(y > 0 for y in ys) and n >= 3
    r_log = None
    if log_applicable:
        r_log = _pearson([math.log10(x) for x in xs], [math.log10(y) for y in ys])

    return {
        "id_a": id_a,
        "id_b": id_b,
        "on": keys,
        "year": str(year) if year is not None else None,
        "value_a": val_a,
        "value_b": val_b,
        "n": n,
        "rows": joined,
        "stats": {
            "pearson_r": pearson_r,
            "n": n,
            "pearson_r_drop_extreme": r_drop,
            "dropped_point": dropped,
            "pearson_r_log": r_log,
            "log_applicable": log_applicable,
        },
    }


def _fmt(x):
    return "None" if x is None else f"{x:+.4f}"


def main():
    args = sys.argv[1:]
    on = value_a = value_b = year = None
    as_json = False
    pos = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--on":
            on = args[i + 1].split(","); i += 2
        elif a == "--value-a":
            value_a = args[i + 1]; i += 2
        elif a == "--value-b":
            value_b = args[i + 1]; i += 2
        elif a == "--year":
            year = args[i + 1]; i += 2
        elif a == "--json":
            as_json = True; i += 1
        else:
            pos.append(a); i += 1

    if len(pos) != 2:
        print("usage: python3 catalog/join.py <id_a> <id_b> "
              "[--on k1,k2] [--value-a col] [--value-b col] [--year YYYY] [--json]",
              file=sys.stderr)
        sys.exit(1)

    try:
        res = inner_join(pos[0], pos[1], on=on, value_a=value_a, value_b=value_b,
                         year=year)
    except (FileNotFoundError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    if as_json:
        # Full result incl. the exact joined rows (the cross-section to ship) and the
        # r computed over them — so rows + r travel together and the badge matches.
        print(json.dumps(res, indent=2))
        return

    s = res["stats"]
    print(f"join: {res['id_a']}.{res['value_a']}  x  {res['id_b']}.{res['value_b']}")
    if res["year"] is not None:
        print(f"  mode:           single-year cross-section (year={res['year']})")
    print(f"  on keys:        {res['on']}")
    print(f"  n (joined):     {res['n']}")
    print(f"  Pearson r:      {_fmt(s['pearson_r'])}")
    print(f"  r (drop extreme): {_fmt(s['pearson_r_drop_extreme'])}", end="")
    if s["dropped_point"]:
        dp = s["dropped_point"]
        print(f"   [dropped {dp.get('label') or dp} "
              f"a={dp['value_a']}, b={dp['value_b']}]")
    else:
        print()
    if s["log_applicable"]:
        print(f"  r (log-log):    {_fmt(s['pearson_r_log'])}")
    else:
        print("  r (log-log):    n/a (a non-positive value on one axis)")

    if s["pearson_r"] is not None:
        if res["year"] is not None:
            print(f"\n  caption-ready: \"cross-section year={res['year']}; "
                  f"n = {res['n']}; r = {s['pearson_r']:+.2f}; "
                  f"{res['value_a']} vs {res['value_b']}\"")
        else:
            print(f"\n  caption-ready: \"Pearson r = {s['pearson_r']:+.2f}, "
                  f"n = {res['n']}, {res['value_a']} vs {res['value_b']}\"")


if __name__ == "__main__":
    main()
