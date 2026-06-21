#!/usr/bin/env python3
"""Tests for core/bundle_builder.py's OPTIONAL `stats.control_swap` stamping (commit B5b).

The promise: when the builder finalizes a DECOMPOSITION or REGRESSION visual, it screens the
SOURCE dataset's (stats.source_dataset_id) LEFTOVER numeric columns — every declared number
column NOT in the headline model (not the outcome, not the focal, not a base adjustor) and NOT a
synthetic added-variable residual column — as SINGLE-ADJUSTOR confound candidates via the SHARED
certified catalog.derive.screen_confounds_from_rows. Each candidate lets a reader toggle "what if
I controlled for this one covariate?" against the focal association. It is STRICTLY ADDITIVE —
never load-bearing — so a source with no leftover covariates is a clean no-op.

builder == core: every candidate's adjusted_r / share_accounted / vif EQUAL a direct
screen_confounds_from_rows call on the SAME shipped rows, so builder and (the forthcoming) gate
recompute agree by construction (both screen over ds["rows"] of source_dataset_id).

Two realities are covered:
  * The realistic future state, exercised via the add_visual ESCAPE HATCH with a hand-built
    decomposition / regression badge whose source dataset carries genuine leftover covariates
    (this is exactly what _attach_control_swap sees). control_swap fires; builder == core; the
    synthetic `resid_*` columns are excluded.
  * The CURRENT add_decomposition_from_dataset / add_regression_from_dataset pipeline, whose
    DERIVED source dataset strips the input's extra covariates (decomposition) or carries only
    added-variable residual columns (regression) — so control_swap correctly does NOT fire. This
    documents that, today, no extra-covariate channel reaches the derived source dataset.

Stdlib + pytest only; NO materialised catalog data needed.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.bundle_builder import BundleBuilder  # noqa: E402
from catalog.derive import screen_confounds_from_rows  # noqa: E402

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"


def _builder():
    b = BundleBuilder(slug="cs", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the focal not to relate to the outcome.")
    return b


def _scatter_spec(x, y):
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "mark": "circle",
        "encoding": {
            "x": {"field": x, "type": "quantitative"},
            "y": {"field": y, "type": "quantitative"},
        },
    }


def _assert_candidates_match_core(swap, rows, outcome, focal, candidate_fields,
                                  focal_transform="raw"):
    """Prove builder output == a direct screen_confounds_from_rows call on the same rows."""
    rec = screen_confounds_from_rows(
        rows, outcome, focal, candidate_fields, focal_transform=focal_transform)
    assert rec is not None
    assert swap["total_r"] == rec["total_r"]
    assert swap["n"] == rec["n"]
    by_field = {c["field"]: c for c in swap["candidates"]}
    rec_by_field = {c["field"]: c for c in rec["candidates"]}
    assert set(by_field) == set(rec_by_field), "builder & core must screen the SAME candidates"
    for f, core_c in rec_by_field.items():
        bc = by_field[f]
        assert bc["adjusted_r"] == core_c["adjusted_r"]
        assert bc["share_accounted"] == core_c["share_accounted"]
        assert bc["vif"] == core_c["vif"]


# Shared rows: outcome, focal, adj1 (the headline model) + two leftover covariates.
def _rich_rows():
    base = [
        ("AAA", 10, 1, 5, 2, 9), ("BBB", 13, 2, 4, 4, 7), ("CCC", 17, 3, 6, 3, 8),
        ("DDD", 19, 4, 5, 6, 5), ("EEE", 24, 5, 7, 5, 6), ("FFF", 27, 6, 4, 8, 4),
        ("GGG", 31, 7, 8, 7, 3), ("HHH", 34, 8, 5, 9, 2), ("III", 39, 9, 9, 10, 1),
        ("JJJ", 41, 10, 6, 11, 0),
    ]
    return [{"label": k, "outcome": float(o), "focal": float(fc),
             "adj1": float(a), "cand_a": float(ca), "cand_b": float(cb)}
            for k, o, fc, a, ca, cb in base]


_RICH_COLS = [
    {"name": "label", "type": "string"},
    {"name": "outcome", "type": "number"},
    {"name": "focal", "type": "number"},
    {"name": "adj1", "type": "number"},
    {"name": "cand_a", "type": "number"},
    {"name": "cand_b", "type": "number"},
]


# ---------------------------------------------------------------------------
# DECOMPOSITION badge over a source dataset WITH leftover covariates -> control_swap.
# (add_visual escape hatch: source_dataset_id points at the rich dataset itself.)
# ---------------------------------------------------------------------------

def test_decomposition_badge_emits_control_swap():
    rows = _rich_rows()
    b = _builder()
    b.add_fresh_dataset("dc", _RICH_COLS, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    badge = {
        "relationship": "decomposition",
        "source_dataset_id": "dc",
        "n": len(rows),
        "decomposition": {
            "outcome": "outcome",
            "focal": {"name": "focal", "transform": "raw", "vif": 1.0},
            "adjustors": [{"name": "adj1", "transform": "raw", "vif": 1.0}],
            "total_r": 0.99, "adjusted_r": 0.9, "share_accounted": 0.1, "n": len(rows),
        },
    }
    b.add_visual("dc", "outcome vs focal", _scatter_spec("focal", "outcome"),
                 stats=badge, title="Outcome by focal")
    bundle = b.build()

    swap = bundle["visuals"][0]["stats"]["control_swap"]
    assert swap["outcome"] == "outcome"
    assert swap["focal"] == {"field": "focal", "transform": "raw"}
    assert swap["base_adjustors"] == ["adj1"]
    # Candidates are EXACTLY the leftover numeric columns (outcome/focal/adj1 excluded).
    assert {c["field"] for c in swap["candidates"]} == {"cand_a", "cand_b"}
    ds = next(d for d in b._datasets if d["id"] == "dc")
    _assert_candidates_match_core(swap, ds["rows"], "outcome", "focal", ["cand_a", "cand_b"])


# ---------------------------------------------------------------------------
# REGRESSION badge: predictors[0] is the focal, the rest are base_adjustors. Synthetic
# `resid_*` columns on the source are EXCLUDED — only genuine leftovers are screened.
# ---------------------------------------------------------------------------

def test_regression_badge_emits_control_swap_excluding_residuals():
    rows = [dict(r, resid_outcome=0.1, resid_focal=0.2) for r in _rich_rows()]
    cols = _RICH_COLS + [
        {"name": "resid_outcome", "type": "number"},
        {"name": "resid_focal", "type": "number"},
    ]
    b = _builder()
    b.add_fresh_dataset("rg", cols, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    badge = {
        "relationship": "regression",
        "source_dataset_id": "rg",
        "n": len(rows),
        "model": {
            "outcome": "outcome",
            "predictors": [
                {"name": "focal", "transform": "raw", "beta_std": 0.8, "vif": 1.0},
                {"name": "adj1", "transform": "raw", "beta_std": 0.1, "vif": 1.0},
            ],
            "r2": 0.9, "n": len(rows), "pooled": False,
        },
    }
    b.add_visual("rg", "outcome on focal + adj1", _scatter_spec("focal", "outcome"),
                 stats=badge, title="Outcome by focal")
    bundle = b.build()

    swap = bundle["visuals"][0]["stats"]["control_swap"]
    assert swap["outcome"] == "outcome"
    assert swap["focal"] == {"field": "focal", "transform": "raw"}
    assert swap["base_adjustors"] == ["adj1"]
    # cand_a / cand_b are screened; resid_outcome / resid_focal are NOT (synthetic AV residuals).
    assert {c["field"] for c in swap["candidates"]} == {"cand_a", "cand_b"}
    ds = next(d for d in b._datasets if d["id"] == "rg")
    _assert_candidates_match_core(swap, ds["rows"], "outcome", "focal", ["cand_a", "cand_b"])


# ---------------------------------------------------------------------------
# NO leftover candidates -> NO control_swap (clean no-op).
# ---------------------------------------------------------------------------

def test_badge_without_leftover_columns_omits_control_swap():
    rows = [{"label": r["label"], "outcome": r["outcome"],
             "focal": r["focal"], "adj1": r["adj1"]} for r in _rich_rows()]
    cols = [{"name": "label", "type": "string"},
            {"name": "outcome", "type": "number"},
            {"name": "focal", "type": "number"},
            {"name": "adj1", "type": "number"}]
    b = _builder()
    b.add_fresh_dataset("tight", cols, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    badge = {
        "relationship": "decomposition",
        "source_dataset_id": "tight",
        "n": len(rows),
        "decomposition": {
            "outcome": "outcome",
            "focal": {"name": "focal", "transform": "raw", "vif": 1.0},
            "adjustors": [{"name": "adj1", "transform": "raw", "vif": 1.0}],
            "total_r": 0.99, "adjusted_r": 0.9, "share_accounted": 0.1, "n": len(rows),
        },
    }
    b.add_visual("tight", "outcome vs focal", _scatter_spec("focal", "outcome"),
                 stats=badge, title="Outcome by focal")
    bundle = b.build()
    assert "control_swap" not in bundle["visuals"][0]["stats"], \
        "no leftover numeric columns -> clean no-op (no control_swap)"


# ---------------------------------------------------------------------------
# NON-decomposition/regression badge (correlation) -> NO control_swap, even with leftovers.
# ---------------------------------------------------------------------------

def test_correlation_badge_has_no_control_swap():
    rows = _rich_rows()
    b = _builder()
    b.add_fresh_dataset("corr", _RICH_COLS, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_scatter("corr", "focal", "outcome", "focal vs outcome", stats_from=("focal", "outcome"))
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "correlation"
    assert "control_swap" not in stats, "a correlation badge must NOT carry control_swap"


# ---------------------------------------------------------------------------
# CURRENT PIPELINE REALITY: the add_*_from_dataset builders strip the input's extra
# covariates into a DERIVED source dataset, so control_swap does NOT fire today.
# These tests document that behavior (and that nothing breaks).
# ---------------------------------------------------------------------------

def test_decomposition_from_dataset_today_omits_control_swap():
    """The derived source dataset carries ONLY outcome/focal/adjustor cols — the input's
    cand_a / cand_b never reach it, so there are no leftover candidates to screen."""
    b = _builder()
    b.add_fresh_dataset("dc-in", _RICH_COLS, _rich_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_decomposition_from_dataset("dc-in", "outcome", "focal", ["adj1"],
                                     log_skewed=False, caption="outcome ~ focal | adj1")
    bundle = b.build()
    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "decomposition"
    assert "control_swap" not in stats, \
        "the derived source strips input covariates -> no control_swap fires today"


def test_regression_from_dataset_today_omits_control_swap():
    """The derived source dataset carries outcome/predictors + synthetic resid_* cols only;
    the input's covariates are stripped and the resid_* cols are excluded -> no candidates."""
    cols = [
        {"name": "iso3", "type": "string"},
        {"name": "outcome", "type": "number"},
        {"name": "p1", "type": "number"},
        {"name": "p2", "type": "number"},
        {"name": "cand_x", "type": "number"},
        {"name": "cand_y", "type": "number"},
    ]
    rows = [{"iso3": f"C{i}", "outcome": float(10 + i), "p1": float(i + 1),
             "p2": float((i % 3) + 4), "cand_x": float(i + 3), "cand_y": float(9 - i)}
            for i in range(10)]
    b = _builder()
    b.add_fresh_dataset("rg-in", cols, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_regression_from_dataset("rg-in", "outcome", ["p1", "p2"],
                                  log_skewed=False, caption="outcome on p1 + p2")
    bundle = b.build()
    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "regression"
    assert "control_swap" not in stats, \
        "the derived source carries only resid_* leftovers (excluded) -> no control_swap today"
