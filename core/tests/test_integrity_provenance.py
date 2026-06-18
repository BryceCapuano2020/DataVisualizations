#!/usr/bin/env python3
"""Regression tests for the per-visual provenance audit-stamp verification.

A visual MAY carry `provenance` = {columns: [...], n: int} — the dataset columns a chart
encodes and its contributing row count — which is surfaced to READERS for per-chart
auditability. The integrity gate (core/integrity._check_provenance_per_visual) makes those
numbers trustworthy the same recompute-by-construction way it certifies every other stat:

  1. provenance.columns ⊆ the declared columns of the visual's dataset (fatal otherwise).
  2. provenance.n == the dataset's shipped row count, i.e. len(rows) — the EXACT quantity the
     builder stamps (provenance = {..., "n": len(ds["rows"])}) and the gate reads via
     _row_count (fatal otherwise).
  3. A visual WITHOUT provenance is unaffected (provenance stays optional).

These tests pin all four behaviours and confirm a builder-produced bundle passes by
construction (no false positive).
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


def _bundle(provenance=None, include_provenance=True):
    """A minimal bundle: one dataset (3 rows, columns region/value) and one visual on it.

    When include_provenance is True the visual carries the given provenance (defaulting to a
    CORRECT stamp: columns ⊆ declared, n == len(rows)). When False the visual carries no
    provenance at all (the still-optional case)."""
    ds = {
        "id": "ds1",
        "columns": [{"name": "region", "type": "string"}, {"name": "value", "type": "number"}],
        "rows": [{"region": r, "value": v} for r, v in (("a", 1), ("b", 2), ("c", 3))],
    }
    vis = {"id": "v1", "dataset_id": "ds1", "caption": "c", "vega_lite": {}}
    if include_provenance:
        if provenance is None:
            provenance = {"columns": ["region", "value"], "n": 3}
        vis["provenance"] = provenance
    return {"datasets": [ds], "visuals": [vis]}


def _provenance_findings(findings):
    return [f for f in findings if f.check == "provenance-consistency"]


class TestProvenanceConsistency(unittest.TestCase):
    def test_correct_provenance_passes(self):
        """A visual whose provenance columns are all real and n == len(rows) raises nothing."""
        findings = integrity.run_integrity_checks(_bundle())
        self.assertEqual(
            _provenance_findings(findings), [],
            "correct provenance (columns ⊆ declared, n == len(rows)) must pass clean",
        )

    def test_tampered_n_is_fatal(self):
        """provenance.n that disagrees with the shipped row count is a fatal finding."""
        findings = integrity.run_integrity_checks(
            _bundle(provenance={"columns": ["region", "value"], "n": 99})
        )
        prov = _provenance_findings(findings)
        self.assertEqual(len(prov), 1, "a tampered provenance.n must raise exactly one finding")
        self.assertTrue(prov[0].is_fatal(), "a provenance.n mismatch must be fatal")

    def test_fabricated_column_is_fatal(self):
        """A provenance.columns entry absent from the dataset's declared columns is fatal."""
        findings = integrity.run_integrity_checks(
            _bundle(provenance={"columns": ["region", "not_a_column"], "n": 3})
        )
        prov = _provenance_findings(findings)
        self.assertEqual(len(prov), 1, "a fabricated provenance column must raise one finding")
        self.assertTrue(prov[0].is_fatal(), "a fabricated provenance column must be fatal")

    def test_visual_without_provenance_unaffected(self):
        """A visual carrying no provenance object triggers nothing (still optional)."""
        findings = integrity.run_integrity_checks(_bundle(include_provenance=False))
        self.assertEqual(
            _provenance_findings(findings), [],
            "a visual without provenance must not trip the provenance check",
        )

    def test_severity_registered_fatal(self):
        """The finding code is registered fatal in the SEVERITY policy table."""
        self.assertEqual(integrity.SEVERITY.get("provenance-consistency"), "fatal")


class TestBuilderBundlePassesByConstruction(unittest.TestCase):
    def test_builder_produced_bundle_has_no_provenance_findings(self):
        """A bundle produced by core.bundle_builder stamps provenance = {columns ⊆ declared,
        n == len(rows)} on every visual (the same len(rows)/declared-columns notions this
        gate uses), so the gate must accept it with NO provenance finding (no false positive).

        Built catalog-independently via add_fresh_dataset + public chart builders — the same
        choke point (add_visual) that stamps provenance in production."""
        from core.bundle_builder import BundleBuilder

        b = BundleBuilder("prov-bystruction", "Provenance by construction", "dek",
                          topic_tags=["x"])
        cols = [
            {"name": "country", "type": "string"},
            {"name": "region", "type": "string"},
            {"name": "gdp_per_capita", "type": "number"},
            {"name": "life_expectancy", "type": "number"},
            {"name": "population", "type": "number"},
        ]
        rows = [
            {"country": "A", "region": "North", "gdp_per_capita": 1000.0,
             "life_expectancy": 60.0, "population": 5.0},
            {"country": "B", "region": "North", "gdp_per_capita": 2000.0,
             "life_expectancy": 65.0, "population": 9.0},
            {"country": "C", "region": "South", "gdp_per_capita": 4000.0,
             "life_expectancy": 70.0, "population": 3.0},
            {"country": "D", "region": "South", "gdp_per_capita": 8000.0,
             "life_expectancy": 75.0, "population": 12.0},
            {"country": "E", "region": "East", "gdp_per_capita": 16000.0,
             "life_expectancy": 80.0, "population": 7.0},
        ]
        ds = b.add_fresh_dataset(
            "world", cols, rows,
            source_url="https://example.org/data.csv",
            publisher="Example", license="CC-BY",
        )
        b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                      caption="GDP lines up with longer lives here.",
                      stats_from=("gdp_per_capita", "life_expectancy"))
        b.add_bubble(ds, x="gdp_per_capita", y="life_expectancy", size="population",
                     caption="Three measures at once.")
        bundle = b.build()

        findings = integrity.run_integrity_checks(bundle)
        prov = _provenance_findings(findings)
        self.assertEqual(
            prov, [],
            f"a builder-produced bundle must pass provenance by construction; got {prov!r}",
        )
        # And every visual the builder emitted actually carries a provenance stamp to verify.
        stamped = [v for v in bundle.get("visuals", []) if isinstance(v.get("provenance"), dict)]
        self.assertEqual(len(stamped), len(bundle["visuals"]),
                         "builder must stamp provenance on every visual")


if __name__ == "__main__":
    unittest.main()
