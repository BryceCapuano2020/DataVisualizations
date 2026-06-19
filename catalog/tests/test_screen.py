#!/usr/bin/env python3
"""Tests for catalog/screen.py — the confound-survivor sweep.

Pure-stdlib unittest, no network, no real catalog data. CSV fixtures are written to a
tempdir and passed via data_dir= (mirrors test_derive.py / test_join.py). The fixtures
are engineered so the EXPECTED finding ranks above the EXPECTED confound, so the test
asserts on ranking behavior, not just on the underlying residualize() numbers (which
test_derive.py already covers).
"""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import (
    screen, discover_ids, _best_year, _verdict, _rank_key, _resolve_controls,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _series(td, eid, values_by_iso, year="2020"):
    """Write a single-year country series: iso3,year,<value>."""
    rows = [[iso, year, f"{v}"] for iso, v in values_by_iso.items()]
    _write_csv(td, eid, ["iso3", "year", eid.replace("-", "_")], rows)


class TestRankingSurvivorAboveConfound(unittest.TestCase):

    def test_survivor_ranks_above_confound(self):
        """One pair is a PURE confound of the control (both ride the control, partial
        ~0); another pair is a GENUINE link (independent of the control, partial stays
        high). The survivor must rank ABOVE the confound in the sweep."""
        with tempfile.TemporaryDirectory() as td:
            n = 60
            iso = [f"C{i:03d}" for i in range(n)]
            # Control: a clean linear driver (not skewed -> linear-control partial used).
            control = {iso[i]: float(i) for i in range(n)}
            # Independent, deterministic mean-zero "noise" patterns.
            no = [((i * 7) % 11) - 5 for i in range(n)]
            np_ = [((i * 5) % 13) - 6 for i in range(n)]

            # CONFOUND pair: both outcome & predictor are functions of the control only.
            conf_out = {iso[i]: 3.0 * i + no[i] for i in range(n)}
            conf_pred = {iso[i]: 2.0 * i + np_[i] for i in range(n)}

            # SURVIVOR pair: a direct link not routed through the control.
            base = [((i * 3) % 17) for i in range(n)]   # unrelated to control
            surv_pred = {iso[i]: float(base[i]) for i in range(n)}
            surv_out = {iso[i]: 4.0 * base[i] + 0.05 * i for i in range(n)}

            _series(td, "control", control)
            _series(td, "conf_out", conf_out)
            _series(td, "conf_pred", conf_pred)
            _series(td, "surv_out", surv_out)
            _series(td, "surv_pred", surv_pred)

            res = screen(["control"], year="auto", min_n=10, data_dir=td)
            recs = res["records"]
            self.assertTrue(recs, "sweep produced no records")

            def find(pair):
                want = frozenset(pair)
                return next(r for r in recs if frozenset(r["pair"]) == want)

            surv = find(("surv_out", "surv_pred"))
            conf = find(("conf_out", "conf_pred"))

            # Sanity: the survivor really survives, the confound really collapses.
            self.assertIn(surv["verdict"], ("survives", "weakens-but-survives"))
            self.assertEqual(conf["verdict"], "collapses")
            self.assertGreater(abs(surv["headline_partial_r"]), 0.5)
            self.assertLess(abs(conf["headline_partial_r"]), 0.2)

            # THE assertion: survivor ranks strictly above the confound.
            self.assertLess(recs.index(surv), recs.index(conf))


class TestAutoYear(unittest.TestCase):

    def test_auto_year_picks_max_coverage(self):
        """--year auto selects the year with the most jointly-covered entities across
        the pair + control, even when an earlier year exists with thinner coverage."""
        with tempfile.TemporaryDirectory() as td:
            # 2010: only 4 entities present in all three. 2020: 30 entities.
            def panel(eid, mult):
                rows = []
                for i in range(4):
                    rows.append([f"C{i:03d}", "2010", f"{mult * i + (i % 3)}"])
                for i in range(30):
                    rows.append([f"C{i:03d}", "2020", f"{mult * i + (i % 3)}"])
                _write_csv(td, eid, ["iso3", "year", eid], rows)

            panel("a", 3)
            panel("b", 2)
            panel("control", 1)

            res = screen(["control"], year="auto", min_n=5, data_dir=td)
            rec = next(r for r in res["records"]
                       if frozenset(r["pair"]) == frozenset(("a", "b")))
            self.assertEqual(rec["year"], "2020")
            self.assertEqual(rec["n"], 30)

    def test_best_year_helper(self):
        with tempfile.TemporaryDirectory() as td:
            rows_a = [["C0", "2010", "1"], ["C1", "2010", "2"],
                      ["C0", "2020", "1"], ["C1", "2020", "2"], ["C2", "2020", "3"]]
            _write_csv(td, "a", ["iso3", "year", "v"], rows_a)
            from catalog.join import _read_tidy
            ha, ra = _read_tidy("a", Path(td))
            best, cov = _best_year([(ha, ra), (ha, ra)], "iso3")
            self.assertEqual(best, "2020")
            self.assertEqual(cov, 3)


class TestMinNFiltering(unittest.TestCase):

    def test_min_n_drops_thin_pair(self):
        """A pair whose cross-section has fewer than min_n entities is dropped from the
        scored records (and noted as skipped), while a wide pair survives."""
        with tempfile.TemporaryDirectory() as td:
            # 'control' + 'wide' overlap on 40 entities; 'thin' only on 5.
            wide = {f"C{i:03d}": float(i) for i in range(40)}
            control = {f"C{i:03d}": float((i * 3) % 19) for i in range(40)}
            thin = {f"C{i:03d}": float(i) for i in range(5)}
            _series(td, "control", control)
            _series(td, "wide", wide)
            _series(td, "thin", thin)

            res = screen(["control"], year="auto", min_n=20, data_dir=td)
            scored_pairs = {frozenset(r["pair"]) for r in res["records"]}
            # The thin pair (wide x thin and thin alone) must not appear in scored recs.
            self.assertNotIn(frozenset(("wide", "thin")), scored_pairs)
            # And it shows up as a skip with a min_n reason.
            thin_skips = [s for s in res["skipped"]
                          if frozenset(s[0]) == frozenset(("wide", "thin"))]
            self.assertTrue(thin_skips)
            self.assertIn("min_n", thin_skips[0][2])


class TestDegeneratePairSkipped(unittest.TestCase):

    def test_constant_series_skipped_without_crashing(self):
        """A degenerate predictor/outcome (a constant series -> zero variance) must be
        caught and skipped; the rest of the sweep still produces records."""
        with tempfile.TemporaryDirectory() as td:
            n = 40
            good_a = {f"C{i:03d}": float(i) for i in range(n)}
            good_b = {f"C{i:03d}": float((i * 2) % 23) for i in range(n)}
            control = {f"C{i:03d}": float((i * 3) % 17) for i in range(n)}
            constant = {f"C{i:03d}": 5.0 for i in range(n)}  # zero variance
            _series(td, "control", control)
            _series(td, "good_a", good_a)
            _series(td, "good_b", good_b)
            _series(td, "constant", constant)

            # Must not raise even though every pair touching 'constant' is degenerate.
            res = screen(["control"], year="auto", min_n=10, data_dir=td)
            self.assertTrue(res["records"], "good pairs should still be scored")
            scored_pairs = {frozenset(r["pair"]) for r in res["records"]}
            self.assertIn(frozenset(("good_a", "good_b")), scored_pairs)
            # No record involves the constant series.
            self.assertFalse(any("constant" in r["pair"] for r in res["records"]))

    def test_no_overlap_pair_skipped(self):
        """A pair whose entities never overlap with the control yields no cross-section
        and is skipped, not crashed."""
        with tempfile.TemporaryDirectory() as td:
            control = {f"C{i:03d}": float(i) for i in range(30)}
            a = {f"C{i:03d}": float(i) for i in range(30)}
            # 'b' lives in a totally disjoint entity space -> no common year/entity.
            b = {f"Z{i:03d}": float(i) for i in range(30)}
            _series(td, "control", control)
            _series(td, "a", a)
            _series(td, "b", b)
            res = screen(["control"], year="auto", min_n=5, data_dir=td)
            # 'a x b' (and 'b x control') can't form a cross-section -> not scored.
            self.assertFalse(any(frozenset(r["pair"]) == frozenset(("a", "b"))
                                 for r in res["records"]))


class TestJsonOutput(unittest.TestCase):

    def test_json_is_valid_with_expected_keys(self):
        """screen() returns JSON-serializable records carrying the documented keys."""
        with tempfile.TemporaryDirectory() as td:
            n = 40
            iso = [f"C{i:03d}" for i in range(n)]
            control = {iso[i]: float(i) for i in range(n)}
            out = {iso[i]: 4.0 * ((i * 3) % 17) + 0.05 * i for i in range(n)}
            pred = {iso[i]: float((i * 3) % 17) for i in range(n)}
            _series(td, "control", control)
            _series(td, "outcome", out)
            _series(td, "predictor", pred)

            res = screen(["control"], year="auto", min_n=10, data_dir=td)
            blob = json.dumps(res)          # must be serializable
            reparsed = json.loads(blob)
            self.assertIn("records", reparsed)
            self.assertTrue(reparsed["records"])
            rec = reparsed["records"][0]
            for key in ("pair", "control", "year", "n", "raw_r",
                        "headline_partial_r", "shrink", "verdict"):
                self.assertIn(key, rec)
            # pair round-trips as a 2-element sequence.
            self.assertEqual(len(rec["pair"]), 2)

    def test_n_pairs_tested_surfaces_true_pair_count(self):
        """screen() reports n_pairs_tested = the actual unordered candidate pairs
        evaluated (C(n_candidates, 2)), distinct from the series count n_candidates."""
        with tempfile.TemporaryDirectory() as td:
            n = 40
            iso = [f"C{i:03d}" for i in range(n)]
            control = {iso[i]: float(i) for i in range(n)}
            # Four non-control candidate series -> C(4, 2) = 6 pairs.
            for s in range(4):
                _series(td, f"s{s}", {iso[i]: float((i * (s + 1)) % 17) for i in range(n)})
            _series(td, "control", control)

            res = screen(["control"], year="auto", min_n=10, data_dir=td)
            self.assertEqual(res["n_candidates"], 4)        # series count
            self.assertEqual(res["n_pairs_tested"], 6)      # C(4, 2)


class TestHelpers(unittest.TestCase):

    def test_verdict_thresholds(self):
        self.assertEqual(_verdict(0.8, 0.05), "collapses")
        self.assertEqual(_verdict(0.8, 0.6), "weakens-but-survives")
        self.assertEqual(_verdict(0.5, 0.48), "survives")
        self.assertEqual(_verdict(None, 0.5), "n/a")

    def test_resolve_controls_alias_and_missing(self):
        ids = ["gdp-per-capita", "hdi", "life-expectancy"]
        self.assertEqual(_resolve_controls(["loggdp"], ids), ["gdp-per-capita"])
        self.assertEqual(_resolve_controls(["hdi"], ids), ["hdi"])
        # Missing control is dropped, not fatal.
        self.assertEqual(_resolve_controls(["nope"], ids), [])

    def test_discover_ids(self):
        with tempfile.TemporaryDirectory() as td:
            _series(td, "a", {"C0": 1.0, "C1": 2.0})
            _series(td, "b", {"C0": 1.0, "C1": 2.0})
            self.assertEqual(discover_ids(td), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
