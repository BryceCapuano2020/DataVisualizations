#!/usr/bin/env python3
"""Tests for agents/journalist/editorial_journalist.py — the journalism-editorial gate layer.

Covers the three checks moved out of integrity.py (causation-language, hypothesis-before-
correlation, robustness-nudge): that editorial_journalist raises each on a triggering bundle,
that integrity.run_integrity_checks NO LONGER raises any of them (the gate is genre-neutral),
and — the key behavior-preservation assertion — that the journalist's COMPOSED gate (integrity
∪ editorial_journalist, exactly as submit.run_integrity_report composes it) still raises all
three on inputs that triggered them before the split.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402
import editorial_journalist  # noqa: E402


# ---------------------------------------------------------------------------
# Bundle fixtures that trigger each of the three editorial checks.
# ---------------------------------------------------------------------------

def _dataset(ds_id, columns, rows, derived_from=None):
    ds = {
        "id": ds_id, "columns": columns, "rows": rows,
        "source_url": "https://example.org/" + ds_id, "publisher": "Example",
        "license": "CC BY 4.0", "retrieved_at": "2026-06-14T00:00:00Z",
    }
    if derived_from:
        ds["derived_from"] = derived_from
        ds["methodology_note"] = "inner join on key"
    return ds


_ROWS = [
    {"country": "A", "x": 1.0, "y": 2.0},
    {"country": "B", "x": 2.0, "y": 4.1},
    {"country": "C", "x": 3.0, "y": 5.9},
    {"country": "D", "x": 4.0, "y": 8.2},
    {"country": "E", "x": 5.0, "y": 9.8},
]


def _true_r():
    return integrity._pearson([r["x"] for r in _ROWS], [r["y"] for r in _ROWS])


def _base_bundle(stats, *, dek="d.", finding="There is one.",
                 expectation="Readers expect no relationship.", caption="scatter"):
    cols = [
        {"name": "country", "type": "string"},
        {"name": "x", "type": "number"},
        {"name": "y", "type": "number"},
    ]
    b = {
        "slug": "t", "title": "T", "dek": dek, "topic_tags": ["t"],
        "status": "draft", "published_at": None,
        "finding": finding,
        "datasets": [
            _dataset("a", [{"name": "country", "type": "string"}, {"name": "x", "type": "number"}],
                     [{"country": r["country"], "x": r["x"]} for r in _ROWS]),
            _dataset("b", [{"name": "country", "type": "string"}, {"name": "y", "type": "number"}],
                     [{"country": r["country"], "y": r["y"]} for r in _ROWS]),
            _dataset("joined", cols, _ROWS, derived_from=["a", "b"]),
        ],
        "visuals": [{
            "id": "v1", "dataset_id": "joined", "caption": caption,
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
            "stats": stats,
        }],
        "articles": [],
    }
    if expectation is not None:
        b["expectation"] = expectation
    return b


def _clean_stats():
    return {"relationship": "correlation", "pearson_r": round(_true_r(), 4),
            "source_dataset_id": "joined", "value_columns": ["x", "y"],
            "robustness": "log-x ok", "n": len(_ROWS)}


def _checks(findings):
    return {f.check for f in findings}


def _editorial(bundle):
    return editorial_journalist.run_editorial_checks(bundle, integrity.Finding)


def _composed(bundle):
    """The journalist's total gate exactly as submit.run_integrity_report composes it."""
    findings = integrity.run_integrity_checks(bundle)
    findings += editorial_journalist.run_editorial_checks(bundle, integrity.Finding)
    return findings


# ---------------------------------------------------------------------------
# editorial_journalist raises each check on a triggering bundle.
# ---------------------------------------------------------------------------

