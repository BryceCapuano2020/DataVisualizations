#!/usr/bin/env python3
"""Tests for catalog/reverify.py — re-fetch a bundle's root sources and diff the
recomputed digest against the bundled source_fingerprint.

The core comparison (reverify.reverify_bundle) is a PURE function of the bundle, an
injected re-fetch callable, and an injected sidecar-parts lookup. These tests drive it
with in-memory bytes and NEVER touch the network — the live network call is only the
default callable, which is not exercised here.

Coverage:
  - MATCH when the re-fetched bytes reproduce the bundled (single-file) digest;
  - MISMATCH (ok False / non-zero) when a single byte differs;
  - SKIPPED for a derived dataset, a dataset with no fingerprint, and a url that
    can't be re-fetched (network error);
  - the multi-file path re-fetches the sidecar part urls and recombines to a match;
  - --json report shape: ok/results/summary with the documented per-dataset keys.
"""

import hashlib
import sys
import urllib.error
from pathlib import Path

import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch, reverify


def _single_fp(raw: bytes, url: str) -> dict:
    """Build the lean single-file bundle fingerprint for `raw` served at `url`."""
    fp = fetch._fingerprint_bytes(raw, url)
    return {"algorithm": fp["algorithm"], "digest": fp["digest"],
            "bytes": fp["bytes"], "url": url, "retrieved_at": fp["retrieved_at"]}


def _multifile_fp(part_bytes: dict) -> tuple[dict, list]:
    """Given {url: bytes}, return (lean bundle fingerprint, sidecar parts list)."""
    parts = [fetch._fingerprint_bytes(b, u) for u, b in part_bytes.items()]
    combined = fetch._combine_fingerprints(parts)
    lean = {"algorithm": combined["algorithm"], "digest": combined["digest"],
            "bytes": combined["bytes"], "files": combined["files"],
            "retrieved_at": combined["retrieved_at"]}
    return lean, combined["parts"]


def _map_refetch(byte_map: dict):
    """A re-fetch callable backed by an in-memory {url: bytes} map. KeyError -> a
    URLError, the same shape the live getter raises on a dead endpoint."""
    def _refetch(url):
        if url not in byte_map:
            raise urllib.error.URLError(f"no fixture bytes for {url}")
        return byte_map[url]
    return _refetch


class TestReverifySingleFile(unittest.TestCase):

    def test_match_when_bytes_reproduce_digest(self):
        raw = b"observation_date,DGS10\n2020-01-01,1.92\n"
        url = "https://fred.test/DGS10.csv"
        bundle = {"datasets": [{"id": "ds", "source_fingerprint": _single_fp(raw, url)}]}
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({url: raw}))
        self.assertTrue(report["ok"])
        self.assertEqual(report["results"][0]["status"], reverify.MATCH)
        self.assertEqual(report["summary"], {"match": 1, "mismatch": 0, "skipped": 0})

    def test_mismatch_when_one_byte_differs(self):
        raw = b"observation_date,DGS10\n2020-01-01,1.92\n"
        url = "https://fred.test/DGS10.csv"
        bundle = {"datasets": [{"id": "ds", "source_fingerprint": _single_fp(raw, url)}]}
        # The source now serves a revised byte (e.g. a FRED revision).
        revised = b"observation_date,DGS10\n2020-01-01,1.93\n"
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({url: revised}))
        self.assertFalse(report["ok"])
        r = report["results"][0]
        self.assertEqual(r["status"], reverify.MISMATCH)
        self.assertEqual(r["expected_digest"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(r["recomputed_digest"], hashlib.sha256(revised).hexdigest())
        self.assertEqual(report["summary"]["mismatch"], 1)


class TestReverifySkipped(unittest.TestCase):

    def test_derived_dataset_skipped(self):
        bundle = {"datasets": [{"id": "derived", "derived_from": ["root"],
                                "source_fingerprint": {"digest": "deadbeef"}}]}
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({}))
        r = report["results"][0]
        self.assertEqual(r["status"], reverify.SKIPPED)
        self.assertIn("derived", r["reason"])
        self.assertTrue(report["ok"])  # skipped is not a failure

    def test_no_fingerprint_skipped(self):
        bundle = {"datasets": [{"id": "ds", "source_url": "https://x.test"}]}
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({}))
        r = report["results"][0]
        self.assertEqual(r["status"], reverify.SKIPPED)
        self.assertIn("no source_fingerprint", r["reason"])
        self.assertTrue(report["ok"])

    def test_unreachable_url_skipped_not_failed(self):
        raw = b"some bytes"
        url = "https://gone.test/data.csv"
        bundle = {"datasets": [{"id": "ds", "source_fingerprint": _single_fp(raw, url)}]}
        # Empty map -> URLError -> SKIPPED(network error), NOT a mismatch failure.
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({}))
        r = report["results"][0]
        self.assertEqual(r["status"], reverify.SKIPPED)
        self.assertIn("network error", r["reason"])
        self.assertTrue(report["ok"])

    def test_multifile_without_sidecar_parts_skipped(self):
        lean, _parts = _multifile_fp({
            "https://fred.test/AL": b"AL-bytes",
            "https://fred.test/AK": b"AK-bytes",
        })
        bundle = {"datasets": [{"id": "us-state", "source_fingerprint": lean}]}
        # No sidecar parts available -> SKIPPED, not failed.
        report = reverify.reverify_bundle(
            bundle, refetch=_map_refetch({}), sidecar_parts=lambda _id: None)
        r = report["results"][0]
        self.assertEqual(r["status"], reverify.SKIPPED)
        self.assertIn("sidecar", r["reason"])
        self.assertTrue(report["ok"])


