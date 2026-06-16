#!/usr/bin/env python3
"""Tests for catalog/screen.py's --defiers mode (Mode 4): the entities that most defy the
certified joint multivariate fit (largest |residual_z|).

Pure-stdlib unittest, no network. CSV fixtures in a tempdir passed via data_dir= (mirrors
test_screen.py / test_screen_multivariate.py). Fixtures are engineered so ONE entity is a
known large over-performer and ONE a known under-performer; the rest follow the model.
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

from catalog.screen import screen_defiers, screen_outcome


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
    """outcome = 5*driver (+ small deterministic noise), with C000 a large OVER-performer
    and C001 a large UNDER-performer. p2 is an unrelated extra predictor for breadth.
    Returns the iso list."""
    iso = [f"C{i:03d}" for i in range(n)]
    driver = {iso[i]: float((i * 3) % 17) for i in range(n)}
    onoise = [((i * 7) % 11) - 5 for i in range(n)]
    outcome = {iso[i]: 5.0 * driver[iso[i]] + onoise[i] for i in range(n)}
    outcome[iso[0]] += over_bump      # known over-performer
    outcome[iso[1]] -= under_bump     # known under-performer
    p2 = {iso[i]: float((i * 5) % 7) for i in range(n)}
    _series(td, "driver", driver)
    _series(td, "p2", p2)
    _series(td, "outcome", outcome)
    return iso


class TestDefiersRanking(unittest.TestCase):

    def test_over_and_under_performer_top_the_lists(self):
        """The injected over-performer tops `over` (residual_z > 0); the under-performer
        tops `under` (residual_z < 0); and one of them tops |residual_z| overall."""
        with tempfile.TemporaryDirectory() as td:
            iso = _fixture(td)
            res = screen_defiers("outcome", predictor_ids=["driver", "p2"],
                                 year="auto", min_n=10, top=5, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))

            self.assertEqual(res["over"][0]["entity"], iso[0])
            self.assertGreater(res["over"][0]["residual_z"], 0)
            self.assertEqual(res["under"][0]["entity"], iso[1])
            self.assertLess(res["under"][0]["residual_z"], 0)

            # The biggest |residual_z| is one of the two injected defiers.
            top_defier = res["defiers"][0]["entity"]
            self.assertIn(top_defier, (iso[0], iso[1]))
            # Labels are attached from the country column.
            self.assertEqual(res["over"][0]["label"], f"Name_{iso[0]}")

    def test_residual_sign_matches_actual_minus_predicted(self):
        """residual sign is internally consistent: actual - predicted == residual, and the
        over-performer's actual exceeds its predicted (under-performer's is below)."""
        with tempfile.TemporaryDirectory() as td:
            iso = _fixture(td)
            res = screen_defiers("outcome", predictor_ids=["driver", "p2"],
                                 year="auto", min_n=10, data_dir=td)
            by_ent = {d["entity"]: d for d in res["defiers"]}
            over = by_ent[iso[0]]
            under = by_ent[iso[1]]
            self.assertAlmostEqual(over["actual"] - over["predicted"],
                                   over["residual"], places=9)
            self.assertGreater(over["residual"], 0)
            self.assertLess(under["residual"], 0)


class TestDefiersDeterminism(unittest.TestCase):

    def test_same_fixture_same_ranking(self):
        """The same fixture yields the identical defier ranking (entity order + z's)."""
        with tempfile.TemporaryDirectory() as td:
            _fixture(td)
            a = screen_defiers("outcome", predictor_ids=["driver", "p2"],
                               year="auto", min_n=10, data_dir=td)
            b = screen_defiers("outcome", predictor_ids=["driver", "p2"],
                               year="auto", min_n=10, data_dir=td)
            self.assertEqual([d["entity"] for d in a["defiers"]],
                             [d["entity"] for d in b["defiers"]])
            self.assertEqual([round(d["residual_z"], 9) for d in a["defiers"]],
                             [round(d["residual_z"], 9) for d in b["defiers"]])


class TestDefiersModelReuse(unittest.TestCase):

    def test_model_matches_screen_outcome(self):
        """No drift: the model sub-dict screen_defiers reports equals what screen_outcome
        reports on the SAME data (same r2, same per-predictor beta_std/partial_r/vif)."""
        with tempfile.TemporaryDirectory() as td:
            _fixture(td)
            preds = ["driver", "p2"]
            d = screen_defiers("outcome", predictor_ids=preds, year="auto",
                               min_n=10, data_dir=td)
            o = screen_outcome("outcome", predictor_ids=preds, year="auto",
                               min_n=10, data_dir=td)
            self.assertAlmostEqual(d["model"]["r2"], o["r2"], places=12)
            self.assertEqual(d["model"]["k"], o["k"])
            # Per-predictor numbers line up field-for-field.
            o_by = {r["predictor_id"]: r for r in o["ranked"]}
            # screen_outcome keys ranked by predictor_id; defiers keys model by FIELD.
            for field, mp in d["model"]["predictors"].items():
                # field == dataset id here (no transform renaming for raw single col).
                self.assertIn(field, o_by)
                self.assertEqual(mp["beta_std"], o_by[field]["beta_std"])
                self.assertEqual(mp["partial_r"], o_by[field]["partial_r"])
                self.assertEqual(mp["vif"], o_by[field]["vif"])


class TestDefiersGuards(unittest.TestCase):

    def test_underdetermined_returns_error_not_crash(self):
        """k >= n-1 predictors -> a graceful error record, never a raise."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(5)]
            _series(td, "outcome", {iso[i]: float(i) for i in range(5)})
            for j in range(6):
                _series(td, f"p{j}",
                        {iso[i]: float((i * (j + 1)) % 5) for i in range(5)})
            res = screen_defiers("outcome",
                                 predictor_ids=[f"p{j}" for j in range(6)],
                                 year="2020", min_n=3, data_dir=td)
            self.assertIn("error", res)

    def test_missing_outcome_returns_error(self):
        with tempfile.TemporaryDirectory() as td:
            _series(td, "a", {f"C{i:03d}": float(i) for i in range(30)})
            _series(td, "b", {f"C{i:03d}": float(i * 2) for i in range(30)})
            res = screen_defiers("nope", predictor_ids=["a", "b"], data_dir=td)
            self.assertIn("error", res)


class TestDefiersJsonShape(unittest.TestCase):

    def test_json_serializable_with_expected_keys(self):
        with tempfile.TemporaryDirectory() as td:
            _fixture(td)
            res = screen_defiers("outcome", predictor_ids=["driver", "p2"],
                                 year="auto", min_n=10, data_dir=td)
            blob = json.loads(json.dumps(res))
            for key in ("mode", "outcome", "year", "n", "model",
                        "predictors_used", "defiers", "over", "under", "warnings"):
                self.assertIn(key, blob)
            self.assertEqual(blob["mode"], "defiers")
            rec = blob["defiers"][0]
            for key in ("entity", "label", "actual", "predicted",
                        "residual", "residual_z"):
                self.assertIn(key, rec)


if __name__ == "__main__":
    unittest.main()
