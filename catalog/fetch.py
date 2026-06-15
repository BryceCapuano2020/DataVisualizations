#!/usr/bin/env python3
"""fetch.py — Materialize the catalog manifest into tidy long CSVs with provenance.

For each entry in catalog/manifest.json this script:
  1. Downloads the RAW bytes via urllib to catalog/data/<id>.raw
  2. Parses them (CSV / per-state CSV for FRED) with the stdlib only
  3. Normalizes to TIDY LONG with a canonical STRING-typed join key:
       - country_year entries -> columns [iso3, country, year, <value...>] (+ optional m49)
       - us_state entries     -> columns [fips, state, year, <value...>]
     FIPS is zero-padded to 2 chars; ISO3 is upper-case; an M49 numeric STRING
     column is added for country entries so a world choropleth can join geometry ids.
  4. Writes catalog/data/<id>.csv (tidy) and catalog/data/<id>.meta.json with
       {retrieved_at, row_count, key_coverage, source_url, publisher, license}

Resilient: an entry that fails to fetch/parse is SKIPPED and logged; the run continues.

Usage:
    python3 catalog/fetch.py            # fetch every manifest entry
    python3 catalog/fetch.py <id> ...   # fetch only the named entries

Stdlib only (runs in the scheduled agent environment; no pip installs).
"""

import csv
import json
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
MANIFEST = HERE / "manifest.json"

USER_AGENT = "DataViz-catalog-fetch/1.0 (+https://ourworldindata.org)"


# ---------------------------------------------------------------------------
# Reference tables (embedded so we stay stdlib-only)
# ---------------------------------------------------------------------------

# US state / DC: USPS code -> (zero-padded FIPS string, name)
USPS_TO_FIPS = {
    "AL": ("01", "Alabama"), "AK": ("02", "Alaska"), "AZ": ("04", "Arizona"),
    "AR": ("05", "Arkansas"), "CA": ("06", "California"), "CO": ("08", "Colorado"),
    "CT": ("09", "Connecticut"), "DE": ("10", "Delaware"), "DC": ("11", "District of Columbia"),
    "FL": ("12", "Florida"), "GA": ("13", "Georgia"), "HI": ("15", "Hawaii"),
    "ID": ("16", "Idaho"), "IL": ("17", "Illinois"), "IN": ("18", "Indiana"),
    "IA": ("19", "Iowa"), "KS": ("20", "Kansas"), "KY": ("21", "Kentucky"),
    "LA": ("22", "Louisiana"), "ME": ("23", "Maine"), "MD": ("24", "Maryland"),
    "MA": ("25", "Massachusetts"), "MI": ("26", "Michigan"), "MN": ("27", "Minnesota"),
    "MS": ("28", "Mississippi"), "MO": ("29", "Missouri"), "MT": ("30", "Montana"),
    "NE": ("31", "Nebraska"), "NV": ("32", "Nevada"), "NH": ("33", "New Hampshire"),
    "NJ": ("34", "New Jersey"), "NM": ("35", "New Mexico"), "NY": ("36", "New York"),
    "NC": ("37", "North Carolina"), "ND": ("38", "North Dakota"), "OH": ("39", "Ohio"),
    "OK": ("40", "Oklahoma"), "OR": ("41", "Oregon"), "PA": ("42", "Pennsylvania"),
    "RI": ("44", "Rhode Island"), "SC": ("45", "South Carolina"), "SD": ("46", "South Dakota"),
    "TN": ("47", "Tennessee"), "TX": ("48", "Texas"), "UT": ("49", "Utah"),
    "VT": ("50", "Vermont"), "VA": ("51", "Virginia"), "WA": ("53", "Washington"),
    "WV": ("54", "West Virginia"), "WI": ("55", "Wisconsin"), "WY": ("56", "Wyoming"),
}

