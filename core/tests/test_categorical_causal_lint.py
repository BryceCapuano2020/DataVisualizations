#!/usr/bin/env python3
"""Tests for the categorical-causal-determination lint (agent/integrity.py Check 3c).

A descriptive between-group variance decomposition (eta^2) must NEVER be narrated as the
grouping CAUSING / DRIVING / DETERMINING the outcome. The scoped lint bans the active
determination verbs ("drives", "determines", "driver of", "responsible for", "dictates") on a
categorical-decomposition visual's caption and, when the story carries one, in its dek/finding —
while leaving plain stories untouched so an innocuous "drives the point home" isn't tripped.

Includes the before/after example: the SAME categorical decomposition is rejected with causal
wording and accepted with the descriptive "accounts for X% of the variance in Y" wording.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402
from catalog.derive import eta_squared_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


def _grouped_rows():
    rows = []
    for v in (1.0, 2.0, 3.0, 2.5):
        rows.append({"country": f"A{v}", "score": v, "regime": "Has quota"})
    for v in (7.0, 8.0, 9.0, 8.5):
        rows.append({"country": f"B{v}", "score": v, "regime": "No quota"})
    return rows


def _categorical_story(caption, dek="A descriptive look.",
                       finding="The grouping accounts for much of the spread."):
    """A GENUINE (recompute-clean) categorical-decomposition story whose caption / dek / finding
    are caller-controlled, so the scoped lint is the only thing under test."""
    rows = _grouped_rows()
    core = eta_squared_from_rows(rows, "score", "regime")
    cd = {"outcome": "score", "group": "regime",
          "eta_squared": round(core["eta_squared"], 6), "k": core["k"], "n": core["n"]}
    cols = [_column("country", "string"), _column("score"), _column("regime", "string")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": dek, "topic_tags": ["t"], "status": "draft",
        "published_at": None, "expectation": "Readers expect no link between regime and score.",
        "finding": finding,
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "d", "caption": caption,
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "regime"}, "y": {"field": "score"}}},
            "stats": {"relationship": "categorical_decomposition", "source_dataset_id": "d",
                      "n": core["n"], "categorical_decomposition": cd},
        }],
        "articles": [],
    }


# The before/after pair: same decomposition, two wordings.
_CAUSAL_CAPTION = ("the quota regime drives the score and determines most of where a country "
                   "lands; the regime is responsible for the gap.")
_DESCRIPTIVE_CAPTION = ("the quota regime accounts for 86% of the variance in the score; the "
                        "grouping explains most of the spread.")


class TestCategoricalCausalLint(unittest.TestCase):

    def test_causally_worded_decomposition_is_rejected(self):
        findings = integrity.run_integrity_checks(_categorical_story(_CAUSAL_CAPTION))
        self.assertIn("categorical-causal-language", _checks(_fatals(findings)),
                      msg="a causally-worded categorical decomposition must be rejected")

    def test_descriptively_worded_decomposition_passes(self):
        findings = integrity.run_integrity_checks(_categorical_story(_DESCRIPTIVE_CAPTION))
        self.assertEqual(_fatals(findings), [],
                         msg=f"a descriptively-worded decomposition must pass: {findings}")

    def test_each_banned_phrase_fires(self):
        for phrase in ("drives", "determines", "driver of", "responsible for", "dictates",
                       "determined by"):
            cap = f"the variance shows the regime {phrase} the score in these countries."
            findings = integrity.run_integrity_checks(_categorical_story(cap))
            self.assertIn("categorical-causal-language", _checks(_fatals(findings)),
                          msg=f"phrase {phrase!r} should fire the categorical-causal lint")

    def test_phrase_in_dek_fires(self):
        story = _categorical_story(_DESCRIPTIVE_CAPTION,
                                   dek="The quota drives women into parliament.")
        self.assertIn("categorical-causal-language",
                      _checks(_fatals(integrity.run_integrity_checks(story))))

    def test_phrase_in_finding_fires(self):
        story = _categorical_story(_DESCRIPTIVE_CAPTION,
                                   finding="The regime determines the outcome.")
        self.assertIn("categorical-causal-language",
                      _checks(_fatals(integrity.run_integrity_checks(story))))

    def test_variance_explained_language_passes(self):
        # "explains X% of the variance" / "accounts for" is the descriptive target — must pass.
        story = _categorical_story("the grouping explains 86% of the variance in the score.")
        self.assertEqual(_fatals(integrity.run_integrity_checks(story)), [])

    def test_non_categorical_story_is_not_tripped(self):
        # A plain story using "drives"/"determines" descriptively is NOT a categorical
        # decomposition, so the scoped lint must not fire on it.
        bundle = {
            "slug": "s", "title": "T", "dek": "What drives ferry traffic.",
            "topic_tags": ["t"], "status": "draft", "published_at": None,
            "expectation": "Readers expect no link.",
            "finding": "Distance determines the route count.",
            "datasets": [{
                "id": "d", "columns": [_column("country", "string"), _column("v")],
                "rows": [{"country": "FR", "v": 1.0}],
                "source_url": "u", "publisher": "p", "license": "l",
                "retrieved_at": "2026-06-14T00:00:00Z",
            }],
            "visuals": [{
                "id": "v1", "dataset_id": "d", "caption": "what drives the count",
                "vega_lite": {"mark": "bar",
                              "encoding": {"x": {"field": "country"}, "y": {"field": "v"}}},
            }],
            "articles": [],
        }
        self.assertNotIn("categorical-causal-language",
                         _checks(integrity.run_integrity_checks(bundle)))


if __name__ == "__main__":
    unittest.main()
