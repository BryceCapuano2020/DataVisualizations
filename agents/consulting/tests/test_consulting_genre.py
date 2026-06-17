#!/usr/bin/env python3
"""Tests for the consulting genre seam (agents/consulting/genre.py).

The consulting genre is the integration proof that a SECOND, real genre slots into
the genre-neutral registry WITHOUT touching the certified data core or the integrity
gate. These pin:

  1. registration/resolve — importing agents.consulting.genre registers it, and
     core.genre.resolve("consulting") returns it (payload_validator wired);
  2. payload_validator — happy path returns no errors; each failure mode (missing
     payload, blank prose, empty/missing recommendations, recommendation missing
     title/detail, recommendation not an object) is caught;
  3. integrity is GENRE-BLIND — core.integrity.run_integrity_checks on the shipped
     consulting example returns no FATAL findings (integrity doesn't know/care about
     agent_type — it only certifies the shared data surfaces).

Stdlib-only unittest, no network (mirrors the scheduled-agent env).
"""

import json
import os
import sys
import unittest

# Make the repo root importable (so `from core import ...` and `import agents.*`
# resolve) — mirrors how the journalist tests bootstrap sys.path.
_HERE = os.path.dirname(os.path.abspath(__file__))
_CONSULTING_DIR = os.path.dirname(_HERE)
_AGENTS_DIR = os.path.dirname(_CONSULTING_DIR)
_REPO_ROOT = os.path.dirname(_AGENTS_DIR)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import genre as genre_core  # noqa: E402
from core import integrity  # noqa: E402
import agents.consulting.genre as consulting_genre  # noqa: E402  (import side effect: registers)

_EXAMPLE_PATH = os.path.join(
    _REPO_ROOT, "schema", "examples", "consulting-story.json"
)


def _valid_payload():
    return {
        "prose": "An engagement narrative framing the recommendation set.",
        "recommendations": [
            {"title": "First action", "detail": "Why and how to do it."},
            {"title": "Second action", "detail": "Supporting rationale."},
        ],
    }


def _bundle(payload):
    return {"payload": payload}


class TestConsultingRegistration(unittest.TestCase):
    def test_resolve_returns_consulting_genre(self):
        g = genre_core.resolve("consulting")
        self.assertEqual(g.agent_type, "consulting")
        self.assertIs(g, consulting_genre.CONSULTING_GENRE)
        self.assertIsNotNone(g.payload_validator)
        self.assertIsNone(g.editorial_checks)

    def test_required_top_level_is_base_envelope(self):
        g = genre_core.resolve("consulting")
        self.assertEqual(
            g.required_top_level,
            ("slug", "title", "dek", "topic_tags",
             "status", "published_at", "datasets", "visuals"),
        )


class TestConsultingPayloadValidator(unittest.TestCase):
    def test_happy_path_is_clean(self):
        self.assertEqual(
            consulting_genre.validate_consulting_payload(_bundle(_valid_payload())),
            [],
        )

    def test_resolved_validator_matches(self):
        # The validator reachable through the registry is the same function.
        g = genre_core.resolve("consulting")
        self.assertEqual(g.payload_validator(_bundle(_valid_payload())), [])

    def test_missing_payload_fails(self):
        self.assertTrue(consulting_genre.validate_consulting_payload({}))

    def test_payload_not_a_dict_fails(self):
        self.assertTrue(consulting_genre.validate_consulting_payload({"payload": []}))

    def test_blank_prose_fails(self):
        p = _valid_payload()
        p["prose"] = "   "
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_missing_prose_fails(self):
        p = _valid_payload()
        del p["prose"]
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_empty_recommendations_fails(self):
        p = _valid_payload()
        p["recommendations"] = []
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_missing_recommendations_fails(self):
        p = _valid_payload()
        del p["recommendations"]
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_recommendation_not_object_fails(self):
        p = _valid_payload()
        p["recommendations"] = ["not an object"]
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_recommendation_missing_title_fails(self):
        p = _valid_payload()
        del p["recommendations"][0]["title"]
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_recommendation_missing_detail_fails(self):
        p = _valid_payload()
        del p["recommendations"][0]["detail"]
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))

    def test_recommendation_blank_detail_fails(self):
        p = _valid_payload()
        p["recommendations"][0]["detail"] = ""
        self.assertTrue(consulting_genre.validate_consulting_payload(_bundle(p)))


class TestIntegrityIsGenreBlind(unittest.TestCase):
    def test_consulting_example_has_no_fatal_findings(self):
        with open(_EXAMPLE_PATH, encoding="utf-8") as f:
            bundle = json.load(f)
        self.assertEqual(bundle.get("agent_type"), "consulting")
        findings = integrity.run_integrity_checks(bundle)
        # Genre-blind: integrity certifies only the shared data surfaces — no FATAL
        # finding may come from the consulting agent_type/payload being present.
        fatal = [f for f in findings if f.is_fatal(strict=True)]
        self.assertEqual(
            fatal, [], f"expected no fatal integrity findings, got: {fatal}"
        )


if __name__ == "__main__":
    unittest.main()
