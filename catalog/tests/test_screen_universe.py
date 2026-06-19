#!/usr/bin/env python3
"""Tests for catalog/screen.py's --universe mode (Mode 10): the unified one-pass scan that
ranks candidates net of the wealth control, surfaces the top defiers, and flags Simpson's
reversals touching the outcome.

Pure-stdlib unittest, no network. CSV fixtures in a tempdir passed via data_dir= (mirrors
test_screen_defiers.py / test_screen_multivariate.py). Because the universe scan COMPOSES
screen_outcome / screen_defiers / screen_reversals_all, the tests assert it returns exactly
those sub-results (no drift) and that it degrades gracefully when few sources are present.
"""

import sys
import csv
import json
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import (
    screen_universe, screen_outcome, screen_defiers, screen_reversals_all,
)


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _series(td, eid, values_by_iso, year="2020"):
    """Single-year country series carrying a country label: iso3,country,year,<value>."""
    rows = [[iso, f"Name_{iso}", year, f"{v}"] for iso, v in values_by_iso.items()]
    _write_csv(td, eid, ["iso3", "country", "year", eid.replace("-", "_")], rows)


def _fixture(td, n=60, over_bump=200.0, under_bump=200.0):
    """outcome = 5*driver (+ deterministic noise), C000 a large OVER-performer and C001 a
    large UNDER-performer; p2 an unrelated extra predictor. Same shape as the defiers test
    so the composed sub-results are directly comparable. Returns the iso list."""
    iso = [f"C{i:03d}" for i in range(n)]
    driver = {iso[i]: float((i * 3) % 17) for i in range(n)}
    onoise = [((i * 7) % 11) - 5 for i in range(n)]
    outcome = {iso[i]: 5.0 * driver[iso[i]] + onoise[i] for i in range(n)}
    outcome[iso[0]] += over_bump
    outcome[iso[1]] -= under_bump
    p2 = {iso[i]: float((i * 5) % 7) for i in range(n)}
    _series(td, "driver", driver)
    _series(td, "p2", p2)
    _series(td, "outcome", outcome)
    return iso


class TestUniverseComposition(unittest.TestCase):

    def test_ranked_candidates_and_defiers_match_sub_modes(self):
        """The universe scan reports EXACTLY screen_outcome's ranking + screen_defiers'
        over/under lists on the same data — it composes, it does not re-derive."""
        with tempfile.TemporaryDirectory() as td:
            iso = _fixture(td)
            preds = ["driver", "p2"]
            u = screen_universe("outcome", predictor_ids=preds, year="auto",
                                min_n=10, top=5, data_dir=td)
            self.assertNotIn("error", u, u.get("error"))
            self.assertEqual(u["mode"], "universe")

            o = screen_outcome("outcome", predictor_ids=preds, year="auto",
                               min_n=10, data_dir=td)
            self.assertEqual([c["predictor_id"] for c in u["candidates"]],
                             [c["predictor_id"] for c in o["ranked"]])
            self.assertEqual([c["beta_std"] for c in u["candidates"]],
                             [c["beta_std"] for c in o["ranked"]])
            self.assertEqual(u["model"]["r2"], o["r2"])

            d = screen_defiers("outcome", predictor_ids=preds, year="auto",
                               min_n=10, top=5, data_dir=td)
            self.assertEqual([r["entity"] for r in u["over"]],
                             [r["entity"] for r in d["over"][:5]])
            self.assertEqual([r["entity"] for r in u["under"]],
                             [r["entity"] for r in d["under"][:5]])

    def test_injected_defiers_surface(self):
        """The known over-/under-performers top the universe scan's defier lists."""
        with tempfile.TemporaryDirectory() as td:
            iso = _fixture(td)
            u = screen_universe("outcome", predictor_ids=["driver", "p2"],
                                year="auto", min_n=10, top=5, data_dir=td)
            self.assertEqual(u["over"][0]["entity"], iso[0])
            self.assertGreater(u["over"][0]["residual_z"], 0)
            self.assertEqual(u["under"][0]["entity"], iso[1])
            self.assertLess(u["under"][0]["residual_z"], 0)


