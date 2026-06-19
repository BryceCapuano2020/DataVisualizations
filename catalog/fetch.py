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

Hardening guarantees:
  - Writes are ATOMIC: a temp file in the same dir is written then os.replace()d so
    a crash mid-write never leaves a truncated output file.
  - Freshness skip: if the output CSV + meta already exist and retrieved_at is within
    MAX_AGE_HOURS (default 24), the fetch is skipped unless --force is passed.
  - Coverage threshold: for multi-request entries (us-state, ~51 requests), the entry
    fails if fewer than COVERAGE_THRESHOLD_PCT % of states succeed.
  - Non-zero exit: main() exits with code 1 if any requested entry failed or fell
    below the coverage threshold.
  - Value-header matching: the manifest must carry a `value_header` field; fetch.py
    matches against it exactly (substring for obesity, exact otherwise) and fails
    loudly if the expected header is absent, rather than guessing positionally.
  - HTTP size cap: http_get refuses responses over MAX_RESPONSE_MB megabytes.

Usage:
    python3 catalog/fetch.py                    # fetch every manifest entry
    python3 catalog/fetch.py <id> ...           # fetch only the named entries
    python3 catalog/fetch.py --force            # re-fetch even if fresh
    python3 catalog/fetch.py --force <id> ...  # force-fetch named entries

