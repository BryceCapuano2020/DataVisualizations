#!/usr/bin/env python3
"""Tests for catalog/screen.py's WITHIN-SWEEP mode (mode 9): the Easterlin-gap discovery scan.

screen_within_sweep scans every unordered pair of panel datasets that share an entity key and
ranks them by the standardized within-vs-pooled beta gap (|within_beta - pooled_beta|), reusing
derive.within_regress (it returns BOTH betas on the same fit). Engineered tempdir panel fixtures
(no network) make the ranking deterministic. Pure-stdlib unittest, mirroring the fixture style of
test_screen_within.py.
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import screen_within_sweep, screen_within
from catalog.derive import within_regress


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
    """Build "outcome" + "pred" panels engineered so the WITHIN and POOLED betas DIFFER in
    SIGN — the textbook within-vs-between split, a LARGE gap. Both carry a large positive
    between-entity level (higher-e entities sit higher on both) so the pooled slope is strongly
    positive, but over time WITHIN each entity the predictor rises while the outcome falls, so
    the within slope is negative. Copied from test_screen_within.py's engineering."""
    outcome = {}
    pred = {}
    for e in range(n_entities):
        for t in range(n_t):
            iso, yr = f"E{e}", str(2000 + t)
            pred[(iso, yr)] = 40.0 * e + float(t)
            outcome[(iso, yr)] = 50.0 * e + 100.0 - 4.0 * t
    _write_panel(td, "outcome", outcome)
    _write_panel(td, "pred", pred)


def _build_aligned_panel(td, n_entities=6, n_t=8):
    """Build an "aligned" panel that pairs with "outcome" to a SMALL gap: its within and pooled
    betas against "outcome" share a sign and a similar magnitude. It moves with "outcome" in
    BOTH dimensions — a positive between-entity level (+10*e, same sign as outcome's +50*e) and
    a falling within-entity trend (-1*t, same sign as outcome's -4*t) — so demeaning by entity
    barely changes the slope and within ~ pooled. A small deterministic jitter keeps it from
    being a perfect copy (which would force |beta|==1 and an artificially tidy gap)."""
    aligned = {}
    for e in range(n_entities):
        for t in range(n_t):
            iso, yr = f"E{e}", str(2000 + t)
            jitter = ((e * 7 + t * 3) % 5) - 2  # deterministic wiggle in [-2, 2]
            aligned[(iso, yr)] = 10.0 * e + 80.0 - 1.0 * t + jitter
    _write_panel(td, "aligned", aligned)


class TestScreenWithinSweep(unittest.TestCase):

    def test_ranking_and_match_by_construction(self):
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td)        # "outcome" + "pred" => big sign-flip gap
            _build_aligned_panel(td)       # "aligned" => small gap vs "outcome"
            rows = screen_within_sweep(data_dir=td, min_n=10)
            self.assertTrue(rows)

            # The big-gap pair ranks first.
            top = rows[0]
            self.assertEqual({top["outcome"], top["predictor"]}, {"outcome", "pred"})

            # The record's gap/betas match a direct within_regress on the SAME temp dir, to full
            # float precision (no math reimplemented in the sweep — it just reads the betas).
            direct = within_regress(top["outcome"], [top["predictor"]], data_dir=td)
            field = direct["predictor_fields"][0]
            d_within = direct["stats"]["predictors"][field]["beta_std"]
            d_pooled = direct["stats"]["pooled_betas"][field]["beta_std"]
            self.assertAlmostEqual(top["within_beta"], d_within, places=9)
            self.assertAlmostEqual(top["pooled_beta"], d_pooled, places=9)
            self.assertAlmostEqual(top["gap"], abs(d_within - d_pooled), places=9)
            # Sign-flip pair: within negative, pooled positive (so the gap is large).
            self.assertLess(top["within_beta"], 0.0)
            self.assertGreater(top["pooled_beta"], 0.0)

            # The small-gap pair (outcome x aligned) ranks STRICTLY below the big-gap pair.
            small = [r for r in rows
                     if {r["outcome"], r["predictor"]} == {"outcome", "aligned"}]
            self.assertEqual(len(small), 1)
            self.assertLess(small[0]["gap"], top["gap"])
            self.assertGreater(rows.index(small[0]), 0)

    def test_no_mirror_double_counting(self):
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td)
            _build_aligned_panel(td)
            rows = screen_within_sweep(data_dir=td, min_n=10)
            seen = set()
            for r in rows:
                pair = frozenset((r["outcome"], r["predictor"]))
                self.assertNotIn(pair, seen,
                                 f"unordered pair {set(pair)} appears more than once")
                seen.add(pair)
            # And each member of a pair is distinct (no self-pairs).
            for r in rows:
                self.assertNotEqual(r["outcome"], r["predictor"])

    def test_min_n_filter_excludes_thin_pairs(self):
        # n = joined rows = n_entities * n_t. With 6 entities x 8 years, n = 48.
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td, n_entities=6, n_t=8)
            _build_aligned_panel(td, n_entities=6, n_t=8)
            self.assertTrue(screen_within_sweep(data_dir=td, min_n=48))   # boundary: kept
            self.assertEqual(screen_within_sweep(data_dir=td, min_n=49), [])  # above n: dropped

    def test_non_panel_inputs_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            _build_within_panel(td)            # the one valid panel pair
            # A cross-section: no 'year' column -> not a panel.
            _write_csv(td, "xsection", ["iso3", "xsection"],
                       [[f"E{e}", float(e)] for e in range(8)])
            # A no-entity-key panel: has 'year' but no iso3/fips/m49 entity key.
            _write_csv(td, "noentity", ["label", "year", "noentity"],
                       [["row", str(2000 + t), float(t)] for t in range(8)])
            rows = screen_within_sweep(data_dir=td, min_n=10)
            self.assertTrue(rows)
            ids_in_records = {r["outcome"] for r in rows} | {r["predictor"] for r in rows}
            self.assertNotIn("xsection", ids_in_records)
            self.assertNotIn("noentity", ids_in_records)
            self.assertEqual(ids_in_records, {"outcome", "pred"})


if __name__ == "__main__":
    unittest.main()
