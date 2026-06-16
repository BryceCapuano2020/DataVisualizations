#!/usr/bin/env python3
"""Tests for catalog/derive.py::segment_points + segment_series_from_rows — the fully
deterministic change-point / segmentation primitive the integrity gate recomputes against.

Pure-stdlib unittest, no network; direct (xs, ys) and row dicts. The determinism contract
is the subject under test: identical input -> identical segmentation, documented tie-breaks,
and the result certifiable by same_partition (label names are arbitrary, the partition is
the object).
"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.derive import (
    segment_points, segment_series_from_rows, same_partition,
    CHANGE_POINT_MIN_SEG, CHANGE_POINT_MAX_SEGMENTS,
)


def _group_indices(labels):
    """Map each label to the SET of indices carrying it (a partition, label-agnostic)."""
    groups = {}
    for i, lab in enumerate(labels):
        groups.setdefault(lab, set()).add(i)
    return {frozenset(s) for s in groups.values()}


class TestDeterminism(unittest.TestCase):

    def test_identical_input_identical_result(self):
        xs = [float(i) for i in range(20)]
        ys = [float(i) if i < 10 else float(20 - i) for i in range(20)]  # tent -> a break
        a = segment_points(xs, ys)
        b = segment_points(xs, ys)
        self.assertIsNotNone(a)
        self.assertEqual(a, b)  # byte-for-byte; zero randomness


class TestBreakDetection(unittest.TestCase):

    def test_flat_then_rising_splits_at_the_knee(self):
        # 10 flat years at 0, then 10 years rising from a clear jump: unambiguous break at
        # i=10 (the rising line does NOT pass through the last flat point, so no tie).
        xs = [float(i) for i in range(20)]
        ys = [0.0] * 10 + [50.0 + j * 5.0 for j in range(10)]
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertEqual(res["n_segments"], 2)
        self.assertEqual(res["breakpoints"], [10])
        # Contiguous labels: first 10 in segment 0, next 10 in segment 1.
        self.assertTrue(same_partition(res["labels"], [0] * 10 + [1] * 10))

    def test_pure_straight_line_is_one_segment(self):
        # A clean line has no SSE to recover by splitting -> no break.
        xs = [float(i) for i in range(30)]
        ys = [3.0 + 2.0 * i for i in range(30)]
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertEqual(res["n_segments"], 1)
        self.assertEqual(res["breakpoints"], [])
        self.assertTrue(all(lab == 0 for lab in res["labels"]))

    def test_noise_only_is_one_segment(self):
        # Small symmetric wiggles around a flat mean: no split clears the 5%-of-SST bar.
        xs = [float(i) for i in range(24)]
        ys = [1.0 if i % 2 == 0 else -1.0 for i in range(24)]
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertEqual(res["n_segments"], 1)

    def test_two_breaks_three_segments(self):
        # up, then down, then up -> a non-monotone series a single line fits terribly;
        # the segmentation recovers >= 3 contiguous segments.
        xs = [float(i) for i in range(30)]
        ys = ([float(i) * 5.0 for i in range(10)]          # rise 0..45
              + [45.0 - (j + 1) * 5.0 for j in range(10)]  # fall 45..0
              + [(j + 1) * 5.0 for j in range(10)])        # rise again 0..45
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res["n_segments"], 3)
        # The segments are contiguous in time (each label is a run of consecutive indices).
        prev = res["labels"][0]
        runs = 1
        for lab in res["labels"][1:]:
            if lab != prev:
                runs += 1
                prev = lab
        self.assertEqual(runs, res["n_segments"])  # no label ever recurs out of order


class TestFitted(unittest.TestCase):

    def test_fitted_matches_segment_ols(self):
        xs = [float(i) for i in range(20)]
        ys = [0.0] * 10 + [float(j) * 5.0 for j in range(1, 11)]
        res = segment_points(xs, ys)
        self.assertEqual(res["n_segments"], 2)
        # First segment is flat at 0 -> fitted ~ 0 across it.
        for i in range(10):
            self.assertAlmostEqual(res["fitted"][i], 0.0, places=9)
        # Each segment's fitted is exactly its own OLS line at xs[i].
        for seg in res["segments"]:
            lo, hi = seg["start"], seg["end"]
            if seg["slope"] is None:
                continue
            for i in range(lo, hi):
                self.assertAlmostEqual(
                    res["fitted"][i], seg["slope"] * xs[i] + seg["intercept"], places=9)


class TestCaps(unittest.TestCase):

    def test_min_segment_length_respected(self):
        xs = [float(i) for i in range(20)]
        ys = [0.0] * 10 + [50.0] * 10
        res = segment_points(xs, ys)
        for seg in res["segments"]:
            self.assertGreaterEqual(seg["n"], CHANGE_POINT_MIN_SEG)

    def test_max_segments_cap(self):
        # A long sawtooth would invite many breaks; the cap bounds them.
        xs = [float(i) for i in range(60)]
        ys = []
        for i in range(60):
            block = i // 6
            ys.append(float(block) * 100.0 + (i % 6) * 1.0)  # staircase, many candidate knees
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertLessEqual(res["n_segments"], CHANGE_POINT_MAX_SEGMENTS)


class TestGuards(unittest.TestCase):

    def test_too_short_to_split_is_single_segment(self):
        xs = [0.0, 1.0, 2.0, 3.0]  # < 2*min_seg
        ys = [0.0, 0.0, 9.0, 9.0]
        res = segment_points(xs, ys)
        self.assertIsNotNone(res)
        self.assertEqual(res["n_segments"], 1)

    def test_constant_x_returns_none(self):
        xs = [5.0] * 8
        ys = [float(i) for i in range(8)]
        self.assertIsNone(segment_points(xs, ys))

    def test_length_mismatch_returns_none(self):
        self.assertIsNone(segment_points([1.0, 2.0, 3.0], [1.0, 2.0]))


class TestFromRows(unittest.TestCase):

    def test_sorts_by_time_and_aligns_order(self):
        # Ship rows OUT of time order; the wrapper sorts and reports the mapping.
        rows = [
            {"year": "2010", "v": 50.0},
            {"year": "2001", "v": 0.0},
            {"year": "2003", "v": 0.0},
            {"year": "2002", "v": 0.0},
            {"year": "2009", "v": 40.0},
            {"year": "2008", "v": 30.0},
            {"year": "2004", "v": 0.0},
            {"year": "2005", "v": 0.0},
            {"year": "2006", "v": 10.0},
            {"year": "2007", "v": 20.0},
        ]
        res = segment_series_from_rows(rows, "year", "v")
        self.assertIsNotNone(res)
        # Order is the rows sorted ascending by year.
        years_sorted = [rows[i]["year"] for i in res["order"]]
        self.assertEqual(years_sorted, sorted(years_sorted))
        # labels/fitted are reported in that sorted order, same length as the series.
        self.assertEqual(len(res["labels"]), len(rows))
        self.assertEqual(len(res["fitted"]), len(rows))

    def test_non_numeric_value_returns_none(self):
        rows = [{"year": str(2000 + i), "v": ("x" if i == 3 else float(i))}
                for i in range(8)]
        self.assertIsNone(segment_series_from_rows(rows, "year", "v"))

    def test_missing_field_returns_none(self):
        rows = [{"year": str(2000 + i)} for i in range(8)]
        self.assertIsNone(segment_series_from_rows(rows, "year", "v"))


if __name__ == "__main__":
    unittest.main()
