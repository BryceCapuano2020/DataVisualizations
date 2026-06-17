#!/usr/bin/env python3
"""Tests for agents/journalist/news.py.

All tests are pure-stdlib unittest and run WITHOUT network access: every HTTP
call is mocked. Covers RSS + Atom parsing, graceful per-source failure,
all-sources-fail nonzero exit, and the --json output shape.
"""

import io
import json
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

# Ensure the repo root is importable so `from agents.journalist import news` works
# regardless of where unittest is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from agents.journalist import news


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Sample Feed</title>
    <item>
      <title>Inflation cools to 2.1% in May</title>
      <link>https://example.com/a</link>
      <pubDate>Mon, 15 Jun 2026 13:10:58 GMT</pubDate>
    </item>
    <item>
      <title>Tech giant unveils new chip &amp; tools</title>
      <link>https://example.com/b</link>
      <pubDate>Mon, 15 Jun 2026 17:10:03 GMT</pubDate>
    </item>
    <item>
      <title>Headline with no link</title>
    </item>
  </channel>
</rss>
"""

ATOM_SAMPLE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Sample</title>
  <entry>
    <title>Drought hits record across the plains</title>
    <link rel="alternate" href="https://example.org/x"/>
    <published>2026-06-15T12:00:00Z</published>
  </entry>
  <entry>
    <title>Second atom story</title>
    <link href="https://example.org/y"/>
    <updated>2026-06-15T09:00:00Z</updated>
  </entry>
</feed>
"""

