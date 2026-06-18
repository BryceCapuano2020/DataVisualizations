#!/usr/bin/env python3
"""Regression tests for the genre-permissive contract in agents/journalist/submit.py.

The narrative envelope (`articles`) is now OPTIONAL so a non-journalist agent can emit
a valid bundle, but every data-integrity / cross-field rule stays strict. These pin:

  1. A bundle that OMITS `articles` (and carries agent_type + a loose payload) passes
     structural_validate() — `articles` is no longer a hard requirement.
  2. A journalist bundle WITH articles still passes (full back-compat).
  3. Omitting `articles` does NOT relax integrity: an unresolvable visual.dataset_id is
     still reported by structural_validate().
  4. A still-present but malformed `articles` array is still rejected.

Stdlib-only unittest, no network (mirrors the scheduled-agent env).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import submit  # noqa: E402


def _base_bundle():
    """A minimal valid journalist bundle (with articles) callers can mutate."""
    return {
        "slug": "genre-permissive-test",
        "title": "Genre Permissive Test",
        "dek": "A test story.",
        "topic_tags": ["test"],
        "status": "draft",
        "published_at": None,
        "datasets": [
            {
                "id": "a",
                "columns": [
                    {"name": "country", "type": "string"},
                    {"name": "x", "type": "number"},
                ],
                "rows": [{"country": "FR", "x": 1}],
                "source_url": "https://example.org/a.csv",
                "publisher": "Example",
                "license": "CC BY 4.0",
                "retrieved_at": "2026-06-14T00:00:00Z",
            }
        ],
        "visuals": [
            {
                "id": "v1",
                "dataset_id": "a",
                "caption": "A caption stating the fact.",
                "title": "Country x at a glance",
                "provenance": {"columns": ["country", "x"], "n": 1},
                "vega_lite": {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "country"},
                        "y": {"field": "x"},
                    },
                },
            }
        ],
        "articles": [
            {
                "title": "Some article",
                "url": "https://news.example/story",
                "publisher": "Example News",
                "published_at": "2026-06-01T00:00:00Z",
            }
        ],
    }


class GenrePermissiveTest(unittest.TestCase):
    def test_journalist_bundle_with_articles_still_valid(self):
        """Back-compat: an existing journalist bundle with articles passes."""
        errs = submit.structural_validate(_base_bundle())
        self.assertEqual(errs, [], f"expected no structural errors, got: {errs}")

    def test_bundle_without_articles_valid(self):
        """New capability: omit articles, add agent_type + loose payload -> valid."""
        b = _base_bundle()
        del b["articles"]
        b["agent_type"] = "journalist"
        b["payload"] = {"kind": "consultant-brief", "notes": ["anything"]}
        errs = submit.structural_validate(b)
        self.assertEqual(errs, [], f"expected no structural errors, got: {errs}")

    def test_articles_not_in_required_top_level(self):
        """`articles` is no longer a hard-required top-level field."""
        self.assertNotIn("articles", submit.REQUIRED_TOP_LEVEL)

    def test_no_articles_still_enforces_dataset_resolution(self):
        """Integrity intact: an unresolvable dataset_id is still flagged even without articles."""
        b = _base_bundle()
        del b["articles"]
        b["visuals"][0]["dataset_id"] = "ghost-dataset"
        errs = submit.structural_validate(b)
        self.assertTrue(
            any("ghost-dataset" in e for e in errs),
            f"expected an unresolvable dataset_id error, got: {errs}",
        )

    def test_malformed_articles_still_rejected(self):
        """When present, a non-array articles is still rejected."""
        b = _base_bundle()
        b["articles"] = "not-a-list"
        errs = submit.structural_validate(b)
        self.assertTrue(
            any("articles" in e and "array" in e for e in errs),
            f"expected an articles-must-be-array error, got: {errs}",
        )


if __name__ == "__main__":
    unittest.main()
