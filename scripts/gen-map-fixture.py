#!/usr/bin/env python3
"""Generate the choropleth example fixture (schema/examples/map-comparison-story.json).

Emits a US-states story built as an ORDERED NARRATIVE ARC (agent/PROMPT.md directive 7)
on one throughline — "where is heat rising, and who carries the cooling burden?":

  1. ESTABLISH    line   — 90F+ days by census region, 1980->2024 (the trend/stakes)
  2. DECOMPOSE    map    — added 90F+ days by state (where it concentrates)
  3. RELATE       scatter— heat-days vs. home-AC share, inner-joined on FIPS (the link)
  4. CONSEQUENCE  map    — residential energy use per capita by state (the so-what)

Four datasets feed the four beats, plus a derived inner-join for beat 3. The narrative
is carried structurally (selection + order + factual captions), never by prose.

Figures are *illustrative* (clearly labelled) — the point is to exercise rendering and
to model the arc, not to publish real journalism. Values are deterministic (hash-seeded)
so the file regenerates identically, and real associations are built in so the captions
are honest about THIS data.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from core.bundle_builder import _collect_encoding_fields  # noqa: E402

# Per-visual takeaway titles (3-7 words, distinct from caption) for the arc beats.
VISUAL_TITLES = {
    "vis-heat-trend": "Hot days climb across every region",
    "vis-heat-map": "The South and Southwest heat fastest",
    "vis-heat-ac-scatter": "Hotter states cool with more AC",
    "vis-energy-map": "Energy use per person varies widely",
}

# (FIPS, name, census region). Zero-padded FIPS matches the us-atlas states-10m `id`.
STATES = [
    (1, "Alabama", "South"), (2, "Alaska", "West"), (4, "Arizona", "West"),
    (5, "Arkansas", "South"), (6, "California", "West"), (8, "Colorado", "West"),
    (9, "Connecticut", "Northeast"), (10, "Delaware", "South"),
    (11, "District of Columbia", "South"), (12, "Florida", "South"),
    (13, "Georgia", "South"), (15, "Hawaii", "West"), (16, "Idaho", "West"),
    (17, "Illinois", "Midwest"), (18, "Indiana", "Midwest"), (19, "Iowa", "Midwest"),
    (20, "Kansas", "Midwest"), (21, "Kentucky", "South"), (22, "Louisiana", "South"),
    (23, "Maine", "Northeast"), (24, "Maryland", "South"),
    (25, "Massachusetts", "Northeast"), (26, "Michigan", "Midwest"),
    (27, "Minnesota", "Midwest"), (28, "Mississippi", "South"),
    (29, "Missouri", "Midwest"), (30, "Montana", "West"), (31, "Nebraska", "Midwest"),
    (32, "Nevada", "West"), (33, "New Hampshire", "Northeast"),
    (34, "New Jersey", "Northeast"), (35, "New Mexico", "West"),
    (36, "New York", "Northeast"), (37, "North Carolina", "South"),
    (38, "North Dakota", "Midwest"), (39, "Ohio", "Midwest"),
    (40, "Oklahoma", "South"), (41, "Oregon", "West"),
    (42, "Pennsylvania", "Northeast"), (44, "Rhode Island", "Northeast"),
    (45, "South Carolina", "South"), (46, "South Dakota", "Midwest"),
    (47, "Tennessee", "South"), (48, "Texas", "South"), (49, "Utah", "West"),
    (50, "Vermont", "Northeast"), (51, "Virginia", "South"),
    (53, "Washington", "West"), (54, "West Virginia", "South"),
    (55, "Wisconsin", "Midwest"), (56, "Wyoming", "Midwest"),
]

# Regional baselines for the rise in 90F+ days (2024 vs 1979-2000 baseline).
HEAT_BASE = {"South": 26.0, "West": 16.0, "Midwest": 13.0, "Northeast": 8.0}
COLD_OUTLIERS = {"Alaska": 2.0, "Hawaii": 9.0}  # marine/high-latitude tempering

# Beat 1 — absolute count of 90F+ days by region, 1980 -> 2024 (illustrative trend).
TREND_YEARS = [1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2024]
TREND_1980 = {"South": 41.0, "West": 22.0, "Midwest": 17.0, "Northeast": 7.0}
TREND_2024 = {"South": 67.0, "West": 38.0, "Midwest": 30.0, "Northeast": 15.0}

# Beat 4 — residential energy per capita leans on cooling (heat) AND heating (cold north).
HEAT_ADJ = {"Northeast": 13.0, "Midwest": 15.0, "West": 3.0, "South": 0.0}


def jitter(name, spread):
    """Deterministic [-spread, +spread] offset seeded by the state name."""
    h = int(hashlib.md5(name.encode()).hexdigest()[:8], 16)
    return (h / 0xFFFFFFFF - 0.5) * 2 * spread


def pearson(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return cov / (sx * sy)


# --- Beat 1: regional warming trend over time -------------------------------------
trend_rows = []
for region in ("South", "West", "Midwest", "Northeast"):
    start, end = TREND_1980[region], TREND_2024[region]
    for year in TREND_YEARS:
        frac = (year - 1980) / (2024 - 1980)
        val = start + (end - start) * frac + jitter(f"{region}{year}", 1.6)
        trend_rows.append({"region": region, "year": year,
                           "hot_days": round(max(0.0, val), 1)})

# National (unweighted region mean) change across the trend window, for the caption.
def _region_mean(year):
    vals = [row["hot_days"] for row in trend_rows if row["year"] == year]
    return sum(vals) / len(vals)
trend_delta = _region_mean(2024) - _region_mean(1980)

# --- Beats 2-4: per-state datasets ------------------------------------------------
heat_rows, ac_rows, energy_rows, joined = [], [], [], []
for fips_num, name, region in STATES:
    # us-atlas state ids are ZERO-PADDED STRINGS ("01".."56"). The lookup matches
    # on exact string value, so a numeric or unpadded fips silently misses for
    # single-digit states — store the padded string and match that.
    fips = f"{fips_num:02d}"
    base = COLD_OUTLIERS.get(name, HEAT_BASE[region])
    hot = round(max(1.0, base + jitter(name + "h", 6.0)), 1)
    # AC saturation rises with heat (the relationship we'll measure), plus noise.
    ac = 52 + 1.35 * hot + jitter(name + "ac", 9.0)
    ac = round(min(99.0, max(38.0, ac)), 1)
    # Residential energy per capita: cooling (heat) + heating (cold-north adj) + noise.
    energy = 44 + 0.42 * hot + HEAT_ADJ[region] + jitter(name + "en", 9.0)
    energy = round(min(110.0, max(25.0, energy)), 1)
    heat_rows.append({"state": name, "fips": fips, "hot_days": hot})
    ac_rows.append({"state": name, "fips": fips, "ac_share": ac})
    energy_rows.append({"state": name, "fips": fips, "region": region,
                        "energy_per_capita": energy})
    joined.append({"state": name, "fips": fips, "hot_days": hot,
                   "ac_share": ac, "region": region})

r = pearson([j["hot_days"] for j in joined], [j["ac_share"] for j in joined])
n = len(joined)

en_lo = min(energy_rows, key=lambda e: e["energy_per_capita"])
en_hi = max(energy_rows, key=lambda e: e["energy_per_capita"])

RETRIEVED = "2026-06-15T00:00:00Z"
NOAA_URL = "https://www.ncei.noaa.gov/access/monitoring/climate-at-a-glance/statewide/time-series"
EIA_RECS_URL = "https://www.eia.gov/consumption/residential/"
EIA_SEDS_URL = "https://www.eia.gov/state/seds/"

story = {
    "slug": "us-heat-and-air-conditioning",
    "title": "Where America's Heat Is Rising — and Who Carries the Cooling Burden",
    "dek": ("The decades-long climb in 90°F-plus days, where it concentrates by state, "
            "how tightly it tracks home air conditioning, and the residential energy use "
            "per person that follows."),
    "topic_tags": ["climate", "heat", "united-states", "energy", "housing"],
    "status": "draft",
    "published_at": None,
    "datasets": [
        {
            "id": "heat-trend-by-region",
            "columns": [
                {"name": "region", "type": "string"},
                {"name": "year", "type": "number"},
                {"name": "hot_days", "type": "number", "unit": "days/yr above 90°F"},
            ],
            "rows": trend_rows,
            "source_url": NOAA_URL,
            "publisher": "NOAA NCEI (illustrative figures for demonstration)",
            "license": "Public Domain (US Government)",
            "retrieved_at": RETRIEVED,
            "methodology_note": ("Illustrative annual count of days at or above 90°F, averaged by "
                                 "census region, 1980-2024. Hash-seeded demonstration figures, "
                                 "not for citation."),
        },
        {
            "id": "heat-days-by-state",
            "columns": [
                {"name": "state", "type": "string"},
                {"name": "fips", "type": "string"},
                {"name": "hot_days", "type": "number", "unit": "added days/yr above 90°F"},
            ],
            "rows": heat_rows,
            "source_url": NOAA_URL,
            "publisher": "NOAA NCEI (illustrative figures for demonstration)",
            "license": "Public Domain (US Government)",
            "retrieved_at": RETRIEVED,
            "methodology_note": ("Illustrative change in the annual count of days at or above "
                                 "90°F per state, 2024 vs a 1979-2000 baseline, keyed by zero-padded "
                                 "state FIPS (\"01\"..\"56\") to match the us-atlas geometry id. Hash-seeded "
                                 "demonstration figures, not for citation."),
        },
        {
            "id": "ac-by-state",
            "columns": [
                {"name": "state", "type": "string"},
                {"name": "fips", "type": "string"},
                {"name": "ac_share", "type": "number", "unit": "% of homes"},
            ],
            "rows": ac_rows,
            "source_url": EIA_RECS_URL,
            "publisher": "U.S. Energy Information Administration, RECS (illustrative figures)",
            "license": "Public Domain (US Government)",
            "retrieved_at": RETRIEVED,
            "methodology_note": ("Illustrative share of occupied homes with air conditioning per "
                                 "state, keyed by zero-padded state FIPS. Hash-seeded demonstration "
                                 "figures, not for citation. Raw input to the heat-vs-ac join."),
        },
        {
            "id": "heat-vs-ac",
            "columns": [
                {"name": "state", "type": "string"},
                {"name": "fips", "type": "string"},
                {"name": "hot_days", "type": "number", "unit": "added days/yr above 90°F"},
                {"name": "ac_share", "type": "number", "unit": "% of homes"},
                {"name": "region", "type": "string"},
            ],
            "rows": joined,
            "source_url": NOAA_URL,
            "publisher": "DataViz pipeline (joined from NOAA + EIA RECS)",
            "license": "Public Domain (US Government)",
            "retrieved_at": RETRIEVED,
            "methodology_note": (f"Inner-joined heat-days-by-state (NOAA) and ac-by-state (EIA RECS) "
                                 f"on state FIPS. All {n} of {n} states (plus D.C.) matched. Census "
                                 f"region carried through for color. Illustrative demonstration "
                                 f"figures, not for citation."),
            "derived_from": ["heat-days-by-state", "ac-by-state"],
        },
        {
            "id": "energy-per-capita-by-state",
            "columns": [
                {"name": "state", "type": "string"},
                {"name": "fips", "type": "string"},
                {"name": "region", "type": "string"},
                {"name": "energy_per_capita", "type": "number", "unit": "MMBtu/person/yr"},
            ],
            "rows": energy_rows,
            "source_url": EIA_SEDS_URL,
            "publisher": "U.S. Energy Information Administration, SEDS (illustrative figures)",
            "license": "Public Domain (US Government)",
            "retrieved_at": RETRIEVED,
            "methodology_note": ("Illustrative residential energy consumption per capita per state, "
                                 "keyed by zero-padded state FIPS. Hash-seeded demonstration figures, "
                                 "not for citation."),
        },
    ],
    "visuals": [
        {
            "id": "vis-heat-trend",
            "dataset_id": "heat-trend-by-region",
            "caption": (f"Days per year at or above 90°F, averaged by census region, 1980-2024. "
                        f"The unweighted four-region mean rose {trend_delta:.0f} days over the "
                        f"period, with every region trending upward."),
            "vega_lite": {
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "title": "90°F-plus Days by Region, 1980–2024",
                "height": 340,
                "mark": {"type": "line", "point": True},
                "encoding": {
                    "x": {"field": "year", "type": "quantitative",
                          "axis": {"title": "Year", "format": "d"},
                          "scale": {"nice": False}},
                    "y": {"field": "hot_days", "type": "quantitative",
                          "axis": {"title": "Days/yr above 90°F"}},
                    "color": {"field": "region", "type": "nominal", "legend": {"title": "Region"}},
                    "tooltip": [
                        {"field": "region", "type": "nominal", "title": "Region"},
                        {"field": "year", "type": "quantitative", "title": "Year"},
                        {"field": "hot_days", "type": "quantitative", "title": "Days above 90°F"},
                    ],
                },
            },
        },
        {
            "id": "vis-heat-map",
            "dataset_id": "heat-days-by-state",
            "caption": ("Added days per year at or above 90°F, by state (2024 vs 1979-2000 "
                        "baseline). The largest increases concentrate across the South and Southwest."),
            "vega_lite": {
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "title": "Rise in 90°F-plus Days by State",
                "width": 700,
                "height": 420,
                "projection": {"type": "albersUsa"},
                "data": {
                    "url": "https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json",
                    "format": {"type": "topojson", "feature": "states"},
                },
                "transform": [
                    {"lookup": "id",
                     "from": {"data": {"name": "source"}, "key": "fips",
                              "fields": ["hot_days", "state"]}}
                ],
                "mark": {"type": "geoshape"},
                "encoding": {
                    "color": {"field": "hot_days", "type": "quantitative",
                              "legend": {"title": "Added 90°F+ days/yr"}},
                    "tooltip": [
                        {"field": "state", "type": "nominal", "title": "State"},
                        {"field": "hot_days", "type": "quantitative", "title": "Added 90°F+ days"},
                    ],
                },
            },
        },
        {
            "id": "vis-heat-ac-scatter",
            "dataset_id": "heat-vs-ac",
            "caption": (f"Added 90°F-plus days vs. share of homes with air conditioning across "
                        f"{n} states and D.C. (color = census region). The two track closely "
                        f"(Pearson r = {r:.2f}, n = {n})."),
            "vega_lite": {
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "title": "Rising Heat vs. Air-Conditioning Prevalence",
                "height": 380,
                "mark": {"type": "point"},
                "encoding": {
                    "x": {"field": "hot_days", "type": "quantitative",
                          "axis": {"title": "Added days/yr above 90°F"}},
                    "y": {"field": "ac_share", "type": "quantitative",
                          "axis": {"title": "Homes with air conditioning (%)"}},
                    "color": {"field": "region", "type": "nominal", "legend": {"title": "Region"}},
                    "tooltip": [
                        {"field": "state", "type": "nominal", "title": "State"},
                        {"field": "hot_days", "type": "quantitative", "title": "Added 90°F+ days"},
                        {"field": "ac_share", "type": "quantitative", "title": "Homes with AC (%)"},
                        {"field": "region", "type": "nominal", "title": "Region"},
                    ],
                },
            },
        },
        {
            "id": "vis-energy-map",
            "dataset_id": "energy-per-capita-by-state",
            "caption": (f"Residential energy use per capita, by state. It ranges from "
                        f"{en_lo['energy_per_capita']:.0f} MMBtu/person ({en_lo['state']}) to "
                        f"{en_hi['energy_per_capita']:.0f} MMBtu/person ({en_hi['state']})."),
            "vega_lite": {
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "title": "Residential Energy Use per Capita by State",
                "width": 700,
                "height": 420,
                "projection": {"type": "albersUsa"},
                "data": {
                    "url": "https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json",
                    "format": {"type": "topojson", "feature": "states"},
                },
                "transform": [
                    {"lookup": "id",
                     "from": {"data": {"name": "source"}, "key": "fips",
                              "fields": ["energy_per_capita", "state"]}}
                ],
                "mark": {"type": "geoshape"},
                "encoding": {
                    "color": {"field": "energy_per_capita", "type": "quantitative",
                              "scale": {"scheme": "purples"},
                              "legend": {"title": "MMBtu/person/yr"}},
                    "tooltip": [
                        {"field": "state", "type": "nominal", "title": "State"},
                        {"field": "energy_per_capita", "type": "quantitative",
                         "title": "Energy/person (MMBtu)"},
                    ],
                },
            },
        },
    ],
    "articles": [
        {
            "title": "Climate at a Glance: Statewide Time Series",
            "url": NOAA_URL,
            "publisher": "NOAA National Centers for Environmental Information",
            "published_at": "2025-01-15T00:00:00Z",
        },
        {
            "title": "Residential Energy Consumption Survey (RECS): Air Conditioning",
            "url": EIA_RECS_URL,
            "publisher": "U.S. Energy Information Administration",
            "published_at": "2024-09-01T00:00:00Z",
        },
        {
            "title": "State Energy Data System (SEDS): Consumption",
            "url": EIA_SEDS_URL,
            "publisher": "U.S. Energy Information Administration",
            "published_at": "2024-06-30T00:00:00Z",
        },
    ],
}

# Stamp title + provenance on every visual the SAME way core/bundle_builder does:
# provenance.columns = encoded fields (transform refs skipped) ∩ the dataset's real
# columns, in dataset column order; n = rows shipped in that visual's dataset. The
# title field sits right after caption to mirror the builder's emitted key order.
_ds_by_id = {d["id"]: d for d in story["datasets"]}
for _vis in story["visuals"]:
    _ds = _ds_by_id[_vis["dataset_id"]]
    _cols = [c["name"] for c in _ds["columns"]]
    _col_set = set(_cols)
    _encoded = _collect_encoding_fields(_vis["vega_lite"])
    _prov_columns = [c for c in _cols if c in _col_set and c in _encoded]
    _stamped = {}
    for _k, _v in _vis.items():
        _stamped[_k] = _v
        if _k == "caption":
            _stamped["title"] = VISUAL_TITLES[_vis["id"]]
            _stamped["provenance"] = {"columns": _prov_columns, "n": len(_ds["rows"])}
    _vis.clear()
    _vis.update(_stamped)

out = Path(__file__).parent.parent / "schema" / "examples" / "map-comparison-story.json"
out.write_text(json.dumps(story, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"Wrote {out}")
print(f"Arc beats: line(trend) -> map(heat) -> scatter(heat~ac) -> map(energy/capita)")
print(f"Pearson r(hot_days, ac_share) = {r:.4f}  n = {n}")
print(f"Regional-mean 90F+ days 1980->2024: +{trend_delta:.1f} days")
print(f"energy/capita range: {en_lo['energy_per_capita']} ({en_lo['state']}) .. "
      f"{en_hi['energy_per_capita']} ({en_hi['state']})")
