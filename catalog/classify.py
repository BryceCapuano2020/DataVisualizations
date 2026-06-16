#!/usr/bin/env python3
"""classify.py — load the catalog's categorical entity classification.

The catalog is almost entirely tidy numeric [iso3, year, value] series. Two questions
the agent wants to ask, though, need a CATEGORICAL grouping of countries that does NOT
fit that shape:

  * the Simpson's --reversals scanner (catalog/screen.py): is a pooled correlation's sign
    the OPPOSITE of its sign WITHIN every region / income group? (Year alone found none.)
  * faceting (build_bundle.add_small_multiples): repeat an x->y panel per REAL income
    group, not per gdp tercile.

Both want: iso3 -> region, iso3 -> income_group. That lookup is materialized by
catalog/fetch.py into catalog/data/classifications.json (downloaded raw from OWID
continents + World Bank income groups, parsed in code — see manifest.classification_*).
This module is the thin, stdlib-only reader other tools import.

API:
    from catalog.classify import load_classifications, group_of, DIMENSIONS

    cls = load_classifications()              # full payload dict (or raises if absent)
    region = group_of("FRA", "region", cls)   # "Europe" | None
    income = group_of("FRA", "income_group")  # loads lazily if cls omitted

`group_of` returns None for an unknown iso3 or a missing dimension value (never raises on
a lookup miss), so callers can skip ungrouped entities cleanly.

Stdlib only.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = HERE / "data"

# The categorical dimensions the lookup carries. Kept here so screen.py / tests refer to
# one canonical list rather than hardcoding the strings in several places.
DIMENSIONS = ("region", "income_group")

_CACHE = {}  # data_dir (str) -> payload dict, so repeat loads in one process are cheap.


def classifications_path(data_dir=None) -> Path:
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    return data_dir / "classifications.json"


def load_classifications(data_dir=None, required=True):
    """Load catalog/data/classifications.json into a dict.

    required=True (default): raise FileNotFoundError if it is not materialized (run
    catalog/fetch.py classifications first). required=False: return None instead, so a
    caller can degrade gracefully (e.g. screen.py skips region/income grouping). The
    parsed payload is cached per data_dir for the life of the process.
    """
    key = str(Path(data_dir) if data_dir else DEFAULT_DATA_DIR)
    if key in _CACHE:
        return _CACHE[key]
    path = classifications_path(data_dir)
    if not path.exists():
        if required:
            raise FileNotFoundError(
                f"{path} not found — materialize it first: "
                "python3 catalog/fetch.py classifications"
            )
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    _CACHE[key] = payload
    return payload


def iso3_table(data_dir=None, cls=None, required=True):
    """The {iso3: {country, region, income_group}} sub-dict, or {} when absent and
    required=False."""
    if cls is None:
        cls = load_classifications(data_dir=data_dir, required=required)
    if not cls:
        return {}
    table = cls.get("iso3")
    return table if isinstance(table, dict) else {}


def group_of(iso3, dimension, cls=None, data_dir=None):
    """The categorical group of `iso3` along `dimension` ('region'|'income_group'), or
    None if the country/dimension is unknown. Never raises on a lookup miss; only raises
    if the lookup file itself is absent AND cls was not supplied (load_classifications's
    required=True). Pass `cls` (a preloaded payload) in hot loops to avoid re-reading."""
    if dimension not in DIMENSIONS:
        raise ValueError(
            f"unknown classification dimension {dimension!r}; one of {DIMENSIONS}")
    table = iso3_table(data_dir=data_dir, cls=cls, required=cls is None)
    rec = table.get(iso3) if iso3 else None
    if not isinstance(rec, dict):
        return None
    val = rec.get(dimension)
    return val if val else None


def _main():
    import sys
    cls = load_classifications(required=False)
    if cls is None:
        print("classifications.json not materialized — run "
              "`python3 catalog/fetch.py classifications`.", file=sys.stderr)
        sys.exit(1)
    cov = cls.get("coverage", {})
    print(f"classifications.json: {cov.get('distinct_iso3')} countries "
          f"(region={cov.get('with_region')}, income_group={cov.get('with_income_group')})")
    table = iso3_table(cls=cls)
    for iso3 in ("USA", "FRA", "CHN", "IND", "NGA", "BRA"):
        rec = table.get(iso3, {})
        print(f"  {iso3}: region={rec.get('region')!r}  "
              f"income_group={rec.get('income_group')!r}")


if __name__ == "__main__":
    _main()
