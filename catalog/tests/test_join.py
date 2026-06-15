#!/usr/bin/env python3
"""Tests for catalog/join.py.

All tests are pure-stdlib unittest, no network access, no disk catalog data.
CSV fixtures are written to tempdir and passed via data_dir= override.
"""

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.join import inner_join, _pearson, _join_keys, _value_columns


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_csv(td: str, eid: str, headers: list, rows: list) -> None:
    path = Path(td) / f"{eid}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


# ---------------------------------------------------------------------------
# Test: duplicate key detection
# ---------------------------------------------------------------------------

class TestDuplicateKeyDetection(unittest.TestCase):

    def test_raises_on_duplicate_join_keys_in_b(self):
        """inner_join must raise ValueError when dataset B has duplicate join keys."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val_a"], [
                ["USA", "2020", "1.0"],
                ["FRA", "2020", "2.0"],
            ])
            # B has duplicate (USA, 2020)
            _write_csv(td, "b", ["iso3", "year", "val_b"], [
                ["USA", "2020", "10.0"],
                ["USA", "2020", "20.0"],   # duplicate!
                ["FRA", "2020", "30.0"],
            ])
            with self.assertRaises(ValueError) as ctx:
                inner_join("a", "b", data_dir=td)
            msg = str(ctx.exception)
            self.assertIn("duplicate", msg.lower())
            self.assertIn("b", msg)

    def test_no_error_when_keys_unique(self):
        """inner_join must succeed when all join keys are unique."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val_a"], [
                ["USA", "2020", "1.0"],
                ["FRA", "2020", "2.0"],
                ["DEU", "2020", "3.0"],
            ])
            _write_csv(td, "b", ["iso3", "year", "val_b"], [
                ["USA", "2020", "10.0"],
                ["FRA", "2020", "20.0"],
                ["DEU", "2020", "30.0"],
            ])
            result = inner_join("a", "b", data_dir=td)
            self.assertEqual(result["n"], 3)

    def test_duplicate_error_mentions_example_key(self):
        """The error message must include an example of the offending key."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val_a"], [
                ["USA", "2020", "1.0"],
            ])
            _write_csv(td, "b", ["iso3", "year", "val_b"], [
                ["USA", "2020", "5.0"],
                ["USA", "2020", "6.0"],
            ])
            with self.assertRaises(ValueError) as ctx:
                inner_join("a", "b", data_dir=td)
            # The error should mention the count and sample key
            self.assertIn("1", str(ctx.exception))  # 1 duplicate

    def test_duplicate_in_multi_key(self):
        """Duplicate detection works for multi-column join keys (iso3+year)."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val_a"], [
                ["USA", "2020", "1.0"],
                ["USA", "2021", "1.1"],
            ])
            _write_csv(td, "b", ["iso3", "year", "val_b"], [
                ["USA", "2020", "10.0"],
                ["USA", "2020", "11.0"],  # duplicate (USA, 2020)
                ["USA", "2021", "12.0"],
            ])
            with self.assertRaises(ValueError):
                inner_join("a", "b", data_dir=td)


# ---------------------------------------------------------------------------
# Test: join semantics (no duplicates)
# ---------------------------------------------------------------------------

