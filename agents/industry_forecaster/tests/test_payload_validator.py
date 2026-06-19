#!/usr/bin/env python3
"""Structural-validator tests for validate_industry_forecaster_payload.

A complete, hand-built valid industry-forecaster bundle validates clean; a battery of
one-corruption-at-a-time mutations each produce a SPECIFIC error. (Unlike market-research,
there is no committed example JSON for this genre yet — the seam-4 capstone will author one —
so the valid fixture is built here and deep-copied per case so cases stay isolated.)

Stdlib-only unittest, no network (mirrors the journalist tests' bootstrap).
"""

import copy
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PKG_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_PKG_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import agents.industry_forecaster.genre as if_genre  # noqa: E402

_VALID_AS_OF = "2026-06-12T21:00:00Z"


def _valid_bundle():
    """A structurally-complete industry-forecaster bundle that must validate clean."""
    return {
        "slug": "ev-battery-2026",
        "title": "EV Battery Capacity 2026",
        "dek": "Where announced cell capacity is heading.",
        "topic_tags": ["energy"],
        "status": "published",
        "published_at": _VALID_AS_OF,
        "visuals": [{"id": "v1", "caption": "Announced capacity."}],
        "datasets": [{"id": "d1"}],
        "agent_type": "industry-forecaster",
        "payload": {
            "as_of": _VALID_AS_OF,
            "thesis": "Announced cell capacity is projected to outpace demand through 2027.",
            "subject": {
                "kind": "industry",
                "name": "EV battery manufacturing",
                "source": "BloombergNEF capacity tracker",
            },
            "forward_claims": [
                {
                    "claim": "Global cell capacity reaches 3 TWh by 2027.",
                    "basis": "analyst-projection",
                    "source": "BloombergNEF 2026 long-term outlook",
                },
            ],
            "coverage": {
                "covered": ["Announced gigafactory capacity"],
                "gaps": [
                    {
                        "what": "Yield ramp at new plants",
                        "reason": "Not disclosed at the cohort level.",
                        "as_of": _VALID_AS_OF,
                    },
                ],
            },
            "sections": [
                {"kind": "state-of-play", "heading": "Today", "prose": "Capacity stands at 1.5 TWh.",
                 "visual_ids": ["v1"]},
                {"kind": "trajectory", "heading": "Ahead", "prose": "Announced builds keep climbing."},
                {"kind": "dissent", "heading": "The other read", "prose": "Many announcements slip."},
            ],
            "limits": "Announced capacity is not realized capacity.",
        },
    }


class PayloadValidatorPositiveTest(unittest.TestCase):
    def test_valid_bundle_validates_clean(self):
        errs = if_genre.validate_industry_forecaster_payload(_valid_bundle())
        self.assertEqual(errs, [], f"expected no errors, got: {errs}")


