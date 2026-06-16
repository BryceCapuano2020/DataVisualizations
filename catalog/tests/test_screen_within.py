#!/usr/bin/env python3
"""Tests for catalog/screen.py's WITHIN mode (mode 7): the fixed-effects panel screen.

screen_within fits derive.within_regress and reports each predictor's WITHIN beta against
its POOLED (between) beta — the within-vs-between contrast that is the finding. Engineered
tempdir panel fixtures (no network) make the assertions deterministic. Pure-stdlib unittest,
mirroring the fixture style of test_screen_multivariate.py.
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import screen_within


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _write_panel(td, eid, value_by_entity_year):
    """Panel CSV iso3,year,<value> from {(iso3, year): value}."""
    rows = [[iso, yr, f"{v}"] for (iso, yr), v in value_by_entity_year.items()]
    _write_csv(td, eid, ["iso3", "year", eid.replace("-", "_")], rows)


def _build_within_panel(td, n_entities=6, n_t=8):
    """Build outcome + predictor panels engineered so the WITHIN and POOLED betas DIFFER in
    SIGN — the textbook within-vs-between split. Both the outcome AND the predictor carry a
    large positive between-entity level (higher-e entities sit higher on both), so the POOLED
    cross-entity slope is strongly positive. But over time WITHIN each entity the predictor
    rises while the outcome falls, so the WITHIN slope is negative. xv varies within entity
    (it rises with t) so the fixed-effects design is non-singular."""
    outcome = {}
    pred = {}
    for e in range(n_entities):
        for t in range(n_t):
            iso, yr = f"E{e}", str(2000 + t)
            # Predictor: big between-level (40*e) + a rising within-entity trend (+t).
            pred[(iso, yr)] = 40.0 * e + float(t)
            # Outcome: big between-level (50*e, aligned with the predictor's level so pooling
            # is positive) but a falling within-entity trend (-4*t).
            outcome[(iso, yr)] = 50.0 * e + 100.0 - 4.0 * t
    _write_panel(td, "outcome", outcome)
    _write_panel(td, "pred", pred)


class TestScreenWithin(unittest.TestCase):

    def test_within_differs_from_pooled(self):
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td)
            res = screen_within("outcome", ["pred"], data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["mode"], "within")
            self.assertEqual(res["n_entities"], 6)
            self.assertEqual(res["entity_field"], "iso3")
            ps = res["predictors_stats"]["pred"]
            # within recovers the negative over-time slope; pooled is dragged positive by the
            # between-entity level spread — they DIFFER.
            self.assertLess(ps["within_beta"], 0.0)
            self.assertGreater(ps["pooled_beta"], 0.0)
            self.assertNotAlmostEqual(ps["within_beta"], ps["pooled_beta"], places=3)
            for key in ("within_beta", "within_partial_r", "pooled_beta",
                        "transform", "vif"):
                self.assertIn(key, ps)

    def test_non_panel_returns_error(self):
        # A cross-section (no 'year' column) is not a panel — within is undefined.
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "outcome"],
                       [[f"E{e}", float(e)] for e in range(8)])
            _write_csv(td, "pred", ["iso3", "pred"],
                       [[f"E{e}", float(e * 2)] for e in range(8)])
            res = screen_within("outcome", ["pred"], data_dir=td)
            self.assertIn("error", res)
            self.assertEqual(res["outcome"], "outcome")

    def test_entities_filter_narrows_n_entities(self):
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td, n_entities=6)
            full = screen_within("outcome", ["pred"], data_dir=td)
            self.assertEqual(full["n_entities"], 6)
            # Restrict to 3 of the 6 entities -> n_entities narrows to 3.
            subset = screen_within("outcome", ["pred"],
                                   entities=["E0", "E1", "E2"], data_dir=td)
            self.assertNotIn("error", subset, subset.get("error"))
            self.assertEqual(subset["n_entities"], 3)
            self.assertLess(subset["n"], full["n"])


if __name__ == "__main__":
    unittest.main()