MALFORMED = b"<rss><channel><item><title>broken"  # truncated/invalid XML
EMPTY_FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Empty</title></channel></rss>"""


def _rss_source(sid="sample"):
    return {"id": sid, "name": "Sample Feed", "kind": "rss",
            "url": "https://example.com/rss", "section": "Top"}


def _atom_source(sid="atomsrc"):
    return {"id": sid, "name": "Atom Sample", "kind": "atom",
            "url": "https://example.org/atom", "section": "World"}


# ---------------------------------------------------------------------------
# Parsing: RSS
# ---------------------------------------------------------------------------

class TestParseRSS(unittest.TestCase):
    def test_parses_titles_links_dates(self):
        items = news.parse_feed(RSS_SAMPLE, _rss_source(), limit=12)
        # 3 items: two with links, one without (still titled -> kept)
        self.assertEqual(len(items), 3)
        first = items[0]
        self.assertEqual(first["headline"], "Inflation cools to 2.1% in May")
        self.assertEqual(first["url"], "https://example.com/a")
        self.assertEqual(first["source"], "Sample Feed")
        self.assertEqual(first["source_id"], "sample")
        self.assertEqual(first["published"], "Mon, 15 Jun 2026 13:10:58 GMT")
        self.assertEqual(first["section"], "Top")

    def test_unescapes_entities(self):
        items = news.parse_feed(RSS_SAMPLE, _rss_source(), limit=12)
        self.assertEqual(items[1]["headline"], "Tech giant unveils new chip & tools")

    def test_limit_is_respected(self):
        items = news.parse_feed(RSS_SAMPLE, _rss_source(), limit=1)
        self.assertEqual(len(items), 1)

    def test_item_without_link_kept_with_empty_url(self):
        items = news.parse_feed(RSS_SAMPLE, _rss_source(), limit=12)
        self.assertEqual(items[2]["headline"], "Headline with no link")
        self.assertEqual(items[2]["url"], "")


# ---------------------------------------------------------------------------
# Parsing: Atom
# ---------------------------------------------------------------------------

class TestParseAtom(unittest.TestCase):
    def test_parses_atom_entries(self):
        items = news.parse_feed(ATOM_SAMPLE, _atom_source(), limit=12)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["headline"], "Drought hits record across the plains")
        self.assertEqual(items[0]["url"], "https://example.org/x")
        self.assertEqual(items[0]["published"], "2026-06-15T12:00:00Z")

    def test_atom_link_without_rel(self):
        items = news.parse_feed(ATOM_SAMPLE, _atom_source(), limit=12)
        self.assertEqual(items[1]["url"], "https://example.org/y")


# ---------------------------------------------------------------------------
# Parsing: failure modes
# ---------------------------------------------------------------------------

class TestParseFailures(unittest.TestCase):
    def test_malformed_xml_raises_valueerror(self):
        with self.assertRaises(ValueError):
            news.parse_feed(MALFORMED, _rss_source(), limit=12)

    def test_feed_with_no_items_raises(self):
        with self.assertRaises(ValueError):
            news.parse_feed(EMPTY_FEED, _rss_source(), limit=12)


# ---------------------------------------------------------------------------
# Graceful per-source failure in harvest()
# ---------------------------------------------------------------------------

class TestHarvestGracefulFailure(unittest.TestCase):
    def test_one_source_blocked_others_succeed(self):
        sources = [_rss_source("good"), _rss_source("bad")]

        def fake_get(url, timeout=news.FETCH_TIMEOUT):
            # The "bad" source's URL is the same; differentiate by call order.
            raise AssertionError  # replaced below

        # Map by source url is identical, so patch harvest_source-level fetch by
        # making http_get raise for the 2nd call.
        calls = {"n": 0}

        def get_side_effect(url, timeout=news.FETCH_TIMEOUT):
            calls["n"] += 1
            if calls["n"] == 1:
                return RSS_SAMPLE
            raise urllib.error.URLError("blocked")

        with patch.object(news, "http_get", side_effect=get_side_effect):
            headlines, failures = news.harvest(sources, limit=12)

        # First source yielded headlines; second failed but did not crash.
        self.assertTrue(len(headlines) > 0)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["id"], "bad")
        self.assertIn("URLError", failures[0]["error"])

    def test_http_error_is_caught(self):
        sources = [_rss_source("h")]
        errs = []

        def boom(url, timeout=news.FETCH_TIMEOUT):
            e = urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b""))
            errs.append(e)
            raise e

        try:
            with patch.object(news, "http_get", side_effect=boom):
                headlines, failures = news.harvest(sources, limit=12)
        finally:
            for e in errs:
                e.close()  # release the BytesIO fp so no ResourceWarning leaks
        self.assertEqual(headlines, [])
        self.assertEqual(len(failures), 1)
        self.assertIn("HTTPError", failures[0]["error"])

    def test_unexpected_exception_does_not_crash(self):
        sources = [_rss_source("x")]

        def boom(url, timeout=news.FETCH_TIMEOUT):
            raise RuntimeError("totally unexpected")

        with patch.object(news, "http_get", side_effect=boom):
            headlines, failures = news.harvest(sources, limit=12)
        self.assertEqual(headlines, [])
        self.assertEqual(len(failures), 1)
        self.assertIn("RuntimeError", failures[0]["error"])


# ---------------------------------------------------------------------------
# http_get size cap
# ---------------------------------------------------------------------------

class TestSizeCap(unittest.TestCase):
    def test_oversize_response_raises(self):
        class FakeResp:
            def __init__(self):
                self._sent = False

            def read(self, n):
                if self._sent:
                    return b""
                self._sent = True
                return b"x" * (news._MAX_RESPONSE_BYTES + 10)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            with self.assertRaises(ValueError):
                news.http_get("https://example.com/big")


# ---------------------------------------------------------------------------
# main(): exit codes + --json shape
# ---------------------------------------------------------------------------

class TestMainCLI(unittest.TestCase):
    def _run_main(self, argv, get_side_effect):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(news, "http_get", side_effect=get_side_effect):
            with redirect_stdout(out), redirect_stderr(err):
                code = news.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_json_output_shape(self):
        code, stdout, _ = self._run_main(
            ["--json", "--source", "bbc"],
            lambda url, timeout=news.FETCH_TIMEOUT: RSS_SAMPLE,
        )
        self.assertEqual(code, 0)
        payload = json.loads(stdout)
        self.assertIn("retrieved_at", payload)
        self.assertIn("count", payload)
        self.assertIn("headlines", payload)
        self.assertIn("sources_ok", payload)
        self.assertIn("sources_failed", payload)
        self.assertEqual(payload["count"], len(payload["headlines"]))
        self.assertTrue(payload["count"] > 0)
        h = payload["headlines"][0]
        for field in ("headline", "source", "source_id", "url", "published", "section"):
            self.assertIn(field, h)

    def test_all_sources_fail_exits_nonzero(self):
        def boom(url, timeout=news.FETCH_TIMEOUT):
            raise urllib.error.URLError("down")

        code, stdout, stderr = self._run_main(["--json"], boom)
        self.assertEqual(code, 1)
        payload = json.loads(stdout)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["headlines"], [])
        self.assertTrue(len(payload["sources_failed"]) > 0)
        self.assertIn("every source failed", stderr.lower())

    def test_human_output_succeeds(self):
        code, stdout, _ = self._run_main(
            ["--source", "bbc", "--limit", "2"],
            lambda url, timeout=news.FETCH_TIMEOUT: RSS_SAMPLE,
        )
        self.assertEqual(code, 0)
        self.assertIn("Live headline harvest", stdout)
        self.assertIn("harvest summary", stdout)

    def test_unknown_source_exits_nonzero(self):
        code, _, stderr = self._run_main(
            ["--source", "does-not-exist"],
            lambda url, timeout=news.FETCH_TIMEOUT: RSS_SAMPLE,
        )
        self.assertEqual(code, 1)
        self.assertIn("No sources match", stderr)

    def test_list_sources_exits_zero_without_fetch(self):
        # http_get must never be called for --list-sources.
        def must_not_fetch(url, timeout=news.FETCH_TIMEOUT):
            raise AssertionError("http_get should not be called for --list-sources")

        code, stdout, _ = self._run_main(["--list-sources"], must_not_fetch)
        self.assertEqual(code, 0)
        self.assertIn("aljazeera", stdout)


if __name__ == "__main__":
    unittest.main()