# ISO 3166-1 alpha-3 -> UN M49 numeric code (STRING). Used to emit an 'm49' column so
# a WORLD choropleth can join to world-atlas geometry ids (which are M49 strings, NOT
# ISO3). Covers all sovereign states OWID/World Bank emit; entries not present simply
# get an empty m49 (the country still joins fine on iso3/year for non-map use).
ISO3_TO_M49 = {
    "AFG":"4","ALB":"8","DZA":"12","AND":"20","AGO":"24","ATG":"28","ARG":"32","ARM":"51",
    "AUS":"36","AUT":"40","AZE":"31","BHS":"44","BHR":"48","BGD":"50","BRB":"52","BLR":"112",
    "BEL":"56","BLZ":"84","BEN":"204","BTN":"64","BOL":"68","BIH":"70","BWA":"72","BRA":"76",
    "BRN":"96","BGR":"100","BFA":"854","BDI":"108","CPV":"132","KHM":"116","CMR":"120","CAN":"124",
    "CAF":"140","TCD":"148","CHL":"152","CHN":"156","COL":"170","COM":"174","COG":"178","COD":"180",
    "CRI":"188","CIV":"384","HRV":"191","CUB":"192","CYP":"196","CZE":"203","DNK":"208","DJI":"262",
    "DMA":"212","DOM":"214","ECU":"218","EGY":"818","SLV":"222","GNQ":"226","ERI":"232","EST":"233",
    "SWZ":"748","ETH":"231","FJI":"242","FIN":"246","FRA":"250","GAB":"266","GMB":"270","GEO":"268",
    "DEU":"276","GHA":"288","GRC":"300","GRD":"308","GTM":"320","GIN":"324","GNB":"624","GUY":"328",
    "HTI":"332","HND":"340","HUN":"348","ISL":"352","IND":"356","IDN":"360","IRN":"364","IRQ":"368",
    "IRL":"372","ISR":"376","ITA":"380","JAM":"388","JPN":"392","JOR":"400","KAZ":"398","KEN":"404",
    "KIR":"296","PRK":"408","KOR":"410","KWT":"414","KGZ":"417","LAO":"418","LVA":"428","LBN":"422",
    "LSO":"426","LBR":"430","LBY":"434","LIE":"438","LTU":"440","LUX":"442","MDG":"450","MWI":"454",
    "MYS":"458","MDV":"462","MLI":"466","MLT":"470","MHL":"584","MRT":"478","MUS":"480","MEX":"484",
    "FSM":"583","MDA":"498","MCO":"492","MNG":"496","MNE":"499","MAR":"504","MOZ":"508","MMR":"104",
    "NAM":"516","NRU":"520","NPL":"524","NLD":"528","NZL":"554","NIC":"558","NER":"562","NGA":"566",
    "MKD":"807","NOR":"578","OMN":"512","PAK":"586","PLW":"585","PAN":"591","PNG":"598","PRY":"600",
    "PER":"604","PHL":"608","POL":"616","PRT":"620","QAT":"634","ROU":"642","RUS":"643","RWA":"646",
    "KNA":"659","LCA":"662","VCT":"670","WSM":"882","SMR":"674","STP":"678","SAU":"682","SEN":"686",
    "SRB":"688","SYC":"690","SLE":"694","SGP":"702","SVK":"703","SVN":"705","SLB":"90","SOM":"706",
    "ZAF":"710","SSD":"728","ESP":"724","LKA":"144","SDN":"729","SUR":"740","SWE":"752","CHE":"756",
    "SYR":"760","TWN":"158","TJK":"762","TZA":"834","THA":"764","TLS":"626","TGO":"768","TON":"776",
    "TTO":"780","TUN":"788","TUR":"792","TKM":"795","TUV":"798","UGA":"800","UKR":"804","ARE":"784",
    "GBR":"826","USA":"840","URY":"858","UZB":"860","VUT":"548","VEN":"862","VNM":"704","YEM":"887",
    "ZMB":"894","ZWE":"716","PSE":"275","XKX":"412","HKG":"344","MAC":"446",
}


def now_rfc3339() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def slugify_value_col(name: str) -> str:
    return name.strip().lower()