class TestEditorialRaises(unittest.TestCase):
    def test_causation_language_in_dek(self):
        bundle = _base_bundle(_clean_stats(), dek="Income rose because trade opened.")
        findings = _editorial(bundle)
        self.assertIn("causation-language", _checks(findings))
        self.assertTrue(any(f.is_fatal() for f in findings if f.check == "causation-language"))

    def test_causation_language_in_caption(self):
        bundle = _base_bundle(_clean_stats(), caption="growth driven by exports")
        self.assertIn("causation-language", _checks(_editorial(bundle)))

    def test_hypothesis_before_correlation_when_no_expectation(self):
        bundle = _base_bundle(_clean_stats(), expectation=None)
        findings = _editorial(bundle)
        self.assertIn("hypothesis-before-correlation", _checks(findings))

    def test_no_hypothesis_finding_when_expectation_present(self):
        bundle = _base_bundle(_clean_stats())  # has expectation
        self.assertNotIn("hypothesis-before-correlation", _checks(_editorial(bundle)))

    def test_robustness_nudge_when_no_robustness_note(self):
        s = _clean_stats()
        del s["robustness"]
        bundle = _base_bundle(s)
        self.assertIn("robustness-nudge", _checks(_editorial(bundle)))

    def test_clean_bundle_raises_nothing(self):
        self.assertEqual(_editorial(_base_bundle(_clean_stats())), [])


# ---------------------------------------------------------------------------
# integrity.run_integrity_checks is now GENRE-NEUTRAL: it raises none of the three.
# ---------------------------------------------------------------------------

class TestIntegrityNeutral(unittest.TestCase):
    def test_integrity_does_not_raise_causation(self):
        bundle = _base_bundle(_clean_stats(), dek="Income rose because trade opened.")
        self.assertNotIn("causation-language", _checks(integrity.run_integrity_checks(bundle)))

    def test_integrity_does_not_raise_hypothesis(self):
        bundle = _base_bundle(_clean_stats(), expectation=None)
        self.assertNotIn("hypothesis-before-correlation",
                         _checks(integrity.run_integrity_checks(bundle)))

    def test_integrity_does_not_raise_robustness(self):
        s = _clean_stats()
        del s["robustness"]
        bundle = _base_bundle(s)
        self.assertNotIn("robustness-nudge", _checks(integrity.run_integrity_checks(bundle)))


# ---------------------------------------------------------------------------
# KEY behavior-preservation: the COMPOSED journalist gate still raises all three.
# ---------------------------------------------------------------------------

class TestComposedGateUnchanged(unittest.TestCase):
    def test_composed_raises_all_three_when_all_triggered(self):
        s = _clean_stats()
        del s["robustness"]  # triggers robustness-nudge
        bundle = _base_bundle(
            s,
            dek="Income rose because trade opened.",  # triggers causation-language
            expectation=None,                         # triggers hypothesis-before-correlation
        )
        found = _checks(_composed(bundle))
        self.assertIn("causation-language", found)
        self.assertIn("hypothesis-before-correlation", found)
        self.assertIn("robustness-nudge", found)

    def test_composed_clean_bundle_clean(self):
        findings = _composed(_base_bundle(_clean_stats()))
        self.assertEqual([f for f in findings if f.is_fatal(strict=True)], [],
                         msg=[repr(f) for f in findings])


# ---------------------------------------------------------------------------
# Check 4: source -> claim link (ported from market-research).
# ---------------------------------------------------------------------------

class TestSourceClaimLink(unittest.TestCase):
    def test_clean_matching_source_passes(self):
        # _clean_stats ships source_dataset_id == the visual's dataset_id ("joined").
        self.assertNotIn("source-claim-link", _checks(_editorial(_base_bundle(_clean_stats()))))

    def test_mismatched_source_flags(self):
        s = _clean_stats()
        s["source_dataset_id"] = "a"  # a shipped dataset, but NOT the one the chart plots
        findings = _editorial(_base_bundle(s))
        self.assertIn("source-claim-link", _checks(findings))
        self.assertFalse(any(f.is_fatal() for f in findings if f.check == "source-claim-link"))

    def test_unshipped_source_flags(self):
        s = _clean_stats()
        s["source_dataset_id"] = "ghost"  # resolves to nothing in the bundle
        self.assertIn("source-claim-link", _checks(_editorial(_base_bundle(s))))

    def test_absent_source_dataset_id_is_noop(self):
        s = _clean_stats()
        del s["source_dataset_id"]  # recompute gate owns absence
        self.assertNotIn("source-claim-link", _checks(_editorial(_base_bundle(s))))


if __name__ == "__main__":
    unittest.main()