Stdlib only (runs in the scheduled agent environment; no pip installs).
"""

import csv
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
MANIFEST = HERE / "manifest.json"

USER_AGENT = "DataViz-catalog-fetch/1.0 (+https://ourworldindata.org)"

# ---------------------------------------------------------------------------
# Tuneable constants
# ---------------------------------------------------------------------------

# Skip re-fetching if the existing meta's retrieved_at is within this many hours.
MAX_AGE_HOURS: float = 24.0

# For us-state multi-request entries: fail the entry if fewer than this fraction
# of states succeed. 90 % means at most ~5 of 51 states may fail.
COVERAGE_THRESHOLD_PCT: float = 0.90

# Refuse (abort) HTTP responses larger than this many megabytes.
MAX_RESPONSE_MB: float = 50.0
_MAX_RESPONSE_BYTES: int = int(MAX_RESPONSE_MB * 1024 * 1024)

# Per-series retry/back-off for the multi-request FRED loops (us_state ~51 reqs,
# us_county per-roster). A transient 429/5xx or connection/timeout would otherwise
# silently drop that series — and a partial dataset can still slip under the 90%
# coverage gate. We retry TRANSIENT failures only (HTTP 429, HTTP 5xx, and
# urllib URLError connection/timeout errors); permanent 4xx-other (e.g. 404) are
# NOT retried. Attempts is total tries (1 initial + N-1 retries). Back-off is
# exponential from RETRY_BACKOFF_BASE_SEC, doubling each attempt, capped at
# RETRY_BACKOFF_MAX_SEC; a server-sent Retry-After header (when parseable) wins
# over the computed back-off for that wait.
RETRY_MAX_ATTEMPTS: int = 3
RETRY_BACKOFF_BASE_SEC: float = 1.0
RETRY_BACKOFF_MAX_SEC: float = 8.0

# Stooq daily price-CSV endpoint. The ticker is lower-cased and appended; `i=d`
# requests daily granularity. A ticker_date manifest entry may carry an explicit
# source_url (same shape) which overrides this default — fetch_stooq accepts a
# source_url override so a fixture/manifest URL can be substituted verbatim.
STOOQ_BASE_URL: str = "https://stooq.com/q/d/l/?s={TICKER}&i=d"
# Expected Stooq daily-CSV header columns. Volume is OPTIONAL (Stooq sometimes
# emits Date,Open,High,Low,Close with no Volume) — when absent, volume is 0.
STOOQ_DATE_COL: str = "Date"
STOOQ_CLOSE_COL: str = "Close"
STOOQ_VOLUME_COL: str = "Volume"

# FRED single-series CSV endpoint for NATIONAL macro/price series (daily yields,
# monthly CPI, the SP500 index level, etc). Unlike the us_state/us_county FRED paths
# this keeps the FULL observation_date (it does NOT collapse to one value per year)
# and does NOT iterate a {STATE}/{FIPS} template — it fetches one national series id.
# FRED ids are case-sensitive uppercase (DGS10, SP500, CPIAUCSL); the id is substituted
# verbatim and a fred_series manifest entry may carry an explicit source_url override.
FRED_SERIES_URL: str = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={SERIES}"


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

# Width (chars) of a zero-padded US county FIPS join key. County FIPS is the 2-char
# state FIPS + 3-char county code -> 5 digits, matching us-atlas counties-10m geometry
# ids. (State FIPS, by contrast, is 2 chars — see USPS_TO_FIPS.)
COUNTY_FIPS_WIDTH: int = 5

# State FIPS -> roster of that state's counties as [(fips5, county_name), ...].
# Each (fips, name) pair is sourced from the us-atlas@3 counties-10m topojson — the SAME
# geometry catalog/mapcheck.py validates against (us-counties) — by taking every feature
# whose 5-digit id starts with the state FIPS prefix and reading its properties.name. So
# every fips↔name here is real AND guaranteed to match the geometry a county choropleth
# joins on (verified end-to-end with `python3 catalog/mapcheck.py <id> --geo us-counties`).
# Rosters are embedded (stdlib-only, deterministic at fetch time — no per-county geometry
# refetch). Add a state by extracting its counties from the same topojson.
COUNTY_ROSTERS = {
    # California (state FIPS 06) — all 58 counties, Census standard FIPS 06001..06115.
    "06": [
        ("06001", "Alameda"), ("06003", "Alpine"), ("06005", "Amador"),
        ("06007", "Butte"), ("06009", "Calaveras"), ("06011", "Colusa"),
        ("06013", "Contra Costa"), ("06015", "Del Norte"), ("06017", "El Dorado"),
        ("06019", "Fresno"), ("06021", "Glenn"), ("06023", "Humboldt"),
        ("06025", "Imperial"), ("06027", "Inyo"), ("06029", "Kern"),
        ("06031", "Kings"), ("06033", "Lake"), ("06035", "Lassen"),
        ("06037", "Los Angeles"), ("06039", "Madera"), ("06041", "Marin"),
        ("06043", "Mariposa"), ("06045", "Mendocino"), ("06047", "Merced"),
        ("06049", "Modoc"), ("06051", "Mono"), ("06053", "Monterey"),
        ("06055", "Napa"), ("06057", "Nevada"), ("06059", "Orange"),
        ("06061", "Placer"), ("06063", "Plumas"), ("06065", "Riverside"),
        ("06067", "Sacramento"), ("06069", "San Benito"), ("06071", "San Bernardino"),
        ("06073", "San Diego"), ("06075", "San Francisco"), ("06077", "San Joaquin"),
        ("06079", "San Luis Obispo"), ("06081", "San Mateo"), ("06083", "Santa Barbara"),
        ("06085", "Santa Clara"), ("06087", "Santa Cruz"), ("06089", "Shasta"),
        ("06091", "Sierra"), ("06093", "Siskiyou"), ("06095", "Solano"),
        ("06097", "Sonoma"), ("06099", "Stanislaus"), ("06101", "Sutter"),
        ("06103", "Tehama"), ("06105", "Trinity"), ("06107", "Tulare"),
        ("06109", "Tuolumne"), ("06111", "Ventura"), ("06113", "Yolo"),
        ("06115", "Yuba"),
    ],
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
    # Inhabited dependent territories & special entities OWID emits as their own
    # ISO3 rows. Official UN M49 numeric codes (ISO 3166-1 numeric), verified
    # against the UN M49 standard via the ISO-3166 crosswalk and cross-checked
    # against world-atlas geometry ids. Mapping these lets those rows join a world
    # choropleth and keeps integrity's row-provenance key non-blank.
    "ABW":"533","AIA":"660","ASM":"16","BES":"535","BLM":"652","BMU":"60","COK":"184",
    "CUW":"531","CYM":"136","ESH":"732","FLK":"238","FRO":"234","GGY":"831","GIB":"292",
    "GLP":"312","GRL":"304","GUF":"254","GUM":"316","IMN":"833","JEY":"832","MAF":"663",
    "MNP":"580","MSR":"500","MTQ":"474","MYT":"175","NCL":"540","NIU":"570","PRI":"630",
    "PYF":"258","REU":"638","SHN":"654","SPM":"666","SXM":"534","TCA":"796","TKL":"772",
    "VAT":"336","VGB":"92","VIR":"850","WLF":"876",
}


def now_rfc3339() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Source-byte fingerprinting (ingest-time content provenance)
#
# Throughline recomputes every charted statistic FROM the rows bundled with a
# chart, but it trusts that those rows faithfully match what the source served.
# A fingerprint of the RAW fetched bytes closes that seam: a later commit can
# thread it into bundle provenance and a re-verify step can re-fetch + re-hash
# the source to prove the bundled data is what was actually served.
#
# Determinism rules (so the same payload always yields the same digest):
#   - Hash ONLY the raw response bytes — never the URL, timestamp, or any
#     metadata. The timestamp/url/length are RECORDED alongside the digest but
#     are NOT part of the hashed content (they vary run-to-run; the bytes don't).
#   - SHA-256 hex digest; a stable, OS-independent algorithm.
# ---------------------------------------------------------------------------

FINGERPRINT_ALGO: str = "sha256"


def _fingerprint_bytes(raw: bytes, url: str) -> dict:
    """Content fingerprint of one raw fetched payload + minimal re-fetch provenance.

    Hashes ONLY `raw` (the bytes served) with SHA-256 — deterministic across OS,
    process, and dict ordering. Records the retrieval `url`, byte length, the
    algorithm name, and a retrieval timestamp so a later re-verify step can
    re-fetch the same endpoint and re-hash to confirm the bundled rows match the
    source. The timestamp is metadata, NOT hashed.
    """
    return {
        "algorithm": FINGERPRINT_ALGO,
        "digest": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "url": url,
        "retrieved_at": now_rfc3339(),
    }


def _combine_fingerprints(parts: list) -> dict:
    """Combine per-file fingerprints from a multi-request fetch into one stable
    record (e.g. the ~51 per-state / per-county FRED CSVs behind one dataset).

    Combining rule: hash the concatenation of the individual hex digests in
    URL-sorted order, so the combined digest is INDEPENDENT of fetch/iteration
    order and reproducible — any per-file byte change flips it. The combined
    record reports the algorithm, the combined digest, the file count, the
    summed byte length, and carries the sorted per-file `parts` so a re-verify
    step can re-fetch and re-check each endpoint individually.
    """
    ordered = sorted(parts, key=lambda p: p["url"])
    joined = "".join(p["digest"] for p in ordered).encode("ascii")
    return {
        "algorithm": FINGERPRINT_ALGO,
        "digest": hashlib.sha256(joined).hexdigest(),
        "files": len(ordered),
        "bytes": sum(p["bytes"] for p in ordered),
        "retrieved_at": now_rfc3339(),
        "parts": ordered,
    }


def http_get(url: str, timeout: int = 60, user_agent: str = None) -> bytes:
    """Fetch url, returning the raw bytes.

    user_agent overrides the default USER_AGENT header when provided (some hosts,
    e.g. SEC EDGAR, require a descriptive caller UA); default None keeps the
    module's USER_AGENT unchanged.

    Raises ValueError if the response body exceeds MAX_RESPONSE_MB.
    Raises urllib.error.URLError / urllib.error.HTTPError on network errors.
    """
    req = urllib.request.Request(url, headers={"User-Agent": user_agent or USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        chunks = []
        total = 0
        while True:
            chunk = resp.read(65536)  # 64 KiB at a time
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_RESPONSE_BYTES:
                raise ValueError(
                    f"Response from {url} exceeds size cap "
                    f"({MAX_RESPONSE_MB:.0f} MB); aborting fetch."
                )
            chunks.append(chunk)
        return b"".join(chunks)


def _is_transient_http_error(err: Exception) -> bool:
    """True if err is a TRANSIENT HTTP/network failure worth retrying.

    Transient = HTTP 429 (rate limit) or any HTTP 5xx (server-side), and any
    urllib.error.URLError that is NOT itself an HTTPError (connection refused,
    DNS, timeouts). Permanent 4xx-other (404, 403, 400, ...) are NOT transient
    and must not be retried — they won't fix themselves on a retry.
    """
    if isinstance(err, urllib.error.HTTPError):
        code = getattr(err, "code", None)
        return code == 429 or (code is not None and 500 <= code < 600)
    # URLError (but not the HTTPError subclass, handled above) covers connection
    # refused / DNS / timeout — transient. TimeoutError can also surface bare.
    if isinstance(err, urllib.error.URLError):
        return True
    if isinstance(err, TimeoutError):
        return True
    return False


def _retry_after_seconds(err: Exception) -> float | None:
    """Parse a server-sent Retry-After header (delta-seconds form only) off an
    HTTPError, returning a non-negative float of seconds, or None if absent/
    unparseable. The HTTP-date form is intentionally not honored (rare here and
    we already cap the wait) — we fall back to the computed back-off then."""
    if not isinstance(err, urllib.error.HTTPError):
        return None
    hdrs = getattr(err, "headers", None)
    if hdrs is None:
        return None
    raw = hdrs.get("Retry-After")
    if not raw:
        return None
    try:
        secs = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return secs if secs >= 0 else None


def http_get_retry(url: str, timeout: int = 60, user_agent: str = None,
                   max_attempts: int = RETRY_MAX_ATTEMPTS) -> bytes:
    """http_get with bounded retry + exponential back-off on TRANSIENT failures.

    Wraps http_get (kept patchable so existing tests that patch
    catalog.fetch.http_get keep driving this path). Retries ONLY transient
    HTTP/network errors — HTTP 429, HTTP 5xx, and urllib connection/timeout
    URLErrors — up to max_attempts total tries. Back-off doubles from
    RETRY_BACKOFF_BASE_SEC, capped at RETRY_BACKOFF_MAX_SEC; a parseable
    Retry-After header overrides the computed wait. Permanent errors (4xx-other
    like 404, the size-cap ValueError, parse ValueErrors) are re-raised
    immediately with no retry. The final transient failure is re-raised after
    the last attempt so the caller's success-rate/coverage accounting is
    unchanged on a genuinely-down series.
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            # Only forward user_agent when overridden so callers/tests that patch
            # http_get with the (url, timeout=...) signature keep working.
            if user_agent is None:
                return http_get(url, timeout=timeout)
            return http_get(url, timeout=timeout, user_agent=user_agent)
        except Exception as err:
            if attempt >= max_attempts or not _is_transient_http_error(err):
                raise
            backoff = min(
                RETRY_BACKOFF_BASE_SEC * (2 ** (attempt - 1)),
                RETRY_BACKOFF_MAX_SEC,
            )
            retry_after = _retry_after_seconds(err)
            wait = retry_after if retry_after is not None else backoff
            wait = min(wait, RETRY_BACKOFF_MAX_SEC)
            time.sleep(wait)


