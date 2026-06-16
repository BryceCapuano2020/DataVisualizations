#!/usr/bin/env python3
"""Tests for catalog/screen.py's two MULTIVARIATE modes (Phase 3):

  * screen_outcome  — the outcome-centric multiple-regression screen (the strongest
                      INDEPENDENT driver; which candidates COLLAPSE; VIF flag).
  * screen_reversals — the Simpson's / sign-reversal scanner.

Two of these run on the REAL materialized catalog (gated to skip when data isn't
fetched, so CI without data still passes); the rest use engineered tempdir fixtures so
the assertions are deterministic. Pure-stdlib unittest, no network. Mirrors the fixture
style of test_screen.py / test_derive.py.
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

from catalog.screen import screen_outcome, screen_reversals
from catalog.join import DEFAULT_DATA_DIR

_CATALOG = DEFAULT_DATA_DIR


def _has(*ids):
    """True only if every catalog id is materialized (so real-data tests can skip)."""
    return all((_CATALOG / f"{i}.csv").exists() for i in ids)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _series(td, eid, values_by_iso, year="2020"):
    """Single-year country series: iso3,year,<value>."""
    rows = [[iso, year, f"{v}"] for iso, v in values_by_iso.items()]
    _write_csv(td, eid, ["iso3", "year", eid.replace("-", "_")], rows)


# ---------------------------------------------------------------------------
# Outcome-centric screen — real catalog data (the contract's worked example).
# ---------------------------------------------------------------------------

class TestOutcomeScreenRealData(unittest.TestCase):

    @unittest.skipUnless(
        _has("obesity-adults", "meat-consumption", "gdp-per-capita",
             "alcohol-consumption"),
        "catalog data not materialized")
    def test_meat_outranks_collapsing_gdp(self):
        """obesity ~ meat + gdp + alcohol: meat is the strongest INDEPENDENT driver and
        ranks first; gdp had a real simple link but collapses once meat is held in."""
        res = screen_outcome(
            "obesity-adults",
            predictor_ids=["meat-consumption", "gdp-per-capita",
                           "alcohol-consumption"],
            year="auto", min_n=20, data_dir=_CATALOG)
        self.assertNotIn("error", res, res.get("error"))
        ranked = res["ranked"]
        order = [r["predictor_id"] for r in ranked]
        # Meat ranks above gdp (the collapsing confound).
        self.assertLess(order.index("meat-consumption"),
                        order.index("gdp-per-capita"))
        # The headline survivor is meat.
        self.assertIsNotNone(res["headline"])
        self.assertEqual(res["headline"]["predictor_id"], "meat-consumption")
        # gdp had a meaningful simple r but a near-zero independent beta.
        gdp = next(r for r in ranked if r["predictor_id"] == "gdp-per-capita")
        self.assertGreaterEqual(abs(gdp["simple_r"]), 0.2)
        self.assertLess(abs(gdp["beta_std"]), 0.2)

    @unittest.skipUnless(_has("obesity-adults", "gdp-per-capita", "hdi"),
                         "catalog data not materialized")
    def test_vif_flag_fires_on_collinear_set(self):
        """gdp + hdi are near-collinear; at least one must trip the severe-VIF flag and a
        collinearity warning, and the JSON carries the VIF numbers."""
        res = screen_outcome(
            "obesity-adults", predictor_ids=["gdp-per-capita", "hdi"],
            year="auto", min_n=20, data_dir=_CATALOG)
        self.assertNotIn("error", res, res.get("error"))
        vifs = [r["vif"] for r in res["ranked"] if r["vif"] is not None]
        self.assertTrue(any(v > 5 for v in vifs),
                        f"expected a high VIF on gdp+hdi, got {vifs}")
        self.assertTrue(any(r["severe_vif"] for r in res["ranked"])
                        or any("collinear" in w.lower() for w in res["warnings"]))


# ---------------------------------------------------------------------------
# Outcome-centric screen — engineered fixtures (deterministic).
# ---------------------------------------------------------------------------

class TestOutcomeScreenFixture(unittest.TestCase):

    def test_independent_driver_ranks_above_confound(self):
        """A predictor with a DIRECT link to the outcome ranks above a 'rider' whose
        simple link is real but whose INDEPENDENT beta collapses to ~0 once the true
        driver is held constant — and the collapse is a genuine confound, NOT a
        collinearity (severe-VIF) artifact (the rider is only modestly correlated with
        the driver, so its VIF stays low)."""
        with tempfile.TemporaryDirectory() as td:
            n = 90
            iso = [f"C{i:03d}" for i in range(n)]
            # The true independent driver: a clean signal with its own variance.
            driver_vals = [float((i * 3) % 17) for i in range(n)]
            driver = {iso[i]: driver_vals[i] for i in range(n)}
            # Rider: shares HALF the driver's signal + its OWN large independent noise,
            # so simple_r(rider, outcome) is real but rider adds nothing once driver is
            # in — and rider is only ~moderately correlated with driver (low VIF).
            rnoise = [((i * 11) % 19) - 9 for i in range(n)]
            rider = {iso[i]: 1.0 * driver_vals[i] + 1.0 * rnoise[i] for i in range(n)}
            # A third unrelated predictor for breadth.
            other = {iso[i]: float((i * 5) % 7) for i in range(n)}
            # Outcome is driven ONLY by the driver (+ small noise), so the rider's link is
            # entirely the shared driver signal — it must collapse.
            onoise = [((i * 7) % 11) - 5 for i in range(n)]
            outcome = {iso[i]: 6.0 * driver_vals[i] + onoise[i] for i in range(n)}

            _series(td, "driver", driver)
            _series(td, "rider", rider)
            _series(td, "other", other)
            _series(td, "outcome", outcome)

            res = screen_outcome(
                "outcome", predictor_ids=["driver", "rider", "other"],
                year="auto", min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            order = [r["predictor_id"] for r in res["ranked"]]
            self.assertLess(order.index("driver"), order.index("rider"))
            self.assertEqual(res["headline"]["predictor_id"], "driver")
            # rider had a real simple link but collapses (NOT a VIF artifact).
            rider_rec = next(r for r in res["ranked"]
                             if r["predictor_id"] == "rider")
            self.assertFalse(rider_rec["severe_vif"])
            self.assertGreaterEqual(abs(rider_rec["simple_r"]), 0.3)
            self.assertTrue(rider_rec["collapses"])

    def test_auto_predictors_and_json_shape(self):
        """--predictors auto discovers the joining series, and the JSON record carries a
        stable, documented shape."""
        with tempfile.TemporaryDirectory() as td:
            n = 60
            iso = [f"C{i:03d}" for i in range(n)]
            _series(td, "gdp-per-capita", {iso[i]: float(i + 1) for i in range(n)})
            _series(td, "outcome",
                    {iso[i]: 3.0 * ((i * 3) % 13) + 0.1 * i for i in range(n)})
            _series(td, "p1", {iso[i]: float((i * 3) % 13) for i in range(n)})
            _series(td, "p2", {iso[i]: float((i * 5) % 7) for i in range(n)})

            res = screen_outcome("outcome", predictor_ids="auto", year="auto",
                                 min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            # auto picked up the three non-outcome series.
            self.assertIn("p1", res["predictors_used"])
            self.assertIn("gdp-per-capita", res["predictors_used"])
            blob = json.loads(json.dumps(res))   # must be serializable
            for key in ("mode", "outcome", "year", "n", "k", "r2", "adj_r2",
                        "ranked", "headline", "collapsed", "warnings"):
                self.assertIn(key, blob)
            self.assertEqual(blob["mode"], "outcome")
            rec = blob["ranked"][0]
            for key in ("predictor_id", "beta_std", "partial_r", "transform",
                        "vif", "simple_r", "severe_vif", "collapses"):
                self.assertIn(key, rec)

    def test_underdetermined_returns_error_not_crash(self):
        """k >= n-1 predictors must return a graceful error record, never raise."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(5)]
            _series(td, "outcome", {iso[i]: float(i) for i in range(5)})
            for j in range(6):
                _series(td, f"p{j}", {iso[i]: float((i * (j + 1)) % 5)
                                      for i in range(5)})
            res = screen_outcome("outcome", predictor_ids=[f"p{j}" for j in range(6)],
                                 year="2020", min_n=3, data_dir=td)
            self.assertIn("error", res)


