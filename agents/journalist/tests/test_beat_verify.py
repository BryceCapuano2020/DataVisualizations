#!/usr/bin/env python3
"""Tests for submit.verify_beat — the --beat fragment self-certification mode.

A beat is a FRAGMENT (not a full story), so verify_beat runs ONLY the layers that
matter for a fragment: numeric INTEGRITY (badge recompute/match, provenance,
n-consistency) + structural COHERENCE (dangling beat). It SKIPS the story-level
editorial/structural requirements (arc length, multi-source synthesis advisories,
evergreen-peg, red-team critique, full-arc finding/expectation/articles schema).

These call verify_beat directly — no server, no subprocess. The badge fixture mirrors
the explicit-linkage recompute discipline in core/tests/test_integrity.py.

Stdlib only; unittest.TestCase style (this dir runs under unittest discover).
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

from agents.journalist import submit  # noqa: E402
from core import integrity  # noqa: E402


# Ten paired points; r recomputed from these exact rows so the badge matches.
_ROWS = [
    {"country": "A", "x": 1.0, "y": 2.0},
    {"country": "B", "x": 2.0, "y": 4.1},
    {"country": "C", "x": 3.0, "y": 5.9},
    {"country": "D", "x": 4.0, "y": 8.2},
    {"country": "E", "x": 5.0, "y": 9.8},
    {"country": "F", "x": 6.0, "y": 12.1},
    {"country": "G", "x": 7.0, "y": 13.9},
    {"country": "H", "x": 8.0, "y": 16.2},
    {"country": "I", "x": 9.0, "y": 17.8},
    {"country": "J", "x": 10.0, "y": 20.1},
]


def _true_r():
    return integrity._pearson([r["x"] for r in _ROWS], [r["y"] for r in _ROWS])


def _dataset(rows):
    return {
        "id": "evidence",
        "columns": [
            {"name": "country", "type": "string"},
            {"name": "x", "type": "number"},
            {"name": "y", "type": "number"},
        ],
        "rows": rows,
        "source_url": "https://example.org/evidence",
        "publisher": "Example",
        "license": "CC BY 4.0",
        "retrieved_at": "2026-06-14T00:00:00Z",
    }


def _fragment(stats, rows=None, spine=None, beat_id=None):
    """A minimal beat FRAGMENT: one dataset + one visual with `stats`. No finding /
    expectation / articles / arc — exactly the shape a fanned-out researcher hands off."""
    rows = rows if rows is not None else _ROWS
    visual = {
        "id": "v1", "dataset_id": "evidence", "caption": "scatter",
        "vega_lite": {"mark": "point",
                      "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
        "stats": stats,
    }
    if beat_id is not None:
        visual["beat_id"] = beat_id
    bundle = {"datasets": [_dataset(rows)], "visuals": [visual]}
    if spine is not None:
        bundle["spine"] = spine
    return bundle


def _correct_stats():
    """An explicit-linkage pearson_r badge that recomputes cleanly from _ROWS."""
    return {
        "relationship": "correlation",
        "pearson_r": round(_true_r(), 4),
        "n": len(_ROWS),
        "source_dataset_id": "evidence",
        "value_columns": ["x", "y"],
    }


def _checks(findings):
    return {f.check for f in findings}


class BeatVerifyTest(unittest.TestCase):
    def test_minimal_valid_fragment_passes(self):
        """One dataset + one correctly-computed badge, no finding/articles -> ok, no fatal."""
        ok, findings = submit.verify_beat(_fragment(_correct_stats()))
        self.assertTrue(ok, f"expected pass, got findings: {findings}")
        self.assertEqual([f for f in findings if f.is_fatal()], [])

    def test_tampered_badge_trips_integrity_fatal(self):
        """A pearson_r that will NOT recompute from the rows is a fatal stat-verification."""
        stats = _correct_stats()
        stats["pearson_r"] = -0.99  # the true r is ~ +1.0
        ok, findings = submit.verify_beat(_fragment(stats))
        self.assertFalse(ok)
        self.assertIn("stat-verification", _checks([f for f in findings if f.is_fatal()]))

    def test_story_level_checks_not_applied(self):
        """A 1-visual, no-articles fragment must NOT fail for arc-length / evergreen /
        synthesis reasons — those are story-level and skipped under --beat."""
        ok, findings = submit.verify_beat(_fragment(_correct_stats()))
        self.assertTrue(ok)
        checks = _checks(findings)
        # No advisory/editorial/critique-style findings leaked in.
        for forbidden in ("arc", "evergreen", "synthesis", "novelty", "timeliness"):
            self.assertFalse(
                any(forbidden in c for c in checks),
                f"story-level check {forbidden!r} unexpectedly fired: {checks}",
            )

    def test_one_beat_spine_with_matching_visual_passes_coherence(self):
        """A one-beat spine + matching visual.beat_id -> coherence clean."""
        spine = {"thesis": "t", "beats": [{"id": "b1", "question": "q?"}]}
        ok, findings = submit.verify_beat(
            _fragment(_correct_stats(), spine=spine, beat_id="b1")
        )
        self.assertTrue(ok, f"expected pass, got findings: {findings}")
        self.assertNotIn("coherence-dangling-beat", _checks(findings))

    def test_dangling_beat_id_trips_coherence_fatal(self):
        """A visual.beat_id with no matching spine beat is a fatal dangling-beat."""
        spine = {"thesis": "t", "beats": [{"id": "b1", "question": "q?"}]}
        ok, findings = submit.verify_beat(
            _fragment(_correct_stats(), spine=spine, beat_id="nope")
        )
        self.assertFalse(ok)
        self.assertIn("coherence-dangling-beat", _checks([f for f in findings if f.is_fatal()]))


if __name__ == "__main__":
    unittest.main()