def _is_fresh(eid: str, max_age_hours: float = MAX_AGE_HOURS) -> bool:
    """Return True if data/<eid>.csv and data/<eid>.meta.json both exist and
    the meta's retrieved_at timestamp is within max_age_hours of now."""
    csv_path = DATA_DIR / f"{eid}.csv"
    meta_path = DATA_DIR / f"{eid}.meta.json"
    if not csv_path.exists() or not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        retrieved_at = meta.get("retrieved_at", "")
        if not retrieved_at:
            return False
        # Parse RFC3339 UTC timestamp
        dt = datetime.strptime(retrieved_at, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
        age_hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
        return age_hours < max_age_hours
    except Exception:
        return False


def _classifications_fresh(path: Path, max_age_hours: float = MAX_AGE_HOURS) -> bool:
    """True if classifications.json exists and its retrieved_at is within max_age_hours."""
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        retrieved_at = payload.get("retrieved_at", "")
        if not retrieved_at:
            return False
        dt = datetime.strptime(retrieved_at, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0 < max_age_hours
    except Exception:
        return False


def slugify_value_col(name: str) -> str:
    return name.strip().lower()


# ---------------------------------------------------------------------------
# Country (OWID grapher CSV) handling
# ---------------------------------------------------------------------------

def _pick_value_header(headers: list, expected: str) -> str:
    """Choose the data column from an OWID grapher CSV by matching against the
    manifest's `value_header`.  The first 3 columns are always Entity, Code, Year.

    Matching logic:
      - If the expected header appears exactly in the remaining columns, use it.
      - For headers that are long / contain extra qualifiers (e.g. obesity), try
        a case-insensitive substring match within the candidates.
      - If neither match succeeds, raise ValueError immediately rather than
        guessing positionally — schema drift must never ship the wrong metric.
    """
    candidates = [h for h in headers[3:] if h and "World region according to OWID" not in h]
    # Exact match first
    if expected in candidates:
        return expected
    # Substring match (handles long OWID column names like "Obesity among adults, BMI >= 30 (%)")
    lower_expected = expected.lower()
    substr_matches = [h for h in candidates if lower_expected in h.lower()]
    if len(substr_matches) == 1:
        return substr_matches[0]
    if len(substr_matches) > 1:
        raise ValueError(
            f"Ambiguous value header: manifest says {expected!r} but multiple candidates "
            f"matched by substring: {substr_matches!r}. Update the manifest's value_header "
            "to an unambiguous exact match."
        )
    raise ValueError(
        f"Expected value header {expected!r} not found in CSV columns. "
        f"Candidates were: {candidates!r}. "
        "The source schema may have drifted — update the manifest's value_header field."
    )


def fetch_country_entry(entry: dict, raw_bytes: bytes) -> tuple[list, list, dict]:
    value_header_expected = entry.get("value_header")
    if not value_header_expected:
        raise ValueError(
            f"Manifest entry {entry['id']!r} is missing the required 'value_header' field. "
            "Add it to manifest.json so fetch.py can match the correct column."
        )

    text = raw_bytes.decode("utf-8-sig")
    reader = csv.reader(text.splitlines())
    rows = list(reader)
    if not rows:
        raise ValueError("empty CSV")
    headers = rows[0]
    # OWID grapher CSVs are Entity, Code, Year, <value(s)>...
    if len(headers) < 4 or headers[1] != "Code" or headers[2] != "Year":
        raise ValueError(f"unexpected OWID header layout: {headers[:4]}")

    value_header = _pick_value_header(headers, value_header_expected)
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
        "source_fingerprint": _fingerprint_bytes(raw_bytes, entry.get("source_url", "")),
    }
    return out_headers, out_rows, coverage


# ---------------------------------------------------------------------------
# US-state (FRED per-state CSV) handling
# ---------------------------------------------------------------------------

def _annual_reduce(observations, reduce_mean: bool):
    """observations: list of (year:str, value:float). Return dict year-> annual value.
    If reduce_mean, average all obs in a year (sub-annual series); else last/only value."""
    by_year = {}
    for year, val in observations:
        by_year.setdefault(year, []).append(val)
    out = {}
    for year, vals in by_year.items():
        out[year] = sum(vals) / len(vals) if reduce_mean else vals[-1]
    return out


def _parse_fred_csv(raw: bytes):
    """Parse a single-series FRED CSV (header `observation_date,<SERIESID>`) into a list
    of (year:str, value:float) observations. Blank values and the missing-marker '.' FRED
    uses are skipped, as are any rows that don't parse as a float. Raises ValueError if
    the CSV has no rows or no parseable observation. Shared by the us_state and us_county
    fetch paths (both hit FRED's single-series CSV endpoint with the same shape)."""
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(text.splitlines()))
    if len(rows) < 2:
        raise ValueError("no data rows")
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
    return obs


