#!/usr/bin/env python3
"""providers_market.py — Agent-fresh single-name fundamentals from SEC EDGAR.

This is a sibling to catalog/fetch.py kept deliberately lean: it provides ONE
agent-fresh fetch helper, fetch_edgar_companyfacts, for pulling a single
company's reported fundamentals (revenue, net income, assets, ...) from the SEC
EDGAR company-facts XBRL API and flattening them into tidy long rows.

It is NOT wired into the catalog manifest: company-facts are fetched live by the
agent for a single ticker/CIK on demand, not materialized as a curated grain.

The HTTP fetch is delegated to catalog.fetch.http_get (size cap + raw bytes),
passing a DESCRIPTIVE User-Agent (EDGAR_USER_AGENT) because SEC returns 403 to
the generic urllib / catalog default UA. Parsing is stdlib-only and deterministic.
"""

import json
import re

from catalog import fetch

# ---------------------------------------------------------------------------
# SEC EDGAR company-facts constants
# ---------------------------------------------------------------------------

# Company-facts endpoint. {CIK10} is the 10-digit ZERO-PADDED CIK (e.g. Apple
# CIK 320193 -> CIK0000320193). SEC serves one JSON blob of every reported XBRL
# fact for the filer.
EDGAR_COMPANYFACTS_URL: str = "https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK10}.json"

# SEC policy REQUIRES a descriptive User-Agent naming the app + a contact email;
# the generic urllib / catalog UA is blocked with HTTP 403.
EDGAR_USER_AGENT: str = "DataVisualizations research agent (bryce.capuano@gmail.com)"

# Width (chars) of a zero-padded EDGAR CIK in the company-facts URL.
_CIK_WIDTH: int = 10

# Default set of broadly-reported us-gaap concepts. Most operating filers report
# these on their income statement / balance sheet, so they make a sensible
# default fundamentals pull. Concepts a given filer doesn't report degrade
# gracefully into coverage["concepts_missing"] (not an error).
EDGAR_DEFAULT_CONCEPTS: tuple = (
    "Revenues",
    "NetIncomeLoss",
    "Assets",
    "Liabilities",
    "StockholdersEquity",
    "CashAndCashEquivalentsAtCarryingValue",
)

# Order in which to pick a concept's reporting unit when several are present;
# first present wins. Monetary USD is preferred over per-share / share counts.
_DEFAULT_UNITS_PRIORITY: tuple = ("USD", "USD/shares", "shares")

# Tidy long output header, one row per reported observation.
EDGAR_ROW_HEADERS: list = [
    "cik", "entity_name", "concept", "unit", "period_end",
    "fiscal_year", "fiscal_period", "form", "value",
]


def _normalize_cik(cik) -> str:
    """Return the 10-digit zero-padded CIK string for an int or str input.

    Strips any non-digit characters (so "CIK0000320193", "320193", 320193 all
    normalize to "0000320193"). Raises ValueError on an empty/invalid CIK or one
    wider than _CIK_WIDTH digits."""
    digits = re.sub(r"\D", "", str(cik))
    if not digits:
        raise ValueError(f"Invalid EDGAR CIK {cik!r}: no digits found.")
    if len(digits) > _CIK_WIDTH:
        raise ValueError(
            f"Invalid EDGAR CIK {cik!r}: {len(digits)} digits exceeds the "
            f"{_CIK_WIDTH}-digit maximum."
        )
    return digits.zfill(_CIK_WIDTH)


def fetch_edgar_companyfacts(cik, concepts=None, *, units_priority=None,
                             timeout: int = 60) -> tuple:
    """Fetch one filer's SEC EDGAR company-facts and emit tidy fundamentals.

    Importable + callable standalone (agent-fresh): pass a CIK as int or str
    (any non-digit chars are stripped, zero-padded to 10 digits). The raw JSON is
    fetched via catalog.fetch.http_get with the descriptive EDGAR_USER_AGENT
    (SEC blocks the generic UA with 403) and parsed in code.

    concepts defaults to EDGAR_DEFAULT_CONCEPTS — the us-gaap concept names to
    pull. For each requested concept present under facts["us-gaap"], the unit key
    is chosen by units_priority (default ("USD", "USD/shares", "shares"), first
    present wins) and one row is emitted PER observation with headers EXACTLY
    EDGAR_ROW_HEADERS. Observations missing "end" or "val" are skipped.

    Dedupe rule: EDGAR repeats restated values for the same period across later
    filings. Observations are de-duplicated on
    (concept, unit, period_end, fiscal_year, form) keeping the LAST occurrence in
    the API's array order — the most recently filed (restated) value. Rows are
    then sorted by (concept, period_end).

    Returns (headers, rows, coverage). coverage is the graceful-degradation
    signal: concepts the filer doesn't report land in concepts_missing, NOT an
    error. Raises ValueError only on an invalid CIK or when ZERO requested
    concepts are found AND zero rows are produced.
    """
    cik10 = _normalize_cik(cik)
    url = EDGAR_COMPANYFACTS_URL.replace("{CIK10}", cik10)
    if concepts is None:
        concepts = EDGAR_DEFAULT_CONCEPTS
    if units_priority is None:
        units_priority = _DEFAULT_UNITS_PRIORITY

    raw = fetch.http_get(url, timeout=timeout, user_agent=EDGAR_USER_AGENT)
    payload = json.loads(raw.decode("utf-8"))

    entity_name = payload.get("entityName") or ""
    us_gaap = (payload.get("facts") or {}).get("us-gaap") or {}

    concepts_found = []
    concepts_missing = []
    # De-dupe keeping the LAST occurrence: index by the dedupe key, later writes
    # in array order overwrite earlier ones (restated value wins).
    deduped = {}
    for concept in concepts:
        fact = us_gaap.get(concept)
        units = (fact or {}).get("units") if fact else None
        if not units:
            concepts_missing.append(concept)
            continue
        unit = next((u for u in units_priority if u in units), None)
        if unit is None:
            concepts_missing.append(concept)
            continue
        concepts_found.append(concept)
        for obs in units[unit]:
            period_end = obs.get("end")
            value = obs.get("val")
            if period_end is None or value is None:
                continue
            fiscal_year = obs.get("fy")
            form = obs.get("form")
            key = (concept, unit, period_end, fiscal_year, form)
            deduped[key] = [
                cik10, entity_name, concept, unit, period_end,
                fiscal_year, obs.get("fp"), form, value,
            ]

    rows = sorted(deduped.values(), key=lambda r: (r[2], r[4]))

    if not concepts_found and not rows:
        raise ValueError(
            f"SEC EDGAR company-facts for CIK {cik10} reported none of the "
            f"requested concepts {list(concepts)} (url {url}). The CIK may be "
            "wrong or the filer reports under different concept names."
        )

    coverage = {
        "cik": cik10,
        "entity_name": entity_name,
        "concepts_found": concepts_found,
        "concepts_missing": concepts_missing,
        "rows": len(rows),
        "source_url": url,
    }
    return list(EDGAR_ROW_HEADERS), rows, coverage
