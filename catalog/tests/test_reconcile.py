#!/usr/bin/env python3
"""Tests for catalog/reconcile.py.

Pure-stdlib unittest. The canonical universe is INJECTED via table= so tests are
offline and deterministic (no classifications.json dependency). The CLI exit policy is
asserted via the factored-out exit_code() and a subprocess smoke for the real path.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.reconcile import (
    EXACT, OVERRIDE, FUZZY, AMBIGUOUS, UNMATCHED,
    normalize, reconcile, load_names, exit_code, main,
)

# A small canonical universe shaped like iso3_table(): {iso3: {country, ...}}.
TABLE = {
    "USA": {"country": "United States"},
    "GBR": {"country": "United Kingdom"},
    "FRA": {"country": "France"},
    "DEU": {"country": "Germany"},
    "RUS": {"country": "Russia"},
    "AUS": {"country": "Australia"},
    "AUT": {"country": "Austria"},
    "CIV": {"country": "Cote d'Ivoire"},
}


class TestNormalize(unittest.TestCase):
    def test_folds_accents_punct_case_whitespace(self):
        self.assertEqual(normalize("  Côte d'Ivoire "), "cote d ivoire")
        self.assertEqual(normalize("United  States"), "united states")


class TestExact(unittest.TestCase):
    def test_exact_name_and_code(self):
        res = reconcile(["France", "usa", "United Kingdom"], table=TABLE)
        self.assertEqual(res.mapping["France"], "FRA")
        self.assertEqual(res.mapping["usa"], "USA")       # iso3 code, case-insensitive
        self.assertEqual(res.mapping["United Kingdom"], "GBR")
        self.assertEqual({m.bucket for m in res.matches}, {EXACT})
        self.assertFalse(res.needs_review)

    def test_accent_folded_exact(self):
        res = reconcile(["cote d'ivoire"], table=TABLE)
        self.assertEqual(res.matches[0].bucket, EXACT)
        self.assertEqual(res.mapping["cote d'ivoire"], "CIV")


class TestOverride(unittest.TestCase):
    def test_override_precedence_and_reported(self):
        # England has no canonical entry; USSR isn't a country — overrides resolve both.
        res = reconcile(
            ["England", "USSR", "France"],
            overrides={"England": "GBR", "USSR": "RUS"},
            table=TABLE,
        )
        self.assertEqual(res.mapping["England"], "GBR")
        self.assertEqual(res.mapping["USSR"], "RUS")
        self.assertEqual({m.name for m in res.override}, {"England", "USSR"})
        # France is still exact, not overridden.
        self.assertEqual(res.matches[2].bucket, EXACT)
        self.assertFalse(res.needs_review)

    def test_override_wins_over_exact(self):
        res = reconcile(["France"], overrides={"France": "USA"}, table=TABLE)
        self.assertEqual(res.matches[0].bucket, OVERRIDE)
        self.assertEqual(res.mapping["France"], "USA")

    def test_override_unknown_iso3_reported(self):
        res = reconcile(["Narnia"], overrides={"Narnia": "ZZZ"}, table=TABLE)
        m = res.override[0]
        self.assertEqual(m.iso3, "ZZZ")
        self.assertIsNone(m.country)  # flagged as not-in-universe in the report


class TestFuzzy(unittest.TestCase):
    def test_confident_fuzzy_suggestion(self):
        # 'Germny' is a typo of Germany — one confident near-match, no rival.
        res = reconcile(["Germny"], table=TABLE)
        m = res.matches[0]
        self.assertEqual(m.bucket, FUZZY)
        self.assertEqual(m.iso3, "DEU")
        self.assertGreaterEqual(m.score, res.threshold)
        # FUZZY alone does NOT trigger review.
        self.assertFalse(res.needs_review)
        self.assertEqual(exit_code(res), 0)


class TestAmbiguous(unittest.TestCase):
    def test_two_close_candidates(self):
        # 'Austr' sits between Australia and Austria — a near-tie the tool won't call.
        res = reconcile(["Austr"], threshold=0.5, table=TABLE)
        m = res.matches[0]
        self.assertEqual(m.bucket, AMBIGUOUS)
        self.assertIsNone(m.iso3)
        cand_codes = {c.iso3 for c in m.candidates}
        self.assertTrue({"AUS", "AUT"} <= cand_codes)
        self.assertTrue(res.needs_review)
        self.assertEqual(exit_code(res), 1)


class TestUnmatched(unittest.TestCase):
    def test_nothing_above_floor(self):
        res = reconcile(["Zzqqxabc"], table=TABLE)
        m = res.matches[0]
        self.assertEqual(m.bucket, UNMATCHED)
        self.assertIsNone(m.iso3)
        self.assertTrue(res.needs_review)
        self.assertEqual(exit_code(res), 1)


class TestCollapsed(unittest.TestCase):
    def test_two_names_one_iso3_detected(self):
        # Russia (exact) and USSR (override) both land on RUS -> collapsed.
        res = reconcile(
            ["Russia", "USSR"], overrides={"USSR": "RUS"}, table=TABLE)
        self.assertIn("RUS", res.collapsed)
        self.assertEqual(set(res.collapsed["RUS"]), {"Russia", "USSR"})

    def test_no_false_collapse(self):
        res = reconcile(["France", "Germany"], table=TABLE)
        self.assertEqual(res.collapsed, {})


class TestAsDict(unittest.TestCase):
    def test_json_serializable_with_buckets(self):
        res = reconcile(["France", "Zzqqxabc"], table=TABLE)
        d = res.as_dict()
        json.dumps(d)  # must serialize
        for b in (EXACT, OVERRIDE, FUZZY, AMBIGUOUS, UNMATCHED):
            self.assertIn(b, d["buckets"])
        self.assertTrue(d["needs_review"])


class TestLoadNames(unittest.TestCase):
    def test_newline_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "names.txt"
            p.write_text("France\n\n United Kingdom \nUSA\n", encoding="utf-8")
            self.assertEqual(load_names(p), ["France", "United Kingdom", "USA"])

    def test_json_list_of_scalars(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "n.json"
            p.write_text(json.dumps(["France", "USA"]), encoding="utf-8")
            self.assertEqual(load_names(p), ["France", "USA"])

    def test_json_rows_with_column(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ds.json"
            p.write_text(json.dumps({"rows": [
                {"team": "France", "v": 1}, {"team": "Brazil", "v": 2}]}),
                encoding="utf-8")
            self.assertEqual(load_names(p, column="team"), ["France", "Brazil"])

    def test_json_rows_missing_column_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ds.json"
            p.write_text(json.dumps([{"team": "France"}]), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_names(p)  # objects need --column


class TestCliExitCode(unittest.TestCase):
    """End-to-end CLI exit policy via subprocess on the REAL code path (uses the real
    iso3_table / classifications.json)."""

    def _run(self, names):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "names.txt"
            p.write_text("\n".join(names), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(_REPO_ROOT / "catalog" / "reconcile.py"), str(p)],
                capture_output=True, text=True)

    def test_clean_inputs_exit_zero(self):
        r = self._run(["France", "Germany", "USA"])
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unmatched_exits_nonzero(self):
        r = self._run(["Zzqqxabcdef"])
        self.assertEqual(r.returncode, 1, r.stderr)


class TestMainInProcess(unittest.TestCase):
    def test_main_returns_nonzero_on_unmatched(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "names.txt"
            p.write_text("France\nZzqqxabcdef\n", encoding="utf-8")
            self.assertEqual(main([str(p)]), 1)


if __name__ == "__main__":
    unittest.main()
