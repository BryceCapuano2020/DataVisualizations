#!/usr/bin/env python3
"""Tests for catalog/derive.py::cluster_entities + same_partition — the fully
deterministic typology primitive the integrity gate recomputes against.

Pure-stdlib unittest, no network; direct row dicts. The determinism contract is the
subject under test: identical input -> identical partition, every tie-break documented,
and `same_partition` (the certification comparator) correct under relabeling.
"""

import math
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import cluster_entities, same_partition


def _rows(records, fields):
    """Helper: list of value-tuples -> list of dicts with the given field names."""
    return [{f: v for f, v in zip(fields, rec)} for rec in records]


def _group_indices(labels):
    """Map each label to the SET of indices carrying it (a partition, label-agnostic)."""
    groups = {}
    for i, lab in enumerate(labels):
        groups.setdefault(lab, set()).add(i)
    return {frozenset(s) for s in groups.values()}


# ---------------------------------------------------------------------------
# same_partition: the certification comparator.
# ---------------------------------------------------------------------------

class TestSamePartition(unittest.TestCase):

    def test_identical_labelings_equal(self):
        self.assertTrue(same_partition([0, 0, 1, 1], [0, 0, 1, 1]))

    def test_relabeled_but_equivalent_equal(self):
        # Same grouping {0,1} | {2,3}, just different label NAMES.
        self.assertTrue(same_partition([0, 0, 1, 1], [2, 2, 5, 5]))
        self.assertTrue(same_partition([1, 1, 0, 0], [0, 0, 1, 1]))

    def test_genuinely_different_grouping_unequal(self):
        # {0,1}|{2,3} vs {0}|{1,2,3} — not the same partition under any relabeling.
        self.assertFalse(same_partition([0, 0, 1, 1], [0, 1, 1, 1]))

    def test_split_vs_merge_unequal(self):
        # a merges what b splits: {0,1,2} vs {0,1}|{2}.
        self.assertFalse(same_partition([0, 0, 0], [0, 0, 1]))

    def test_length_mismatch_false(self):
        self.assertFalse(same_partition([0, 1], [0, 1, 1]))


# ---------------------------------------------------------------------------
# cluster_entities: determinism + correctness.
# ---------------------------------------------------------------------------

class TestDeterminism(unittest.TestCase):

    def test_identical_input_identical_labels(self):
        rows = _rows(
            [(float(i), float((i * 7) % 13)) for i in range(40)],
            ["f1", "f2"])
        specs = [("f1", "raw"), ("f2", "raw")]
        a = cluster_entities(rows, specs, 3)
        b = cluster_entities(rows, specs, 3)
        self.assertIsNotNone(a)
        # Byte-for-byte equal: labels, centroids, everything (no randomness anywhere).
        self.assertEqual(a, b)

    def test_permutation_invariance_of_certification(self):
        """Re-running and comparing as a PARTITION (what certification does) is True."""
        rows = _rows(
            [(math.sin(i), math.cos(i * 1.3)) for i in range(30)],
            ["x", "y"])
        specs = [("x", "raw"), ("y", "raw")]
        first = cluster_entities(rows, specs, 4)
        again = cluster_entities(rows, specs, 4)
        self.assertTrue(same_partition(first["labels"], again["labels"]))


class TestSeparableBlobs(unittest.TestCase):

    def test_three_well_separated_blobs(self):
        """Three obvious blobs far apart in feature space are partitioned correctly."""
        records = []
        expected_label_by_idx = []
        # Blob centers far apart; tight clusters of 6 points each.
        centers = [(0.0, 0.0), (100.0, 100.0), (0.0, 200.0)]
        for b, (cx, cy) in enumerate(centers):
            for j in range(6):
                records.append((cx + (j % 3) * 0.1, cy + (j % 2) * 0.1))
                expected_label_by_idx.append(b)
        rows = _rows(records, ["f1", "f2"])
        res = cluster_entities(rows, [("f1", "raw"), ("f2", "raw")], 3)
        self.assertIsNotNone(res)
        self.assertEqual(_group_indices(res["labels"]),
                         _group_indices(expected_label_by_idx))
        self.assertTrue(same_partition(res["labels"], expected_label_by_idx))

    def test_two_blobs(self):
        records = [(0.0, 0.0)] * 5 + [(50.0, 50.0)] * 5
        # perturb slightly so points aren't all identical (still 2 distinct clusters)
        records = [(x + (i % 2) * 0.01, y) for i, (x, y) in enumerate(records)]
        rows = _rows(records, ["a", "b"])
        res = cluster_entities(rows, [("a", "raw"), ("b", "raw")], 2)
        self.assertIsNotNone(res)
        expected = [0] * 5 + [1] * 5
        self.assertTrue(same_partition(res["labels"], expected))


