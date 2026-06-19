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
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402

EXAMPLES_DIR = os.path.join(_REPO_ROOT, "schema", "examples")
EXAMPLE_FILES = [
    "example-story.json",
    "example-story-annotated.json",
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

    def _bundle_with_m49(self, rows):
        """Bundle whose shipped columns include m49, so m49 becomes a join key and
        a blank m49 exercises the key-normalization path."""
        cols = [{"name": "iso3", "type": "string"}, {"name": "m49", "type": "string"},
                {"name": "year", "type": "number"},
                {"name": "co2_per_capita", "type": "number"}]
        b = self._bundle(rows)
        b["datasets"][0]["columns"] = cols
        return b

    def test_blank_m49_territory_passes_provenance(self):
        """A territory with no UN M49 code ships a blank m49 that matches the
        catalog CSV's own blank m49 cell — the blank key component must NOT cause a
        false row-provenance failure (defense-in-depth for entities Fix A leaves
        unmapped)."""
        # Catalog CSV: a row whose m49 cell is blank (no code for this entity).
        with open(os.path.join(integrity._CATALOG_DATA_DIR, "co2-per-capita.csv"),
                  "w", encoding="utf-8") as f:
            f.write("iso3,m49,country,year,co2_per_capita\n")
            f.write("USA,840,United States,2020,13.0\n")
            f.write("ZZZ,,Madeup Territory,2020,2.0\n")  # blank m49 cell
        # Shipped row has a blank m49 for the same entity.
        rows = [{"iso3": "ZZZ", "m49": "", "year": 2020, "co2_per_capita": 2.0}]
        findings = integrity.run_integrity_checks(self._bundle_with_m49(rows))
        prov = [f for f in findings if f.check.startswith("row-provenance")]
        self.assertEqual(prov, [], msg=[repr(f) for f in prov])

    def test_none_m49_matches_blank_catalog_cell(self):
        """A shipped row whose m49 is None (not just "") must still match a blank
        catalog cell — None and "" are normalized identically in the key tuple."""
        with open(os.path.join(integrity._CATALOG_DATA_DIR, "co2-per-capita.csv"),
                  "w", encoding="utf-8") as f:
            f.write("iso3,m49,country,year,co2_per_capita\n")
            f.write("ZZZ,,Madeup Territory,2020,2.0\n")
        rows = [{"iso3": "ZZZ", "m49": None, "year": 2020, "co2_per_capita": 2.0}]
        findings = integrity.run_integrity_checks(self._bundle_with_m49(rows))
        prov = [f for f in findings if f.check.startswith("row-provenance")]
        self.assertEqual(prov, [], msg=[repr(f) for f in prov])


# ---------------------------------------------------------------------------
# All four shipped examples pass submit.py --dry-run --strict.
# ---------------------------------------------------------------------------

class TestExamplesPassGate(unittest.TestCase):
    def test_each_example_exits_zero(self):
        submit = os.path.join(_REPO_ROOT, "agents", "journalist", "submit.py")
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


# ---------------------------------------------------------------------------
# Regression (model) badge recompute & certify.
# ---------------------------------------------------------------------------

from catalog.derive import multi_regress  # noqa: E402


# A small, non-degenerate panel: outcome y driven by x1 (+) and x2 (-), 12 entities,
# single year so the cross-section/pooled paths coincide.
_MODEL_X = [(i, (i * 7) % 5) for i in range(12)]
_MODEL_ISOS = [f"C{i:02d}" for i in range(12)]


def _model_csvs(td):
    import csv as _csv

    def w(eid, headers, rows):
        with open(os.path.join(td, f"{eid}.csv"), "w", newline="", encoding="utf-8") as f:
            wr = _csv.writer(f)
            wr.writerow(headers)
            wr.writerows(rows)

    w("outcome", ["iso3", "yv"],
      [[iso, 3.0 + 2.0 * a - 1.0 * b] for iso, (a, b) in zip(_MODEL_ISOS, _MODEL_X)])
    w("x1", ["iso3", "x1v"], [[iso, a] for iso, (a, b) in zip(_MODEL_ISOS, _MODEL_X)])
    w("x2", ["iso3", "x2v"], [[iso, b] for iso, (a, b) in zip(_MODEL_ISOS, _MODEL_X)])


def _build_model_bundle(tamper=None):
    """Build a bundle whose visual carries a CORRECT model badge computed via
    multi_regress from the shipped rows. `tamper` mutates the badge to test the gate."""
    with tempfile.TemporaryDirectory() as td:
        _model_csvs(td)
        res = multi_regress("outcome", ["x1", "x2"], data_dir=td, log_skewed=False)
    assert res is not None
    s = res["stats"]
    pf = res["predictor_fields"]            # ["x1", "x2"]
    outcome_field = res["outcome_field"]    # "outcome"

    # The shipped dataset's rows carry the raw joined columns (iso3, outcome, x1, x2).
    rows = res["rows"]
    cols = [{"name": "iso3", "type": "string"},
            {"name": outcome_field, "type": "number"}]
    cols += [{"name": f, "type": "number"} for f in pf]

    model = {
        "outcome": outcome_field,
        "predictors": [
            {"name": f,
             "beta_std": round(s["predictors"][f]["beta_std"], 6),
             "partial_r": round(s["predictors"][f]["partial_r"], 6),
             "transform": s["predictors"][f]["transform"],
             "vif": s["predictors"][f]["vif"]}
            for f in pf
        ],
        "r2": round(s["r2"], 6),
        "adj_r2": round(s["adj_r2"], 6),
        "n": s["n"],
        "pooled": s["pooled"],
    }
    if tamper:
        tamper(model, rows, cols)

    stats = {"relationship": "regression", "model": model,
             "source_dataset_id": "joined", "n": model["n"]}

    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "Readers expect no relationship.",
        "finding": "There is one.",
        "datasets": [
            _dataset("joined", cols, rows, derived_from=["outcome", "x1"]),
            _dataset("outcome", [{"name": "iso3", "type": "string"},
                                 {"name": "yv", "type": "number"}],
                     [{"iso3": r["iso3"], "yv": r[outcome_field]} for r in rows]),
            _dataset("x1", [{"name": "iso3", "type": "string"},
                            {"name": "x1v", "type": "number"}],
                     [{"iso3": r["iso3"], "x1v": r["x1"]} for r in rows]),
        ],
        "visuals": [{
            "id": "v1", "dataset_id": "joined", "caption": "regression",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "x1"}, "y": {"field": outcome_field}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestModelBadge(unittest.TestCase):

    def test_correct_model_passes(self):
        bundle = _build_model_bundle()
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_tampered_beta_std_fails(self):
        def tamper(model, rows, cols):
            model["predictors"][0]["beta_std"] += 0.5
        findings = integrity.run_integrity_checks(_build_model_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_tampered_r2_fails(self):
        def tamper(model, rows, cols):
            model["r2"] = max(0.0, min(1.0, model["r2"] - 0.4))
        findings = integrity.run_integrity_checks(_build_model_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_tampered_partial_r_fails(self):
        def tamper(model, rows, cols):
            model["predictors"][1]["partial_r"] = 0.5  # true is ~ -1.0
        findings = integrity.run_integrity_checks(_build_model_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_dropped_predictor_column_fails(self):
        # Remove x2 from the shipped rows AND declared columns -> column absent.
        def tamper(model, rows, cols):
            cols[:] = [c for c in cols if c["name"] != "x2"]
            for r in rows:
                r.pop("x2", None)
        findings = integrity.run_integrity_checks(_build_model_bundle(tamper))
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_wrong_n_fails(self):
        def tamper(model, rows, cols):
            model["n"] = model["n"] + 3
        findings = integrity.run_integrity_checks(_build_model_bundle(tamper))
        # n no longer matches the recomputed row count -> stat-linkage fatal.
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_regression_relationship_without_model_fails(self):
        bundle = _build_model_bundle()
        bundle["visuals"][0]["stats"].pop("model")
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_missing_source_dataset_id_fails(self):
        bundle = _build_model_bundle()
        bundle["visuals"][0]["stats"].pop("source_dataset_id")
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_model_core_source_reports_shared_import(self):
        # The recompute must use the shared derive core, not a replica (badge-match by
        # construction). If this is unavailable the gate would fail every model badge.
        self.assertIn("catalog.derive", integrity.model_core_source())


class TestBivariateBackwardCompat(unittest.TestCase):
    def test_existing_pearson_badge_still_passes(self):
        # A pre-existing bivariate correlation badge (no model) is unaffected by the
        # model-badge additions and still verifies clean.
        r = round(_true_r(_ROWS), 4)
        s = {"relationship": "correlation", "pearson_r": r,
             "source_dataset_id": "joined", "value_columns": ["x", "y"],
             "robustness": "log-x ok", "n": len(_ROWS)}
        bundle = _bundle_with_stats(_ROWS, s)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])


# ---------------------------------------------------------------------------
# Finding A: a non-integer n must be a finding EVERYWHERE — the provenance and the
# correlation/model/decomposition paths must reject a fractional n instead of
# silently truncating it (int(3.9)==3), matching the strict isinstance(int) guard
# the concentration/period_return/categorical/historical_percentile paths use.
# ---------------------------------------------------------------------------


def _checks_at(findings, check):
    return [f for f in findings if f.check == check]


def _bundle_with_provenance(n, *, rows=None):
    """Minimal bundle whose visual carries a provenance audit stamp (n + columns)
    over a 2-row dataset. n is supplied as-is so a fractional n can be tested."""
    rows = rows if rows is not None else [
        {"iso3": "USA", "co2_per_capita": 13.0},
        {"iso3": "FRA", "co2_per_capita": 4.5},
    ]
    cols = [{"name": "iso3", "type": "string"},
            {"name": "co2_per_capita", "type": "number"}]
    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "datasets": [{
            "id": "d1", "columns": cols, "rows": rows,
            "source_url": "https://example.org/d1", "publisher": "Example",
            "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
        }],
        "visuals": [{
            "id": "v1", "dataset_id": "d1", "caption": "c",
            "vega_lite": {"mark": "bar",
                          "encoding": {"x": {"field": "iso3"},
                                       "y": {"field": "co2_per_capita"}}},
            "provenance": {"columns": ["iso3", "co2_per_capita"], "n": n},
        }],
        "articles": [],
    }


class TestProvenanceFractionalN(unittest.TestCase):
    def test_clean_integer_n_passes(self):
        findings = integrity.run_integrity_checks(_bundle_with_provenance(2))
        self.assertEqual(_checks_at(findings, "provenance-consistency"), [],
                         msg=[repr(f) for f in findings])

    def test_fractional_n_is_a_finding(self):
        # n=1.9 truncates to 1 under int() and would have falsely "passed" a 2-row
        # dataset before the fix; now it is a fatal provenance-consistency finding.
        findings = integrity.run_integrity_checks(_bundle_with_provenance(1.9))
        prov = _checks_at(findings, "provenance-consistency")
        self.assertTrue(prov, msg=[repr(f) for f in findings])
        self.assertTrue(all(f.is_fatal() for f in prov))

    def test_fractional_n_equal_to_count_is_still_a_finding(self):
        # Even a float numerically equal to the row count (2.0) is rejected: an audit
        # row count must be an integer, not a float that merely happens to be whole.
        findings = integrity.run_integrity_checks(_bundle_with_provenance(2.0))
        self.assertTrue(_checks_at(findings, "provenance-consistency"),
                        msg=[repr(f) for f in findings])


class TestStatsFractionalN(unittest.TestCase):
    """The correlation (explicit + heuristic-derived), model, and decomposition n
    checks must reject a non-integer n the same way."""

    def test_explicit_correlation_clean_integer_n_passes(self):
        r = round(_true_r(_ROWS), 4)
        s = {"relationship": "correlation", "pearson_r": r,
             "source_dataset_id": "joined", "value_columns": ["x", "y"],
             "robustness": "log-x ok", "n": len(_ROWS)}
        findings = integrity.run_integrity_checks(_bundle_with_stats(_ROWS, s))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_explicit_correlation_fractional_n_is_fatal(self):
        # n=9.9 over 10 pairs truncates to 9 and would NOT have equalled 10 either —
        # but a fractional n must be rejected on its own terms, not by accident of the
        # equality check. (Picks a fractional value that truncates to the true count.)
        r = round(_true_r(_ROWS), 4)
        s = {"relationship": "correlation", "pearson_r": r,
             "source_dataset_id": "joined", "value_columns": ["x", "y"],
             "robustness": "log-x ok", "n": 10.9}  # int() -> 10 == pair count
        findings = integrity.run_integrity_checks(_bundle_with_stats(_ROWS, s))
        self.assertIn("stat-linkage", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_heuristic_derived_fractional_n_is_a_finding(self):
        # No explicit linkage, no pearson_r: only the legacy n-vs-derived check runs.
        # n=10.0 would int()-match the 10-row 'joined' dataset and pass silently before
        # the fix; now the non-integer is flagged.
        s = {"relationship": "correlation", "n": 10.0, "robustness": "x"}
        findings = integrity.run_integrity_checks(_bundle_with_stats(_ROWS, s))
        nc = _checks_at(findings, "n-consistency")
        self.assertTrue(nc, msg=[repr(f) for f in findings])

    def test_heuristic_derived_integer_n_still_passes(self):
        s = {"relationship": "correlation", "n": len(_ROWS), "robustness": "x"}
        findings = integrity.run_integrity_checks(_bundle_with_stats(_ROWS, s))
        self.assertEqual(_checks_at(findings, "n-consistency"), [],
                         msg=[repr(f) for f in findings])


# ---------------------------------------------------------------------------
# Finding B: a catalog dataset keyed by series_id+date (the fred_series grain) is
# now aligned cell-for-cell instead of slipping out the "unverifiable" warn escape
# hatch. The warn now fires only when there is LITERALLY no alignable key column.
# ---------------------------------------------------------------------------


class TestFredSeriesRowProvenance(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        data_dir = os.path.join(self._tmp.name, "data")
        os.makedirs(data_dir)
        self._orig_manifest = integrity._CATALOG_MANIFEST
        self._orig_data = integrity._CATALOG_DATA_DIR
        manifest_path = os.path.join(self._tmp.name, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump({"datasets": [{"id": "fred-nasdaqcom"}]}, f)
        with open(os.path.join(data_dir, "fred-nasdaqcom.csv"), "w", encoding="utf-8") as f:
            f.write("series_id,date,value\n")
            f.write("NASDAQCOM,2020-01-02,9092.19\n")
            f.write("NASDAQCOM,2020-01-03,9020.77\n")
        integrity._CATALOG_MANIFEST = manifest_path
        integrity._CATALOG_DATA_DIR = data_dir

    def tearDown(self):
        integrity._CATALOG_MANIFEST = self._orig_manifest
        integrity._CATALOG_DATA_DIR = self._orig_data
        self._tmp.cleanup()

    def _bundle(self, rows):
        cols = [{"name": "series_id", "type": "string"},
                {"name": "date", "type": "string"},
                {"name": "value", "type": "number"}]
        return {
            "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
            "status": "draft", "published_at": None,
            "datasets": [{
                "id": "fred-nasdaqcom", "columns": cols, "rows": rows,
                "source_url": "https://fred.stlouisfed.org/series/NASDAQCOM",
                "publisher": "FRED", "license": "Public domain",
                "retrieved_at": "2026-06-14T00:00:00Z",
            }],
            "visuals": [{
                "id": "v1", "dataset_id": "fred-nasdaqcom", "caption": "c",
                "vega_lite": {"mark": "line",
                              "encoding": {"x": {"field": "date"},
                                           "y": {"field": "value"}}},
            }],
            "articles": [],
        }

    def test_faithful_fred_rows_pass_without_unverifiable_warn(self):
        # The honest case: real (series_id, date) keys align and values match — so the
        # dataset is now CHECKED (no false fatal) and does NOT emit the can't-align warn.
        rows = [{"series_id": "NASDAQCOM", "date": "2020-01-02", "value": 9092.19},
                {"series_id": "NASDAQCOM", "date": "2020-01-03", "value": 9020.77}]
        findings = integrity.run_integrity_checks(self._bundle(rows))
        self.assertEqual(_checks_at(findings, "row-provenance-unverifiable"), [],
                         msg=[repr(f) for f in findings])
        self.assertEqual(_checks_at(findings, "row-provenance"), [],
                         msg=[repr(f) for f in findings])

    def test_altered_fred_value_is_now_fatal(self):
        # Before the fix this slipped through as an "unverifiable" warn; now the
        # series_id+date alignment catches the tampered value as fatal.
        rows = [{"series_id": "NASDAQCOM", "date": "2020-01-02", "value": 99999.0}]
        findings = integrity.run_integrity_checks(self._bundle(rows))
        self.assertIn("row-provenance", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_invented_fred_date_is_fatal(self):
        rows = [{"series_id": "NASDAQCOM", "date": "1999-12-31", "value": 1.0}]
        findings = integrity.run_integrity_checks(self._bundle(rows))
        self.assertIn("row-provenance", _checks(findings))
        self.assertTrue(_fatals(findings))


if __name__ == "__main__":
    unittest.main()
