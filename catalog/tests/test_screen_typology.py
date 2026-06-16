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

from catalog.screen import screen_typology, silhouette_verdict, _print_typology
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


if __name__ == "__main__":
    unittest.main()
