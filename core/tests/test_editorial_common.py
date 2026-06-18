#!/usr/bin/env python3
"""Direct tests for the shared editorial causal scanner (core/editorial_common.py).

Exercise scan_causal_phrases at the module boundary with a minimal Finding stub: each canonical
phrase flags exactly one finding, word boundaries and case-insensitivity hold, the journalist's
default check name is emitted when not overridden, and the check name is configurable so a
different genre can reuse the scan with its own code. Stdlib only.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import editorial_common  # noqa: E402


class _Finding:
    """Minimal Finding stub mirroring integrity.Finding's signature."""

    def __init__(self, check, severity, message, where=""):
        self.check = check
        self.severity = severity
        self.message = message
        self.where = where


def _scan(text, *, severity="fatal", check=None):
    findings = []
    if check is None:
        editorial_common.scan_causal_phrases(text, "dek", findings, _Finding, severity)
    else:
        editorial_common.scan_causal_phrases(text, "dek", findings, _Finding, severity, check)
    return findings


class TestScanCausalPhrases(unittest.TestCase):
    def test_each_canonical_phrase_flags_one_finding(self):
        for phrase in editorial_common.CAUSAL_PHRASES:
            findings = _scan(f"It happened {phrase} of the trend.")
            hits = [f for f in findings if f.check == "causation-language"]
            self.assertEqual(len(hits), 1, msg=f"phrase {phrase!r}")
            self.assertIn(repr(phrase), hits[0].message)

    def test_default_check_name_is_causation_language(self):
        findings = _scan("Income rose because trade opened.")
        self.assertEqual([f.check for f in findings], ["causation-language"])

    def test_check_name_is_configurable(self):
        findings = _scan("Income rose because trade opened.", check="no-causal")
        self.assertEqual([f.check for f in findings], ["no-causal"])

    def test_severity_passes_through(self):
        findings = _scan("driven by exports", severity="warn")
        self.assertTrue(findings and all(f.severity == "warn" for f in findings))

    def test_case_insensitive(self):
        self.assertTrue(_scan("BECAUSE the data says so."))
        self.assertTrue(_scan("Driven By exports."))

    def test_word_boundary_no_substring_match(self):
        # "because" must not match inside a larger word.
        self.assertEqual(_scan("The becauseness of it all."), [])
        # an unrelated sentence with no banned phrase is a clean no-op.
        self.assertEqual(_scan("Exports rose while income climbed."), [])

    def test_non_string_and_empty_are_noops(self):
        self.assertEqual(_scan(None), [])
        self.assertEqual(_scan(""), [])
        self.assertEqual(_scan(123), [])

    def test_multiple_distinct_phrases_each_flag(self):
        findings = _scan("Rose because of trade, driven by exports, thanks to policy.")
        flagged = {f.message.split("'")[1] for f in findings}
        self.assertEqual(flagged, {"because", "driven by", "thanks to"})


class TestIsRfc3339(unittest.TestCase):
    """The shared RFC3339 check used by a genre's structural payload validator and its
    editorial as-of lint (single source of truth)."""

    def test_accepts_valid_with_z_and_offset(self):
        self.assertTrue(editorial_common.is_rfc3339("2026-06-17T13:21:46Z"))
        self.assertTrue(editorial_common.is_rfc3339("2026-06-17T13:21:46+00:00"))
        self.assertTrue(editorial_common.is_rfc3339("2026-06-17T13:21:46-05:00"))

    def test_rejects_garbage_empty_and_non_string(self):
        for bad in ("not-a-date", "2026-13-40", "", "   ", None, 123, {"as_of": "x"}):
            self.assertFalse(editorial_common.is_rfc3339(bad), repr(bad))


if __name__ == "__main__":
    unittest.main()
