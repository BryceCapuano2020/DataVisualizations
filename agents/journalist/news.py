#!/usr/bin/env python3
"""news.py — Harvest CURRENT headlines from known agent-fetchable feeds.

This is the news analog of the dataset catalog. The pipeline agent runs it
FIRST (Stage 1, alongside dedupe) to observe what is actually in the news this
week, then extracts candidate THEMES from the real front pages — rather than
guessing an angle from memory and googling to confirm it. Reading the live
headlines IS the anti-confirmation mechanism: you cannot fish for validation of
a pre-chosen angle if you start from what is demonstrably there.

It fetches a curated list of RSS/Atom feeds (the most reliable, parseable shape)
that are confirmed to return bytes to an unauthenticated stdlib fetch, plus the
plain-text NPR endpoint. It outputs a clean, structured list of headlines:
each carries `headline`, `source`, `url`, and (when available) `published` and
`section`.

Design constraints (match catalog/fetch.py + check_dedupe.py conventions):
  - Stdlib ONLY (runs in the scheduled agent environment; no pip installs).
  - Reuse the fetch hardening: a User-Agent header and a hard response SIZE CAP.
  - NEVER eval/exec fetched content. XML is parsed with the stdlib
    ElementTree, which does not expand external general entities; we parse
    defensively and treat any parse failure as a per-source failure.
  - FAIL GRACEFULLY PER SOURCE: one blocked/slow/garbled feed must not crash the
    run. Exit nonzero only if EVERY source fails.

Usage:
    python3 agents/journalist/news.py                 # human-readable headlines, grouped by source
    python3 agents/journalist/news.py --json          # machine-readable JSON for the agent
    python3 agents/journalist/news.py --limit 5       # cap headlines per source (default 12)
    python3 agents/journalist/news.py --source bbc    # only the named source(s); repeatable
    python3 agents/journalist/news.py --list-sources  # print the curated source registry and exit

Exit codes:
    0  At least one source returned headlines.
    1  Every source failed (network down, all blocked, etc.).

Curated sources — every feed below was verified to return parseable bytes to an
unauthenticated stdlib urllib fetch. RSS/Atom endpoints are preferred over HTML
front pages because they are stable and machine-parseable. The original agent
run found the HTML front pages of several outlets blocked (apnews.com,
reuters.com, bbc.com, npr.org, theguardian.com via WebFetch); their RSS feeds,
however, are openly fetchable, which is why we target feeds here.
"""

import argparse
import html
import json
import sys
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

USER_AGENT = "DataViz-news/1.0 (+https://github.com/DataVisualizations)"

# Refuse responses larger than this many megabytes (mirrors catalog/fetch.py).
MAX_RESPONSE_MB: float = 25.0
_MAX_RESPONSE_BYTES: int = int(MAX_RESPONSE_MB * 1024 * 1024)

# Per-feed fetch timeout (seconds).
FETCH_TIMEOUT: int = 20

# Default cap on headlines emitted per source.
DEFAULT_LIMIT: int = 12


