#!/usr/bin/env python3
"""Tests for the structure-first integrity certifications in agent/integrity.py:

  * Residuals-as-subject — a derived dataset shipping per-entity predicted/residual/
    residual_z alongside a multivariate model badge. The gate recomputes them from the
    SAME shipped rows the model fit on (catalog.derive.residuals_from_rows) and FAILS on
    any element-wise mismatch.
  * Typology — a derived dataset shipping a deterministic `cluster` label per row. The
    gate recomputes the clustering (catalog.derive.cluster_entities) from the shipped
    feature columns and FAILS unless the shipped labels are the SAME PARTITION
    (same_partition; label names are arbitrary).

Both are built by actually CALLING the derive cores so the happy paths are genuine
(match-by-construction), then a value is tampered to prove the gate bites.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402
from catalog.derive import (  # noqa: E402
    multi_regress, residuals_from_rows, cluster_entities,
)


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


# ---------------------------------------------------------------------------
# Residuals-as-subject.
# ---------------------------------------------------------------------------

# A small, non-degenerate single-year panel: y = 3 + 2*a - 1*b over 12 entities.
_RES_X = [(i, (i * 7) % 5) for i in range(12)]
_RES_ISOS = [f"C{i:02d}" for i in range(12)]


def _residuals_csvs(td):
    import csv as _csv

    def w(eid, headers, rows):
        with open(os.path.join(td, f"{eid}.csv"), "w", newline="", encoding="utf-8") as f:
            wr = _csv.writer(f)
            wr.writerow(headers)
            wr.writerows(rows)

    w("outcome", ["iso3", "yv"],
      [[iso, 3.0 + 2.0 * a - 1.0 * b] for iso, (a, b) in zip(_RES_ISOS, _RES_X)])
    w("x1", ["iso3", "x1v"], [[iso, a] for iso, (a, b) in zip(_RES_ISOS, _RES_X)])
    w("x2", ["iso3", "x2v"], [[iso, b] for iso, (a, b) in zip(_RES_ISOS, _RES_X)])


def _build_residuals_bundle(tamper=None):
    """Build a bundle whose visual carries a model badge AND whose derived dataset ships
    predicted/residual/residual_z computed by residuals_from_rows on the same rows.
    `tamper(model, rows, cols)` may mutate the shipped residuals/badge to test the gate."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        _residuals_csvs(td)
        res = multi_regress("outcome", ["x1", "x2"], data_dir=td, log_skewed=False)
    assert res is not None
    s = res["stats"]
    pf = res["predictor_fields"]          # ["x1", "x2"]
    outcome_field = res["outcome_field"]  # "outcome"
    rows = [dict(r) for r in res["rows"]]

    # Build the model's clean rows + specs exactly as the gate would, then compute the
    # residuals via the shared core and attach predicted/residual/residual_z to each row.
    specs = [(f, s["predictors"][f]["transform"]) for f in pf]
    clean = [{c: float(r[c]) for c in [outcome_field] + pf} for r in rows]
    rr = residuals_from_rows(clean, outcome_field, specs)
    assert rr is not None
    for r, resid in zip(rows, rr["residuals"]):
        r["predicted"] = resid["predicted"]
        r["residual"] = resid["residual"]
        r["residual_z"] = resid["residual_z"]

    cols = [_column("iso3", "string"), _column(outcome_field)]
    cols += [_column(f) for f in pf]
    cols += [_column("predicted"), _column("residual"), _column("residual_z")]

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

    def _ds(ds_id, columns, drows, derived_from=None):
        d = {"id": ds_id, "columns": columns, "rows": drows,
             "source_url": "https://example.org/" + ds_id, "publisher": "Example",
             "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z"}
        if derived_from:
            d["derived_from"] = derived_from
            d["methodology_note"] = "regression residuals"
        return d

    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "Readers expect no relationship.",
        "finding": "Some entities defy the model.",
        "datasets": [
            _ds("joined", cols, rows, derived_from=["outcome", "x1"]),
            _ds("outcome", [_column("iso3", "string"), _column("yv")],
                [{"iso3": r["iso3"], "yv": r[outcome_field]} for r in rows]),
            _ds("x1", [_column("iso3", "string"), _column("x1v")],
                [{"iso3": r["iso3"], "x1v": r["x1"]} for r in rows]),
        ],
        "visuals": [{
            "id": "v1", "dataset_id": "joined", "caption": "residual subject",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "x1"},
                                       "y": {"field": "residual"}}},
            "stats": stats,
        }],
        "articles": [],
    }


