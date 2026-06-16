#!/usr/bin/env python3
"""Tests for catalog/screen.py's --typology mode (Mode 5): deterministic clustering of
entities into k distinct profiles from a set of feature datasets.

Pure-stdlib unittest, no network. CSV fixtures in a tempdir passed via data_dir=. The
partition is compared with derive.same_partition (cluster LABEL numbers are arbitrary —
only which entities group together is meaningful and certified).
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
    screen_typology, silhouette_verdict, _print_typology,
    _cluster_sizes, _is_nontrivial_partition,
    TYPOLOGY_MIN_CLUSTER_FRAC, TYPOLOGY_MIN_K_NONTRIVIAL,
)
from catalog.derive import same_partition


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _series(td, eid, values_by_iso, year="2020"):
    rows = [[iso, f"Name_{iso}", year, f"{v}"] for iso, v in values_by_iso.items()]
    _write_csv(td, eid, ["iso3", "country", "year", eid.replace("-", "_")], rows)


def _blobs(td, centers, per=12):
    """Write two feature series with `len(centers)` well-separated 2D blobs of `per`
    points each. Returns (iso_list, true_blob_index_per_iso)."""
    f1, f2 = {}, {}
    isos, truth = [], []
    idx = 0
    for b, (cx, cy) in enumerate(centers):
        for j in range(per):
            iso = f"C{idx:03d}"
            isos.append(iso)
            truth.append(b)
            # Small within-blob jitter, tiny vs the inter-center gap.
            f1[iso] = cx + (j % 3)
            f2[iso] = cy + (j % 4)
            idx += 1
    _series(td, "feat1", f1)
    _series(td, "feat2", f2)
    return isos, truth


class TestTypologyPartition(unittest.TestCase):

    def test_separable_blobs_recover_true_partition(self):
        """Three well-separated blobs -> the recovered partition equals the true one."""
        with tempfile.TemporaryDirectory() as td:
            isos, truth = _blobs(td, [(0, 0), (100, 100), (0, 100)], per=12)
            res = screen_typology(["feat1", "feat2"], k=3, year="auto",
                                  min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["k"], 3)
            labels = [res["labels_by_entity"][e] for e in isos]
            self.assertTrue(same_partition(labels, truth),
                            "recovered partition should match the true blobs")
            # Every entity is assigned and cluster sizes sum to n.
            self.assertEqual(sum(c["size"] for c in res["clusters"]), res["n"])

    def test_centroid_summary_in_raw_units(self):
        """The per-cluster centroid_summary is the RAW-unit per-feature mean, so a blob
        centered near (100,100) reports means near there."""
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100)], per=15)
            res = screen_typology(["feat1", "feat2"], k=2, year="auto",
                                  min_n=10, data_dir=td)
            means_f1 = sorted(c["centroid_summary"]["feat1"] for c in res["clusters"])
            self.assertLess(means_f1[0], 10)     # the (0,0) blob
            self.assertGreater(means_f1[1], 90)  # the (100,100) blob


class TestTypologyDeterminism(unittest.TestCase):

    def test_same_fixture_same_partition(self):
        with tempfile.TemporaryDirectory() as td:
            isos, _ = _blobs(td, [(0, 0), (60, 60), (0, 60)], per=12)
            a = screen_typology(["feat1", "feat2"], k=3, year="auto",
                                min_n=10, data_dir=td)
            b = screen_typology(["feat1", "feat2"], k=3, year="auto",
                                min_n=10, data_dir=td)
            la = [a["labels_by_entity"][e] for e in isos]
            lb = [b["labels_by_entity"][e] for e in isos]
            self.assertTrue(same_partition(la, lb))


class TestTypologyAutoK(unittest.TestCase):

    def test_silhouette_picks_separable_k(self):
        """With three crisp blobs the silhouette k-pick should land on k=3."""
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100), (0, 100)], per=14)
            res = screen_typology(["feat1", "feat2"], k=None, year="auto",
                                  min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["k_method"], "silhouette")
            self.assertEqual(res["k"], 3)
            self.assertIsNotNone(res["silhouette"])


class TestTypologyGuards(unittest.TestCase):

    def test_n_less_than_k_returns_error(self):
        with tempfile.TemporaryDirectory() as td:
            # Only 5 entities; ask for k=99 (and min_n small so n<k is the binding guard).
            iso = [f"C{i:03d}" for i in range(5)]
            _series(td, "feat1", {iso[i]: float(i) for i in range(5)})
            _series(td, "feat2", {iso[i]: float(i * 2) for i in range(5)})
            res = screen_typology(["feat1", "feat2"], k=99, year="auto",
                                  min_n=3, data_dir=td)
            self.assertIn("error", res)

    def test_too_few_features_returns_error(self):
        with tempfile.TemporaryDirectory() as td:
            _series(td, "feat1", {f"C{i:03d}": float(i) for i in range(30)})
            res = screen_typology(["feat1"], k=2, year="auto", min_n=10, data_dir=td)
            self.assertIn("error", res)

    def test_missing_feature_returns_error(self):
        with tempfile.TemporaryDirectory() as td:
            _series(td, "feat1", {f"C{i:03d}": float(i) for i in range(30)})
            res = screen_typology(["feat1", "nope"], k=2, year="auto",
                                  min_n=10, data_dir=td)
            self.assertIn("error", res)

    def test_min_n_filters_thin_cross_section(self):
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (50, 50)], per=5)   # n = 10
            res = screen_typology(["feat1", "feat2"], k=2, year="auto",
                                  min_n=20, data_dir=td)
            self.assertIn("error", res)
            self.assertIn("min_n", res["error"])


class TestTypologyJsonShape(unittest.TestCase):

    def test_json_serializable_with_expected_keys(self):
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100), (0, 100)], per=12)
            res = screen_typology(["feat1", "feat2"], k=3, year="auto",
                                  min_n=10, data_dir=td)
            blob = json.loads(json.dumps(res))
            for key in ("mode", "features", "year", "n", "k", "transforms",
                        "k_method", "silhouette", "clusters", "labels_by_entity"):
                self.assertIn(key, blob)
            self.assertEqual(blob["mode"], "typology")
            c = blob["clusters"][0]
            for key in ("cluster", "size", "members", "centroid_summary"):
                self.assertIn(key, c)


class TestSilhouetteVerdict(unittest.TestCase):
    """The shared silhouette -> verdict mapping (Kaufman–Rousseeuw bands) that both the CLI
    printer and build_bundle's methodology_note reuse."""

    def test_clear_separation_at_and_above_half(self):
        self.assertEqual(silhouette_verdict(0.50, "silhouette"), "clear separation")
        self.assertEqual(silhouette_verdict(0.83, "silhouette"), "clear separation")

    def test_moderate_separation_quarter_to_half(self):
        self.assertEqual(silhouette_verdict(0.25, "silhouette"), "moderate separation")
        self.assertEqual(silhouette_verdict(0.42, "silhouette"), "moderate separation")
        # Just under 0.50 is still moderate, not clear.
        self.assertEqual(silhouette_verdict(0.4999, "silhouette"), "moderate separation")

    def test_weak_separation_below_quarter(self):
        for s in (0.24, 0.05, 0.0):
            v = silhouette_verdict(s, "silhouette")
            self.assertIn("weak separation", v)
            self.assertIn("trivial split", v)

    def test_none_silhouette_is_degenerate(self):
        v = silhouette_verdict(None, "silhouette")
        self.assertIn("no valid silhouette", v)
        self.assertIn("degenerate", v)
        self.assertIn("NOT a real typology", v)

    def test_fallback3_is_degenerate_even_with_a_number(self):
        # k_method fallback(3) overrides any incidental silhouette value.
        v = silhouette_verdict(0.9, "fallback(3)")
        self.assertIn("no valid silhouette", v)
        self.assertIn("degenerate", v)


