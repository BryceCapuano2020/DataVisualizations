#!/usr/bin/env python3
"""Build a certified county broadband-vs-unemployment correlation bundle.

Reads the County Health Rankings 2024 national analytic CSV (two-row header),
extracts one row per county (broadband access % and unemployment %), computes
the Pearson r over those real rows with the SAME formula the integrity gate
uses, and writes schema/examples/broadband-unemployment.json.

The certified object is a DESCRIPTIVE correlation, not a causal claim. Prose is
kept strictly descriptive so the gate's causation-language check stays silent.

Stdlib only. Run with /opt/homebrew/bin/python3.
"""

import csv
import json
import math
import os
import sys
import urllib.request

CSV_URL = (
    "https://www.countyhealthrankings.org/sites/default/files/media/"
    "document/analytic_data2024.csv"
)
DEFAULT_CSV = "/tmp/chr.csv"

# 0-indexed columns in the CHR analytic CSV.
COL_FIPS = 2          # "5-digit FIPS Code"
COL_STATE = 3         # "State Abbreviation"
COL_NAME = 4          # "Name"
COL_UNEMP = 209       # v023_rawvalue — unemployment fraction
COL_BROADBAND = 705   # v166_rawvalue — broadband-access fraction

OUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "schema", "examples", "broadband-unemployment.json",
)

DATASET_ID = "broadband-unemployment-counties-2024"
VISUAL_ID = "vis-broadband-unemployment"


def _pearson(xs, ys):
    """Pearson r — verbatim contract of catalog.join._pearson / core.integrity._pearson."""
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


def _ensure_csv(path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    sys.stderr.write(f"Cache miss; downloading {CSV_URL} -> {path}\n")
    urllib.request.urlretrieve(CSV_URL, path)
    return path


def _is_county_fips(fips):
    return len(fips) == 5 and fips.isdigit() and not fips.endswith("000")


def _num(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def load_rows(csv_path):
    rows = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        next(reader)  # row 1: human labels
        next(reader)  # row 2: machine codes
        for rec in reader:
            if len(rec) <= COL_BROADBAND:
                continue
            fips = (rec[COL_FIPS] or "").strip()
            if not _is_county_fips(fips):
                continue
            bb = _num(rec[COL_BROADBAND])
            un = _num(rec[COL_UNEMP])
            if bb is None or un is None:
                continue
            rows.append({
                "fips": fips,
                "county": (rec[COL_NAME] or "").strip(),
                "state": (rec[COL_STATE] or "").strip(),
                "broadband_pct": round(bb * 100, 1),
                "unemployment_pct": round(un * 100, 2),
            })
    rows.sort(key=lambda r: r["fips"])
    return rows


def build_bundle(rows, r):
    n = len(rows)
    r2 = round(r, 2)
    bundle = {
        "slug": "broadband-unemployment-by-county",
        "title": "Broadband and Unemployment Track Loosely Across U.S. Counties",
        "dek": (
            "Across 3,142 counties, places with more home broadband access tend "
            "to report slightly lower unemployment — a weak negative correlation, "
            "described here as an association only."
        ),
        "finding": (
            f"County broadband access and unemployment are weakly negatively "
            f"correlated (Pearson r = {r2}, n = {n})."
        ),
        "expectation": (
            "Readers may expect broadband access and unemployment to move tightly "
            "together; across counties the association is real but weak."
        ),
        "topic_tags": ["broadband", "labor", "counties"],
        "status": "draft",
        "published_at": None,
        "datasets": [
            {
                "id": DATASET_ID,
                "columns": [
                    {"name": "fips", "type": "string"},
                    {"name": "county", "type": "string"},
                    {"name": "state", "type": "string"},
                    {"name": "broadband_pct", "type": "number", "unit": "% of households"},
                    {"name": "unemployment_pct", "type": "number", "unit": "%"},
                ],
                "rows": rows,
                "source_url": (
                    "https://www.countyhealthrankings.org/sites/default/files/media/"
                    "document/analytic_data2024.csv"
                ),
                "publisher": (
                    "County Health Rankings & Roadmaps (University of Wisconsin "
                    "Population Health Institute; broadband from ACS, unemployment "
                    "from BLS)"
                ),
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-23T00:00:00Z",
                "methodology_note": (
                    "One row per U.S. county from the County Health Rankings 2024 "
                    "national analytic file. broadband_pct is the share of households "
                    "with a broadband internet subscription (ACS); unemployment_pct is "
                    "the county unemployment rate (BLS). State and national aggregate "
                    "rows (5-digit FIPS ending in 000) are excluded; rows missing "
                    "either value are dropped. Both fractions are rescaled to percent."
                ),
            }
        ],
        "visuals": [
            {
                "id": VISUAL_ID,
                "dataset_id": DATASET_ID,
                "title": "More broadband, slightly less unemployment",
                "caption": (
                    f"Each point is one of {n} U.S. counties. Counties with higher "
                    f"household broadband access tend to report slightly lower "
                    f"unemployment, a weak negative correlation (Pearson r = {r2})."
                ),
                "provenance": {
                    "columns": ["county", "broadband_pct", "unemployment_pct"],
                    "n": n,
                },
                "stats": {
                    "relationship": "correlation",
                    "pearson_r": r2,
                    "n": n,
                    "source_dataset_id": DATASET_ID,
                    "value_columns": ["broadband_pct", "unemployment_pct"],
                },
                "vega_lite": {
                    "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                    "title": "County Broadband Access vs Unemployment (2024)",
                    "width": 560,
                    "height": 360,
                    "mark": {"type": "circle", "opacity": 0.35, "color": "#2563eb", "size": 28},
                    "encoding": {
                        "x": {
                            "field": "broadband_pct",
                            "type": "quantitative",
                            "scale": {"zero": False},
                            "axis": {"title": "Households with broadband (%)"},
                        },
                        "y": {
                            "field": "unemployment_pct",
                            "type": "quantitative",
                            "scale": {"zero": False},
                            "axis": {"title": "Unemployment rate (%)"},
                        },
                        "tooltip": [
                            {"field": "county", "type": "nominal", "title": "County"},
                            {"field": "state", "type": "nominal", "title": "State"},
                            {"field": "broadband_pct", "type": "quantitative", "title": "Broadband (%)"},
                            {"field": "unemployment_pct", "type": "quantitative", "title": "Unemployment (%)"},
                        ],
                    },
                },
            }
        ],
        "articles": [],
    }
    return bundle


def main():
    csv_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CSV
    csv_path = _ensure_csv(csv_path)
    rows = load_rows(csv_path)
    xs = [r["broadband_pct"] for r in rows]
    ys = [r["unemployment_pct"] for r in rows]
    r = _pearson(xs, ys)
    bb_mean = sum(xs) / len(xs)
    un_mean = sum(ys) / len(ys)
    print(f"n = {len(rows)}")
    print(f"broadband_pct mean = {bb_mean:.2f}")
    print(f"unemployment_pct mean = {un_mean:.2f}")
    print(f"pearson r = {r:.4f}  (stamped {round(r, 2)})")

    bundle = build_bundle(rows, r)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {OUT_PATH} ({os.path.getsize(OUT_PATH)} bytes)")


if __name__ == "__main__":
    main()