def _parse_fred_series_csv(raw: bytes):
    """Parse a single-series FRED CSV (header `observation_date,<SERIESID>`) into a list
    of (date:str, value:float) observations, keeping the FULL observation_date (YYYY-MM-DD)
    rather than collapsing to a year. Blank values and the missing-marker '.' FRED uses are
    skipped, as are any rows that don't parse as a float. Raises ValueError if the CSV has no
    rows or no parseable observation. Date-level sibling of _parse_fred_csv (which the
    annual us_state/us_county paths use); both are kept deliberately."""
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(text.splitlines()))
    if len(rows) < 2:
        raise ValueError("no data rows")
    obs = []
    for r in rows[1:]:
        if len(r) < 2 or r[1] in ("", "."):
            continue
        date, val = r[0], r[1]
        try:
            obs.append((date, float(val)))
        except ValueError:
            continue
    if not obs:
        raise ValueError("no parseable observations")
    return obs


def fetch_us_state_entry(entry: dict) -> tuple[list, list, dict]:
    url_template = entry["source_url"]          # contains {STATE}
    out_value_col = entry["value_columns"][0]
    # How a sub-annual FRED series collapses to one value per state-year is declared in the
    # manifest entry, not hardcoded: annual_reduction="mean" averages all obs in a year (the
    # conventional annualization for a monthly/quarterly rate, level, or index), else the
    # last/only value is kept. An already-annual series can omit the field (last-of-one == it).
    reduce_mean = entry.get("annual_reduction", "last") == "mean"

    out_headers = ["fips", "state", "year", out_value_col]
    out_rows = []
    fingerprints = []
    states_ok = 0
    states_failed = []
    for usps, (fips, name) in sorted(USPS_TO_FIPS.items()):
        url = url_template.replace("{STATE}", usps)
        try:
            raw = http_get_retry(url, timeout=40)
            fingerprints.append(_fingerprint_bytes(raw, url))
            obs = _parse_fred_csv(raw)
            annual = _annual_reduce(obs, reduce_mean)
            for year, value in sorted(annual.items()):
                # round mean to 2dp, leave annual series as-is
                v = round(value, 2) if reduce_mean else value
                out_rows.append([fips, name, year, v])
            states_ok += 1
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            states_failed.append(f"{usps}:{type(e).__name__}")
            continue

    total_states = len(USPS_TO_FIPS)
    success_rate = states_ok / total_states if total_states > 0 else 0.0
    coverage = {
        "rows": len(out_rows),
        "states_ok": states_ok,
        "states_total": total_states,
        "states_failed": states_failed,
        "distinct_fips": len({r[0] for r in out_rows}),
        "success_rate": success_rate,
        "source_fingerprint": _combine_fingerprints(fingerprints),
    }

    if success_rate < COVERAGE_THRESHOLD_PCT:
        raise ValueError(
            f"US-state coverage too low: only {states_ok}/{total_states} states succeeded "
            f"({success_rate:.1%} < threshold {COVERAGE_THRESHOLD_PCT:.0%}). "
            f"Failed: {states_failed}"
        )

    return out_headers, out_rows, coverage


# ---------------------------------------------------------------------------
# US-county (FRED per-county CSV) handling
# ---------------------------------------------------------------------------

