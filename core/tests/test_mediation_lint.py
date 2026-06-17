#!/usr/bin/env python3
"""Tests for the mediation/causal-mechanism lint (agent/integrity.py Check 3b).

A descriptive decomposition must NEVER be narrated as a transmitted/causal effect. The lint
bans mediation jargon (mediates, pathway, channel, operates through, indirect effect, …) on a
decomposition visual's caption and, when the story carries a decomposition, in its dek/finding
— while leaving plain (non-decomposition) stories untouched so innocuous uses aren't tripped.

Includes the before/after example: the SAME decomposition is rejected with causal wording and
accepted with descriptive wording.
"""

import math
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
from catalog.derive import decompose_association_from_rows  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


def _confounded_rows(n=120):
    rows = []
    for i in range(n):
        z = i / 20.0
        x = 0.5 * z + (math.sin(i * 1.7) + math.cos(i * 0.9)) * 0.6
        y = 0.6 * z + 0.5 * x + (math.sin(i * 2.3) + math.cos(i * 1.1)) * 0.6
        rows.append({"iso3": f"E{i}", "y": y, "x": x, "z": z})
    return rows


def _decomposition_story(caption, dek="A descriptive look.", finding="An adjusted association."):
    """A GENUINE (recompute-clean) decomposition story whose visual caption / dek / finding
    are caller-controlled, so the lint is the only thing under test."""
    rows = _confounded_rows()
    core = decompose_association_from_rows(rows, "y", ("x", "raw"), [("z", "raw")])
    dec = {
        "outcome": "y", "focal": {"name": "x", "transform": "raw"},
        "adjustors": [{"name": "z", "transform": "raw"}],
        "total_r": round(core["total_r"], 6), "adjusted_r": round(core["adjusted_r"], 6),
        "share_accounted": round(core["share_accounted"], 6), "n": len(rows),
    }
    cols = [_column("iso3", "string"), _column("y"), _column("x"), _column("z")]
    ds = {"id": "d", "columns": cols, "rows": rows, "source_url": "u", "publisher": "p",
          "license": "l", "retrieved_at": "2026-06-14T00:00:00Z",
          "derived_from": ["raw"], "methodology_note": "association decomposition"}
    parent = {"id": "raw", "columns": cols, "rows": rows, "source_url": "u",
              "publisher": "p", "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}
    return {
        "slug": "s", "title": "T", "dek": dek, "topic_tags": ["t"], "status": "draft",
        "published_at": None, "expectation": "Readers expect the association to persist.",
        "finding": finding,
        "datasets": [ds, parent],
        "visuals": [{
            "id": "v1", "dataset_id": "d", "caption": caption,
            "vega_lite": {"mark": "point", "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
            "stats": {"relationship": "decomposition", "source_dataset_id": "d",
                      "n": len(rows), "decomposition": dec},
        }],
        "articles": [],
    }


# The before/after pair the owner asked for: same decomposition, two wordings.
_CAUSAL_CAPTION = ("x operates through z: the association is an indirect effect of x on y "
                   "and z is the channel that mediates it.")
_DESCRIPTIVE_CAPTION = ("the x–y association attenuates from r=0.85 to r=0.45 after adjusting "
                        "for z; about 47% of the association is accounted for by z.")


class TestMediationLint(unittest.TestCase):

    def test_causally_worded_decomposition_is_rejected(self):
        findings = integrity.run_integrity_checks(_decomposition_story(_CAUSAL_CAPTION))
        self.assertIn("mediation-language", _checks(_fatals(findings)),
                      msg="a causally-worded decomposition must be rejected")

    def test_descriptively_worded_decomposition_passes(self):
        findings = integrity.run_integrity_checks(_decomposition_story(_DESCRIPTIVE_CAPTION))
        self.assertEqual(_fatals(findings), [],
                         msg=f"a descriptively-worded decomposition must pass: {findings}")

    def test_each_banned_phrase_fires(self):
        for phrase in ("mediates", "mediated by", "pathway", "channel", "operates through",
                       "indirect effect", "transmitted through"):
            cap = f"adjusting for z; the association {phrase} the outcome here."
            findings = integrity.run_integrity_checks(_decomposition_story(cap))
            self.assertIn("mediation-language", _checks(_fatals(findings)),
                          msg=f"phrase {phrase!r} should fire the mediation lint")

    def test_mediation_phrase_in_dek_fires(self):
        story = _decomposition_story(_DESCRIPTIVE_CAPTION,
                                     dek="GDP is the channel that mediates the link.")
        self.assertIn("mediation-language", _checks(_fatals(integrity.run_integrity_checks(story))))

    def test_mediation_phrase_in_finding_fires(self):
        story = _decomposition_story(_DESCRIPTIVE_CAPTION,
                                     finding="The effect operates through the adjustor.")
        self.assertIn("mediation-language", _checks(_fatals(integrity.run_integrity_checks(story))))

    def test_non_decomposition_story_is_not_tripped(self):
        # A plain correlation story using "channel"/"pathway" descriptively is NOT a
        # decomposition, so the scoped mediation lint must not fire on it.
        bundle = {
            "slug": "s", "title": "T", "dek": "Trade through the Suez channel.",
            "topic_tags": ["t"], "status": "draft", "published_at": None,
            "expectation": "Readers expect no link.",
            "finding": "A pathway of ports lights up.",
            "datasets": [{
                "id": "d", "columns": [_column("country", "string"), _column("v")],
                "rows": [{"country": "FR", "v": 1.0}],
                "source_url": "u", "publisher": "p", "license": "l",
                "retrieved_at": "2026-06-14T00:00:00Z",
            }],
            "visuals": [{
                "id": "v1", "dataset_id": "d", "caption": "ships per channel by pathway",
                "vega_lite": {"mark": "bar", "encoding": {"x": {"field": "country"}, "y": {"field": "v"}}},
            }],
            "articles": [],
        }
        self.assertNotIn("mediation-language", _checks(integrity.run_integrity_checks(bundle)))


if __name__ == "__main__":
    unittest.main()