# ---------------------------------------------------------------------------
# Curated source registry
# ---------------------------------------------------------------------------
# kind:
#   "rss"  — RSS 2.0 / RDF feed (<item> elements)
#   "atom" — Atom feed (<entry> elements)
#
# Each "url" was verified to return bytes + parse to real current headlines via
# an unauthenticated stdlib fetch. We deliberately ship only RSS/Atom feeds:
# they are static, namespaced XML that parses without a browser. The plain
# text.npr.org index was evaluated and REJECTED — its root and section pages
# render story links client-side via JS, so a stdlib fetch sees only the section
# nav, not headlines; NPR is instead covered by its openly-fetchable RSS feed
# below (feeds.npr.org/1001).
SOURCES: list[dict] = [
    {
        "id": "aljazeera",
        "name": "Al Jazeera",
        "kind": "rss",
        "url": "https://www.aljazeera.com/xml/rss/all.xml",
        "section": "World",
    },
    {
        "id": "googlenews",
        "name": "Google News (Top stories)",
        "kind": "rss",
        "url": "https://news.google.com/rss",
        "section": "Top",
    },
    {
        "id": "bbc",
        "name": "BBC News",
        "kind": "rss",
        "url": "http://feeds.bbci.co.uk/news/rss.xml",
        "section": "Top",
    },
    {
        "id": "guardian",
        "name": "The Guardian (World)",
        "kind": "rss",
        "url": "https://www.theguardian.com/world/rss",
        "section": "World",
    },
    {
        "id": "npr",
        "name": "NPR News",
        "kind": "rss",
        "url": "https://feeds.npr.org/1001/rss.xml",
        "section": "Top",
    },
    {
        "id": "pbs",
        "name": "PBS NewsHour",
        "kind": "rss",
        "url": "https://www.pbs.org/newshour/feeds/rss/headlines",
        "section": "Top",
    },
    {
        "id": "cnbc",
        "name": "CNBC (Top news)",
        "kind": "rss",
        "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
        "section": "Business",
    },
]


# ---------------------------------------------------------------------------
# Fetch (mirrors catalog/fetch.py http_get: UA header + hard size cap)
# ---------------------------------------------------------------------------

