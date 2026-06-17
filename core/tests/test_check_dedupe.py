#!/usr/bin/env python3
"""Tests for agent/check_dedupe.py's report enrichment.

The dedupe pre-flight now surfaces each published story's FINDING (its headline claim) so the
agent can judge ANGLE overlap, not just topic-slug overlap. These tests cover the pure,
network-free report formatting (the finding appears; a missing finding falls back gracefully)
and the graceful-degradation contract of the per-slug finding fetch.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

from core import dedupe as check_dedupe  # noqa: E402


class TestFormatReport(unittest.TestCase):

    def test_finding_is_surfaced_per_story(self):
        stories = [{"slug": "women-govern", "title": "Where Women Govern"}]
        lookup = {"women-govern": "Quota-adopters lead; wealth barely predicts the share."}
        text = "\n".join(check_dedupe.format_report(stories, lookup))
        self.assertIn("women-govern", text)
        self.assertIn("Where Women Govern", text)
        self.assertIn("Quota-adopters lead", text)
        self.assertIn("Finding:", text)

    def test_missing_finding_falls_back(self):
        stories = [{"slug": "s", "title": "T"}]
        text = "\n".join(check_dedupe.format_report(stories, {"s": None}))
        self.assertIn("<no finding recorded>", text)

    def test_multiple_stories_each_get_a_finding_line(self):
        stories = [{"slug": "a", "title": "A"}, {"slug": "b", "title": "B"}]
        lookup = {"a": "Finding A.", "b": "Finding B."}
        lines = check_dedupe.format_report(stories, lookup)
        finding_lines = [ln for ln in lines if ln.strip().startswith("Finding:")]
        self.assertEqual(len(finding_lines), 2)
        self.assertIn("Finding A.", finding_lines[0])
        self.assertIn("Finding B.", finding_lines[1])


class TestFetchFindingGraceful(unittest.TestCase):

    def test_bad_base_url_degrades_to_none(self):
        # An unreachable API must NOT raise — the finding simply enriches to None.
        result = check_dedupe.fetch_story_finding(
            "http://127.0.0.1:1", "any-slug", timeout=0.2)
        self.assertIsNone(result)

    def test_finding_extracted_from_a_bundle_dict(self, ):
        # The extraction logic: a bundle dict with a non-empty 'finding' yields it; monkeypatch
        # the fetch so the test stays offline.
        orig = check_dedupe._fetch_json
        try:
            check_dedupe._fetch_json = lambda url, timeout=15: {"finding": "  A real finding.  "}
            self.assertEqual(
                check_dedupe.fetch_story_finding("http://x", "slug"), "A real finding.")
            check_dedupe._fetch_json = lambda url, timeout=15: {"dek": "no finding here"}
            self.assertIsNone(check_dedupe.fetch_story_finding("http://x", "slug"))
        finally:
            check_dedupe._fetch_json = orig


if __name__ == "__main__":
    unittest.main()
