#!/usr/bin/env python3
"""Tests for BundleBuilder.add_beat_contribution — the one-call ingest for the evidence a
fanned-out researcher subagent returns (a plain JSON dict), so the lead-editor orchestrator
integrates a beat in ONE call instead of hand-wiring dataset + visual + beat_id.

The contract under test: each evidence kind (join_sources / control_for / fresh) routes
through the existing certified add_* helpers, stamps the contribution's beat_id onto the
produced visual, optionally updates the beat's claim, and returns the new visual id — adding
no math/rendering. The validation guards (no spine, unknown beat_id, unknown kind, non-
whitelisted fresh method) fail fast. The end-to-end case assembles a whole bundle via
set_spine + add_beat_contribution and asserts it RECOMPUTE-PASSES both gates with no fatal.

Catalog-backed cases mirror test_build_bundle_synthesis (real primitives so the envelopes are
shaped exactly like production output and the gate recomputes identically), skipped when the
data is not materialised; the fresh + pure-validation cases need no catalog. Stdlib + pytest.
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

from core.bundle_builder import BundleBuilder  # noqa: E402
from core import integrity, coherence  # noqa: E402


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


def _fatal(findings):
    return [f for f in findings if f.is_fatal(strict=True)]


_JOIN_HAS = _has("life-expectancy") and _has("gdp-per-capita")
_CTRL_HAS = _JOIN_HAS and _has("co2-per-capita")


def _spine_builder():
    """A two-beat builder ready for contributions."""
    b = BundleBuilder(slug="beats", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected national income to track how long people live.")
    b.set_spine(
        "Wealth shapes how long people live, but the link is not the whole story.",
        [
            {"id": "income", "question": "Does income track life expectancy?"},
            {"id": "freshen", "question": "What does a fresh series add?"},
        ],
    )
    return b


# --- validation guards (no catalog needed) ----------------------------------

def test_no_spine_raises():
    b = BundleBuilder(slug="x", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_beat_contribution({"beat_id": "income", "evidence": {"kind": "fresh"}})


def test_unknown_beat_id_raises():
    b = _spine_builder()
    with pytest.raises(ValueError):
        b.add_beat_contribution({"beat_id": "nope", "evidence": {"kind": "fresh"}})


def test_unknown_evidence_kind_raises():
    b = _spine_builder()
    with pytest.raises(ValueError):
        b.add_beat_contribution({"beat_id": "income", "evidence": {"kind": "wat"}})


def test_non_whitelisted_fresh_method_raises():
    b = _spine_builder()
    contribution = {
        "beat_id": "freshen",
        "evidence": {"kind": "fresh",
                     "dataset": _fresh_dataset_kwargs(),
                     "visual": {"method": "build", "args": {}}},
    }
    with pytest.raises(ValueError):
        b.add_beat_contribution(contribution)


# --- fresh evidence (no catalog dependency) ---------------------------------

def _fresh_dataset_kwargs():
    """A small fresh time-series the change-point builder can fit."""
    rows = [{"year": str(2000 + i), "swe": v}
            for i, v in enumerate([10, 11, 9, 10, 11, 40, 41, 39, 40, 42])]
    return dict(
        ds_id="fresh-swe",
        columns=[{"name": "year", "type": "string"}, {"name": "swe", "type": "number"}],
        rows=rows,
        source_url="https://example.gov/swe",
        publisher="Example Agency",
        license="public-domain",
    )


def test_fresh_contribution_round_trips_and_stamps_beat():
    b = _spine_builder()
    contribution = {
        "beat_id": "freshen",
        "claim": "A fresh snow-water series jumps mid-year.",
        "evidence": {
            "kind": "fresh",
            "dataset": _fresh_dataset_kwargs(),
            "visual": {"method": "add_change_point_from_dataset",
                       "args": {"value": "swe",
                                "caption": "Snow-water equivalent steps up partway through "
                                           "the year, a clear regime shift in the series."}},
        },
    }
    vid = b.add_beat_contribution(contribution)
    bundle = b.build()
    vis = next(v for v in bundle["visuals"] if v["id"] == vid)
    assert vis["beat_id"] == "freshen"
    # The fresh dataset shipped; the change-point builder derives its segments dataset from it.
    assert any(d["id"] == "fresh-swe" for d in bundle["datasets"])
    beat = next(bt for bt in bundle["spine"]["beats"] if bt["id"] == "freshen")
    assert beat["claim"] == "A fresh snow-water series jumps mid-year."


# --- catalog-backed: join_sources -------------------------------------------

@pytest.mark.skipif(not _JOIN_HAS, reason="catalog data not materialised")
def test_join_sources_contribution_builds_scatter_and_updates_claim():
    from catalog.derive import join_sources
    env = join_sources(["life-expectancy", "gdp-per-capita"], year="auto")
    b = _spine_builder()
    contribution = {
        "beat_id": "income",
        "claim": "Richer countries live measurably longer.",
        "evidence": {
            "kind": "join_sources",
            "envelope": env,
            "x": "gdp_per_capita", "y": "life_expectancy",
            "stats_from": ("gdp_per_capita", "life_expectancy"),
            "caption": "Across countries, higher GDP per capita lines up with longer lives.",
            "tooltip": [{"field": "label", "type": "nominal"}],
        },
    }
    vid = b.add_beat_contribution(contribution)
    bundle = b.build()
    vis = next(v for v in bundle["visuals"] if v["id"] == vid)
    assert vis["beat_id"] == "income"
    assert vis["stats"]["relationship"] == "correlation"
    beat = next(bt for bt in bundle["spine"]["beats"] if bt["id"] == "income")
    assert beat["claim"] == "Richer countries live measurably longer."
    assert _fatal(integrity.run_integrity_checks(bundle)) == []


# --- catalog-backed: control_for --------------------------------------------

@pytest.mark.skipif(not _CTRL_HAS, reason="catalog data not materialised")
def test_control_for_contribution_round_trips_with_badge_and_beat():
    from catalog.derive import control_for
    env = control_for("life-expectancy", "co2-per-capita", ["gdp-per-capita"])
    b = _spine_builder()
    contribution = {
        "beat_id": "income",
        "evidence": {
            "kind": "control_for",
            "envelope": env,
            "caption": "The CO2-longevity link mostly reflects wealth, not emissions.",
        },
    }
    vid = b.add_beat_contribution(contribution)
    bundle = b.build()
    vis = next(v for v in bundle["visuals"] if v["id"] == vid)
    assert vis["beat_id"] == "income"
    assert vis["stats"]["relationship"] == "decomposition"
    assert _fatal(integrity.run_integrity_checks(bundle)) == []


# --- end-to-end: a whole 2-beat bundle assembled only via contributions ------

@pytest.mark.skipif(not _JOIN_HAS, reason="catalog data not materialised")
def test_end_to_end_bundle_passes_integrity_and_coherence():
    from catalog.derive import join_sources
    env = join_sources(["life-expectancy", "gdp-per-capita"], year="auto")
    b = _spine_builder()
    # Beat 1: a catalog join_sources scatter.
    b.add_beat_contribution({
        "beat_id": "income",
        "claim": "Richer countries live measurably longer.",
        "evidence": {
            "kind": "join_sources", "envelope": env,
            "x": "gdp_per_capita", "y": "life_expectancy",
            "stats_from": ("gdp_per_capita", "life_expectancy"),
            "caption": "Across countries, higher GDP per capita lines up with longer lives.",
            "tooltip": [{"field": "label", "type": "nominal"}],
        },
    })
    # Beat 2: a fresh series + a whitelisted from-dataset visual.
    b.add_beat_contribution({
        "beat_id": "freshen",
        "claim": "A fresh snow-water series jumps mid-year.",
        "evidence": {
            "kind": "fresh", "dataset": _fresh_dataset_kwargs(),
            "visual": {"method": "add_change_point_from_dataset",
                       "args": {"value": "swe",
                                "caption": "Snow-water equivalent steps up partway through "
                                           "the year, a clear regime shift in the series."}},
        },
    })
    bundle = b.build()
    assert _fatal(integrity.run_integrity_checks(bundle)) == [], "integrity must have no fatal"
    assert _fatal(coherence.run_coherence_checks(bundle)) == [], "coherence must have no fatal"
    # Every beat earned a chart, every chart attached to a beat.
    referenced = {v.get("beat_id") for v in bundle["visuals"]}
    assert referenced == {"income", "freshen"}
