#!/usr/bin/env python3
"""Tests for ingest-time source-byte fingerprinting in catalog/fetch.py.

A fingerprint hashes the RAW fetched bytes (SHA-256) at ingest so a later
re-verify step can re-fetch and prove the bundled rows match what the source
served. These tests are pure-stdlib unittest and run WITHOUT network access:
either the helpers are called on in-memory bytes, or http_get is patched to
return fixture bytes (the same pattern the other fetch tests use).

Coverage:
  - the digest is stable across calls for identical bytes;
  - it changes when a single byte changes;
  - it is independent of the record's dict ordering (it hashes ONLY the bytes,
    never the metadata);
  - the record carries url / byte length / algorithm;
  - the timestamp is metadata, NOT part of the hashed content;
  - a multi-file fetch follows the documented order-independent combining rule;
  - the fingerprint is exposed on each fetch path's coverage return (for 3b).
"""

import csv
import hashlib
import io
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

# Ensure the repo root is importable so `from catalog.fetch import ...` works
# regardless of where pytest/unittest is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch


def _make_fred_csv(series_id: str, rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["observation_date", series_id])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _make_owid_csv(value_col: str, rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Entity", "Code", "Year", value_col])
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# _fingerprint_bytes — the single shared helper
# ---------------------------------------------------------------------------

class TestFingerprintBytes(unittest.TestCase):

    def test_digest_matches_sha256_of_bytes(self):
        """The digest is exactly the SHA-256 hex of the raw payload — nothing else."""
        raw = b"Date,Close\n2020-01-01,3200.0\n"
        fp = fetch._fingerprint_bytes(raw, "https://example.test/x.csv")
        self.assertEqual(fp["digest"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(fp["algorithm"], "sha256")

    def test_stable_across_calls_for_identical_bytes(self):
        raw = b"same payload bytes"
        a = fetch._fingerprint_bytes(raw, "u")
        b = fetch._fingerprint_bytes(raw, "u")
        self.assertEqual(a["digest"], b["digest"])

    def test_one_byte_change_flips_digest(self):
        a = fetch._fingerprint_bytes(b"payload-A", "u")
        b = fetch._fingerprint_bytes(b"payload-B", "u")
        self.assertNotEqual(a["digest"], b["digest"])

    def test_digest_independent_of_record_dict_ordering(self):
        """Re-serializing the record in any key order doesn't change the digest:
        the digest is a function of the bytes alone, not the dict's layout."""
        raw = b"order-independence check"
        fp = fetch._fingerprint_bytes(raw, "u")
        reordered = {k: fp[k] for k in sorted(fp)}
        self.assertEqual(reordered["digest"], fp["digest"])
        self.assertEqual(reordered["digest"], hashlib.sha256(raw).hexdigest())

    def test_record_carries_url_length_and_algorithm(self):
        raw = b"twelve bytes"  # 12 bytes
        fp = fetch._fingerprint_bytes(raw, "https://example.test/data.csv")
        self.assertEqual(fp["url"], "https://example.test/data.csv")
        self.assertEqual(fp["bytes"], len(raw))
        self.assertEqual(fp["algorithm"], "sha256")
        self.assertIn("retrieved_at", fp)

    def test_timestamp_is_metadata_not_hashed(self):
        """Two fingerprints of the SAME bytes share a digest even if their
        retrieval timestamps differ — the timestamp is metadata, never hashed."""
        raw = b"timestamp must not affect the hash"
        with patch("catalog.fetch.now_rfc3339", return_value="2020-01-01T00:00:00Z"):
            a = fetch._fingerprint_bytes(raw, "u")
        with patch("catalog.fetch.now_rfc3339", return_value="2099-12-31T23:59:59Z"):
            b = fetch._fingerprint_bytes(raw, "u")
        self.assertNotEqual(a["retrieved_at"], b["retrieved_at"])
        self.assertEqual(a["digest"], b["digest"])

    def test_url_not_part_of_hashed_content(self):
        """Identical bytes fetched from two different URLs share a digest."""
        raw = b"same bytes, different endpoint"
        a = fetch._fingerprint_bytes(raw, "https://a.test/x")
        b = fetch._fingerprint_bytes(raw, "https://b.test/y")
        self.assertEqual(a["digest"], b["digest"])


# ---------------------------------------------------------------------------
# _combine_fingerprints — multi-file fetch combining rule
# ---------------------------------------------------------------------------

class TestCombineFingerprints(unittest.TestCase):

    def _parts(self):
        return [
            fetch._fingerprint_bytes(b"state-AL", "https://fred/AL"),
            fetch._fingerprint_bytes(b"state-AK", "https://fred/AK"),
            fetch._fingerprint_bytes(b"state-AZ", "https://fred/AZ"),
        ]

    def test_combined_independent_of_part_order(self):
        """The combined digest is order-independent (parts sorted by url before
        hashing), so fetch/iteration order can't change it."""
        parts = self._parts()
        a = fetch._combine_fingerprints(parts)
        b = fetch._combine_fingerprints(list(reversed(parts)))
        self.assertEqual(a["digest"], b["digest"])

    def test_combined_changes_when_one_part_byte_changes(self):
        parts = self._parts()
        before = fetch._combine_fingerprints(parts)
        parts[1] = fetch._fingerprint_bytes(b"state-AK-CHANGED", "https://fred/AK")
        after = fetch._combine_fingerprints(parts)
        self.assertNotEqual(before["digest"], after["digest"])

    def test_combined_reports_file_count_and_summed_bytes(self):
        parts = self._parts()
        combined = fetch._combine_fingerprints(parts)
        self.assertEqual(combined["files"], 3)
        self.assertEqual(combined["bytes"], sum(p["bytes"] for p in parts))
        self.assertEqual(combined["algorithm"], "sha256")
        # Parts are retained (sorted) for per-endpoint re-verify.
        self.assertEqual([p["url"] for p in combined["parts"]],
                         ["https://fred/AK", "https://fred/AL", "https://fred/AZ"])

    def test_combined_digest_matches_documented_rule(self):
        """Combined digest == SHA-256 of the url-sorted per-file digests, joined."""
        parts = self._parts()
        combined = fetch._combine_fingerprints(parts)
        ordered = sorted(parts, key=lambda p: p["url"])
        expected = hashlib.sha256(
            "".join(p["digest"] for p in ordered).encode("ascii")).hexdigest()
        self.assertEqual(combined["digest"], expected)


# ---------------------------------------------------------------------------
# Fingerprint is exposed on each fetch path's coverage return (for 3b)
# ---------------------------------------------------------------------------

class TestFingerprintExposedOnFetchReturn(unittest.TestCase):

    def test_fred_series_coverage_carries_fingerprint(self):
        raw = _make_fred_csv("DGS10", [["2020-01-01", "1.92"]])
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            _, _, coverage = fetch.fetch_fred_series("DGS10")
        fp = coverage["source_fingerprint"]
        self.assertEqual(fp["digest"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(fp["bytes"], len(raw))

    def test_stooq_coverage_carries_fingerprint(self):
        raw = b"Date,Open,High,Low,Close,Volume\n2020-01-01,1,1,1,3200.0,10\n"
        with patch("catalog.fetch.http_get", side_effect=lambda url, timeout=60: raw):
            _, _, coverage = fetch.fetch_stooq("spy")
        fp = coverage["source_fingerprint"]
        self.assertEqual(fp["digest"], hashlib.sha256(raw).hexdigest())

    def test_country_coverage_carries_fingerprint(self):
        raw = _make_owid_csv("Life expectancy", [["France", "FRA", "2020", "82.1"]])
        entry = {
            "id": "le", "value_columns": ["life_expectancy"],
            "value_header": "Life expectancy",
            "source_url": "https://example.test/le.csv",
        }
        _, _, coverage = fetch.fetch_country_entry(entry, raw)
        fp = coverage["source_fingerprint"]
        self.assertEqual(fp["digest"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(fp["url"], "https://example.test/le.csv")

    def test_us_state_coverage_carries_combined_fingerprint(self):
        """The multi-request us_state path emits a COMBINED fingerprint over the
        per-state payloads (files == states that succeeded)."""
        fred = _make_fred_csv("XXTEST", [["2020-01-01", "5.0"]])
        entry = {
            "id": "us-state-test", "entity_grain": "us_state",
            "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id={STATE}TEST",
            "value_columns": ["test_value"],
        }
        with patch("catalog.fetch.http_get", return_value=fred), \
             patch.object(fetch, "COVERAGE_THRESHOLD_PCT", 0.90):
            _, _, coverage = fetch.fetch_us_state_entry(entry)
        fp = coverage["source_fingerprint"]
        self.assertEqual(fp["files"], len(fetch.USPS_TO_FIPS))
        self.assertEqual(fp["algorithm"], "sha256")
        # 51 identical-byte states still combine to one stable digest.
        self.assertEqual(fp["bytes"], len(fred) * len(fetch.USPS_TO_FIPS))


if __name__ == "__main__":
    unittest.main()
