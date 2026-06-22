#!/usr/bin/env python3
"""Tests for the STRUCTURE-FIRST change-point helper on agent/build_bundle.py:
add_change_point.

The load-bearing promises mirrored here:
  * add_change_point ships a derived dataset whose ONLY numeric value column (besides
    `fitted`) is the raw series value, plus a string `segment` label and a numeric `fitted`,
    computed by catalog.derive.segment_series_from_rows on the EXACT shipped (year, value)
    floats — so the integrity gate RECOMPUTES the SAME partition + fitted (no fatal findings)
    by construction;
  * tampering a shipped fitted/segment makes the gate FAIL (the recompute is authoritative);
  * a no-break (straight-line) entity raises ValueError (not a change-point story);
  * no stats badge (a change-point ships as data, exactly like a typology).

Run per-directory:  python3 -m pytest agent/tests -q
Stdlib + pytest only (mirrors the scheduled-agent env). Uses the real catalog/data dir
exactly like test_build_bundle_structure.py — us-state-unemployment/California segments into
5 runs (verified).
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

_SERIES = "us-state-unemployment"
_ENTITY = "California"          # segments into 5 runs (verified)


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


_HAS_CP = _has(_SERIES)


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _cp_bundle():
    b = BundleBuilder(slug="change-point-test", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected one smooth downward trend, no breaks.")
    b.add_change_point(_SERIES, entity=_ENTITY)
    return b


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_change_point_recompute_passes_integrity():
    """The build -> certify round-trip: a clean segmentation certifies with no fatal findings."""
    bundle = _cp_bundle().build()
    assert _fatal(bundle) == [], (
        "a clean change-point dataset must certify via the segmentation recompute")


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_change_point_dataset_shape():
    b = _cp_bundle()
    bundle = b.build()
    src_id = b._last_change_point["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert ds.get("derived_from") == [_SERIES]  # must be DERIVED
    cols = {c["name"]: c["type"] for c in ds["columns"]}
    assert cols.get("segment") == "string"
    assert cols.get("fitted") == "number"
    assert cols.get("year") == "string"
    # EXACTLY one numeric value column besides `fitted` (the integrity contract).
    numeric = [c["name"] for c in ds["columns"] if c["type"] == "number"]
    assert set(numeric) == {"unemployment_rate", "fitted"}
    # >= 2 segments formed.
    assert b._last_change_point["n_segments"] >= 2
    assert len({r["segment"] for r in ds["rows"]}) >= 2


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_change_point_default_visual_is_layered_segment_colored():
    bundle = _cp_bundle().build()
    spec = bundle["visuals"][0]["vega_lite"]
    assert "layer" in spec and len(spec["layer"]) == 3
    # The fitted-trend layer plots the fitted column on year, colored by segment.
    fit_layer = spec["layer"][2]
    assert fit_layer["encoding"]["y"]["field"] == "fitted"
    assert fit_layer["encoding"]["x"]["type"] == "quantitative"
    assert fit_layer["encoding"]["color"]["field"] == "segment"
    # All 3 layers share the x/y positional scales (layer3 plots y="fitted" on the SAME
    # y scale as vcol). Each must carry IDENTICAL axis titles, else Vega-Lite merges the
    # shared scale and joins the distinct titles -> garbled "...value, Fitted".
    x_titles = {lyr["encoding"]["x"]["title"] for lyr in spec["layer"]}
    y_titles = {lyr["encoding"]["y"]["title"] for lyr in spec["layer"]}
    assert len(x_titles) == 1
    assert len(y_titles) == 1


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_change_point_no_stats_badge():
    """A change-point ships as data, within contract — no stats badge on the visual."""
    bundle = _cp_bundle().build()
    vis = bundle["visuals"][0]
    assert "stats" not in vis or vis.get("stats") is None


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_tampered_fitted_fails_integrity():
    b = _cp_bundle()
    bundle = b.build()
    assert _fatal(bundle) == []  # clean first
    src_id = b._last_change_point["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    # Corrupt a shipped fitted far beyond the recompute tolerance.
    src["rows"][0]["fitted"] = src["rows"][0]["fitted"] + 100.0
    assert _fatal(bundle), "tampering a fitted value must produce a fatal finding"


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_change_point_panel_without_entity_raises():
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_change_point(_SERIES)  # a multi-entity panel needs an entity


@pytest.mark.skipif(not _HAS_CP, reason="catalog data not materialised")
def test_no_break_straight_line_raises():
    """A perfectly straight series has no detectable change point -> ValueError. We forge a
    synthetic straight-line CSV in the catalog data dir, build, and assert the raise, then
    clean up so the real catalog is untouched."""
    data_dir = os.path.join(_REPO_ROOT, "catalog", "data")
    line_id = "_cp_straight_line_fixture"
    csv_path = os.path.join(data_dir, f"{line_id}.csv")
    meta_path = os.path.join(data_dir, f"{line_id}.meta.json")
    import json
    try:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            f.write("iso3,country,year,metric\n")
            for i in range(30):
                f.write(f"AAA,Atlantis,{1990 + i},{10.0 + 3.0 * i}\n")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump({
                "title": "straight", "source_url": "https://example.org",
                "publisher": "Test", "license": "CC0",
                "retrieved_at": "2020-01-01T00:00:00Z",
            }, f)
        b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["economy"])
        with pytest.raises(ValueError):
            b.add_change_point(line_id, entity="AAA")
    finally:
        for p in (csv_path, meta_path):
            if os.path.exists(p):
                os.remove(p)