def http_get(url: str, timeout: int = FETCH_TIMEOUT) -> bytes:
    """Fetch url, returning the raw bytes.

    Raises ValueError if the response body exceeds MAX_RESPONSE_MB.
    Raises urllib.error.URLError / urllib.error.HTTPError on network errors.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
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


# ---------------------------------------------------------------------------
# Parsing helpers (defensive; never eval/exec; no external-entity resolution)
# ---------------------------------------------------------------------------

def _localname(tag: str) -> str:
    """Strip an XML namespace from a tag: '{http://...}title' -> 'title'."""
    if tag and tag[0] == "{":
        return tag.split("}", 1)[1]
    return tag


def _find_child_text(elem, *names: str) -> str:
    """Return stripped text of the first child whose localname is in `names`."""
    wanted = set(names)
    for child in elem:
        if _localname(child.tag) in wanted:
            txt = child.text or ""
            return txt.strip()
    return ""


def _find_link(elem) -> str:
    """Extract a link from an item/entry, handling RSS <link>text and Atom
    <link href=...> forms."""
    for child in elem:
        if _localname(child.tag) != "link":
            continue
        # Atom: <link href="..."/> (prefer rel=alternate or unspecified rel)
        href = child.get("href")
        if href:
            rel = child.get("rel", "alternate")
            if rel in ("alternate", "", None):
                return href.strip()
        # RSS: <link>http://...</link>
        if child.text and child.text.strip():
            return child.text.strip()
    # Second pass: accept any Atom link href if no alternate was found.
    for child in elem:
        if _localname(child.tag) == "link":
            href = child.get("href")
            if href:
                return href.strip()
    return ""


def parse_feed(raw: bytes, source: dict, limit: int) -> list[dict]:
    """Parse RSS or Atom bytes into a list of headline dicts.

    Returns up to `limit` items. Raises ValueError if the XML cannot be parsed
    or contains no recognizable items/entries (so the caller marks the source
    failed and moves on).
    """
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ValueError(f"XML parse error: {e}") from e

    # RSS items live at .//item; Atom entries at .//{atom}entry. We match by
    # localname so namespaces don't matter.
    entries = [el for el in root.iter() if _localname(el.tag) in ("item", "entry")]
    if not entries:
        raise ValueError("no <item>/<entry> elements found")

    out: list[dict] = []
    for el in entries:
        headline = _find_child_text(el, "title")
        if not headline:
            continue
        headline = html.unescape(headline).strip()
        link = _find_link(el)
        published = _find_child_text(
            el, "pubDate", "published", "updated", "date"
        )
        out.append({
            "headline": headline,
            "source": source["name"],
            "source_id": source["id"],
            "url": link,
            "published": published,
            "section": source.get("section", ""),
        })
        if len(out) >= limit:
            break

    if not out:
        raise ValueError("no titled items parsed")
    return out


def harvest_source(source: dict, limit: int) -> list[dict]:
    """Fetch + parse a single source. Raises on any failure (caller catches)."""
    raw = http_get(source["url"])
    if source["kind"] in ("rss", "atom"):
        return parse_feed(raw, source, limit)
    raise ValueError(f"unknown source kind: {source['kind']!r}")


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def harvest(sources: list[dict], limit: int) -> tuple[list[dict], list[dict]]:
    """Harvest every source, failing gracefully per source.

    Returns (headlines, failures). `failures` is a list of
    {id, name, error} for sources that could not be fetched/parsed.
    """
    headlines: list[dict] = []
    failures: list[dict] = []
    for source in sources:
        try:
            items = harvest_source(source, limit)
            headlines.extend(items)
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            failures.append({
                "id": source["id"],
                "name": source["name"],
                "error": f"{type(e).__name__}: {e}",
            })
        except Exception as e:  # never let one source crash the whole run
            failures.append({
                "id": source["id"],
                "name": source["name"],
                "error": f"{type(e).__name__}: {e}",
            })
    return headlines, failures


def now_rfc3339() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def print_human(headlines: list[dict], failures: list[dict]) -> None:
    print(f"Live headline harvest — {now_rfc3339()}")
    print("Read these as OBSERVATION. Extract themes from what is actually here;")
    print("do NOT search to confirm an angle you already picked.")
    print()

    by_source: dict[str, list[dict]] = {}
    for h in headlines:
        by_source.setdefault(h["source"], []).append(h)

    for source_name, items in by_source.items():
        print(f"## {source_name}  ({len(items)})")
        for h in items:
            when = f"  [{h['published']}]" if h.get("published") else ""
            print(f"  - {h['headline']}{when}")
            if h.get("url"):
                print(f"      {h['url']}")
        print()

    print("=== harvest summary ===")
    print(f"  sources ok:     {len(by_source)}")
    print(f"  headlines:      {len(headlines)}")
    print(f"  sources failed: {len(failures)} -> {[f['id'] for f in failures]}")
    for f in failures:
        print(f"    - {f['id']}: {f['error']}", file=sys.stderr)


def print_json(headlines: list[dict], failures: list[dict]) -> None:
    payload = {
        "retrieved_at": now_rfc3339(),
        "count": len(headlines),
        "sources_ok": sorted({h["source_id"] for h in headlines}),
        "sources_failed": failures,
        "headlines": headlines,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Harvest current headlines from known agent-fetchable feeds."
    )
    parser.add_argument("--json", action="store_true",
                        help="emit machine-readable JSON instead of human text")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help=f"max headlines per source (default {DEFAULT_LIMIT})")
    parser.add_argument("--source", action="append", default=None,
                        metavar="ID",
                        help="only harvest the named source id (repeatable)")
    parser.add_argument("--list-sources", action="store_true",
                        help="print the curated source registry and exit")
    args = parser.parse_args(argv)

    if args.list_sources:
        for s in SOURCES:
            print(f"{s['id']:12s} {s['kind']:9s} {s['name']}")
            print(f"             {s['url']}")
        return 0

    sources = SOURCES
    if args.source:
        wanted = set(args.source)
        sources = [s for s in SOURCES if s["id"] in wanted]
        if not sources:
            print(f"No sources match: {sorted(wanted)}", file=sys.stderr)
            print(f"Known ids: {[s['id'] for s in SOURCES]}", file=sys.stderr)
            return 1

    limit = args.limit if args.limit and args.limit > 0 else DEFAULT_LIMIT
    headlines, failures = harvest(sources, limit)

    if args.json:
        print_json(headlines, failures)
    else:
        print_human(headlines, failures)

    # Nonzero only if EVERY source failed (no headlines at all).
    if not headlines:
        print("ERROR: every source failed; no headlines harvested.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