class TestPrintTypologyVerdict(unittest.TestCase):
    """The CLI printer surfaces the verdict next to the silhouette."""

    def test_print_includes_verdict_line(self):
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100), (0, 100)], per=14)
            res = screen_typology(["feat1", "feat2"], k=None, year="auto",
                                  min_n=10, data_dir=td)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                _print_typology(res)
            out = buf.getvalue()
            self.assertIn("mean silhouette", out)
            # Crisp blobs -> clear separation, printed in parentheses next to the number.
            self.assertIn(silhouette_verdict(res["silhouette"], res["k_method"]), out)


def _two_near_one_far(td, near_gap, far, per, spread):
    """Two TIGHT near blobs (centers 0 and `near_gap`) plus one TIGHT blob at `far`, all
    along the feat1==feat2 diagonal with a tiny within-blob `spread`. The huge near/far ratio
    makes the global silhouette best the k=2 merge {near-pair} vs {far} (trivial, a bare
    2-split), while the genuine 3-type structure is the lower-scoring non-trivial k=3."""
    f1, f2 = {}, {}
    idx = 0
    for cx in (0, near_gap):
        for j in range(per):
            iso = f"C{idx:03d}"
            f1[iso] = cx + (j / per) * spread
            f2[iso] = cx + (j / per) * spread
            idx += 1
    for j in range(per):
        iso = f"C{idx:03d}"
        f1[iso] = far
        f2[iso] = far
        idx += 1
    _series(td, "feat1", f1)
    _series(td, "feat2", f2)


