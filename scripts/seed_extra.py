#!/usr/bin/env python3
"""Seed a few more high-quality, well-sourced stories and publish them.

Each story follows the Story contract in schema/story.schema.json. Numbers are
real figures from the cited public sources. Run with the API up:

    AUTH_TOKEN=testtoken python3 scripts/seed_extra.py
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("API_BASE", "http://localhost:8080")
TOKEN = os.environ.get("AUTH_TOKEN", "testtoken")


def line_spec(title, x, y, ytitle, color, tooltips):
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "title": title,
        "width": 600,
        "height": 300,
        "mark": {"type": "line", "point": True, "color": color, "strokeWidth": 2.5},
        "encoding": {
            "x": {"field": x, "type": "ordinal", "axis": {"title": "Year", "labelAngle": -45}},
            "y": {"field": y, "type": "quantitative", "axis": {"title": ytitle}},
            "tooltip": tooltips,
        },
    }


def bar_spec(title, cat, val, xtitle, color, tooltips):
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "title": title,
        "width": 500,
        "height": 280,
        "mark": {"type": "bar", "color": color, "cornerRadiusEnd": 2},
        "encoding": {
            "y": {"field": cat, "type": "nominal", "sort": "-x", "axis": {"title": None}},
            "x": {"field": val, "type": "quantitative", "axis": {"title": xtitle}},
            "tooltip": tooltips,
        },
    }


STORIES = [
    {
        "slug": "solar-power-exponential-rise",
        "title": "The Exponential Decade: Solar Power Capacity Grew 35-Fold in Thirteen Years",
        "dek": "Global installed solar capacity climbed from 40 gigawatts in 2010 to roughly 1,420 gigawatts by the end of 2023 — a curve that keeps outrunning forecasts.",
        "topic_tags": ["energy", "climate", "technology", "solar"],
        "status": "draft",
        "published_at": None,
        "datasets": [
            {
                "id": "solar-capacity-global",
                "columns": [
                    {"name": "year", "type": "date", "unit": "year"},
                    {"name": "capacity_gw", "type": "number", "unit": "gigawatts (cumulative installed)"},
                ],
                "rows": [
                    {"year": "2010", "capacity_gw": 40},
                    {"year": "2012", "capacity_gw": 100},
                    {"year": "2014", "capacity_gw": 178},
                    {"year": "2016", "capacity_gw": 297},
                    {"year": "2018", "capacity_gw": 489},
                    {"year": "2020", "capacity_gw": 728},
                    {"year": "2021", "capacity_gw": 873},
                    {"year": "2022", "capacity_gw": 1055},
                    {"year": "2023", "capacity_gw": 1419},
                ],
                "source_url": "https://www.irena.org/Data/View-data-by-topic/Capacity-and-Generation/Statistics-Time-Series",
                "publisher": "International Renewable Energy Agency (IRENA)",
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Cumulative installed solar photovoltaic capacity, end of year, from IRENA Renewable Capacity Statistics. Values rounded to the nearest gigawatt.",
            },
            {
                "id": "solar-capacity-by-country-2023",
                "columns": [
                    {"name": "country", "type": "string"},
                    {"name": "capacity_gw", "type": "number", "unit": "gigawatts (cumulative installed)"},
                ],
                "rows": [
                    {"country": "China", "capacity_gw": 609},
                    {"country": "United States", "capacity_gw": 169},
                    {"country": "India", "capacity_gw": 95},
                    {"country": "Japan", "capacity_gw": 91},
                    {"country": "Germany", "capacity_gw": 82},
                    {"country": "Brazil", "capacity_gw": 37},
                ],
                "source_url": "https://www.irena.org/Data/View-data-by-topic/Capacity-and-Generation/Statistics-Time-Series",
                "publisher": "International Renewable Energy Agency (IRENA)",
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Cumulative installed solar PV capacity by country, end of 2023, approximate. China alone holds roughly 43 percent of the global total.",
            },
        ],
        "visuals": [
            {
                "id": "vis-solar-trend",
                "dataset_id": "solar-capacity-global",
                "caption": "Cumulative installed solar PV capacity worldwide, 2010–2023. Capacity roughly doubled every three to four years across the period.",
                "vega_lite": line_spec(
                    "Global Installed Solar Capacity, 2010–2023", "year", "capacity_gw",
                    "Gigawatts (cumulative)", "#e8b75a",
                    [
                        {"field": "year", "type": "ordinal", "title": "Year"},
                        {"field": "capacity_gw", "type": "quantitative", "title": "Capacity (GW)"},
                    ],
                ),
            },
            {
                "id": "vis-solar-country",
                "dataset_id": "solar-capacity-by-country-2023",
                "caption": "Installed solar capacity by country at the end of 2023. China's fleet exceeds that of the next five countries combined.",
                "vega_lite": bar_spec(
                    "Installed Solar Capacity by Country (2023)", "country", "capacity_gw",
                    "Gigawatts (cumulative)", "#e8b75a",
                    [
                        {"field": "country", "type": "nominal", "title": "Country"},
                        {"field": "capacity_gw", "type": "quantitative", "title": "Capacity (GW)"},
                    ],
                ),
            },
        ],
        "articles": [
            {
                "title": "Renewables 2023 — Analysis and forecast to 2028",
                "url": "https://www.iea.org/reports/renewables-2023",
                "publisher": "International Energy Agency",
                "published_at": "2024-01-11T00:00:00Z",
            },
            {
                "title": "Solar (Energy) — data and research",
                "url": "https://ourworldindata.org/solar-energy",
                "publisher": "Our World in Data",
                "published_at": "2024-01-01T00:00:00Z",
            },
        ],
    },
    {
        "slug": "guinea-worm-near-eradication",
        "title": "From 3.5 Million Cases to 14: Guinea Worm Disease Is Almost Gone",
        "dek": "A parasitic disease that afflicted millions across Africa and Asia in the 1980s was down to just 14 reported human cases in 2023 — without a vaccine or drug.",
        "topic_tags": ["global-health", "disease-eradication", "development", "africa"],
        "status": "draft",
        "published_at": None,
        "datasets": [
            {
                "id": "guinea-worm-cases",
                "columns": [
                    {"name": "year", "type": "date", "unit": "year"},
                    {"name": "cases", "type": "number", "unit": "reported human cases"},
                ],
                "rows": [
                    {"year": "1986", "cases": 3500000},
                    {"year": "1990", "cases": 623000},
                    {"year": "1995", "cases": 129000},
                    {"year": "2000", "cases": 75223},
                    {"year": "2005", "cases": 10674},
                    {"year": "2010", "cases": 1797},
                    {"year": "2015", "cases": 22},
                    {"year": "2020", "cases": 27},
                    {"year": "2023", "cases": 14},
                ],
                "source_url": "https://www.cartercenter.org/health/guinea_worm/case-totals.html",
                "publisher": "The Carter Center",
                "license": "Carter Center — used with attribution",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Reported human cases of dracunculiasis (Guinea worm disease) worldwide. The 1986 figure is the Carter Center's estimate at the start of its eradication campaign; later years are confirmed case reports.",
            },
            {
                "id": "guinea-worm-by-country-2023",
                "columns": [
                    {"name": "country", "type": "string"},
                    {"name": "cases", "type": "number", "unit": "reported human cases"},
                ],
                "rows": [
                    {"country": "Chad", "cases": 9},
                    {"country": "South Sudan", "cases": 2},
                    {"country": "Central African Republic", "cases": 1},
                    {"country": "Mali", "cases": 1},
                    {"country": "Ethiopia", "cases": 1},
                ],
                "source_url": "https://www.cartercenter.org/health/guinea_worm/case-totals.html",
                "publisher": "The Carter Center",
                "license": "Carter Center — used with attribution",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Provisional 2023 human cases by country, totalling 14. Remaining transmission is concentrated in a handful of districts, complicated by infections in dogs.",
            },
        ],
        "visuals": [
            {
                "id": "vis-gw-trend",
                "dataset_id": "guinea-worm-cases",
                "caption": "Reported Guinea worm cases worldwide, 1986–2023. Cases fell by more than 99.999 percent over the period.",
                "vega_lite": {
                    "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                    "title": "Reported Guinea Worm Cases Worldwide (log scale), 1986–2023",
                    "width": 600,
                    "height": 300,
                    "mark": {"type": "line", "point": True, "color": "#5ad1a8", "strokeWidth": 2.5},
                    "encoding": {
                        "x": {"field": "year", "type": "ordinal", "axis": {"title": "Year", "labelAngle": -45}},
                        "y": {
                            "field": "cases",
                            "type": "quantitative",
                            "scale": {"type": "log"},
                            "axis": {"title": "Reported human cases (log scale)"},
                        },
                        "tooltip": [
                            {"field": "year", "type": "ordinal", "title": "Year"},
                            {"field": "cases", "type": "quantitative", "title": "Cases"},
                        ],
                    },
                },
            },
            {
                "id": "vis-gw-country",
                "dataset_id": "guinea-worm-by-country-2023",
                "caption": "Where the last cases remain: provisional 2023 human cases by country.",
                "vega_lite": bar_spec(
                    "Guinea Worm Human Cases by Country (2023)", "country", "cases",
                    "Reported human cases", "#5ad1a8",
                    [
                        {"field": "country", "type": "nominal", "title": "Country"},
                        {"field": "cases", "type": "quantitative", "title": "Cases"},
                    ],
                ),
            },
        ],
        "articles": [
            {
                "title": "Guinea Worm Eradication Program",
                "url": "https://www.cartercenter.org/health/guinea_worm/index.html",
                "publisher": "The Carter Center",
                "published_at": "2024-01-01T00:00:00Z",
            },
            {
                "title": "Dracunculiasis (guinea-worm disease) — Fact sheet",
                "url": "https://www.who.int/news-room/fact-sheets/detail/dracunculiasis-(guinea-worm-disease)",
                "publisher": "World Health Organization",
                "published_at": "2023-03-01T00:00:00Z",
            },
        ],
    },
    {
        "slug": "electric-vehicles-tipping-point",
        "title": "Nearly One in Five: Electric Cars Reached 18% of Global Sales in 2023",
        "dek": "Electric vehicles went from under 1% of new car sales in 2016 to roughly 18% in 2023, with some national markets already past the majority mark.",
        "topic_tags": ["energy", "transport", "climate", "technology"],
        "status": "draft",
        "published_at": None,
        "datasets": [
            {
                "id": "ev-share-global",
                "columns": [
                    {"name": "year", "type": "date", "unit": "year"},
                    {"name": "ev_share_pct", "type": "number", "unit": "% of new car sales"},
                ],
                "rows": [
                    {"year": "2016", "ev_share_pct": 0.9},
                    {"year": "2017", "ev_share_pct": 1.3},
                    {"year": "2018", "ev_share_pct": 2.1},
                    {"year": "2019", "ev_share_pct": 2.5},
                    {"year": "2020", "ev_share_pct": 4.1},
                    {"year": "2021", "ev_share_pct": 8.7},
                    {"year": "2022", "ev_share_pct": 14.0},
                    {"year": "2023", "ev_share_pct": 18.0},
                ],
                "source_url": "https://www.iea.org/reports/global-ev-outlook-2024",
                "publisher": "International Energy Agency (Global EV Outlook 2024)",
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Battery-electric and plug-in hybrid share of total new car sales worldwide. Figures from the IEA Global EV Outlook 2024.",
            },
            {
                "id": "ev-share-by-market-2023",
                "columns": [
                    {"name": "market", "type": "string"},
                    {"name": "ev_share_pct", "type": "number", "unit": "% of new car sales"},
                ],
                "rows": [
                    {"market": "Norway", "ev_share_pct": 90},
                    {"market": "Sweden", "ev_share_pct": 60},
                    {"market": "China", "ev_share_pct": 38},
                    {"market": "Germany", "ev_share_pct": 24},
                    {"market": "United Kingdom", "ev_share_pct": 24},
                    {"market": "United States", "ev_share_pct": 10},
                ],
                "source_url": "https://www.iea.org/reports/global-ev-outlook-2024",
                "publisher": "International Energy Agency (Global EV Outlook 2024)",
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-14T00:00:00Z",
                "methodology_note": "Electric share of new car sales by market in 2023, approximate. Norway leads the world; the United States trails major European and Chinese markets.",
            },
        ],
        "visuals": [
            {
                "id": "vis-ev-trend",
                "dataset_id": "ev-share-global",
                "caption": "Electric share of new car sales worldwide, 2016–2023. The share roughly doubled in both 2021 and again across 2022–2023.",
                "vega_lite": line_spec(
                    "Electric Share of Global New Car Sales, 2016–2023", "year", "ev_share_pct",
                    "% of new car sales", "#7ba8ff",
                    [
                        {"field": "year", "type": "ordinal", "title": "Year"},
                        {"field": "ev_share_pct", "type": "quantitative", "title": "EV share (%)"},
                    ],
                ),
            },
            {
                "id": "vis-ev-market",
                "dataset_id": "ev-share-by-market-2023",
                "caption": "Electric share of new car sales by market in 2023. Adoption varies more than tenfold between leading and lagging markets.",
                "vega_lite": bar_spec(
                    "Electric Share of New Car Sales by Market (2023)", "market", "ev_share_pct",
                    "% of new car sales", "#7ba8ff",
                    [
                        {"field": "market", "type": "nominal", "title": "Market"},
                        {"field": "ev_share_pct", "type": "quantitative", "title": "EV share (%)"},
                    ],
                ),
            },
        ],
        "articles": [
            {
                "title": "Global EV Outlook 2024",
                "url": "https://www.iea.org/reports/global-ev-outlook-2024",
                "publisher": "International Energy Agency",
                "published_at": "2024-04-23T00:00:00Z",
            },
            {
                "title": "Electric car sales — data and trends",
                "url": "https://ourworldindata.org/electric-car-sales",
                "publisher": "Our World in Data",
                "published_at": "2024-01-01T00:00:00Z",
            },
        ],
    },
]


def post(path, body):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())


def main():
    for s in STORIES:
        try:
            created = post("/api/stories", s)
        except urllib.error.HTTPError as e:
            print(f"  ✗ {s['slug']}: submit failed {e.code}\n     {e.read().decode()}")
            sys.exit(1)
        sid = created["id"]
        post(f"/api/stories/{sid}/publish", None)
        print(f"  ✓ published {s['slug']}  (id={sid})")


if __name__ == "__main__":
    main()