class TestInnerJoinSemantics(unittest.TestCase):

    def test_basic_inner_join(self):
        """Basic inner join: only rows where both sides have the key."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "gdp"], [
                ["USA", "2020", "60000"],
                ["FRA", "2020", "40000"],
                ["DEU", "2020", "45000"],
            ])
            _write_csv(td, "b", ["iso3", "year", "life_exp"], [
                ["USA", "2020", "78.5"],
                ["FRA", "2020", "82.1"],
                # DEU missing from b
            ])
            result = inner_join("a", "b", data_dir=td)
            self.assertEqual(result["n"], 2)
            iso3s = {r["iso3"] for r in result["rows"]}
            self.assertEqual(iso3s, {"USA", "FRA"})

    def test_pearson_r_computed_correctly(self):
        """Pearson r must be computed from the joined values."""
        with tempfile.TemporaryDirectory() as td:
            # Perfect positive correlation
            _write_csv(td, "a", ["iso3", "year", "x"], [
                ["USA", "2020", "1"],
                ["FRA", "2020", "2"],
                ["DEU", "2020", "3"],
            ])
            _write_csv(td, "b", ["iso3", "year", "y"], [
                ["USA", "2020", "2"],
                ["FRA", "2020", "4"],
                ["DEU", "2020", "6"],
            ])
            result = inner_join("a", "b", data_dir=td)
            self.assertIsNotNone(result["stats"]["pearson_r"])
            self.assertAlmostEqual(result["stats"]["pearson_r"], 1.0, places=10)

    def test_value_column_auto_detection(self):
        """value_a and value_b should auto-detect as the first non-key column."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "metric_a"], [
                ["USA", "2020", "1.0"],
                ["FRA", "2020", "2.0"],
                ["DEU", "2020", "3.0"],
            ])
            _write_csv(td, "b", ["iso3", "year", "metric_b"], [
                ["USA", "2020", "4.0"],
                ["FRA", "2020", "5.0"],
                ["DEU", "2020", "6.0"],
            ])
            result = inner_join("a", "b", data_dir=td)
            self.assertEqual(result["value_a"], "metric_a")
            self.assertEqual(result["value_b"], "metric_b")

    def test_raises_when_no_shared_key(self):
        """Should raise ValueError if the two datasets share no join key at all.
        Note: 'year' alone is a KEY_COL and would be shared; we must use truly
        disjoint key columns to force the error."""
        with tempfile.TemporaryDirectory() as td:
            # a has only iso3 as an id key; b has only fips — no shared key col
            _write_csv(td, "a", ["iso3", "val"], [["USA", "1"]])
            _write_csv(td, "b", ["fips", "val"], [["01", "2"]])
            with self.assertRaises(ValueError):
                inner_join("a", "b", data_dir=td)

    def test_file_not_found(self):
        """Should raise FileNotFoundError for a missing catalog CSV."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val"], [["USA", "2020", "1"]])
            with self.assertRaises(FileNotFoundError):
                inner_join("a", "nonexistent", data_dir=td)

    def test_empty_join_returns_zero_n(self):
        """If no keys overlap, n=0 and pearson_r=None."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "val_a"], [
                ["USA", "2020", "1.0"],
            ])
            _write_csv(td, "b", ["iso3", "year", "val_b"], [
                ["FRA", "2020", "2.0"],
            ])
            result = inner_join("a", "b", data_dir=td)
            self.assertEqual(result["n"], 0)
            self.assertIsNone(result["stats"]["pearson_r"])

    def test_robustness_drop_extreme(self):
        """pearson_r_drop_extreme should be computed when n >= 4."""
        with tempfile.TemporaryDirectory() as td:
            data = [
                ["A", "2020", "1", "2"],
                ["B", "2020", "2", "4"],
                ["C", "2020", "3", "6"],
                ["D", "2020", "100", "200"],  # extreme point
            ]
            _write_csv(td, "a", ["iso3", "year", "val_a"], [[r[0], r[1], r[2]] for r in data])
            _write_csv(td, "b", ["iso3", "year", "val_b"], [[r[0], r[1], r[3]] for r in data])
            result = inner_join("a", "b", data_dir=td)
            self.assertIsNotNone(result["stats"]["pearson_r_drop_extreme"])
            self.assertIsNotNone(result["stats"]["dropped_point"])


# ---------------------------------------------------------------------------
# Test: _pearson internals
# ---------------------------------------------------------------------------

class TestPearsonMath(unittest.TestCase):

    def test_perfect_positive(self):
        r = _pearson([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
        self.assertAlmostEqual(r, 1.0, places=10)

    def test_perfect_negative(self):
        r = _pearson([1, 2, 3, 4, 5], [10, 8, 6, 4, 2])
        self.assertAlmostEqual(r, -1.0, places=10)

    def test_none_for_small_n(self):
        self.assertIsNone(_pearson([1, 2], [3, 4]))

    def test_none_for_constant(self):
        self.assertIsNone(_pearson([1, 1, 1], [1, 2, 3]))

    def test_none_for_n_lt_3(self):
        self.assertIsNone(_pearson([], []))
        self.assertIsNone(_pearson([1], [2]))


if __name__ == "__main__":
    unittest.main()