# ---------------------------------------------------------------------------
# Reversal / Simpson's scanner.
# ---------------------------------------------------------------------------

class TestReversalScanner(unittest.TestCase):

    def test_real_catalog_runs_clean(self):
        """On the real catalog the scan must run without error and return a well-formed
        (possibly empty) record list."""
        if not _has("gdp-per-capita", "life-expectancy"):
            self.skipTest("catalog data not materialized")
        res = screen_reversals(min_n=20, data_dir=_CATALOG)
        self.assertEqual(res["mode"], "reversals")
        self.assertIsInstance(res["records"], list)
        # Whatever it found must be JSON-serializable and well-shaped.
        blob = json.loads(json.dumps(res))
        for rec in blob["records"]:
            for key in ("pair", "pooled_r", "pooled_n", "within", "within_sign",
                        "starkness"):
                self.assertIn(key, rec)

    def test_detects_injected_reversal(self):
        """A synthetic fixture engineered so the POOLED sign is + but WITHIN each year it
        is - must be flagged as a genuine reversal."""
        with tempfile.TemporaryDirectory() as td:
            # Two years. Within EACH year, x and y are negatively related. But year 2
            # shifts BOTH x and y far up, so pooling the two clouds yields a POSITIVE
            # overall slope — the textbook Simpson's setup.
            rows_x = []
            rows_y = []
            m = 40
            for i in range(m):
                # year 1: x in [0,40), y = -x + noise (negative within-year).
                x1 = float(i)
                y1 = -1.0 * i + ((i * 7) % 5)
                rows_x.append([f"C{i:03d}", "2000", f"{x1}"])
                rows_y.append([f"C{i:03d}", "2000", f"{y1}"])
                # year 2: shift both up so the cross-year cloud trends positive.
                x2 = float(i) + 100.0
                y2 = -1.0 * i + ((i * 7) % 5) + 100.0
                rows_x.append([f"C{i:03d}", "2001", f"{x2}"])
                rows_y.append([f"C{i:03d}", "2001", f"{y2}"])
            _write_csv(td, "xseries", ["iso3", "year", "xseries"], rows_x)
            _write_csv(td, "yseries", ["iso3", "year", "yseries"], rows_y)

            res = screen_reversals(min_n=20, data_dir=td)
            recs = res["records"]
            self.assertTrue(recs, "expected the injected reversal to be detected")
            rec = next(r for r in recs
                       if frozenset(r["pair"]) == frozenset(("xseries", "yseries")))
            self.assertGreater(rec["pooled_r"], 0)          # pooled is positive
            self.assertEqual(rec["within_sign"], -1)        # within every year negative
            self.assertGreaterEqual(rec["n_groups_checked"], 2)

    def test_no_reversal_when_signs_agree(self):
        """When pooled and within-group signs AGREE, no reversal is reported."""
        with tempfile.TemporaryDirectory() as td:
            rows_x = []
            rows_y = []
            for yr in ("2000", "2001"):
                for i in range(40):
                    rows_x.append([f"C{i:03d}", yr, f"{float(i)}"])
                    rows_y.append([f"C{i:03d}", yr, f"{2.0 * i + (i % 3)}"])
            _write_csv(td, "xs", ["iso3", "year", "xs"], rows_x)
            _write_csv(td, "ys", ["iso3", "year", "ys"], rows_y)
            res = screen_reversals(min_n=20, data_dir=td)
            self.assertFalse(any(
                frozenset(r["pair"]) == frozenset(("xs", "ys"))
                for r in res["records"]))


if __name__ == "__main__":
    unittest.main()