def fetch_county_entry(entry: dict) -> tuple[list, list, dict]:
    """County analog of fetch_us_state_entry: iterate ONE state's county roster, fetch a
    FRED single-series CSV per county, and emit tidy long [fips, county, year, <value>]
    with a 5-digit zero-padded county FIPS join key (matches us-atlas counties-10m ids).

    The state is selected by the entry's `state_fips` field (e.g. '06' = California); its
    roster comes from the embedded COUNTY_ROSTERS table (built from the same authoritative
    counties-10m geometry). The source_url is a template containing `{FIPS}` (the 5-digit
    county FIPS). FRED county series here are already ANNUAL (one obs per year), so the
    last/only value per year is kept — same _parse_fred_csv + _annual_reduce(last) path as
    a state series with no annual_reduction. Coverage mirrors the us_state shape and the
    entry fails if fewer than COVERAGE_THRESHOLD_PCT of counties succeed."""
    url_template = entry["source_url"]          # contains {FIPS}
    out_value_col = entry["value_columns"][0]
    state_fips = entry.get("state_fips")
    if not state_fips:
        raise ValueError(
            f"Manifest entry {entry.get('id')!r} (us_county) is missing the required "
            "'state_fips' field selecting which state's county roster to fetch."
        )
    roster = COUNTY_ROSTERS.get(state_fips)
    if not roster:
        raise ValueError(
            f"No county roster for state_fips {state_fips!r} in COUNTY_ROSTERS "
            f"(have: {sorted(COUNTY_ROSTERS)}). Add the state's counties from the "
            "us-atlas counties-10m geometry."
        )
    # FRED county series are already annual (one obs/year); keep the only value per year.
    reduce_mean = entry.get("annual_reduction", "last") == "mean"

    out_headers = ["fips", "county", "year", out_value_col]
    out_rows = []
    fingerprints = []
    counties_ok = 0
    counties_failed = []
    for fips5, county_name in roster:
        fips5 = fips5.zfill(COUNTY_FIPS_WIDTH)
        url = url_template.replace("{FIPS}", fips5)
        try:
            raw = http_get_retry(url, timeout=40)
            fingerprints.append(_fingerprint_bytes(raw, url))
            obs = _parse_fred_csv(raw)
            annual = _annual_reduce(obs, reduce_mean)
            for year, value in sorted(annual.items()):
                v = round(value, 2) if reduce_mean else value
                out_rows.append([fips5, county_name, year, v])
            counties_ok += 1
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            counties_failed.append(f"{fips5}:{type(e).__name__}")
            continue

    total_counties = len(roster)
    success_rate = counties_ok / total_counties if total_counties > 0 else 0.0
    coverage = {
        "rows": len(out_rows),
        "counties_ok": counties_ok,
        "counties_total": total_counties,
        "counties_failed": counties_failed,
        "distinct_fips": len({r[0] for r in out_rows}),
        "success_rate": success_rate,
        "source_fingerprint": _combine_fingerprints(fingerprints),
    }

    if success_rate < COVERAGE_THRESHOLD_PCT:
        raise ValueError(
            f"US-county coverage too low: only {counties_ok}/{total_counties} counties "
            f"succeeded ({success_rate:.1%} < threshold {COVERAGE_THRESHOLD_PCT:.0%}). "
            f"Failed: {counties_failed}"
        )

    return out_headers, out_rows, coverage


# ---------------------------------------------------------------------------
# Ticker-date (Stooq daily price CSV) handling
# ---------------------------------------------------------------------------

def fetch_stooq(ticker: str, *, source_url: str = None,
                timeout: int = 60) -> tuple[list, list, dict]:
    """Fetch a Stooq daily price CSV for one ticker and emit tidy long
    [ticker, date, close, volume] rows.

    Importable + callable standalone with just a ticker (agent-fresh): builds the
    Stooq URL from STOOQ_BASE_URL (lower-cased ticker), unless an explicit
    source_url override is given (manifest entry / fixture). The raw bytes are
    fetched via http_get and parsed in code (stdlib only).

    Stooq's daily CSV header is `Date,Open,High,Low,Close,Volume`; it may also omit
    the Volume column (`Date,Open,High,Low,Close`). When Volume is absent the emitted
    volume is the integer 0 (chosen convention: integer volume, 0 when the column is
    absent). The literal body "No data" / an empty response raises ValueError.

    Rows are sorted ascending by date; a row with a non-numeric/blank close (Stooq
    uses blanks or '-') is dropped. Raises ValueError if 0 usable rows remain.
    Coverage mirrors the fetch_us_state_entry shape.
    """
    ticker = ticker.strip().lower()
    url = source_url or STOOQ_BASE_URL.replace("{TICKER}", ticker)
    raw = http_get(url, timeout=timeout)
    fingerprint = _fingerprint_bytes(raw, url)

    text = raw.decode("utf-8-sig").strip()
    # Stooq signals an unknown/empty ticker with the literal body "No data".
    if not text or text.lower() == "no data":
        raise ValueError(
            f"Stooq returned no data for ticker {ticker!r} (url {url}). "
            "The ticker may be unknown or delisted."
        )

    rows = list(csv.reader(text.splitlines()))
    if len(rows) < 2:
        raise ValueError(f"Stooq CSV for {ticker!r} has no data rows (url {url}).")

    # Match the header case/whitespace-robustly so a casing/spacing drift fails
    # loudly rather than misaligning columns.
    header = [h.strip().lower() for h in rows[0]]
    try:
        date_idx = header.index(STOOQ_DATE_COL.lower())
        close_idx = header.index(STOOQ_CLOSE_COL.lower())
    except ValueError:
        raise ValueError(
            f"Stooq CSV for {ticker!r} is missing the expected "
            f"{STOOQ_DATE_COL!r}/{STOOQ_CLOSE_COL!r} columns. Header was: {rows[0]!r}."
        )
    # Volume is optional; -1 marks "no volume column" -> emit integer 0.
    vol_idx = header.index(STOOQ_VOLUME_COL.lower()) if STOOQ_VOLUME_COL.lower() in header else -1

    out_headers = ["ticker", "date", "close", "volume"]
    out_rows = []
    for r in rows[1:]:
        if len(r) <= close_idx:
            continue
        date = r[date_idx].strip()
        close_raw = r[close_idx].strip()
        if not date or close_raw in ("", "-"):
            continue
        try:
            close = float(close_raw)
        except ValueError:
            continue
        if vol_idx >= 0 and vol_idx < len(r) and r[vol_idx].strip() not in ("", "-"):
            try:
                volume = int(float(r[vol_idx].strip()))
            except ValueError:
                volume = 0
        else:
            volume = 0
        out_rows.append([ticker, date, close, volume])

    out_rows.sort(key=lambda row: row[1])
    if not out_rows:
        raise ValueError(
            f"Stooq CSV for {ticker!r} yielded 0 usable rows after parse "
            f"(all closes blank/non-numeric?). url {url}."
        )

    coverage = {
        "rows": len(out_rows),
        "ticker": ticker,
        "first_date": out_rows[0][1],
        "last_date": out_rows[-1][1],
        "source_url": url,
        "source_fingerprint": fingerprint,
    }
    return out_headers, out_rows, coverage