class PayloadValidatorNegativeTest(unittest.TestCase):
    def setUp(self):
        self.bundle = _valid_bundle()

    def _errs(self):
        return if_genre.validate_industry_forecaster_payload(self.bundle)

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
            ["industry-forecaster bundle must carry a top-level payload object"],
        )

    def test_missing_thesis(self):
        del self.bundle["payload"]["thesis"]
        self._assert_any("payload.thesis is required")

    def test_empty_thesis(self):
        self.bundle["payload"]["thesis"] = "   "
        self._assert_any("payload.thesis is required")

    def test_missing_forward_claims(self):
        del self.bundle["payload"]["forward_claims"]
        self._assert_any("payload.forward_claims is required and must be a non-empty list")

    def test_empty_forward_claims(self):
        self.bundle["payload"]["forward_claims"] = []
        self._assert_any("payload.forward_claims is required and must be a non-empty list")

    def test_forward_claim_no_source_no_grounds(self):
        # Source removed and no grounds present → must carry one justification path.
        del self.bundle["payload"]["forward_claims"][0]["source"]
        self._assert_any("payload.forward_claims[0] must carry either a source or resolving grounds")

    def test_forward_claim_empty_source_no_grounds(self):
        # A present-but-empty source is an error, AND (no grounds) the must-justify error fires.
        self.bundle["payload"]["forward_claims"][0]["source"] = "  "
        self._assert_any("payload.forward_claims[0].source, when present, must be a non-empty string")
        self._assert_any("payload.forward_claims[0] must carry either a source or resolving grounds")

    def test_forward_claim_grounds_only_resolves_clean(self):
        # No source, but grounds resolving to a real dataset id → clean (the data-grounded path).
        fc = self.bundle["payload"]["forward_claims"][0]
        del fc["source"]
        fc["grounds"] = ["d1"]
        self.assertEqual(self._errs(), [], f"expected clean, got: {self._errs()}")

    def test_forward_claim_grounds_resolves_to_visual(self):
        # grounds may resolve to a visual id as well as a dataset id.
        fc = self.bundle["payload"]["forward_claims"][0]
        del fc["source"]
        fc["grounds"] = ["v1"]
        self.assertEqual(self._errs(), [], f"expected clean, got: {self._errs()}")

    def test_forward_claim_grounds_unresolved(self):
        # A grounds id that does not resolve → error naming the bad id; and (no valid source/grounds)
        # the must-justify error also fires.
        fc = self.bundle["payload"]["forward_claims"][0]
        del fc["source"]
        fc["grounds"] = ["nope-not-real"]
        self._assert_any("grounds references unknown id 'nope-not-real'")
        self._assert_any("payload.forward_claims[0] must carry either a source or resolving grounds")

    def test_forward_claim_grounds_empty_list(self):
        fc = self.bundle["payload"]["forward_claims"][0]
        del fc["source"]
        fc["grounds"] = []
        self._assert_any("payload.forward_claims[0].grounds, when present, must be a non-empty list")

    def test_forward_claim_source_keeps_working(self):
        # Source-only (no grounds) is still the existing, valid path.
        self.assertEqual(self._errs(), [], f"expected clean, got: {self._errs()}")

    def test_forward_claim_bad_basis(self):
        self.bundle["payload"]["forward_claims"][0]["basis"] = "gut-feel"
        self._assert_any("payload.forward_claims[0].basis 'gut-feel' is not one of")

    def test_forward_claim_missing_claim(self):
        del self.bundle["payload"]["forward_claims"][0]["claim"]
        self._assert_any("payload.forward_claims[0].claim is required")

    def test_subject_bad_kind(self):
        self.bundle["payload"]["subject"]["kind"] = "crypto"
        self._assert_any("payload.subject.kind 'crypto' is not one of")

    def test_subject_missing_source(self):
        del self.bundle["payload"]["subject"]["source"]
        self._assert_any("payload.subject.source is required")

    def test_section_bad_kind(self):
        self.bundle["payload"]["sections"][0]["kind"] = "speculation"
        self._assert_any("is not one of")

    def test_section_dangling_visual_id(self):
        self.bundle["payload"]["sections"][0]["visual_ids"] = ["v-does-not-exist"]
        self._assert_any("v-does-not-exist")

    def test_empty_sections(self):
        self.bundle["payload"]["sections"] = []
        self._assert_any("payload.sections is required and must be a non-empty list")

    def test_missing_as_of(self):
        del self.bundle["payload"]["as_of"]
        self._assert_any("payload.as_of is required")

    def test_garbage_as_of(self):
        self.bundle["payload"]["as_of"] = "not-a-timestamp"
        self._assert_any("payload.as_of is not a valid RFC3339")

    def test_missing_limits(self):
        del self.bundle["payload"]["limits"]
        self._assert_any("payload.limits is required")

    def test_gap_missing_reason(self):
        del self.bundle["payload"]["coverage"]["gaps"][0]["reason"]
        self._assert_any("payload.coverage.gaps[0].reason is required")


if __name__ == "__main__":
    unittest.main()
