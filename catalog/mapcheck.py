#!/usr/bin/env python3
"""mapcheck.py — Choropleth key-coverage checker.

A blank/holey choropleth is a recurring failure: the dataset's region keys must
EXACTLY match the map geometry's feature ids, and the join is string-typed and fussy.

    - WORLD maps (world-atlas@2/countries-110m): geometry ids are UN M49 NUMERIC codes
      as ZERO-PADDED strings (e.g. "840" for USA) — NOT ISO alpha-3 ("USA").
    - US-state maps (us-atlas@3/states-10m): geometry ids are ZERO-PADDED 2-char FIPS.
    - US-county maps (us-atlas@3/counties-10m): geometry ids are 5-digit FIPS.

This tool loads the geometry id set from the SAME source the frontend renders from
(the world-atlas / us-atlas topojson the Vega-Lite specs reference), so a pass here
means the real map will actually fill. The geometry source registry (urls, object
names, key types, labels) is loaded from frontend/src/lib/geometries.json — the SAME
file the renderer consumes — so the two can never drift. It then reports how many of a
dataset's region keys join, lists the DROPPED keys (regions that won't plot), and —
crucially — flags the classic ISO-alpha-3-vs-M49 mismatch that produces a fully blank
world map.

Importable API (other agents / tests reuse this; geometry id set is injectable so tests
stay offline and deterministic):

    from catalog.mapcheck import check_coverage

    result = check_coverage(
        dataset_id,                 # catalog dataset id (data/<id>.csv must exist)
        geo="world",                # "world" | "us-states" | "us-counties"
        key=None,                   # region-key column; default = auto-detect
        year=None,                  # restrict panel data to this year; None = pooled
        data_dir=None,              # override catalog/data
        geometry_ids=None,          # inject id set (skips fetch) — used by tests
    )

    result is a dict:
    {
      "dataset": str, "geo": str, "key": str,
      "year": int | None, "pooled": bool,
      "matched": int, "total": int,            # distinct dataset keys
      "geometry_total": int,
      "match_rate": float,                     # matched / total
      "dropped": [str, ...],                   # dataset keys with no geometry match
      "unmatched_geometry": [str, ...],        # geometry ids no dataset key covers
      "suspicious": bool,                      # match rate suspiciously low
      "alpha3_vs_m49": bool,                   # keys look like ISO3 but geo wants M49
      "diagnosis": str | None,                 # human-readable headline of the problem
    }

CLI:
    python3 catalog/mapcheck.py <dataset_id> --geo world [--key COL] [--year YYYY] [--json]
    python3 catalog/mapcheck.py <dataset_id> --geo us-states
    python3 catalog/mapcheck.py <dataset_id> --geo us-counties

Stdlib only. Geometry is fetched once and cached under catalog/data (gitignored);
if offline and no cache exists, the tool degrades with a clear message.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

# Reuse the catalog's dataset loader and key/label conventions.
HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from catalog.join import _read_tidy, DEFAULT_DATA_DIR  # noqa: E402

# ---------------------------------------------------------------------------
# Geometry sources — the SINGLE SOURCE OF TRUTH is frontend/src/lib/geometries.json,
# the SAME registry the frontend renderer consumes, so checker and renderer can never
# drift. We map its field names to this module's historical shape:
#   registry "feature"  -> "object"    (topojson object name)
#   registry "idKey"    -> "key_type"  ("m49" | "fips")
#   registry "idLabel"  -> "label"     (human-readable id format)
# Geometry ids are: world = UN M49 string, us-states/us-counties = FIPS string.
# ---------------------------------------------------------------------------
_GEOMETRIES_JSON = (
    Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "geometries.json"
)


def _load_geo_registry(path: Path):
    """Build (GEO_SOURCES, GEO_KEY_CANDIDATES) from the frontend geometry registry.

    Fails loudly if the registry is missing or unparseable — we never fall back to
    stale hardcoded data, because one source of truth is the whole point.
    """
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise RuntimeError(
            f"mapcheck: geometry registry not found at {path} — this file is the "
            f"single source of truth shared with the frontend renderer; cannot continue."
        ) from e
    except ValueError as e:
        raise RuntimeError(
            f"mapcheck: geometry registry at {path} is not valid JSON: {e}"
        ) from e
    geometries = registry.get("geometries")
    candidates = registry.get("keyCandidates")
    if not isinstance(geometries, dict) or not isinstance(candidates, list):
        raise RuntimeError(
            f"mapcheck: geometry registry at {path} is missing 'geometries'/'keyCandidates'."
        )
    sources = {
        geo_id: {
            "url": e["url"],
            "object": e["feature"],
            "key_type": e["idKey"],
            "label": e["idLabel"],
        }
        for geo_id, e in geometries.items()
    }
    return sources, list(candidates)


GEO_SOURCES, GEO_KEY_CANDIDATES = _load_geo_registry(_GEOMETRIES_JSON)

# The dataset key column that SHOULD carry each geometry's id type.
KEY_TYPE_TO_COL = {"m49": "m49", "fips": "fips"}

# Cap on a fetched topojson so we never balloon the cache (world-atlas is ~100KB,
# us counties ~700KB; 8MB is a generous ceiling).
MAX_GEOMETRY_BYTES = 8 * 1024 * 1024

# Below this fraction of dataset keys matched, the key type is almost certainly wrong.
SUSPICIOUS_MATCH_RATE = 0.5


def _cache_path(geo: str, data_dir: Path) -> Path:
    return data_dir / f".mapgeo-{geo}.ids.json"


def topojson_feature_ids(topo: dict, object_name: str) -> set:
    """Extract the set of feature ids (as strings) from a parsed topojson object."""
    objects = topo.get("objects") or {}
    obj = objects.get(object_name)
    if obj is None:
        raise ValueError(
            f"topojson has no object '{object_name}' (have: {sorted(objects)})"
        )
    geometries = obj.get("geometries") or []
    ids = set()
    for g in geometries:
        gid = g.get("id")
        if gid is None:
            continue
        ids.add(str(gid))
    return ids


def load_geometry_ids(geo: str, data_dir: Path = None, allow_fetch: bool = True) -> set:
    """Return the geometry feature-id set for `geo`, preferring a local cache.

    Caches the extracted id list (small JSON) under data_dir so repeat runs are
    offline. If no cache exists and fetching is disabled or fails (offline), raises
    a RuntimeError with a clear, actionable message.
    """
    if geo not in GEO_SOURCES:
        raise ValueError(f"unknown geo '{geo}' (have: {sorted(GEO_SOURCES)})")
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    cache = _cache_path(geo, data_dir)

    if cache.exists():
        try:
            return set(json.loads(cache.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            pass  # corrupt cache — fall through to re-fetch

    src = GEO_SOURCES[geo]
    if not allow_fetch:
        raise RuntimeError(
            f"no cached geometry for '{geo}' and fetching disabled "
            f"(expected cache at {cache})"
        )
    try:
        req = urllib.request.Request(src["url"], headers={"User-Agent": "mapcheck/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read(MAX_GEOMETRY_BYTES + 1)
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(
            f"could not fetch geometry for '{geo}' from {src['url']} "
            f"(offline?): {e}. A cached copy at {cache} would let this run offline."
        )
    if len(raw) > MAX_GEOMETRY_BYTES:
        raise RuntimeError(
            f"geometry for '{geo}' exceeds size cap of {MAX_GEOMETRY_BYTES} bytes"
        )
    topo = json.loads(raw.decode("utf-8"))
    ids = topojson_feature_ids(topo, src["object"])
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    except OSError:
        pass  # cache write is best-effort
    return ids


# ---------------------------------------------------------------------------
# Dataset key extraction
# ---------------------------------------------------------------------------
_ISO3_RE = re.compile(r"^[A-Za-z]{3}$")
_NUMERIC_RE = re.compile(r"^\d{1,5}$")


def detect_key_column(headers, geo: str, explicit: str = None) -> str:
    """Pick the dataset column carrying the region key. Honors an explicit --key;
    otherwise prefers the column matching the geometry's native key type, then falls
    back to other geo-key candidates so an ISO3 mismatch can still be diagnosed."""
    if explicit:
        if explicit not in headers:
            raise ValueError(f"key column '{explicit}' not in dataset (have: {headers})")
        return explicit
    preferred = KEY_TYPE_TO_COL.get(GEO_SOURCES[geo]["key_type"])
    if preferred and preferred in headers:
        return preferred
    for cand in GEO_KEY_CANDIDATES:
        if cand in headers:
            return cand
    raise ValueError(
        f"no geo-key column found in dataset (looked for {GEO_KEY_CANDIDATES}); "
        f"pass --key explicitly. headers={headers}"
    )


def _looks_iso3(keys) -> bool:
    """True if the non-empty keys look like ISO alpha-3 (3 letters), not numeric."""
    sample = [k for k in keys if k]
    if not sample:
        return False
    return all(_ISO3_RE.match(k) for k in sample)


def dataset_keys(dataset_id, key_col, year=None, data_dir=None):
    """Return (distinct_keys:set, pooled:bool). Blank keys are dropped. If `year`
    is given and the data has a `year` column, restrict to that year."""
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    headers, rows = _read_tidy(dataset_id, data_dir)
    has_year = "year" in headers
    pooled = True
    if year is not None and has_year:
        year_s = str(year)
        rows = [r for r in rows if str(r.get("year", "")) == year_s]
        pooled = False
    keys = {str(r.get(key_col, "")).strip() for r in rows}
    keys.discard("")
    return keys, (pooled and has_year and year is None)


# ---------------------------------------------------------------------------
# Core coverage check
# ---------------------------------------------------------------------------
def check_coverage(dataset_id, geo="world", key=None, year=None,
                   data_dir=None, geometry_ids=None, allow_fetch=True):
    """Report how well `dataset_id`'s region keys cover `geo`'s map geometry.

    geometry_ids (set/iterable of str) may be injected to avoid any network access
    (used by tests). Otherwise geometry is loaded via load_geometry_ids (cache → fetch).
    """
    if geo not in GEO_SOURCES:
        raise ValueError(f"unknown geo '{geo}' (have: {sorted(GEO_SOURCES)})")
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    headers, _ = _read_tidy(dataset_id, data_dir)
    key_col = detect_key_column(headers, geo, explicit=key)
    keys, pooled = dataset_keys(dataset_id, key_col, year=year, data_dir=data_dir)

    if geometry_ids is None:
        geometry_ids = load_geometry_ids(geo, data_dir=data_dir, allow_fetch=allow_fetch)
    geometry_ids = {str(g) for g in geometry_ids}

    matched_keys = keys & geometry_ids
    dropped = sorted(keys - geometry_ids)
    unmatched_geo = sorted(geometry_ids - keys)
    total = len(keys)
    matched = len(matched_keys)
    rate = (matched / total) if total else 0.0

    wants = GEO_SOURCES[geo]["key_type"]
    alpha3_vs_m49 = bool(
        wants == "m49"
        and key_col != "m49"
        and _looks_iso3(keys)
        and matched == 0
    )
    # Also flag the case where the user pointed --key at an iso3 column directly.
    if wants == "m49" and _looks_iso3(keys) and matched == 0:
        alpha3_vs_m49 = True

    suspicious = total > 0 and rate < SUSPICIOUS_MATCH_RATE

    diagnosis = None
    if alpha3_vs_m49:
        diagnosis = (
            f"keys in column '{key_col}' look like ISO alpha-3 codes (e.g. "
            f"{', '.join(sorted(keys)[:3])}) but a {geo} map joins on "
            f"{GEO_SOURCES[geo]['label']}. This is the classic blank-map cause: "
            f"join on the 'm49' column instead of '{key_col}'."
        )
    elif suspicious:
        diagnosis = (
            f"only {matched}/{total} keys matched ({rate:.0%}) — match rate is "
            f"suspiciously low; the '{key_col}' key type may not match the {geo} "
            f"geometry ({GEO_SOURCES[geo]['label']})."
        )

    return {
        "dataset": dataset_id,
        "geo": geo,
        "key": key_col,
        "year": year,
        "pooled": pooled,
        "matched": matched,
        "total": total,
        "geometry_total": len(geometry_ids),
        "match_rate": rate,
        "dropped": dropped,
        "unmatched_geometry": unmatched_geo,
        "suspicious": suspicious,
        "alpha3_vs_m49": alpha3_vs_m49,
        "diagnosis": diagnosis,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _format_report(r: dict, show_unmatched: bool = True) -> str:
    lines = []
    scope = (
        "pooled (all years)" if r["pooled"]
        else (f"year={r['year']}" if r["year"] is not None else "all rows")
    )
    lines.append(
        f"{r['dataset']} on '{r['geo']}' via key '{r['key']}' [{scope}]"
    )
    lines.append(
        f"  {r['matched']}/{r['total']} matched "
        f"({r['match_rate']:.0%} of dataset keys; "
        f"geometry has {r['geometry_total']} regions)"
    )
    if r["diagnosis"]:
        flag = "ISO3-vs-M49 MISMATCH" if r["alpha3_vs_m49"] else "LOW MATCH RATE"
        lines.append(f"  [!] {flag}: {r['diagnosis']}")
    if r["dropped"]:
        shown = r["dropped"][:30]
        more = "" if len(r["dropped"]) <= 30 else f" (+{len(r['dropped']) - 30} more)"
        lines.append(
            f"  DROPPED keys ({len(r['dropped'])}) — these regions WON'T plot: "
            f"{', '.join(shown)}{more}"
        )
    else:
        lines.append("  DROPPED keys: none — every dataset key has a geometry match.")
    if show_unmatched and r["unmatched_geometry"]:
        ug = r["unmatched_geometry"]
        shown = ug[:30]
        more = "" if len(ug) <= 30 else f" (+{len(ug) - 30} more)"
        lines.append(
            f"  UNMATCHED geometry ids ({len(ug)}) — map regions with no data: "
            f"{', '.join(shown)}{more}"
        )
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="mapcheck",
        description="Check how well a dataset's region keys cover a map geometry.",
    )
    p.add_argument("dataset", help="catalog dataset id (data/<id>.csv must exist)")
    p.add_argument("--geo", default="world", choices=sorted(GEO_SOURCES),
                   help="map geometry to check against (default: world)")
    p.add_argument("--key", default=None,
                   help="region-key column (default: auto-detect m49/fips/iso3)")
    p.add_argument("--year", type=int, default=None,
                   help="restrict panel data to this year (default: pooled)")
    p.add_argument("--no-unmatched", action="store_true",
                   help="hide the unmatched-geometry-ids list")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    args = p.parse_args(argv)

    try:
        result = check_coverage(
            args.dataset, geo=args.geo, key=args.key, year=args.year,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"mapcheck: {e}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(_format_report(result, show_unmatched=not args.no_unmatched))

    # Exit non-zero on a likely-broken map so this is usable as a gate.
    return 1 if (result["alpha3_vs_m49"] or result["suspicious"]) else 0


if __name__ == "__main__":
    sys.exit(main())