class TestReverifyMultiFile(unittest.TestCase):

    def test_multifile_recombines_and_matches(self):
        byte_map = {
            "https://fred.test/AL": b"AL-bytes",
            "https://fred.test/AK": b"AK-bytes",
            "https://fred.test/AZ": b"AZ-bytes",
        }
        lean, parts = _multifile_fp(byte_map)
        bundle = {"datasets": [{"id": "us-state", "source_fingerprint": lean}]}
        report = reverify.reverify_bundle(
            bundle,
            refetch=_map_refetch(byte_map),
            sidecar_parts=lambda _id: parts,
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["results"][0]["status"], reverify.MATCH)

    def test_multifile_mismatch_when_one_part_changes(self):
        byte_map = {
            "https://fred.test/AL": b"AL-bytes",
            "https://fred.test/AK": b"AK-bytes",
        }
        lean, parts = _multifile_fp(byte_map)
        bundle = {"datasets": [{"id": "us-state", "source_fingerprint": lean}]}
        # One part now serves revised bytes.
        revised = dict(byte_map, **{"https://fred.test/AK": b"AK-bytes-REVISED"})
        report = reverify.reverify_bundle(
            bundle, refetch=_map_refetch(revised), sidecar_parts=lambda _id: parts)
        self.assertFalse(report["ok"])
        self.assertEqual(report["results"][0]["status"], reverify.MISMATCH)


class TestReportShape(unittest.TestCase):

    def test_json_report_shape_and_mixed_statuses(self):
        raw = b"root bytes"
        url = "https://root.test/x.csv"
        bundle = {"datasets": [
            {"id": "root", "source_fingerprint": _single_fp(raw, url)},
            {"id": "derived", "derived_from": ["root"]},
            {"id": "nofp", "source_url": "https://y.test"},
        ]}
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({url: raw}))
        self.assertEqual(set(report), {"ok", "results", "summary"})
        self.assertEqual(set(report["summary"]), {"match", "mismatch", "skipped"})
        self.assertEqual(report["summary"], {"match": 1, "mismatch": 0, "skipped": 2})
        self.assertEqual([r["dataset_id"] for r in report["results"]],
                         ["root", "derived", "nofp"])
        match_rec = report["results"][0]
        self.assertEqual(match_rec["status"], reverify.MATCH)
        self.assertIn("expected_digest", match_rec)
        self.assertIn("recomputed_digest", match_rec)

    def test_format_report_human_summary_renders(self):
        raw = b"root bytes"
        url = "https://root.test/x.csv"
        bundle = {"datasets": [{"id": "root", "source_fingerprint": _single_fp(raw, url)}]}
        report = reverify.reverify_bundle(bundle, refetch=_map_refetch({url: raw}))
        text = reverify.format_report(report)
        self.assertIn(reverify.MATCH, text)
        self.assertIn("summary:", text)


if __name__ == "__main__":
    unittest.main()