# ---------------------------------------------------------------------------
# Country (OWID grapher CSV) handling
# ---------------------------------------------------------------------------

def _pick_value_header(headers, manifest_notes: str):
    """Choose the data column from an OWID grapher CSV. The first 3 columns are
    always Entity, Code, Year. Remaining columns are values + sometimes an OWID
    region column. We pick the first non-region column after Year."""
    candidates = [h for h in headers[3:] if h and "World region according to OWID" not in h]
    return candidates[0] if candidates else None


def fetch_country_entry(entry: dict, raw_bytes: bytes) -> tuple[list, list, dict]:
    text = raw_bytes.decode("utf-8-sig")
    reader = csv.reader(text.splitlines())
    rows = list(reader)
    if not rows:
        raise ValueError("empty CSV")
    headers = rows[0]
    # OWID grapher CSVs are Entity, Code, Year, <value(s)>...
    if len(headers) < 4 or headers[1] != "Code" or headers[2] != "Year":
        raise ValueError(f"unexpected OWID header layout: {headers[:4]}")

    value_header = _pick_value_header(headers, entry.get("notes", ""))
    if value_header is None:
        raise ValueError("no value column found")
    value_idx = headers.index(value_header)
    out_value_col = entry["value_columns"][0]

    out_headers = ["iso3", "m49", "country", "year", out_value_col]
    out_rows = []
    matched_geo = 0
    total = 0
    for r in rows[1:]:
        if len(r) <= value_idx:
            continue
        entity, code, year, value = r[0], r[1], r[2], r[value_idx]
        # Require a real ISO3 (filters OWID aggregate regions like OWID_AFR and the
        # blank-code '(UN M49)' meta rows).
        if not code or len(code) != 3 or not code.isalpha():
            continue
        if value == "" or year == "":
            continue
        iso3 = code.upper()
        m49 = ISO3_TO_M49.get(iso3, "")
        # world-atlas geometry ids are ZERO-PADDED 3-digit M49 strings ("004","076").
        # Emit the padded form so codes <100 don't silently drop from a world choropleth.
        if m49:
            m49 = m49.zfill(3)
        if m49:
            matched_geo += 1
        total += 1
        out_rows.append([iso3, m49, entity, year, value])

    coverage = {
        "rows": total,
        "distinct_iso3": len({r[0] for r in out_rows}),
        "m49_mapped": matched_geo,
        "m49_unmapped": total - matched_geo,
    }
    return out_headers, out_rows, coverage


# ---------------------------------------------------------------------------
# US-state (FRED per-state CSV) handling
# ---------------------------------------------------------------------------

def _annual_reduce(observations, reduce_mean: bool):
    """observations: list of (year:str, value:float). Return dict year-> annual value.
    If reduce_mean, average all obs in a year (monthly series); else last/only value."""
    by_year = {}
    for year, val in observations:
        by_year.setdefault(year, []).append(val)
    out = {}
    for year, vals in by_year.items():
        out[year] = sum(vals) / len(vals) if reduce_mean else vals[-1]
    return out


