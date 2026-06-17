#!/usr/bin/env python3
"""Tests for submit.py's advisory_notes() narrative nudges.

advisory_notes(bundle) returns NON-FATAL coaching strings; it only reads the
bundle's 'datasets' and 'visuals' lists. These tests pin two re-tuned advisories:

  * the derived_from nudge must NOT fire when a non-derived dataset documents
    in-bundle synthesis via a non-empty methodology_note (a fresh join), but MUST
    still fire when no synthesis is documented at all (regression guard);
  * the padded-visuals nudge tolerates a 3-7 beat arc and only fires at 8+ visuals.

Stdlib-only unittest, no network.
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


def _visuals(n):
    return [{"vega_lite": {"mark": "line"}} for _ in range(n)]


def _has_note(notes, substring):
    return any(substring in note for note in notes)


class TestDerivedFromAdvisory(unittest.TestCase):
    def test_methodology_note_counts_as_synthesis(self):
        # 2 datasets, none derived, but one documents an in-bundle join.
        bundle = {
            "datasets": [
                {"name": "a", "methodology_note": "Inner-joined A and B on country code."},
                {"name": "b"},
            ],
            "visuals": _visuals(3),
        }
        notes = submit.advisory_notes(bundle)
        self.assertFalse(
            _has_note(notes, "derived_from"),
            f"derived_from nudge should be suppressed by methodology_note; got: {notes}",
        )

    def test_no_synthesis_still_fires(self):
        # 2 datasets, none derived, no methodology_note anywhere -> nudge fires.
        bundle = {
            "datasets": [{"name": "a"}, {"name": "b"}],
            "visuals": _visuals(3),
        }
        notes = submit.advisory_notes(bundle)
        self.assertTrue(
            _has_note(notes, "derived_from"),
            f"derived_from nudge should fire with no documented synthesis; got: {notes}",
        )


class TestPaddedVisualsAdvisory(unittest.TestCase):
    def _bundle(self, n_vis):
        return {
            "datasets": [
                {"name": "a", "derived_from": ["b"]},
                {"name": "b"},
            ],
            "visuals": _visuals(n_vis),
        }

    def test_six_visuals_not_padded(self):
        notes = submit.advisory_notes(self._bundle(6))
        self.assertFalse(_has_note(notes, "padded"), f"6 visuals should not be padded; got: {notes}")

    def test_seven_visuals_not_padded(self):
        notes = submit.advisory_notes(self._bundle(7))
        self.assertFalse(_has_note(notes, "padded"), f"7 visuals should not be padded; got: {notes}")

    def test_eight_visuals_padded(self):
        notes = submit.advisory_notes(self._bundle(8))
        self.assertTrue(_has_note(notes, "padded"), f"8 visuals should be flagged padded; got: {notes}")


if __name__ == "__main__":
    unittest.main()
