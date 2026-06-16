#!/usr/bin/env python3
"""Tests for the 2-MiB POST-cap size guard in agent/submit.py.

The load-bearing promises mirrored here:
  * the size guard runs during validation (including --dry-run), so an oversized bundle is
    caught at self-validation time, exiting non-zero with an actionable message — not only at
    submit with a mystery HTTP 413;
  * oversize_message names the size, the 2 MiB cap, the largest datasets, and the
    single-year fix;
  * _serialized_bundle_size measures the bundle the way submit.py POSTs it.

Stdlib-only unittest, no network (mirrors the scheduled-agent env).
"""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

_HERE = os.path.dirname(os.path.abspath(__file__))
_AGENT_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_AGENT_DIR)
for p in (_AGENT_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import submit  # noqa: E402


def _bundle_with_datasets(*dataset_sizes):
    """A minimal valid-enough bundle whose datasets carry `n` synthetic rows each, so the
    size machinery has something to rank without touching the catalog."""
    datasets = []
    for i, n in enumerate(dataset_sizes):
        datasets.append({
            "id": f"ds-{i}",
            "columns": [{"name": "iso3", "type": "string"},
                        {"name": "value", "type": "number"}],
            "rows": [{"iso3": f"X{j:03d}", "value": j * 1.23456789} for j in range(n)],
            "source_url": "https://example.org/data.csv",
            "publisher": "Example",
            "license": "CC-BY",
            "retrieved_at": "2026-06-16T00:00:00Z",
        })
    return {
        "slug": "size-test", "title": "T", "dek": "D", "topic_tags": ["x"],
        "status": "draft", "published_at": None,
        "datasets": datasets, "visuals": [], "articles": [],
    }


class TestSerializedSize(unittest.TestCase):
    def test_serialized_size_matches_posted_bytes(self):
        bundle = _bundle_with_datasets(3, 5)
        expected = len(json.dumps(bundle).encode("utf-8"))
        self.assertEqual(submit._serialized_bundle_size(bundle), expected)


class TestOversizeMessage(unittest.TestCase):
    def test_message_has_size_cap_largest_and_fix(self):
        # Two datasets of very different size so the ranking is deterministic.
        bundle = _bundle_with_datasets(2, 50)
        total = submit._serialized_bundle_size(bundle)
        msg = submit.oversize_message(total, bundle)
        self.assertIn("MiB", msg)
        self.assertIn("POST cap", msg)
        self.assertIn("413", msg)
        self.assertIn("year=", msg)
        # The 50-row dataset is the largest and must be named first.
        self.assertIn("'ds-1'", msg)
        first_idx = msg.index("'ds-1'")
        if "'ds-0'" in msg:
            self.assertLess(first_idx, msg.index("'ds-0'"))

    def test_dataset_sizes_ranked_by_bytes_descending(self):
        bundle = _bundle_with_datasets(2, 40, 10)
        ranked = submit._bundle_dataset_sizes(bundle, top=3)
        self.assertEqual([t[0] for t in ranked], ["ds-1", "ds-2", "ds-0"])
        byte_sizes = [t[2] for t in ranked]
        self.assertEqual(byte_sizes, sorted(byte_sizes, reverse=True))


class TestMainSizeGate(unittest.TestCase):
    """End-to-end through submit.main(): an oversized bundle fails the size gate in
    --dry-run (exit 1) with the friendly message, BEFORE the POST is reached."""

    def _run_main(self, bundle, tmpdir, *extra_args):
        path = os.path.join(tmpdir, "bundle.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh)
        argv = ["submit.py", *extra_args, path]
        old_argv = sys.argv
        old_soft = submit._SOFT_BUNDLE_BYTES
        sys.argv = argv
        # Force the gate to trip on a normal-sized bundle rather than building 2 MiB.
        submit._SOFT_BUNDLE_BYTES = 32
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                submit.main()
            code = 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
        finally:
            sys.argv = old_argv
            submit._SOFT_BUNDLE_BYTES = old_soft
        return code, buf.getvalue()

    def test_dry_run_size_gate_blocks_with_message(self):
        import tempfile
        # A structurally valid, integrity-clean (no stats) bundle that would otherwise pass
        # --dry-run, made "oversized" by the lowered soft limit.
        bundle = {
            "slug": "size-test", "title": "T", "dek": "D", "topic_tags": ["x"],
            "status": "draft", "published_at": None,
            "datasets": [{
                "id": "ds-0",
                "columns": [{"name": "iso3", "type": "string"},
                            {"name": "value", "type": "number"}],
                "rows": [{"iso3": "USA", "value": 1.0}],
                "source_url": "https://example.org/data.csv",
                "publisher": "Example", "license": "CC-BY",
                "retrieved_at": "2026-06-16T00:00:00Z",
            }],
            "visuals": [{
                "id": "v1", "dataset_id": "ds-0", "caption": "a descriptive caption here",
                "vega_lite": {"mark": "circle",
                              "encoding": {"x": {"field": "value", "type": "quantitative"}}},
            }],
            "articles": [],
        }
        with tempfile.TemporaryDirectory() as td:
            code, out = self._run_main(bundle, td, "--dry-run")
        self.assertEqual(code, 1, msg=out)
        self.assertIn("SIZE GATE BLOCKED SUBMISSION", out)
        self.assertIn("POST cap", out)
        # The POST is never reached in dry-run.
        self.assertNotIn("Skipping POST", out)


if __name__ == "__main__":
    unittest.main()