def fetch_us_state_entry(entry: dict) -> tuple[list, list, dict]:
    url_template = entry["source_url"]          # contains {STATE}
    out_value_col = entry["value_columns"][0]
    reduce_mean = entry["id"] == "us-state-unemployment"  # monthly -> annual mean

    out_headers = ["fips", "state", "year", out_value_col]
    out_rows = []
    states_ok = 0
    states_failed = []
    for usps, (fips, name) in sorted(USPS_TO_FIPS.items()):
        url = url_template.replace("{STATE}", usps)
        try:
            raw = http_get(url, timeout=40)
            text = raw.decode("utf-8-sig")
            lines = text.splitlines()
            reader = csv.reader(lines)
            rows = list(reader)
            if len(rows) < 2:
                raise ValueError("no data rows")
            # header: observation_date,<SERIESID>
            obs = []
            for r in rows[1:]:
                if len(r) < 2 or r[1] in ("", "."):
                    continue
                date, val = r[0], r[1]
                year = date[:4]
                try:
                    obs.append((year, float(val)))
                except ValueError:
                    continue
            if not obs:
                raise ValueError("no parseable observations")
            annual = _annual_reduce(obs, reduce_mean)
            for year, value in sorted(annual.items()):
                # round mean to 2dp, leave annual series as-is
                v = round(value, 2) if reduce_mean else value
                out_rows.append([fips, name, year, v])
            states_ok += 1
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            states_failed.append(f"{usps}:{type(e).__name__}")
            continue

    coverage = {
        "rows": len(out_rows),
        "states_ok": states_ok,
        "states_total": len(USPS_TO_FIPS),
        "states_failed": states_failed,
        "distinct_fips": len({r[0] for r in out_rows}),
    }
    return out_headers, out_rows, coverage


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def write_outputs(entry: dict, headers: list, rows: list, coverage: dict):
    eid = entry["id"]
    csv_path = DATA_DIR / f"{eid}.csv"
    meta_path = DATA_DIR / f"{eid}.meta.json"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    meta = {
        "id": eid,
        "title": entry.get("title"),
        "domain": entry.get("domain"),
        "entity_grain": entry.get("entity_grain"),
        "join_keys": entry.get("join_keys"),
        "value_columns": entry.get("value_columns"),
        "retrieved_at": now_rfc3339(),
        "row_count": len(rows),
        "key_coverage": coverage,
        "source_url": entry.get("source_url"),
        "publisher": entry.get("publisher"),
        "license": entry.get("license"),
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    return csv_path, meta


def process_entry(entry: dict) -> dict:
    eid = entry["id"]
    grain = entry.get("entity_grain")
    if grain == "us_state":
        headers, rows, coverage = fetch_us_state_entry(entry)
        # save a marker raw file noting the templated multi-fetch
        (DATA_DIR / f"{eid}.raw").write_text(
            f"# multi-series FRED fetch; template={entry['source_url']}\n"
            f"# states_ok={coverage['states_ok']}/{coverage['states_total']}\n",
            encoding="utf-8",
        )
    else:
        raw = http_get(entry["source_url"])
        (DATA_DIR / f"{eid}.raw").write_bytes(raw)
        headers, rows, coverage = fetch_country_entry(entry, raw)

    if not rows:
        raise ValueError("0 tidy rows after parse")
    csv_path, meta = write_outputs(entry, headers, rows, coverage)
    return {"id": eid, "rows": len(rows), "coverage": coverage, "csv": str(csv_path)}


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    wanted = set(sys.argv[1:])
    entries = manifest["datasets"]
    if wanted:
        entries = [e for e in entries if e["id"] in wanted]
        if not entries:
            print(f"No manifest entries match: {sorted(wanted)}", file=sys.stderr)
            sys.exit(1)

    ok, failed = [], []
    for entry in entries:
        eid = entry["id"]
        try:
            print(f"[fetch] {eid} ... ", end="", flush=True)
            result = process_entry(entry)
            cov = result["coverage"]
            extra = (
                f"iso3={cov.get('distinct_iso3')}, m49_mapped={cov.get('m49_mapped')}"
                if entry.get("entity_grain") != "us_state"
                else f"states_ok={cov.get('states_ok')}/{cov.get('states_total')}, fips={cov.get('distinct_fips')}"
            )
            print(f"OK  rows={result['rows']}  {extra}")
            ok.append(result)
        except Exception as e:  # resilient: skip + log, keep going
            print(f"SKIP ({type(e).__name__}: {e})")
            failed.append({"id": eid, "error": f"{type(e).__name__}: {e}"})

    print("\n=== fetch summary ===")
    print(f"  ok:     {len(ok)}  -> {[r['id'] for r in ok]}")
    print(f"  failed: {len(failed)} -> {[f['id'] for f in failed]}")
    for f in failed:
        print(f"    - {f['id']}: {f['error']}")


if __name__ == "__main__":
    main()
