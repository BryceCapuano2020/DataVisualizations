#!/usr/bin/env python3
"""Tests for the 2-MiB POST-cap size guard in agents/journalist/submit.py.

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
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import submit  # noqa: E402
from core import bundle_size  # noqa: E402
from core.bundle_builder import BundleBuilder  # noqa: E402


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
        self.assertEqual(bundle_size.serialized_post_bytes(bundle), expected)


class TestOversizeMessage(unittest.TestCase):
    def test_message_has_size_cap_largest_and_fix(self):
        # Two datasets of very different size so the ranking is deterministic.
        bundle = _bundle_with_datasets(2, 50)
        total = bundle_size.serialized_post_bytes(bundle)
        msg = bundle_size.oversize_message(total, bundle["datasets"])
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
        ranked = bundle_size.largest_datasets(bundle["datasets"], top=3)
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
        old_soft = bundle_size.SOFT_BUNDLE_BYTES
        sys.argv = argv
        # Force the gate to trip on a normal-sized bundle rather than building 2 MiB.
        bundle_size.SOFT_BUNDLE_BYTES = 32
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                submit.main()
            code = 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
        finally:
            sys.argv = old_argv
            bundle_size.SOFT_BUNDLE_BYTES = old_soft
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
                "title": "Value at a glance",
                "provenance": {"columns": ["value"], "n": 1},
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


class TestSingleSourceOfTruth(unittest.TestCase):
    """The POST-size guard lives in ONE shared leaf module. Both callers reference it,
    neither keeps a private copy, and patching the shared constant is honored by both."""

    def test_both_callers_reference_the_same_module(self):
        from core import bundle_builder as build_bundle  # noqa: E402
        self.assertIs(submit.bundle_size, bundle_size)
        self.assertIs(build_bundle.bundle_size, bundle_size)

    def test_no_private_copies_remain(self):
        from core import bundle_builder as build_bundle  # noqa: E402
        self.assertFalse(hasattr(submit, "_serialized_bundle_size"))
        self.assertFalse(hasattr(submit, "_bundle_dataset_sizes"))
        self.assertFalse(hasattr(submit, "_SOFT_BUNDLE_BYTES"))
        self.assertFalse(hasattr(build_bundle, "_oversize_message"))
        self.assertFalse(hasattr(build_bundle, "_compact_bytes"))
        self.assertFalse(hasattr(build_bundle, "_largest_datasets"))
        self.assertFalse(hasattr(build_bundle, "_SOFT_BUNDLE_BYTES"))

    def test_patching_shared_constant_is_honored_by_both_paths(self):
        import io
        import tempfile
        from core import bundle_builder as build_bundle  # noqa: E402

        orig = bundle_size.SOFT_BUNDLE_BYTES
        bundle_size.SOFT_BUNDLE_BYTES = 8  # tiny: anything non-trivial trips the gate
        try:
            # --- build_bundle.build() path ---------------------------------------
            # A synthetic builder bundle (a dataset + a visual, the build() minimums)
            # added directly, so this half needs no materialised catalog data.
            try:
                b = BundleBuilder(slug="ssot", title="T", dek="D", topic_tags=["x"])
                b._datasets.append({
                    "id": "ds-0",
                    "columns": [{"name": "iso3", "type": "string"}],
                    "rows": [{"iso3": "USA"}],
                    "source_url": "https://example.org/d.csv",
                    "publisher": "Example", "license": "CC-BY",
                    "retrieved_at": "2026-06-16T00:00:00Z",
                })
                b._visuals.append({
                    "id": "v1", "dataset_id": "ds-0", "caption": "a caption",
                    "vega_lite": {"mark": "circle",
                                  "encoding": {"x": {"field": "iso3", "type": "nominal"}}},
                })
            except Exception as e:  # pragma: no cover - defensive skip path
                self.skipTest(f"build_bundle.build() half skipped (setup): {e}")
            else:
                with self.assertRaises(ValueError) as cm:
                    b.build()
                self.assertIn("POST cap", str(cm.exception))

            # --- submit.main(--dry-run) path -------------------------------------
            # A structurally valid, integrity-clean bundle (a dataset + a visual) that
            # would pass --dry-run if not for the lowered soft limit.
            bundle = _bundle_with_datasets(1)
            bundle["visuals"] = [{
                "id": "v1", "dataset_id": "ds-0", "caption": "a descriptive caption here",
                "title": "Value at a glance",
                "provenance": {"columns": ["value"], "n": 1},
                "vega_lite": {"mark": "circle",
                              "encoding": {"x": {"field": "value", "type": "quantitative"}}},
            }]
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "bundle.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(bundle, fh)
                old_argv = sys.argv
                sys.argv = ["submit.py", "--dry-run", path]
                buf = io.StringIO()
                try:
                    with redirect_stdout(buf):
                        submit.main()
                    code = 0
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 1
                finally:
                    sys.argv = old_argv
            self.assertEqual(code, 1, msg=buf.getvalue())
            self.assertIn("SIZE GATE BLOCKED", buf.getvalue())
        finally:
            bundle_size.SOFT_BUNDLE_BYTES = orig


if __name__ == "__main__":
    unittest.main()
