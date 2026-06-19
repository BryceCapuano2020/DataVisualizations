#!/usr/bin/env python3
"""Tests for threading the 3a raw-bytes source fingerprint into bundle provenance (3b).

catalog/fetch.py stamps each dataset's <id>.meta.json sidecar with a top-level
`source_fingerprint` = {algorithm, digest, bytes, url, retrieved_at} (single fetch) or a
combined {algorithm, digest, bytes, files, retrieved_at, parts} (multi-file fetch). This
commit carries that record (LEAN — without the heavy `parts` list) onto the bundled
dataset's provenance so a later --reverify can re-fetch + re-hash. The threading must be:

  * additive — a dataset WITHOUT a fingerprint omits the key cleanly and still passes the
    integrity gate (every existing bundle validates byte-for-byte);
  * lean — a multi-file fingerprint's per-part list is dropped, only the combined
    digest + file/byte counts ride along;
  * root-only — DERIVED datasets carry no fingerprint (no single upstream byte payload);
  * shaped exactly like 3a's record keys (so re-verify reads it back).

Stdlib only.
"""

import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402
from core.bundle_builder import BundleBuilder, _lean_fingerprint  # noqa: E402
from catalog import fetch as catalog_fetch  # noqa: E402


# A real 3a single-file record (shaped by catalog.fetch._fingerprint_bytes), and a real
# combined record (shaped by _combine_fingerprints), so the test asserts against the
# ACTUAL keys the ingest path emits, not a hand-typed approximation.
_SINGLE_FP = catalog_fetch._fingerprint_bytes(b"col,val\nA,1\nB,2\n",
                                              "https://example.org/data.csv")
_COMBINED_FP = catalog_fetch._combine_fingerprints([
    catalog_fetch._fingerprint_bytes(b"x", "https://example.org/p2.csv"),
    catalog_fetch._fingerprint_bytes(b"yy", "https://example.org/p1.csv"),
])


def _bundle_with_fresh(source_fingerprint=None, derived=False):
    """A minimal one-dataset, one-scatter bundle over a fresh (catalog-independent)
    dataset, optionally carrying a source_fingerprint (and optionally DERIVED)."""
    b = BundleBuilder("fp", "Fingerprint", "dek", topic_tags=["x"])
    b.set_expectation("Two columns should move together.")
    cols = [
        {"name": "country", "type": "string"},
        {"name": "gdp_per_capita", "type": "number"},
        {"name": "life_expectancy", "type": "number"},
    ]
    rows = [
        {"country": "A", "gdp_per_capita": 1000.0, "life_expectancy": 60.0},
        {"country": "B", "gdp_per_capita": 2000.0, "life_expectancy": 65.0},
        {"country": "C", "gdp_per_capita": 4000.0, "life_expectancy": 70.0},
        {"country": "D", "gdp_per_capita": 8000.0, "life_expectancy": 75.0},
        {"country": "E", "gdp_per_capita": 16000.0, "life_expectancy": 80.0},
    ]
    if derived:
        # A root parent (no fingerprint) + a derived child carrying derived_from. The
        # fingerprint is passed to the derived add — it MUST be ignored (root-only rule).
        b.add_fresh_dataset("root", cols, rows, source_url="https://example.org/root.csv",
                            publisher="Example", license="CC-BY")
        ds = b.add_fresh_dataset(
            "child", cols, rows, source_url="https://example.org/root.csv",
            publisher="Example", license="CC-BY", derived_from=["root"],
            methodology_note="Copy of root for the test.",
            source_fingerprint=source_fingerprint)
    else:
        ds = b.add_fresh_dataset(
            "world", cols, rows, source_url="https://example.org/data.csv",
            publisher="Example", license="CC-BY", source_fingerprint=source_fingerprint)
    b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                  caption="GDP lines up with longer lives across these five points.",
                  stats_from=("gdp_per_capita", "life_expectancy"))
    return b, ds


def _dataset(bundle, ds_id):
    return next(d for d in bundle["datasets"] if d["id"] == ds_id)