def fetch_ticker_date_entry(entry: dict) -> tuple[list, list, dict]:
    """Manifest-driven wrapper around fetch_stooq, analogous to fetch_us_state_entry.

    Reads entry['ticker'] (the curated symbol) and an optional entry['source_url']
    (the Stooq daily-CSV URL for that ticker) and returns fetch_stooq's tidy
    [ticker, date, close, volume] output + coverage. The entry carries the curated
    metadata (title, publisher, license, etc.); the data shape comes from fetch_stooq."""
    ticker = entry.get("ticker")
    if not ticker:
        raise ValueError(
            f"Manifest entry {entry.get('id')!r} (ticker_date) is missing the required "
            "'ticker' field naming the Stooq symbol to fetch."
        )
    return fetch_stooq(ticker, source_url=entry.get("source_url"))


# ---------------------------------------------------------------------------
# FRED national single-series (date-level macro/price) handling
# ---------------------------------------------------------------------------

def fetch_fred_series(series_id: str, *, source_url: str = None,
                      timeout: int = 60) -> tuple[list, list, dict]:
    """Fetch a NATIONAL FRED single-series CSV for one series id and emit tidy long
    [series_id, date, value] rows at FULL date granularity (no year collapse).

    Importable + callable standalone with just a series_id (agent-fresh): builds the
    FRED URL from FRED_SERIES_URL, substituting the series_id AS-GIVEN (FRED ids are
    case-sensitive uppercase like DGS10/SP500/CPIAUCSL — they are NOT lower-cased),
    unless an explicit source_url override is given (manifest entry / fixture). The
    raw bytes are fetched via http_get and parsed in code (stdlib only).

    FRED's single-series CSV header is `observation_date,<SERIESID>`; blank values and
    the missing-marker '.' are skipped, as are rows whose value doesn't parse as a float.
    The emitted series_id is upper-cased; the date is the full ISO date (YYYY-MM-DD).
    Rows are sorted ascending by date. Raises ValueError if 0 usable rows remain.
    Coverage mirrors the fetch_stooq shape.
    """
    url = source_url or FRED_SERIES_URL.replace("{SERIES}", series_id)
    raw = http_get(url, timeout=timeout)
    fingerprint = _fingerprint_bytes(raw, url)

    obs = _parse_fred_series_csv(raw)
    series_upper = series_id.strip().upper()

    out_headers = ["series_id", "date", "value"]
    out_rows = [[series_upper, date, value] for date, value in obs]
    out_rows.sort(key=lambda row: row[1])
    if not out_rows:
        raise ValueError(
            f"FRED series {series_upper!r} yielded 0 usable rows after parse "
            f"(all values blank/'.'/non-numeric?). url {url}."
        )

    coverage = {
        "rows": len(out_rows),
        "series_id": series_upper,
        "first_date": out_rows[0][1],
        "last_date": out_rows[-1][1],
        "source_url": url,
        "source_fingerprint": fingerprint,
    }
    return out_headers, out_rows, coverage


def fetch_fred_series_entry(entry: dict) -> tuple[list, list, dict]:
    """Manifest-driven wrapper around fetch_fred_series, analogous to fetch_ticker_date_entry.

    Reads entry['series_id'] (the curated FRED series id) and an optional entry['source_url']
    (the FRED single-series CSV URL for that id) and returns fetch_fred_series's tidy
    [series_id, date, value] output + coverage. The entry carries the curated metadata
    (title, publisher, license, etc.); the data shape comes from fetch_fred_series."""
    series_id = entry.get("series_id")
    if not series_id:
        raise ValueError(
            f"Manifest entry {entry.get('id')!r} (fred_series) is missing the required "
            "'series_id' field naming the FRED series to fetch."
        )
    return fetch_fred_series(series_id, source_url=entry.get("source_url"))


# ---------------------------------------------------------------------------
# Categorical entity classification (region + income group).
#
# These OWID grapher CSVs are Entity,Code,Year,<label> just like the numeric series,
# but the value is a CATEGORICAL string, not a number, and we want one CURRENT label
# per country — not a tidy [iso3, year, value] panel. So they are parsed here into an
# iso3 -> latest-label dict and merged into a single classifications.json lookup, which
# is the documented categorical convention (see manifest.classification_conventions).
# ---------------------------------------------------------------------------

