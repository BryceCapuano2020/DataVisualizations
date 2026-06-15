#!/usr/bin/env python3
"""check_dedupe.py — Fetch published story slugs from the DataViz API.

The pipeline agent runs this at the start of every run (Stage 1 — Dedupe)
to know which topics have already been published, so it avoids repeating them.

Usage:
    python3 agent/check_dedupe.py

Environment variables:
    API_BASE   Base URL of the API server  (default: http://localhost:8080)

Output:
    Prints existing published slugs and titles to stdout in a readable format.
    Also prints a machine-readable JSON block at the end for the agent to parse.

Exit codes:
    0  Success (even if zero stories are published — that is a valid state).
    1  Could not reach the API.
"""

import json
import os
import sys
import urllib.request
import urllib.error


def main():
    api_base = os.environ.get("API_BASE", "http://localhost:8080")
    url = f"{api_base.rstrip('/')}/api/stories"

    print(f"Fetching published stories from: {url}")
    print()

    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"ERROR: HTTP {e.code} {e.reason} from {url}", file=sys.stderr)
        print(f"Response body: {body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"ERROR: Could not connect to {url}: {e.reason}", file=sys.stderr)
        print(
            "Is the server running? Set API_BASE if the server is not on localhost:8080.",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        stories = json.loads(body)
    except json.JSONDecodeError as e:
        print(f"ERROR: Could not parse API response as JSON: {e}", file=sys.stderr)
        print(f"Raw response: {body[:500]}", file=sys.stderr)
        sys.exit(1)

    # The API returns an array of story summaries for GET /api/stories.
    # We only need slug + title for dedupe purposes.
    if not isinstance(stories, list):
        # Handle case where the API wraps in an object
        if isinstance(stories, dict) and "stories" in stories:
            stories = stories["stories"]
        else:
            print(f"ERROR: Unexpected response shape — expected a JSON array.", file=sys.stderr)
            print(f"Got: {body[:500]}", file=sys.stderr)
            sys.exit(1)

    if not stories:
        print("No published stories found. All topics are available.")
        print()
        print("EXISTING_SLUGS_JSON: []")
        return

    print(f"Found {len(stories)} published story/stories:\n")
    slugs = []
    for story in stories:
        slug  = story.get("slug",  "<no-slug>")
        title = story.get("title", "<no-title>")
        print(f"  {slug}")
        print(f"    Title: {title}")
        print()
        slugs.append(slug)

    # Machine-readable block the agent can grep/parse
    print("EXISTING_SLUGS_JSON:", json.dumps(slugs))
    print()
    print("Do NOT submit a story whose topic substantially overlaps with the above slugs.")


if __name__ == "__main__":
    main()