class TestResidualsSubject(unittest.TestCase):
    def test_genuine_residuals_pass(self):
        bundle = _build_residuals_bundle()
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_tampered_residual_fails(self):
        def tamper(model, rows, cols):
            rows[0]["residual"] += 5.0  # far past the abs+rel tolerance
        findings = integrity.run_integrity_checks(_build_residuals_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_tampered_predicted_fails(self):
        def tamper(model, rows, cols):
            rows[3]["predicted"] += 2.5
        findings = integrity.run_integrity_checks(_build_residuals_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_tampered_residual_z_fails(self):
        def tamper(model, rows, cols):
            rows[5]["residual_z"] += 1.0  # well past MODEL_TOLERANCE
        findings = integrity.run_integrity_checks(_build_residuals_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_non_numeric_residual_fails(self):
        def tamper(model, rows, cols):
            rows[2]["residual_z"] = "n/a"
        findings = integrity.run_integrity_checks(_build_residuals_bundle(tamper))
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_structure_core_source_reports_shared_import(self):
        self.assertIn("catalog.derive", integrity.structure_core_source())


# ---------------------------------------------------------------------------
# Typology (deterministic clustering).
# ---------------------------------------------------------------------------

# Two well-separated blobs of entities across 2 features (so the deterministic
# clustering is unambiguous and reproducible).
def _typology_rows():
    rows = []
    # Cluster L (low) and cluster H (high), 6 each.
    for i in range(6):
        rows.append({"entity": f"L{i}", "f1": 1.0 + 0.1 * i, "f2": 2.0 + 0.1 * i})
    for i in range(6):
        rows.append({"entity": f"H{i}", "f1": 20.0 + 0.1 * i, "f2": 25.0 + 0.1 * i})
    return rows


def _build_typology_bundle(label_fn=None, derived=True, include_cluster=True):
    """Build a bundle with a (by default derived) dataset whose `cluster` column is the
    deterministic partition of f1/f2. `label_fn(i, labels)` overrides the shipped label
    for row i. Set derived=False or include_cluster=False to test conservative detection."""
    rows = _typology_rows()
    feature_specs = [("f1", "raw"), ("f2", "raw")]
    k = 2
    cl = cluster_entities(rows, feature_specs, k)
    assert cl is not None
    labels = cl["labels"]

    drows = []
    for i, r in enumerate(rows):
        nr = {"entity": r["entity"], "f1": r["f1"], "f2": r["f2"]}
        if include_cluster:
            nr["cluster"] = label_fn(i, labels) if label_fn else labels[i]
        drows.append(nr)

    cols = [_column("entity", "string"), _column("f1"), _column("f2")]
    if include_cluster:
        cols.append(_column("cluster"))

    ds = {"id": "typology", "columns": cols, "rows": drows,
          "source_url": "https://example.org/typology", "publisher": "Example",
          "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z"}
    if derived:
        ds["derived_from"] = ["f1src", "f2src"]
        ds["methodology_note"] = "deterministic clustering"

    return {
        "slug": "t", "title": "T", "dek": "d.", "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "expectation": "We expected no clear groups.",
        "finding": "There are two distinct types.",
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": "typology", "caption": "two types",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "f1"}, "y": {"field": "f2"}}},
        }],
        "articles": [],
    }


class TestTypology(unittest.TestCase):
    def test_genuine_partition_passes(self):
        bundle = _build_typology_bundle()
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_relabeled_equivalent_partition_passes(self):
        # Swap the label NAMES (0<->1): same partition, must still pass (permutation-invariant).
        def relabel(i, labels):
            return {0: 1, 1: 0}.get(labels[i], labels[i])
        bundle = _build_typology_bundle(label_fn=relabel)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_permuted_entity_breaks_partition_fails(self):
        # Move exactly one entity into the other cluster -> no longer the deterministic
        # partition -> fatal. (Pick an index whose flip cannot be undone by relabeling.)
        def corrupt(i, labels):
            if i == 0:
                # Flip row 0 to the opposite label; row 1 keeps the original, so the two
                # low-blob rows now disagree -> not the same partition under any relabeling.
                return 1 - labels[0]
            return labels[i]
        bundle = _build_typology_bundle(label_fn=corrupt)
        findings = integrity.run_integrity_checks(bundle)
        self.assertIn("stat-verification", _checks(findings))
        self.assertTrue(_fatals(findings))

    def test_non_derived_with_cluster_not_flagged(self):
        # A non-derived dataset is ignored even with a cluster column and 2 features.
        bundle = _build_typology_bundle(derived=False)
        findings = integrity.run_integrity_checks(bundle)
        self.assertNotIn("stat-verification", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])

    def test_derived_without_cluster_not_flagged(self):
        # A derived dataset with no cluster column is ignored.
        bundle = _build_typology_bundle(include_cluster=False)
        findings = integrity.run_integrity_checks(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in findings])
        # And specifically no typology finding was emitted at all.
        self.assertNotIn("stat-verification", _checks(findings))


if __name__ == "__main__":
    unittest.main()
