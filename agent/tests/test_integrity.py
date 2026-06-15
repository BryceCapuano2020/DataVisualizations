#!/usr/bin/env python3
"""Tests for agent/integrity.py — the statistical-integrity gate.

Run from the repo root with either:

    python3 -m unittest discover -s agent
    python3 -m unittest agent.tests.test_integrity

Covers: _pearson correctness; explicit-linkage recompute pass; recompute fatal on
a >0.02 mismatch; fatal when pearson_r is present but unverifiable (missing linkage,
absent/non-numeric columns); the legacy heuristic escalation to fatal; row-vs-catalog
provenance mismatch detection; and that all four schema/examples pass the gate via
submit.py --dry-run --strict.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

# Make agent/ importable (so `import integrity`) and the repo root importable.
_HERE = os.path.dirname(os.path.abspath(__file__))
_AGENT_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_AGENT_DIR)
for p in (_AGENT_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import integrity  # noqa: E402

EXAMPLES_DIR = os.path.join(_REPO_ROOT, "schema", "examples")
EXAMPLE_FILES = [
    "example-story.json",
    "example-story-annotated.json",
    "comparison-story.json",
    "map-comparison-story.json",
]


# ---------------------------------------------------------------------------
# Bundle fixture builders.
# ---------------------------------------------------------------------------

def _dataset(ds_id, columns, rows, derived_from=None):
    ds = {
        "id": ds_id,
        "columns": columns,
        "rows": rows,
        "source_url": "https://example.org/" + ds_id,
        "publisher": "Example",
        "license": "CC BY 4.0",
        "retrieved_at": "2026-06-14T00:00:00Z",
    }
    if derived_from:
        ds["derived_from"] = derived_from
        ds["methodology_note"] = "inner join on key"
    return ds


def _bundle_with_stats(rows, stats, derived_from=("a", "b")):
    """A minimal bundle whose visual carries `stats`, plotting a derived dataset
    'joined' built from the given rows. Includes expectation/robustness so only the
    stat checks under test fire."""
    cols = [
        {"name": "country", "type": "string"},
        {"name": "x", "type": "number"},
        {"name": "y", "type": "number"},
    ]
    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "Readers expect no relationship.",
        "finding": "There is one.",
        "datasets": [
            _dataset("a", [{"name": "country", "type": "string"}, {"name": "x", "type": "number"}],
                     [{"country": r["country"], "x": r["x"]} for r in rows]),
            _dataset("b", [{"name": "country", "type": "string"}, {"name": "y", "type": "number"}],
                     [{"country": r["country"], "y": r["y"]} for r in rows]),
            _dataset("joined", cols, rows, derived_from=list(derived_from)),
        ],
        "visuals": [{
            "id": "v1", "dataset_id": "joined", "caption": "scatter",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
            "stats": stats,
        }],
        "articles": [],
    }


# Ten paired points with a known correlation.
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


def _true_r(rows, ca="x", cb="y"):
    xs = [r[ca] for r in rows]
    ys = [r[cb] for r in rows]
    return integrity._pearson(xs, ys)


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


# ---------------------------------------------------------------------------
# _pearson correctness.
# ---------------------------------------------------------------------------

class TestPearson(unittest.TestCase):
    def test_perfect_positive(self):
        self.assertAlmostEqual(integrity._pearson([1, 2, 3, 4], [2, 4, 6, 8]), 1.0, places=9)

    def test_perfect_negative(self):
        self.assertAlmostEqual(integrity._pearson([1, 2, 3, 4], [8, 6, 4, 2]), -1.0, places=9)

    def test_matches_manual_formula(self):
        xs = [r["x"] for r in _ROWS]
        ys = [r["y"] for r in _ROWS]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        sy = math.sqrt(sum((y - my) ** 2 for y in ys))
        cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        self.assertAlmostEqual(integrity._pearson(xs, ys), cov / (sx * sy), places=12)

    def test_constant_column_is_none(self):
        self.assertIsNone(integrity._pearson([5, 5, 5], [1, 2, 3]))

    def test_too_few_points_is_none(self):
        self.assertIsNone(integrity._pearson([1, 2], [3, 4]))


# ---------------------------------------------------------------------------
# Explicit-linkage recompute.
# ---------------------------------------------------------------------------

class TestExplicitRecompute(unittest.TestCase):
    def _stats(self, r, **extra):
        s = {"relationship": "correlation", "pearson_r": r,
             "source_dataset_id": "joined", "value_columns": ["x", "y"],
             "robustness": "log-x ok"}
        s.update(extra)
        return s

    def test_passes_when_r_matches(self):
        r = round(_true_r(_ROWS), 4)
        bundle = _bundle_with_stats(_ROWS, self._stats(r, n=len(_ROWS)))
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_passes_within_tolerance(self):
        r = round(_true_r(_ROWS) + 0.015, 4)  # inside 0.02
        bundle = _bundle_with_stats(_ROWS, self._stats(r, n=len(_ROWS)))
        self.assertEqual(_fatals(integrity.run_integrity_checks(bundle)), [])

    def test_fatal_on_mismatch_over_tolerance(self):
        r = round(_true_r(_ROWS) - 0.5, 4)  # well past 0.02
        bundle = _bundle_with_stats(_ROWS, self._stats(r, n=len(_ROWS)))
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_fatal_when_value_columns_absent_from_dataset(self):
        s = {"relationship": "correlation", "pearson_r": 0.99,
             "source_dataset_id": "joined", "value_columns": ["x", "nope"],
             "robustness": "n/a"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_fatal_when_source_dataset_unresolved(self):
        s = {"relationship": "correlation", "pearson_r": 0.99,
             "source_dataset_id": "ghost", "value_columns": ["x", "y"],
             "robustness": "n/a"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_fatal_when_column_non_numeric(self):
        rows = [dict(r) for r in _ROWS]
        rows[0]["y"] = "not-a-number"
        s = self._stats(round(_true_r(_ROWS), 4))
        bundle = _bundle_with_stats(rows, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_fatal_when_value_columns_missing_entirely(self):
        # pearson_r present, partial linkage (only source id) -> stat-linkage fatal.
        s = {"relationship": "correlation", "pearson_r": 0.5,
             "source_dataset_id": "joined", "robustness": "n/a"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_fatal_when_n_disagrees_with_pairs(self):
        r = round(_true_r(_ROWS), 4)
        bundle = _bundle_with_stats(_ROWS, self._stats(r, n=999))
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))


# ---------------------------------------------------------------------------
# Legacy heuristic fallback (no explicit linkage) — escalated to fatal.
# ---------------------------------------------------------------------------

class TestHeuristicFallback(unittest.TestCase):
    def test_no_linkage_no_n_is_fatal(self):
        s = {"relationship": "correlation", "pearson_r": 0.5, "robustness": "x"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-unverifiable", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_heuristic_recompute_passes_when_unique_two_numeric_cols(self):
        # 'joined' has exactly two numeric cols (x, y) and n unique row count -> the
        # heuristic recomputes and passes when r is correct.
        r = round(_true_r(_ROWS), 4)
        s = {"relationship": "correlation", "pearson_r": r, "n": len(_ROWS),
             "robustness": "x"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_heuristic_recompute_fatal_on_mismatch(self):
        r = round(_true_r(_ROWS) - 0.5, 4)
        s = {"relationship": "correlation", "pearson_r": r, "n": len(_ROWS),
             "robustness": "x"}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))


# ---------------------------------------------------------------------------
# Row-vs-catalog provenance.
# ---------------------------------------------------------------------------

class TestRowProvenance(unittest.TestCase):
    def setUp(self):
        # Redirect the module's catalog paths at a temp catalog with a known CSV.
        self._tmp = tempfile.TemporaryDirectory()
        data_dir = os.path.join(self._tmp.name, "data")
        os.makedirs(data_dir)
        self._orig_manifest = integrity._CATALOG_MANIFEST
        self._orig_data = integrity._CATALOG_DATA_DIR
        manifest_path = os.path.join(self._tmp.name, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump({"datasets": [{"id": "co2-per-capita"}]}, f)
        with open(os.path.join(data_dir, "co2-per-capita.csv"), "w", encoding="utf-8") as f:
            f.write("iso3,m49,country,year,co2_per_capita\n")
            f.write("USA,840,United States,2020,13.0\n")
            f.write("FRA,250,France,2020,4.5\n")
        integrity._CATALOG_MANIFEST = manifest_path
        integrity._CATALOG_DATA_DIR = data_dir

    def tearDown(self):
        integrity._CATALOG_MANIFEST = self._orig_manifest
        integrity._CATALOG_DATA_DIR = self._orig_data
        self._tmp.cleanup()

    def _bundle(self, rows):
        cols = [{"name": "iso3", "type": "string"}, {"name": "year", "type": "number"},
                {"name": "co2_per_capita", "type": "number"}]
        return {
            "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
            "status": "draft", "published_at": None,
            "datasets": [{
                "id": "co2-per-capita", "columns": cols, "rows": rows,
                "source_url": "https://ourworldindata.org/x", "publisher": "OWID",
                "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
            }],
            "visuals": [{
                "id": "v1", "dataset_id": "co2-per-capita", "caption": "c",
                "vega_lite": {"mark": "bar",
                              "encoding": {"x": {"field": "iso3"},
                                           "y": {"field": "co2_per_capita"}}},
            }],
            "articles": [],
        }

    def test_faithful_rows_pass(self):
        rows = [{"iso3": "USA", "year": 2020, "co2_per_capita": 13.0},
                {"iso3": "FRA", "year": 2020, "co2_per_capita": 4.5}]
        findings = integrity.run_integrity_checks(self._bundle(rows))
        prov = [f for f in findings if f.check.startswith("row-provenance")]
        self.assertEqual(prov, [], msg=[repr(f) for f in prov])

    def test_altered_value_is_fatal(self):
        rows = [{"iso3": "USA", "year": 2020, "co2_per_capita": 99.0}]  # fabricated
        findings = integrity.run_integrity_checks(self._bundle(rows))
        self.assertIn("row-provenance", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_unknown_key_is_fatal(self):
        rows = [{"iso3": "ZZZ", "year": 2020, "co2_per_capita": 1.0}]  # not in catalog
        findings = integrity.run_integrity_checks(self._bundle(rows))
        self.assertIn("row-provenance", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_missing_catalog_csv_is_warn_not_fatal(self):
        os.remove(os.path.join(integrity._CATALOG_DATA_DIR, "co2-per-capita.csv"))
        rows = [{"iso3": "USA", "year": 2020, "co2_per_capita": 13.0}]
        findings = integrity.run_integrity_checks(self._bundle(rows))
        checks = _checks(findings)
        self.assertIn("row-provenance-unverifiable", checks)
        self.assertEqual(_fatals(findings), [])


# ---------------------------------------------------------------------------
# All four shipped examples pass submit.py --dry-run --strict.
# ---------------------------------------------------------------------------

class TestExamplesPassGate(unittest.TestCase):
    def test_each_example_exits_zero(self):
        submit = os.path.join(_AGENT_DIR, "submit.py")
        for name in EXAMPLE_FILES:
            path = os.path.join(EXAMPLES_DIR, name)
            with self.subTest(example=name):
                proc = subprocess.run(
                    [sys.executable, submit, "--dry-run", "--strict", path],
                    capture_output=True, text=True,
                )
                self.assertEqual(
                    proc.returncode, 0,
                    msg=f"{name} did not pass --dry-run --strict:\n"
                        f"{proc.stdout}\n{proc.stderr}",
                )


if __name__ == "__main__":
    unittest.main()