def parse_owid_categorical(raw_bytes: bytes, value_header_expected: str):
    """Parse an OWID grapher CSV (Entity,Code,Year,<categorical label>) into
    {iso3: (label, year, country)} keeping, per country, the row with the LATEST year
    (so a year-varying classification like World Bank income reduces to its current
    label). Matches the expected value header EXACTLY against the post-Year columns (a
    schema drift fails loudly). Unlike the numeric _pick_value_header it does NOT drop a
    'World region according to OWID' column — for the continents source THAT is the value
    column. Returns the dict plus simple coverage counts."""
    text = raw_bytes.decode("utf-8-sig")
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        raise ValueError("empty CSV")
    headers = rows[0]
    if len(headers) < 4 or headers[1] != "Code" or headers[2] != "Year":
        raise ValueError(f"unexpected OWID header layout: {headers[:4]}")
    candidates = [h for h in headers[3:] if h]
    if value_header_expected not in candidates:
        raise ValueError(
            f"Expected categorical value header {value_header_expected!r} not found in "
            f"CSV columns. Candidates were: {candidates!r}. The source schema may have "
            "drifted — update the manifest classification's value_header field."
        )
    value_idx = headers.index(value_header_expected)

    by_iso = {}  # iso3 -> (label, year_int, country)
    for r in rows[1:]:
        if len(r) <= value_idx:
            continue
        entity, code, year, label = r[0], r[1], r[2], r[value_idx]
        if not code or len(code) != 3 or not code.isalpha():
            continue  # drop OWID aggregate regions / blank-code meta rows
        if label == "" or year == "":
            continue
        try:
            y = int(year)
        except ValueError:
            continue
        iso3 = code.upper()
        prev = by_iso.get(iso3)
        if prev is None or y > prev[1]:
            by_iso[iso3] = (label, y, entity)
    return by_iso


def fetch_classifications(classifications: list) -> dict:
    """Download each classification-source OWID CSV (RAW bytes, parsed in code) and merge
    them into one iso3 -> {country, region, income_group} lookup. `dimension` on each
    source ('region'|'income_group') selects which field it fills. Returns the full
    classifications.json payload dict."""
    iso3_map = {}      # iso3 -> {"country":..., "region":..., "income_group":...}
    sources_meta = {}
    for src in classifications:
        dim = src["dimension"]                       # 'region' | 'income_group'
        url = src["source_url"]
        raw = http_get(url)
        fingerprint = _fingerprint_bytes(raw, url)
        raw_path = DATA_DIR / f"classification-{src['id']}.raw"
        _atomic_write_bytes(raw_path, raw)
        by_iso = parse_owid_categorical(raw, src["value_header"])
        for iso3, (label, _y, country) in by_iso.items():
            rec = iso3_map.setdefault(iso3, {"country": country, "region": None,
                                             "income_group": None})
            # Prefer a real entity name if one slot lacked it.
            if not rec.get("country"):
                rec["country"] = country
            rec[dim] = label
        sources_meta[src["id"]] = {
            "dimension": dim, "source_url": url,
            "publisher": src.get("publisher"), "license": src.get("license"),
            "distinct_iso3": len(by_iso),
            "source_fingerprint": fingerprint,
        }
    payload = {
        "version": 1,
        "retrieved_at": now_rfc3339(),
        "sources": sources_meta,
        "iso3": dict(sorted(iso3_map.items())),
        "coverage": {
            "distinct_iso3": len(iso3_map),
            "with_region": sum(1 for v in iso3_map.values() if v["region"]),
            "with_income_group": sum(1 for v in iso3_map.values()
                                     if v["income_group"]),
        },
    }
    return payload


