#!/usr/bin/env python3
"""Registration tests for the market-research genre.

Importing agents.market_research.genre must self-register the genre under the
hyphenated key "market-research" WITHOUT disturbing the journalist default:

  1. resolve("market-research") returns a Genre with the hyphen agent_type, a
     non-None payload_validator, and the shared 8-field base envelope.
  2. resolve(None) and resolve("") STILL return the journalist genre (absence ==
     journalist) — registering market-research must not touch the default.
  3. resolve("totally-unknown") still raises ValueError (fail-loud guard intact).

Stdlib-only unittest, no network (mirrors the scheduled-agent env + the journalist
tests' bootstrap: repo root on sys.path).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PKG_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_PKG_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import genre as genre_core  # noqa: E402
import agents.journalist.genre  # noqa: E402,F401  (registers the default genre)
import agents.market_research.genre as mr_genre  # noqa: E402


EXPECTED_BASE = (
    "slug", "title", "dek", "topic_tags",
    "status", "published_at", "datasets", "visuals",
)


class MarketResearchRegistrationTest(unittest.TestCase):
    def test_market_research_registered(self):
        g = genre_core.resolve("market-research")
        self.assertEqual(g.agent_type, "market-research")
        self.assertIsNotNone(g.payload_validator)
        self.assertEqual(g.required_top_level, EXPECTED_BASE)

    def test_agent_type_constant_is_hyphenated(self):
        self.assertEqual(mr_genre.MARKET_RESEARCH_AGENT_TYPE, "market-research")

    def test_editorial_checks_wired(self):
        # editorial_checks was wired in D2 (the honesty lint) — no longer None.
        self.assertIsNotNone(genre_core.resolve("market-research").editorial_checks)

    def test_default_fallback_unaffected(self):
        self.assertEqual(genre_core.resolve(None).agent_type, "journalist")
        self.assertEqual(genre_core.resolve("").agent_type, "journalist")

    def test_unknown_agent_type_still_raises(self):
        with self.assertRaises(ValueError):
            genre_core.resolve("totally-unknown")


if __name__ == "__main__":
    unittest.main()