class TestLeanProjection(unittest.TestCase):
    def test_single_file_keys_match_3a_record(self):
        lean = _lean_fingerprint(_SINGLE_FP)
        # Same load-bearing keys as 3a's single-file record (no parts to drop).
        self.assertEqual(lean["algorithm"], "sha256")
        self.assertEqual(lean["digest"], _SINGLE_FP["digest"])
        self.assertEqual(lean["bytes"], _SINGLE_FP["bytes"])
        self.assertEqual(lean["url"], _SINGLE_FP["url"])
        self.assertIn("retrieved_at", lean)
        self.assertNotIn("files", lean)  # single fetch has no file count

    def test_combined_drops_parts_keeps_counts(self):
        lean = _lean_fingerprint(_COMBINED_FP)
        self.assertEqual(lean["digest"], _COMBINED_FP["digest"])
        self.assertEqual(lean["files"], _COMBINED_FP["files"])
        self.assertEqual(lean["bytes"], _COMBINED_FP["bytes"])
        self.assertNotIn("parts", lean)  # heavy per-part list is intentionally dropped

    def test_malformed_record_dropped(self):
        self.assertIsNone(_lean_fingerprint(None))
        self.assertIsNone(_lean_fingerprint({"algorithm": "sha256"}))  # missing digest/bytes
        self.assertIsNone(_lean_fingerprint("not-a-dict"))


class TestThreadedIntoProvenance(unittest.TestCase):
    def test_single_fingerprint_carried_through(self):
        b, ds = _bundle_with_fresh(source_fingerprint=_SINGLE_FP)
        prov = _dataset(b.build(), ds)
        self.assertIn("source_fingerprint", prov)
        fp = prov["source_fingerprint"]
        self.assertEqual(fp["algorithm"], "sha256")
        self.assertEqual(fp["digest"], _SINGLE_FP["digest"])
        self.assertEqual(fp["bytes"], _SINGLE_FP["bytes"])
        self.assertNotIn("parts", fp)

    def test_combined_fingerprint_carried_lean(self):
        b, ds = _bundle_with_fresh(source_fingerprint=_COMBINED_FP)
        fp = _dataset(b.build(), ds)["source_fingerprint"]
        self.assertEqual(fp["files"], _COMBINED_FP["files"])
        self.assertNotIn("parts", fp)

    def test_carrier_bundle_passes_integrity_gate(self):
        b, _ = _bundle_with_fresh(source_fingerprint=_SINGLE_FP)
        bundle = b.build()
        fatal = [f for f in integrity.run_integrity_checks(bundle)
                 if f.is_fatal(strict=True)]
        self.assertEqual(fatal, [], msg=[repr(f) for f in fatal])


class TestOptionalAndRootOnly(unittest.TestCase):
    def test_dataset_without_fingerprint_omits_key(self):
        b, ds = _bundle_with_fresh(source_fingerprint=None)
        self.assertNotIn("source_fingerprint", _dataset(b.build(), ds))

    def test_un_fingerprinted_bundle_passes_integrity_gate(self):
        b, _ = _bundle_with_fresh(source_fingerprint=None)
        bundle = b.build()
        fatal = [f for f in integrity.run_integrity_checks(bundle)
                 if f.is_fatal(strict=True)]
        self.assertEqual(fatal, [], msg=[repr(f) for f in fatal])

    def test_derived_dataset_ignores_fingerprint(self):
        # Even when a fingerprint is passed, a DERIVED dataset must omit it.
        b, ds = _bundle_with_fresh(source_fingerprint=_SINGLE_FP, derived=True)
        child = _dataset(b.build(), ds)
        self.assertTrue(child.get("derived_from"))
        self.assertNotIn("source_fingerprint", child)


class TestSchemaConsistency(unittest.TestCase):
    """The source_fingerprint block must be byte-identical across both schemas and the
    field set must match 3a's record keys exactly."""

    def _load(self, rel):
        with open(os.path.join(_REPO_ROOT, rel), encoding="utf-8") as fh:
            return json.load(fh)

    def test_both_schemas_define_identical_fingerprint_block(self):
        root = self._load("schema/story.schema.json")
        internal = self._load("internal/validate/story.schema.json")
        for sch in (root, internal):
            fp = sch["$defs"]["Dataset"]["properties"]["source_fingerprint"]
            self.assertEqual(fp["additionalProperties"], False)
            self.assertEqual(sorted(fp["required"]), ["algorithm", "bytes", "digest"])
        root_fp = root["$defs"]["Dataset"]["properties"]["source_fingerprint"]
        internal_fp = internal["$defs"]["Dataset"]["properties"]["source_fingerprint"]
        self.assertEqual(root_fp, internal_fp)

    def test_schema_props_match_3a_record_keys(self):
        sch = self._load("schema/story.schema.json")
        props = set(sch["$defs"]["Dataset"]["properties"]["source_fingerprint"]["properties"])
        # Every key the lean projection can emit must be a declared schema property
        # (additionalProperties:false would otherwise reject a carried fingerprint).
        self.assertEqual(set(_lean_fingerprint(_SINGLE_FP)) - props, set())
        self.assertEqual(set(_lean_fingerprint(_COMBINED_FP)) - props, set())


if __name__ == "__main__":
    unittest.main()