class TestUniverseReversals(unittest.TestCase):

    def test_reversals_filtered_to_the_outcome(self):
        """Only reversals whose pair INCLUDES the outcome are surfaced, and they match the
        outcome-touching subset screen_reversals_all finds. Each carries its dimension."""
        with tempfile.TemporaryDirectory() as td:
            # A textbook pooled-vs-within(year) Simpson's reversal: within EACH year the
            # outcome rises with the predictor (+ slope), but the later year sits at lower
            # outcome / higher predictor, so POOLED the slope is negative.
            rows_out, rows_prd = [], []
            eid = 0
            for year, (xoff, yoff) in (("2000", (0, 100)), ("2010", (20, 0))):
                for i in range(15):
                    c = f"C{eid:03d}"; eid += 1
                    x = float(xoff + i)
                    y = x + yoff
                    rows_prd.append([c, f"N_{c}", year, f"{x}"])
                    rows_out.append([c, f"N_{c}", year, f"{y}"])
            _write_csv(td, "predictor", ["iso3", "country", "year", "predictor"], rows_prd)
            _write_csv(td, "outcome", ["iso3", "country", "year", "outcome"], rows_out)

            u = screen_universe("outcome", predictor_ids=["predictor"], year="auto",
                                min_n=10, top=5, data_dir=td)
            self.assertNotIn("error", u, u.get("error"))
            # Every surfaced reversal touches the outcome and is tagged with a dimension.
            for rev in u["reversals"]:
                self.assertIn("outcome", rev["pair"])
                self.assertIn("dimension", rev)
            # It is the same outcome-touching set screen_reversals_all produces.
            all_rev = screen_reversals_all(min_n=10, data_dir=td)
            touching = sum(1 for res in all_rev["by_dimension"].values()
                           for rec in res["records"] if "outcome" in rec["pair"])
            self.assertEqual(len(u["reversals"]), touching)
            self.assertGreaterEqual(touching, 1)  # the engineered year reversal is found


class TestUniverseGracefulDegradation(unittest.TestCase):

    def test_underdetermined_fit_still_returns_structure(self):
        """Too few sources to fit (k >= n-1) -> NOT an error: candidates/over/under empty,
        the fit error is carried in candidates_error, and reversals still ran."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(5)]
            _series(td, "outcome", {iso[i]: float(i) for i in range(5)})
            for j in range(6):
                _series(td, f"p{j}",
                        {iso[i]: float((i * (j + 1)) % 5) for i in range(5)})
            u = screen_universe("outcome",
                                predictor_ids=[f"p{j}" for j in range(6)],
                                year="2020", min_n=3, data_dir=td)
            self.assertEqual(u["mode"], "universe")     # not an error record
            self.assertEqual(u["candidates"], [])
            self.assertIsNotNone(u["candidates_error"])
            self.assertEqual(u["over"], [])
            self.assertEqual(u["under"], [])
            self.assertIn("reversals", u)               # reversal scan still present

    def test_missing_outcome_is_an_error(self):
        """An unresolvable outcome id IS a hard error (the only error path)."""
        with tempfile.TemporaryDirectory() as td:
            _series(td, "a", {f"C{i:03d}": float(i) for i in range(30)})
            _series(td, "b", {f"C{i:03d}": float(i * 2) for i in range(30)})
            u = screen_universe("nope", predictor_ids=["a", "b"], data_dir=td)
            self.assertIn("error", u)


class TestUniverseJsonShape(unittest.TestCase):

    def test_json_serializable_with_expected_keys(self):
        with tempfile.TemporaryDirectory() as td:
            _fixture(td)
            u = screen_universe("outcome", predictor_ids=["driver", "p2"],
                                year="auto", min_n=10, data_dir=td)
            blob = json.loads(json.dumps(u))
            for key in ("mode", "outcome", "year", "n", "predictors_used", "model",
                        "candidates", "over", "under", "reversals",
                        "reversal_dimensions", "warnings"):
                self.assertIn(key, blob)
            self.assertEqual(blob["mode"], "universe")


if __name__ == "__main__":
    unittest.main()