class TestStandardizationMatters(unittest.TestCase):

    def test_big_scale_feature_does_not_dominate(self):
        """Two features: f_small (the TRUE separator, scale ~1) and f_big (no group
        structure but scale ~1e6). WITHOUT z-scoring, f_big's raw magnitude would swamp
        the distance and scramble the obvious f_small grouping. With z-scoring (which
        cluster_entities applies), the f_small structure is recovered."""
        records = []
        expected = []
        # Group A: f_small ~ 0 ; Group B: f_small ~ 10. f_big is a large, structureless
        # ramp shared across both groups (so it must NOT drive the partition).
        for i in range(10):
            big = 1_000_000.0 + i * 1000.0  # huge scale, monotonic, group-agnostic
            if i < 5:
                records.append((0.0 + (i % 2) * 0.1, big))
                expected.append(0)
            else:
                records.append((10.0 + (i % 2) * 0.1, big))
                expected.append(1)
        rows = _rows(records, ["f_small", "f_big"])
        res = cluster_entities(rows, [("f_small", "raw"), ("f_big", "raw")], 2)
        self.assertIsNotNone(res)
        # z-scoring makes f_small (the real structure) recoverable despite f_big's scale.
        self.assertTrue(same_partition(res["labels"], expected))
        # Standardization metadata is reported and reflects the two raw scales.
        self.assertGreater(res["standardization"]["f_big"]["mean"], 1e6)
        self.assertLess(res["standardization"]["f_small"]["mean"], 100)

    def test_zero_variance_feature_handled(self):
        """A constant feature (zero variance) standardizes to all-zeros and contributes 0
        distance — it must not crash and must not affect the partition."""
        records = [(0.0, 5.0), (0.1, 5.0), (50.0, 5.0), (50.1, 5.0)]
        rows = _rows(records, ["sep", "const"])
        res = cluster_entities(rows, [("sep", "raw"), ("const", "raw")], 2)
        self.assertIsNotNone(res)
        self.assertEqual(res["standardization"]["const"]["sd"], 0.0)
        self.assertTrue(same_partition(res["labels"], [0, 0, 1, 1]))


class TestLogTransform(unittest.TestCase):

    def test_log_feature_path(self):
        """Two groups separated on a multiplicative (log) scale: ~1-10 vs ~1000-10000.
        Logging makes them linearly separable; the result is a clean 2-way partition."""
        records = []
        expected = []
        for i in range(6):
            records.append((float(i + 1),))   # 1..6  (small, low group)
            expected.append(0)
        for i in range(6):
            records.append((1000.0 * (i + 1),))  # 1000..6000 (large, high group)
            expected.append(1)
        rows = _rows(records, ["v"])
        res = cluster_entities(rows, [("v", "log")], 2)
        self.assertIsNotNone(res)
        self.assertEqual(res["transforms"]["v"], "log")
        self.assertTrue(same_partition(res["labels"], expected))


class TestGuards(unittest.TestCase):

    def test_n_less_than_k_returns_none(self):
        rows = _rows([(1.0,), (2.0,)], ["v"])
        self.assertIsNone(cluster_entities(rows, [("v", "raw")], 3))

    def test_log_nonpositive_returns_none(self):
        rows = _rows([(1.0,), (0.0,), (3.0,), (4.0,)], ["v"])  # 0 cannot be logged
        self.assertIsNone(cluster_entities(rows, [("v", "log")], 2))

    def test_fewer_than_k_distinct_points_returns_none(self):
        # 6 rows but only 2 distinct standardized points -> cannot seed 3 centroids.
        rows = _rows([(0.0, 0.0), (0.0, 0.0), (0.0, 0.0),
                      (1.0, 1.0), (1.0, 1.0), (1.0, 1.0)], ["a", "b"])
        self.assertIsNone(cluster_entities(rows, [("a", "raw"), ("b", "raw")], 3))

    def test_missing_field_returns_none(self):
        rows = _rows([(1.0,), (2.0,), (3.0,)], ["v"])
        self.assertIsNone(cluster_entities(rows, [("nope", "raw")], 2))

    def test_k_below_two_raises(self):
        rows = _rows([(1.0,), (2.0,)], ["v"])
        with self.assertRaises(ValueError):
            cluster_entities(rows, [("v", "raw")], 1)


class TestOutputShape(unittest.TestCase):

    def test_output_dict_fields(self):
        rows = _rows([(float(i), float((i + 1) ** 2)) for i in range(12)], ["x", "y"])
        res = cluster_entities(rows, [("x", "raw"), ("y", "log")], 3)
        self.assertIsNotNone(res)
        self.assertEqual(set(res), {
            "labels", "k", "features", "transforms", "centroids",
            "standardization", "iterations",
        })
        self.assertEqual(len(res["labels"]), 12)
        self.assertEqual(res["k"], 3)
        self.assertEqual(res["features"], ["x", "y"])
        self.assertEqual(len(res["centroids"]), 3)
        self.assertTrue(all(len(c) == 2 for c in res["centroids"]))
        self.assertTrue(all(0 <= lab < 3 for lab in res["labels"]))
        self.assertGreaterEqual(res["iterations"], 1)


if __name__ == "__main__":
    unittest.main()
