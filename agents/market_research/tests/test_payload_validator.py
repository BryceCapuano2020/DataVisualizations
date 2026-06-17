#!/usr/bin/env python3
"""Structural-validator tests for validate_market_research_payload.

The committed schema/examples/market-research-explainer.json payload must validate
clean; a battery of one-corruption-at-a-time mutations of that same example must each
produce a SPECIFIC error. The example is deep-copied per case so cases stay isolated.

Stdlib-only unittest, no network (mirrors the journalist tests' bootstrap).
"""

import copy
import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PKG_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_PKG_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import agents.market_research.genre as mr_genre  # noqa: E402

_EXAMPLE_PATH = os.path.join(
    _REPO_ROOT, "schema", "examples", "market-research-explainer.json"
)


def _load_example():
    with open(_EXAMPLE_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


class PayloadValidatorPositiveTest(unittest.TestCase):
    def test_committed_example_validates_clean(self):
        bundle = _load_example()
        errs = mr_genre.validate_market_research_payload(bundle)
        self.assertEqual(errs, [], f"expected no errors, got: {errs}")


class PayloadValidatorNegativeTest(unittest.TestCase):
    def setUp(self):
        self.bundle = _load_example()

    def _errs(self):
        return mr_genre.validate_market_research_payload(self.bundle)

    def _assert_any(self, needle):
        errs = self._errs()
        self.assertTrue(
            any(needle in e for e in errs),
            f"expected an error containing {needle!r}, got: {errs}",
        )

    def test_missing_payload(self):
        del self.bundle["payload"]
        self.assertEqual(
            self._errs(),
            ["market-research bundle must carry a top-level payload object"],
        )

    def test_missing_as_of(self):
        del self.bundle["payload"]["as_of"]
        self._assert_any("payload.as_of is required")

    def test_garbage_as_of(self):
        self.bundle["payload"]["as_of"] = "not-a-timestamp"
        self._assert_any("payload.as_of is not a valid RFC3339")

    def test_empty_sections(self):
        self.bundle["payload"]["sections"] = []
        self._assert_any("payload.sections is required and must be a non-empty list")

    def test_section_bad_kind(self):
        self.bundle["payload"]["sections"][0]["kind"] = "speculation"
        self._assert_any("is not one of")

    def test_section_dangling_visual_id(self):
        self.bundle["payload"]["sections"][0]["visual_ids"] = ["v-does-not-exist"]
        self._assert_any("v-does-not-exist")

    def test_gap_missing_reason(self):
        del self.bundle["payload"]["coverage"]["gaps"][0]["reason"]
        self._assert_any("payload.coverage.gaps[0].reason is required")

    def test_gap_bad_as_of(self):
        self.bundle["payload"]["coverage"]["gaps"][0]["as_of"] = "yesterday"
        self._assert_any("payload.coverage.gaps[0].as_of is not a valid RFC3339")

    def test_missing_limits(self):
        del self.bundle["payload"]["limits"]
        self._assert_any("payload.limits is required")

    def test_subject_missing_source(self):
        del self.bundle["payload"]["subject"]["source"]
        self._assert_any("payload.subject.source is required")

    def test_subject_bad_kind(self):
        self.bundle["payload"]["subject"]["kind"] = "crypto"
        self._assert_any("payload.subject.kind 'crypto' is not one of")

    def test_coverage_not_object(self):
        self.bundle["payload"]["coverage"] = ["covered things"]
        self._assert_any("payload.coverage is required and must be an object")


if __name__ == "__main__":
    unittest.main()