class TestTypologyNonTrivial(unittest.TestCase):
    """The additive `auto_k` report surfaces BOTH the global silhouette best AND the best
    NON-TRIVIAL partition, without changing which k the function selects."""

    def test_global_trivial_2split_surfaces_nontrivial_k3(self):
        """Two near blobs + one far blob (per=40 => n=120): the global silhouette best is the
        trivial k=2 merge {80 near} vs {40 far}; the best non-trivial partition is the real
        k=3 (three ~40-member types). auto_k surfaces both; the selected k is untouched."""
        with tempfile.TemporaryDirectory() as td:
            _two_near_one_far(td, near_gap=5, far=200, per=40, spread=2.0)
            res = screen_typology(["feat1", "feat2"], k=None, year="auto",
                                  min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            # The returned/selected k is the global silhouette pick (k=2 here); the feature
            # is purely additive and does not change it.
            self.assertEqual(res["k"], 2)
            self.assertEqual(res["k_method"], "silhouette")

            auto_k = res["auto_k"]
            self.assertIsNotNone(auto_k)
            self.assertEqual(auto_k["global"]["k"], 2)
            self.assertTrue(auto_k["global"]["trivial"])
            # cluster sizes reported sorted descending.
            self.assertEqual(auto_k["global"]["cluster_sizes"], [80, 40])

            nt = auto_k["nontrivial"]
            self.assertIsNotNone(nt)
            self.assertEqual(nt["k"], 3)
            self.assertGreaterEqual(min(nt["cluster_sizes"]),
                                    TYPOLOGY_MIN_CLUSTER_FRAC * 120)
            # The summary mentions both the trivial global and the non-trivial k=3.
            self.assertIn("trivial (2-split)", auto_k["summary"])
            self.assertIn("non-trivial k=3", auto_k["summary"])

    def test_global_already_nontrivial(self):
        """Three crisp separable blobs: the global best is k=3 and is itself non-trivial, so
        nontrivial == global and the summary reads "(non-trivial)"."""
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100), (0, 100)], per=14)
            res = screen_typology(["feat1", "feat2"], k=None, year="auto",
                                  min_n=10, data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            auto_k = res["auto_k"]
            self.assertIsNotNone(auto_k)
            self.assertEqual(auto_k["global"]["k"], 3)
            self.assertFalse(auto_k["global"]["trivial"])
            self.assertIsNotNone(auto_k["nontrivial"])
            self.assertEqual(auto_k["nontrivial"]["k"], 3)
            self.assertIn("(non-trivial)", auto_k["summary"])

    def test_explicit_k_has_no_auto_k(self):
        """When k is given explicitly no auto-pick runs, so auto_k is None (but present)."""
        with tempfile.TemporaryDirectory() as td:
            _blobs(td, [(0, 0), (100, 100), (0, 100)], per=14)
            res = screen_typology(["feat1", "feat2"], k=3, year="auto",
                                  min_n=10, data_dir=td)
            self.assertIn("auto_k", res)
            self.assertIsNone(res["auto_k"])

    def test_printer_advises_nontrivial_k(self):
        """On the trivial-global case the printer prints the auto-k line AND a recommendation
        to consider the non-trivial k for a real typology."""
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as td:
            _two_near_one_far(td, near_gap=5, far=200, per=40, spread=2.0)
            res = screen_typology(["feat1", "feat2"], k=None, year="auto",
                                  min_n=10, data_dir=td)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                _print_typology(res)
            out = buf.getvalue()
            self.assertIn("auto-k:", out)
            self.assertIn("consider --k 3", out)


class TestTypologyHelpers(unittest.TestCase):
    """Unit tests for the trivial/degenerate-partition helpers, no clustering geometry."""

    def test_cluster_sizes_counts_per_label(self):
        cl = {"labels": [0, 0, 1, 2, 2, 2]}
        self.assertEqual(_cluster_sizes(cl, 3), [2, 1, 3])
        # An empty trailing cluster id reports 0.
        self.assertEqual(_cluster_sizes({"labels": [0, 1]}, 3), [1, 1, 0])

    def test_bare_two_split_is_trivial(self):
        # k=2 is trivial regardless of how balanced the sizes are.
        cl = {"labels": [0] * 60 + [1] * 60}
        self.assertFalse(_is_nontrivial_partition(cl, 2, 120))

    def test_balanced_k3_is_nontrivial(self):
        cl = {"labels": [0] * 40 + [1] * 40 + [2] * 40}
        self.assertTrue(_is_nontrivial_partition(cl, 3, 120))

    def test_tiny_outlier_k3_is_degenerate(self):
        # A 109-vs-11-style tiny outlier: 11/120 < 10% floor -> degenerate, not a type.
        cl = {"labels": [0] * 100 + [1] * 9 + [2] * 11}
        self.assertEqual(len(cl["labels"]), 120)
        self.assertLess(11, TYPOLOGY_MIN_CLUSTER_FRAC * 120)  # 11 < 12
        self.assertFalse(_is_nontrivial_partition(cl, 3, 120))

    def test_min_k_constant_boundary(self):
        # Exactly at the floor (12 = 10% of 120) is allowed; just below is not.
        at_floor = {"labels": [0] * 12 + [1] * 12 + [2] * 96}
        self.assertTrue(_is_nontrivial_partition(at_floor, 3, 120))
        self.assertEqual(TYPOLOGY_MIN_K_NONTRIVIAL, 3)


if __name__ == "__main__":
    unittest.main()
