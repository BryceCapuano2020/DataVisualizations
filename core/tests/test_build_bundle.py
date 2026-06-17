#!/usr/bin/env python3
"""Tests for agent/build_bundle.py — the bundle builder.

Run from the repo root with either:

    python3 -m unittest discover -s agent
    python3 -m unittest agent.tests.test_build_bundle

Covers the builder's load-bearing promises:
  * verbatim values — a catalog value with many decimals is shipped EXACT (a rounded
    copy would fail row-provenance at 1e-6; we assert the shipped value round-trips);
  * auto-filled stats — n and pearson_r match an INDEPENDENT _pearson over the shipped
    rows, and value_columns / source_dataset_id are populated correctly;
  * build() output structure — required top-level fields, derived_from + methodology_note
    on the join, a stats block with the right linkage;
  * END-TO-END: a builder bundle passes submit.py --dry-run --strict, the integrity gate,
    and render_lint.py --strict on the REAL validators over REAL materialised catalog data.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

# Make core/ and the repo root importable (so `from core import ...` resolves).
_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import bundle_builder as build_bundle  # noqa: E402
from core import bundle_size  # noqa: E402
from core.bundle_builder import BundleBuilder  # noqa: E402
from catalog.join import _pearson  # noqa: E402

# Two materialised catalog series with a strong cross-section in 2018.
_ID_A = "life-expectancy"
_ID_B = "gdp-per-capita"
_YEAR = 2018
_COL_A = "life_expectancy"
_COL_B = "gdp_per_capita"

_HAS_DATA = os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{_ID_A}.csv")) and \
    os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{_ID_B}.csv"))


def _build_real():
    """A small but complete real cross-section bundle via the builder."""
    b = BundleBuilder(
        slug="wealth-and-longevity-2018",
        title="The price of years",
        dek="In 2018, richer countries lived longer — but the curve flattens fast.",
        topic_tags=["health", "economy"],
    )
    b.set_finding("Across countries in 2018, national income tracks how long people live.")
    b.set_expectation("Richer countries should live longer, with sharply diminishing returns.")
    ds = b.add_derived_join(_ID_A, _ID_B, year=_YEAR)
    b.add_scatter(
        ds, x=_COL_B, y=_COL_A,
        x_title="GDP per capita (int-$)", y_title="Life expectancy (years)",
        caption=("Across the countries observed in 2018, higher GDP per capita lines up "
                 "with longer lives (Pearson r computed from the shipped rows)."),
        stats_from=(_COL_B, _COL_A),
        tooltip=[{"field": "country", "type": "nominal"}],
    )
    return b, ds


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestVerbatimValues(unittest.TestCase):
    def test_catalog_values_shipped_exact_not_rounded(self):
        """A high-precision catalog value is shipped EXACT; a 2dp round would diverge."""
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A, year=_YEAR)
        ds = b._dataset(_ID_A)   # inspect the dataset directly (no visual needed yet)

        # Read the same value straight from the catalog CSV and assert byte-equal float.
        headers, raw = build_bundle._read_catalog_csv(_ID_A)
        raw_2018 = {r["iso3"]: r for r in raw if r.get("year") == str(_YEAR)}
        # Find a row whose value has >2 decimals — a round would break 1e-6 provenance.
        picked = None
        for row in ds["rows"]:
            cat_val = raw_2018[row["iso3"]][_COL_A]
            if "." in cat_val and len(cat_val.split(".")[1]) > 2:
                picked = (row, float(cat_val))
                break
        self.assertIsNotNone(picked, "expected a multi-decimal catalog value to test")
        shipped_row, exact = picked
        self.assertEqual(shipped_row[_COL_A], exact)            # verbatim
        self.assertNotEqual(round(exact, 2), exact)             # rounding WOULD change it

    def test_join_rows_carry_verbatim_floats(self):
        b, ds = _build_real()
        bundle = b.build()
        derived = next(d for d in bundle["datasets"] if d["id"] == ds)
        # Spot-check that join values match the catalog source exactly.
        _, raw_a = build_bundle._read_catalog_csv(_ID_A)
        cat_a = {r["iso3"]: r for r in raw_a if r.get("year") == str(_YEAR)}
        for row in derived["rows"][:10]:
            self.assertEqual(row[_COL_A], float(cat_a[row["iso3"]][_COL_A]))


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestAutoStats(unittest.TestCase):
    def test_n_and_r_match_independent_pearson(self):
        b, ds = _build_real()
        bundle = b.build()
        vis = bundle["visuals"][0]
        stats = vis["stats"]
        derived = next(d for d in bundle["datasets"] if d["id"] == ds)

        # Independently recompute over the shipped rows.
        xs, ys = [], []
        for r in derived["rows"]:
            a, b_ = r.get(_COL_B), r.get(_COL_A)
            if isinstance(a, (int, float)) and isinstance(b_, (int, float)):
                xs.append(float(a))
                ys.append(float(b_))
        self.assertEqual(stats["n"], len(xs))
        self.assertAlmostEqual(stats["pearson_r"], round(_pearson(xs, ys), 4), places=4)

    def test_value_columns_and_source_populated(self):
        b, ds = _build_real()
        stats = b.build()["visuals"][0]["stats"]
        self.assertEqual(stats["relationship"], "correlation")
        self.assertEqual(stats["value_columns"], [_COL_B, _COL_A])
        self.assertEqual(stats["source_dataset_id"], ds)
        self.assertEqual(len(stats["value_columns"]), 2)
        self.assertIn("robustness", stats)            # auto-filled from join diagnostics

    def test_n_equals_recomputed_pair_count(self):
        """stats.n must equal the count of CLEAN numeric pairs (integrity's rule)."""
        b, ds = _build_real()
        bundle = b.build()
        derived = next(d for d in bundle["datasets"] if d["id"] == ds)
        clean = sum(
            1 for r in derived["rows"]
            if isinstance(r.get(_COL_A), (int, float)) and isinstance(r.get(_COL_B), (int, float))
        )
        self.assertEqual(bundle["visuals"][0]["stats"]["n"], clean)

    def test_bad_stats_column_raises_at_build_not_silently(self):
        b, ds = _build_real()
        with self.assertRaises(ValueError):
            b.add_scatter(ds, x=_COL_B, y=_COL_A, caption="c",
                          stats_from=(_COL_B, "country"))   # country is non-numeric


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestBuildStructure(unittest.TestCase):
    def test_top_level_required_fields(self):
        bundle = _build_real()[0].build()
        for k in ("slug", "title", "dek", "topic_tags", "status",
                  "published_at", "datasets", "visuals", "articles"):
            self.assertIn(k, bundle)
        self.assertIsNone(bundle["published_at"])
        self.assertGreaterEqual(len(bundle["datasets"]), 1)
        self.assertGreaterEqual(len(bundle["visuals"]), 1)

    def test_derived_dataset_carries_provenance(self):
        b, ds = _build_real()
        bundle = b.build()
        derived = next(d for d in bundle["datasets"] if d["id"] == ds)
        self.assertEqual(derived["derived_from"], [_ID_A, _ID_B])
        self.assertTrue(derived["methodology_note"].strip())
        # Parents are auto-shipped so derived_from resolves.
        ids = {d["id"] for d in bundle["datasets"]}
        self.assertIn(_ID_A, ids)
        self.assertIn(_ID_B, ids)

    def test_scatter_spec_has_no_inline_data(self):
        """Ordinary charts must NOT set vega_lite.data (renderer injects the rows)."""
        vis = _build_real()[0].build()["visuals"][0]
        self.assertNotIn("data", vis["vega_lite"])
        self.assertEqual(vis["vega_lite"]["mark"]["type"], "circle")

    def test_catalog_dataset_idempotent(self):
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A)
        b.add_catalog_dataset(_ID_A)
        self.assertEqual(sum(1 for d in b._datasets if d["id"] == _ID_A), 1)

    def test_write_and_to_json_roundtrip(self):
        b = _build_real()[0]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            path = fh.name
        try:
            b.write(path)
            with open(path) as fh:
                on_disk = json.load(fh)
            self.assertEqual(on_disk, json.loads(b.to_json()))
        finally:
            os.unlink(path)


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestScaffoldingParentTrimming(unittest.TestCase):
    """The 2-MiB-cap fix: scaffolding parents default-trim to the story year; a parent
    pre-added full is preserved; a real year conflict is surfaced loudly."""

    def _rows(self, b, ds_id):
        return len(b._dataset(ds_id)["rows"])

    def test_year_conflict_guard_raises_on_conflicting_years(self):
        """Two NON-None years for the same id is a real conflict -> ValueError (closes the
        old silent-overwrite where the second add was ignored)."""
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A, year=2017)
        with self.assertRaises(ValueError) as cm:
            b.add_catalog_dataset(_ID_A, year=2018)
        msg = str(cm.exception)
        self.assertIn("2017", msg)
        self.assertIn("2018", msg)
        self.assertIn("pre-add", msg)
        # The first add is untouched (single year), not overwritten.
        self.assertEqual(self._rows(b, _ID_A),
                         len([r for r in build_bundle._read_catalog_csv(_ID_A)[1]
                              if r.get("year") == "2017"]))

    def test_same_year_readd_is_idempotent_noop(self):
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A, year=2018)
        n = self._rows(b, _ID_A)
        b.add_catalog_dataset(_ID_A, year=2018)  # no-op
        self.assertEqual(sum(1 for d in b._datasets if d["id"] == _ID_A), 1)
        self.assertEqual(self._rows(b, _ID_A), n)

    def test_preadded_full_parent_is_preserved_when_helper_requests_a_year(self):
        """An agent who pre-adds a parent FULL (year=None) for a trend beat keeps the full
        panel even though the helper later requests a single year (full covers that year)."""
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_B)                  # FULL panel, pre-added
        full_rows = self._rows(b, _ID_B)
        b.add_derived_join(_ID_A, _ID_B, year=_YEAR)  # helper requests _ID_B for one year
        # The pre-added full panel is preserved (NOT trimmed) — superset wins, no conflict.
        self.assertEqual(self._rows(b, _ID_B), full_rows)
        self.assertGreater(full_rows,
                           len([r for r in build_bundle._read_catalog_csv(_ID_B)[1]
                                if r.get("year") == str(_YEAR)]))

    def test_explicit_year_preserved_over_later_full_request(self):
        """Existing add is year=Y; a later year=None (full) request keeps the year=Y add."""
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A, year=_YEAR)
        n = self._rows(b, _ID_A)
        b.add_catalog_dataset(_ID_A)  # full request -> kept as the earlier single-year add
        self.assertEqual(self._rows(b, _ID_A), n)

    def test_helper_default_trims_scaffolding_parent_to_story_year(self):
        """add_derived_join trims its auto-added parents to the story year by default, so a
        scaffolding parent ships only that year's rows (small bundle)."""
        b, ds = _build_real()  # add_derived_join(_ID_A, _ID_B, year=_YEAR)
        year_rows_a = len([r for r in build_bundle._read_catalog_csv(_ID_A)[1]
                           if r.get("year") == str(_YEAR)])
        year_rows_b = len([r for r in build_bundle._read_catalog_csv(_ID_B)[1]
                           if r.get("year") == str(_YEAR)])
        self.assertEqual(self._rows(b, _ID_A), year_rows_a)
        self.assertEqual(self._rows(b, _ID_B), year_rows_b)
        # And the trimmed parents are STRICTLY smaller than their full panels.
        self.assertLess(year_rows_a, len(build_bundle._read_catalog_csv(_ID_A)[1]))

    def test_trimmed_parent_keeps_blank_key_cell_verbatim(self):
        """A blank m49 cell is shipped as "" (not None), so it round-trips to the catalog's
        own blank cell for the integrity row-provenance key."""
        b = BundleBuilder("s", "t", "d", topic_tags=["x"])
        b.add_catalog_dataset(_ID_A, year=_YEAR)
        ds = b._dataset(_ID_A)
        if "m49" not in {c["name"] for c in ds["columns"]}:
            self.skipTest("dataset has no m49 column")
        for row in ds["rows"]:
            self.assertNotEqual(row.get("m49"), None,
                                "blank key cell must ship as '' not None")


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestBuildSizeGuard(unittest.TestCase):
    """build() fails just under the server's 2 MiB cap with an actionable message naming
    the largest datasets, instead of letting the agent hit a mystery HTTP 413."""

    def test_oversized_bundle_raises_with_helpful_message(self):
        b, _ = _build_real()
        # Monkeypatch the soft limit DOWN so we trip the guard on a normal small bundle
        # rather than constructing a real 2 MiB payload.
        orig = bundle_size.SOFT_BUNDLE_BYTES
        bundle_size.SOFT_BUNDLE_BYTES = 64
        try:
            with self.assertRaises(ValueError) as cm:
                b.build()
        finally:
            bundle_size.SOFT_BUNDLE_BYTES = orig
        msg = str(cm.exception)
        self.assertIn("MiB", msg)
        self.assertIn("POST cap", msg)
        self.assertIn("year=", msg)
        # Names a real shipped dataset id as one of the largest.
        shipped_ids = {d["id"] for d in b._datasets}
        self.assertTrue(any(repr(i) in msg for i in shipped_ids),
                        "message should name a largest dataset by id")

    def test_normal_bundle_under_limit_builds(self):
        b, _ = _build_real()
        bundle = b.build()  # must NOT raise
        size = len(bundle_size.compact_bytes(bundle))
        self.assertLessEqual(size, bundle_size.SOFT_BUNDLE_BYTES)

    def test_largest_datasets_orders_by_bytes(self):
        b, _ = _build_real()
        ranked = bundle_size.largest_datasets(b._datasets, top=2)
        self.assertLessEqual(len(ranked), 2)
        if len(ranked) == 2:
            self.assertGreaterEqual(ranked[0][2], ranked[1][2])  # bytes descending


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestEndToEndAgainstRealValidators(unittest.TestCase):
    """The invariant: a builder bundle passes the REAL gates on the first try."""

    @classmethod
    def setUpClass(cls):
        b, _ = _build_real()
        fd, cls.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        b.write(cls.path)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.path):
            os.unlink(cls.path)

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, *args, self.path],
            cwd=_REPO_ROOT, capture_output=True, text=True,
        )

    def test_submit_dry_run_strict_exits_zero(self):
        r = self._run("agents/journalist/submit.py", "--dry-run", "--strict")
        self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
        self.assertIn("VALIDATION PASSED", r.stdout)
        self.assertIn("Clean — no statistical-integrity findings", r.stdout)

    def test_integrity_gate_clean_under_strict(self):
        from core import integrity
        with open(self.path) as fh:
            bundle = json.load(fh)
        findings = integrity.run_integrity_checks(bundle)
        fatal = [f for f in findings if f.is_fatal(strict=True)]
        self.assertEqual(fatal, [], msg=[repr(f) for f in fatal])

    def test_render_lint_strict_exits_zero(self):
        r = self._run("core/render_lint.py", "--strict")
        self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
