#!/usr/bin/env python3
"""check_dedupe.py — Fetch published story slugs (and their findings) from the DataViz API.

The pipeline agent runs this at the start of every run (Stage 1 — Dedupe) to know which
topics have already been published, so it avoids repeating them. It reports not just each
slug but each story's FINDING — the headline expectation->reveal claim — so the agent can
judge ANGLE overlap (is my reveal already taken?), not just topic-slug overlap, up front.

The list endpoint (GET /api/stories) returns slug/title/dek but NOT the finding (the finding
lives inside the full bundle), so the finding is fetched per slug from GET /api/stories/{slug}.
That enrichment degrades gracefully: a story whose bundle can't be fetched/parsed simply shows
no finding — dedupe never hard-fails on the enrichment.

Usage:
    python3 agent/check_dedupe.py

Environment variables:
    API_BASE   Base URL of the API server  (default: http://localhost:8080)

Output:
    Prints existing published slugs, titles, and findings to stdout in a readable format.
    Also prints machine-readable JSON blocks at the end for the agent to parse:
      EXISTING_SLUGS_JSON:   [slug, ...]                       (unchanged, back-compat)
      EXISTING_STORIES_JSON: [{slug, title, finding}, ...]     (additive — angle overlap)

Exit codes:
    0  Success (even if zero stories are published — that is a valid state).
    1  Could not reach the API.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def _fetch_json(url, timeout=15):
    """GET `url` and parse the JSON body. Raises on a network/HTTP/parse error."""
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_story_finding(api_base, slug, timeout=15):
    """Return the published story `slug`'s FINDING (its headline claim) by fetching the full
    bundle from GET /api/stories/{slug}, or None. The list endpoint omits the finding (it lives
    in the bundle), so it is fetched per slug. Any network/HTTP/parse failure degrades to None —
    the dedupe pre-flight must never hard-fail because one story's finding couldn't be enriched."""
    url = f"{api_base.rstrip('/')}/api/stories/{urllib.parse.quote(slug)}"
    try:
        bundle = _fetch_json(url, timeout=timeout)
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError,
            ValueError, TimeoutError):
        return None
    if isinstance(bundle, dict):
        finding = bundle.get("finding")
        if isinstance(finding, str) and finding.strip():
            return finding.strip()
    return None


def format_report(stories, finding_lookup):
    """Build the human-readable dedupe report lines: per story its slug, title, and FINDING
    (so the journalist can judge ANGLE overlap, not just topic-slug overlap). `finding_lookup`
    maps slug -> finding string (or None). Pure and testable (no network)."""
    lines = [f"Found {len(stories)} published story/stories:", ""]
    for story in stories:
        slug = story.get("slug", "<no-slug>")
        title = story.get("title", "<no-title>")
        finding = finding_lookup.get(slug)
        lines.append(f"  {slug}")
        lines.append(f"    Title:   {title}")
        lines.append(f"    Finding: {finding if finding else '<no finding recorded>'}")
        lines.append("")
    return lines


def main():
    api_base = os.environ.get("API_BASE", "http://localhost:8080")
    url = f"{api_base.rstrip('/')}/api/stories"

    print(f"Fetching published stories from: {url}")
    print()

    try:
        body = _fetch_json(url)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        print(f"ERROR: HTTP {e.code} {e.reason} from {url}", file=sys.stderr)
        print(f"Response body: {detail}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"ERROR: Could not connect to {url}: {e.reason}", file=sys.stderr)
        print(
            "Is the server running? Set API_BASE if the server is not on localhost:8080.",
            file=sys.stderr,
        )
        sys.exit(1)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"ERROR: Could not parse API response as JSON: {e}", file=sys.stderr)
        sys.exit(1)

    # The API returns an array of story summaries for GET /api/stories.
    stories = body
    if not isinstance(stories, list):
        # Handle case where the API wraps in an object
        if isinstance(stories, dict) and "stories" in stories:
            stories = stories["stories"]
        else:
            print("ERROR: Unexpected response shape — expected a JSON array.", file=sys.stderr)
            sys.exit(1)

    if not stories:
        print("No published stories found. All topics are available.")
        print()
        print("EXISTING_SLUGS_JSON: []")
        print("EXISTING_STORIES_JSON: []")
        return

    # Enrich each story with its FINDING (fetched per slug from the full bundle). Graceful:
    # a story whose bundle can't be fetched simply shows no finding.
    slugs = [story.get("slug", "<no-slug>") for story in stories]
    finding_lookup = {slug: fetch_story_finding(api_base, slug) for slug in slugs}

    for line in format_report(stories, finding_lookup):
        print(line)

    # Machine-readable blocks the agent can grep/parse.
    print("EXISTING_SLUGS_JSON:", json.dumps(slugs))
    print("EXISTING_STORIES_JSON:", json.dumps([
        {"slug": story.get("slug", "<no-slug>"),
         "title": story.get("title", "<no-title>"),
         "finding": finding_lookup.get(story.get("slug", "<no-slug>"))}
        for story in stories
    ]))
    print()
    print("Do NOT submit a story whose topic OR finding (headline claim/angle) substantially "
          "overlaps with the above.")


if __name__ == "__main__":
    main()
