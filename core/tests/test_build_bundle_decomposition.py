#!/usr/bin/env python3
"""Tests for agent/build_bundle.py::add_decomposition — the DESCRIPTIVE association-
decomposition finding.

The load-bearing promise: a decomposition bundle the builder produces RECOMPUTE-PASSES the
integrity gate (which recomputes total_r / adjusted_r / share_accounted from the shipped rows
via catalog.derive.decompose_association_from_rows), carries a `decomposition` badge
(relationship "decomposition", outcome + focal + adjustors present), declares the entity key +
outcome + focal + adjustor columns, and ships a default caption that is strictly descriptive
(NO mediation/pathway/channel/causal-mechanism words). An undefined decomposition must raise
ValueError.

Verified on real catalog data: life-expectancy ~ co2-per-capita | gdp-per-capita at year
auto=2022 — the unadjusted association (~+0.72) attenuates to ~+0.01 after adjusting for GDP
(share ~0.99), with focal VIF ~4.9 (clean, NOT collinear). Mirrors test_build_bundle_within.py's
real-_DATA_DIR sourcing (gated to skip when the catalog data isn't materialised). Stdlib +
pytest only.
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

_OUTCOME = "life-expectancy"
_FOCAL = "co2-per-capita"
_ADJUSTORS = ["gdp-per-capita"]

# Mediation/causal-mechanism words that must NEVER appear in user-facing decomposition text.
_BANNED = [
    "mediates", "mediated", "mediation", "mediator", "mediating",
    "pathway", "channel", "operates through", "works through", "acts through",
    "transmitted through", "transmits", "indirect effect",
    "because", "due to", "driven by", "drives", "leads to", "leading to",
    "causes", "caused by", "results in",
]


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


_HAS_DATA = _has(_OUTCOME) and _has(_FOCAL) and all(_has(a) for a in _ADJUSTORS)


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _decomposition_bundle():
    b = BundleBuilder(slug="decomp-test", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected CO2 per capita to track life expectancy even after "
                      "adjusting for wealth.")
    b.add_decomposition(_OUTCOME, _FOCAL, _ADJUSTORS)
    return b


@pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")
def test_decomposition_recompute_passes_integrity():
    bundle = _decomposition_bundle().build()
    assert _fatal(bundle) == [], (
        "a clean decomposition + engine-built badge must pass integrity")


@pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")
def test_decomposition_badge_shape():
    b = _decomposition_bundle()
    bundle = b.build()
    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "decomposition"
    dec = stats["decomposition"]
    assert dec["outcome"] == "life_expectancy"
    assert dec["focal"]["name"] == "co2_per_capita"
    assert [a["name"] for a in dec["adjustors"]] == ["gdp_per_capita"]
    for key in ("total_r", "adjusted_r", "share_accounted", "n"):
        assert key in dec
    # The association genuinely attenuates after adjusting for GDP.
    assert abs(dec["adjusted_r"]) < abs(dec["total_r"])
    assert b._last_decomposition["source_dataset_id"] == stats["source_dataset_id"]


@pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")
def test_decomposition_dataset_declares_columns():
    b = _decomposition_bundle()
    bundle = b.build()
    src_id = bundle["visuals"][0]["stats"]["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert src.get("derived_from") == [_OUTCOME, _FOCAL] + _ADJUSTORS
    cols = {c["name"]: c["type"] for c in src["columns"]}
    assert cols.get("iso3") == "string"
    assert cols.get("life_expectancy") == "number"
    assert cols.get("co2_per_capita") == "number"
    assert cols.get("gdp_per_capita") == "number"


@pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")
def test_default_caption_is_mediation_word_free():
    bundle = _decomposition_bundle().build()
    caption = bundle["visuals"][0]["caption"].lower()
    for word in _BANNED:
        assert word not in caption, f"banned word {word!r} in default caption: {caption!r}"


@pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")
def test_undefined_decomposition_raises_value_error():
    # A nonsense pairing of a dataset with itself as focal AND adjustor is perfectly
    # collinear -> singular fit -> decompose_association returns None -> raise.
    b = BundleBuilder(slug="decomp-bad", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_decomposition(_OUTCOME, _FOCAL, [_FOCAL])
