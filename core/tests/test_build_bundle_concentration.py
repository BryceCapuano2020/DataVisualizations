#!/usr/bin/env python3
"""Tests for agent/build_bundle.py::add_concentration — the CERTIFIED descriptive
concentration/inequality finding (Gini + optional top-k share).

The load-bearing promise: a concentration bundle the builder produces RECOMPUTE-PASSES the
integrity gate (which recomputes gini / top_k_share from the shipped value column via
catalog.derive.gini_from_rows / topk_share_from_rows), carries a `concentration` badge
(relationship "concentration", value_column + gini + n present, source_dataset_id pointing at
the in-bundle dataset whose column it measures), and matches a hand-computed Gini for a tiny
fixture. Degenerate inputs (negative value, missing column) raise ValueError; a constant
column certifies with Gini 0.

Run per-directory:  python3 -m pytest agent/tests -q
Stdlib + pytest only; NO materialised catalog data needed (the column lives on a hand-built
fresh dataset).
"""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import bundle_builder as build_bundle  # noqa: E402
from core.bundle_builder import BundleBuilder  # noqa: E402
from core import integrity  # noqa: E402

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _gini_by_formula(values):
    """The same sorted-rank Gini the core computes, recomputed independently in the test."""
    xs = sorted(values)
    n = len(xs)
    total = sum(xs)
    weighted = sum((i + 1) * x for i, x in enumerate(xs))
    return (2.0 * weighted) / (n * total) - (n + 1.0) / n


# A tiny SKEWED fixture: four 1s and a 6. Hand Gini = 0.4, top-1 share = 0.6.
_FIXTURE = [1.0, 1.0, 1.0, 1.0, 6.0]
_COLS = [
    {"name": "country", "type": "string"},
    {"name": "emissions", "type": "number"},
]


def _skewed_rows():
    labels = ["A", "B", "C", "D", "E"]
    return [{"country": labels[i], "emissions": v} for i, v in enumerate(_FIXTURE)]


def _builder_with_dataset(rows, ds_id="conc-ds"):
    b = BundleBuilder(slug="conc-test", title="T", dek="D", topic_tags=["climate"])
    b.set_expectation("We expected emissions to be spread evenly, not concentrated.")
    b.add_fresh_dataset(ds_id, _COLS, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    return b


def test_concentration_certifies_clean_and_matches_hand_gini():
    b = _builder_with_dataset(_skewed_rows())
    b.add_concentration("conc-ds", "emissions", top_k=1)
    bundle = b.build()

    assert _fatal(bundle) == [], "the concentration bundle must certify clean"

    # Locate the badge.
    badge = bundle["visuals"][0]["stats"]
    assert badge["relationship"] == "concentration"
    assert badge["source_dataset_id"] == "conc-ds"
    conc = badge["concentration"]
    assert conc["value_column"] == "emissions"
    assert conc["n"] == 5

    expected_gini = _gini_by_formula(_FIXTURE)
    assert expected_gini == pytest.approx(0.4, abs=1e-12)  # the known fixture value
    assert conc["gini"] == pytest.approx(expected_gini, abs=1e-9)

    assert conc["top_k"] == 1
    assert conc["top_k_share"] == pytest.approx(6.0 / 10.0, abs=1e-9)  # 0.6


def test_concentration_without_top_k_omits_share():
    b = _builder_with_dataset(_skewed_rows())
    b.add_concentration("conc-ds", "emissions")
    conc = b.build()["visuals"][0]["stats"]["concentration"]
    assert "top_k" not in conc
    assert "top_k_share" not in conc
    assert _fatal(b.build()) == []


def test_constant_column_gives_gini_zero_and_certifies():
    rows = [{"country": c, "emissions": 5.0} for c in ("A", "B", "C", "D")]
    b = _builder_with_dataset(rows)
    b.add_concentration("conc-ds", "emissions")
    bundle = b.build()
    assert _fatal(bundle) == [], "a perfectly-even column must certify clean"
    assert bundle["visuals"][0]["stats"]["concentration"]["gini"] == pytest.approx(0.0, abs=1e-12)


def test_negative_value_raises():
    rows = [{"country": "A", "emissions": -1.0}, {"country": "B", "emissions": 5.0},
            {"country": "C", "emissions": 3.0}]
    b = _builder_with_dataset(rows)
    with pytest.raises(ValueError):
        b.add_concentration("conc-ds", "emissions")


def test_missing_column_raises():
    b = _builder_with_dataset(_skewed_rows())
    with pytest.raises(ValueError):
        b.add_concentration("conc-ds", "not_a_column")