def process_classifications(manifest: dict) -> dict:
    """Materialize catalog/data/classifications.json from the manifest's `classifications`
    block. Returns a small result summary; raises on a network/parse failure (the driver
    catches it and reports a failed entry, like any other)."""
    classifications = manifest.get("classifications") or []
    if not classifications:
        raise ValueError("manifest has no 'classifications' block")
    payload = fetch_classifications(classifications)
    out_path = DATA_DIR / "classifications.json"
    _atomic_write_text(out_path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return {"id": "classifications", "coverage": payload["coverage"],
            "path": str(out_path)}


# ---------------------------------------------------------------------------
# Atomic write helpers
# ---------------------------------------------------------------------------

def _atomic_write_text(path: Path, text: str) -> None:
    """Write text to path atomically via a sibling temp file + os.replace()."""
    dir_ = path.parent
    fd, tmp = tempfile.mkstemp(dir=dir_, prefix=".tmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to path atomically via a sibling temp file + os.replace()."""
    dir_ = path.parent
    fd, tmp = tempfile.mkstemp(dir=dir_, prefix=".tmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def write_outputs(entry: dict, headers: list, rows: list, coverage: dict):
    eid = entry["id"]
    csv_path = DATA_DIR / f"{eid}.csv"
    meta_path = DATA_DIR / f"{eid}.meta.json"

    # Build CSV in memory then write atomically.
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    w.writerows(rows)
    _atomic_write_text(csv_path, buf.getvalue())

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
        # Content fingerprint of the raw fetched bytes (ingest-time provenance for
        # later re-verify). Surfaced top-level for downstream consumers; the same
        # record also rides inside key_coverage from the fetch path.
        "source_fingerprint": coverage.get("source_fingerprint"),
    }
    _atomic_write_text(meta_path, json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return csv_path, meta


def process_entry(entry: dict) -> dict:
    eid = entry["id"]
    grain = entry.get("entity_grain")
    if grain == "us_state":
        headers, rows, coverage = fetch_us_state_entry(entry)
        # save a marker raw file noting the templated multi-fetch (atomic)
        raw_path = DATA_DIR / f"{eid}.raw"
        _atomic_write_text(
            raw_path,
            f"# multi-series FRED fetch; template={entry['source_url']}\n"
            f"# states_ok={coverage['states_ok']}/{coverage['states_total']}\n",
        )
    elif grain == "us_county":
        headers, rows, coverage = fetch_county_entry(entry)
        # save a marker raw file noting the templated multi-fetch (atomic)
        raw_path = DATA_DIR / f"{eid}.raw"
        _atomic_write_text(
            raw_path,
            f"# multi-series FRED fetch; template={entry['source_url']}\n"
            f"# counties_ok={coverage['counties_ok']}/{coverage['counties_total']}\n",
        )
    elif grain == "ticker_date":
        headers, rows, coverage = fetch_ticker_date_entry(entry)
        # save a marker raw file noting the single-ticker Stooq fetch (atomic)
        raw_path = DATA_DIR / f"{eid}.raw"
        _atomic_write_text(
            raw_path,
            f"# Stooq daily price CSV; ticker={coverage['ticker']}; url={coverage['source_url']}\n"
            f"# rows={coverage['rows']} ({coverage['first_date']}..{coverage['last_date']})\n",
        )
    elif grain == "fred_series":
        headers, rows, coverage = fetch_fred_series_entry(entry)
        # save a marker raw file noting the single-series FRED fetch (atomic)
        raw_path = DATA_DIR / f"{eid}.raw"
        _atomic_write_text(
            raw_path,
            f"# FRED single-series CSV; series_id={coverage['series_id']}; url={coverage['source_url']}\n"
            f"# rows={coverage['rows']} ({coverage['first_date']}..{coverage['last_date']})\n",
        )
    else:
        raw = http_get(entry["source_url"])
        raw_path = DATA_DIR / f"{eid}.raw"
        _atomic_write_bytes(raw_path, raw)
        headers, rows, coverage = fetch_country_entry(entry, raw)

    if not rows:
        raise ValueError("0 tidy rows after parse")
    csv_path, meta = write_outputs(entry, headers, rows, coverage)
    return {"id": eid, "rows": len(rows), "coverage": coverage, "csv": str(csv_path)}


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    # Parse --force flag and positional ids from argv.
    args = sys.argv[1:]
    force = "--force" in args
    wanted_ids = [a for a in args if a != "--force"]
    wanted = set(wanted_ids)

    entries = manifest["datasets"]
    if wanted:
        entries = [e for e in entries if e["id"] in wanted]
        # 'classifications' is a valid pseudo-id (the categorical lookup), not a tidy
        # dataset entry — so it can be requested without any dataset entry matching.
        if not entries and "classifications" not in wanted:
            print(f"No manifest entries match: {sorted(wanted)}", file=sys.stderr)
            sys.exit(1)

    ok, failed, skipped = [], [], []
    for entry in entries:
        eid = entry["id"]
        # Freshness skip (unless --force).
        if not force and _is_fresh(eid):
            print(f"[fetch] {eid} ... SKIP (fresh, use --force to re-fetch)")
            skipped.append(eid)
            continue
        try:
            print(f"[fetch] {eid} ... ", end="", flush=True)
            result = process_entry(entry)
            cov = result["coverage"]
            grain = entry.get("entity_grain")
            if grain == "us_state":
                extra = (f"states_ok={cov.get('states_ok')}/{cov.get('states_total')}, "
                         f"fips={cov.get('distinct_fips')}")
            elif grain == "us_county":
                extra = (f"counties_ok={cov.get('counties_ok')}/{cov.get('counties_total')}, "
                         f"fips={cov.get('distinct_fips')}")
            elif grain == "ticker_date":
                extra = (f"ticker={cov.get('ticker')}, "
                         f"{cov.get('first_date')}..{cov.get('last_date')}")
            elif grain == "fred_series":
                extra = (f"series_id={cov.get('series_id')}, "
                         f"{cov.get('first_date')}..{cov.get('last_date')}")
            else:
                extra = f"iso3={cov.get('distinct_iso3')}, m49_mapped={cov.get('m49_mapped')}"
            print(f"OK  rows={result['rows']}  {extra}")
            ok.append(result)
        except Exception as e:
            print(f"FAIL ({type(e).__name__}: {e})", file=sys.stderr)
            failed.append({"id": eid, "error": f"{type(e).__name__}: {e}"})

    # --- Categorical classifications.json (region + income lookup). ---
    # Fetched whenever the whole catalog is requested, or explicitly via the pseudo-id
    # 'classifications'. It is a single JSON lookup (see manifest.classification_*),
    # not a tidy CSV, so it is materialized by its own driver step.
    want_classifications = (not wanted) or ("classifications" in wanted)
    if want_classifications and manifest.get("classifications"):
        cls_csv = DATA_DIR / "classifications.json"
        cls_fresh = (not force and cls_csv.exists() and _classifications_fresh(cls_csv))
        if cls_fresh:
            print("[fetch] classifications ... SKIP (fresh, use --force to re-fetch)")
            skipped.append("classifications")
        else:
            try:
                print("[fetch] classifications ... ", end="", flush=True)
                cres = process_classifications(manifest)
                cov = cres["coverage"]
                print(f"OK  iso3={cov['distinct_iso3']} "
                      f"(region={cov['with_region']}, income={cov['with_income_group']})")
                ok.append(cres)
            except Exception as e:
                print(f"FAIL ({type(e).__name__}: {e})", file=sys.stderr)
                failed.append({"id": "classifications",
                               "error": f"{type(e).__name__}: {e}"})

    print("\n=== fetch summary ===")
    print(f"  ok:      {len(ok)}  -> {[r['id'] for r in ok]}")
    print(f"  skipped: {len(skipped)} -> {skipped}")
    print(f"  failed:  {len(failed)} -> {[f['id'] for f in failed]}")
    for f in failed:
        print(f"    - {f['id']}: {f['error']}", file=sys.stderr)

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
