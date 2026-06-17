#!/usr/bin/env python3
"""Tests for the multivariate helpers on agent/build_bundle.py:
add_regression / add_bubble / add_small_multiples.

The load-bearing promises mirrored here:
  * add_regression builds a `model` badge whose betas/r2/partial_r are COMPUTED by the
    engine, so the integrity gate RECOMPUTES it clean (no fatal findings) by construction;
  * tampering a shipped beta makes the integrity gate FAIL (the recompute is authoritative);
  * the regression dataset ships the RAW columns the badge points at PLUS the added-variable
    residual columns the default visual plots;
  * add_bubble emits a schema-shaped scatter with x/y/size(/color) quantitative encodings
    and a COMPUTED bivariate badge when stats_from is given;
  * add_small_multiples emits a faceted (composite) spec with the facet field.

Run per-directory:  python3 -m pytest agent/tests -q
Stdlib + pytest only (mirrors the scheduled-agent env).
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

_OUTCOME = "obesity-adults"
_PREDS = ["meat-consumption", "gdp-per-capita", "alcohol-consumption"]


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


_HAS_DATA = _has(_OUTCOME) and all(_has(p) for p in _PREDS)
pytestmark = pytest.mark.skipif(not _HAS_DATA, reason="catalog data not materialised")


def _reg_bundle():
    """A complete bundle whose single visual is an add_regression added-variable plot."""
    b = BundleBuilder(
        slug="obesity-drivers-test", title="T", dek="D",
        topic_tags=["health"],
    )
    b.set_expectation("We expected wealth to dominate; meat and alcohol were controls.")
    b.add_regression(_OUTCOME, _PREDS, year="auto")
    return b


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


# --- add_regression: the certified model badge ---------------------------------------

def test_regression_badge_recompute_passes_integrity():
    b = _reg_bundle()
    bundle = b.build()
    assert _fatal(bundle) == [], "a clean engine-built model badge must pass integrity"


def test_regression_badge_shape_and_engine_values():
    b = _reg_bundle()
    bundle = b.build()
    vis = bundle["visuals"][0]
    stats = vis["stats"]
    assert stats["relationship"] == "regression"
    model = stats["model"]
    assert model["outcome"] == "obesity_adults"
    names = {p["name"] for p in model["predictors"]}
    assert names == {"meat_consumption", "gdp_per_capita", "alcohol_consumption"}
    # Every predictor carries the three required badge fields + transform enum.
    for p in model["predictors"]:
        assert isinstance(p["beta_std"], (int, float))
        assert p["transform"] in ("raw", "log")
    assert 0.0 <= model["r2"] <= 1.0
    assert model["n"] == stats["n"]
    # source_dataset_id resolves to a shipped dataset carrying the RAW columns.
    src = next(d for d in bundle["datasets"] if d["id"] == stats["source_dataset_id"])
    cols = {c["name"] for c in src["columns"]}
    assert "obesity_adults" in cols
    assert names <= cols


def test_regression_ships_added_variable_residual_columns():
    b = _reg_bundle()
    bundle = b.build()
    vis = bundle["visuals"][0]
    enc = vis["vega_lite"]["encoding"]
    x_field = enc["x"]["field"]
    y_field = enc["y"]["field"]
    assert x_field.startswith("resid_")
    assert y_field == "resid_obesity_adults"
    src = next(d for d in bundle["datasets"] if d["id"] == vis["stats"]["source_dataset_id"])
    cols = {c["name"] for c in src["columns"]}
    # Residual columns present ALONGSIDE the raw columns the badge recomputes from.
    assert x_field in cols and y_field in cols
    assert "obesity_adults" in cols and "meat_consumption" in cols
    # Default mark is a scatter (the frontend adds the slope line).
    assert vis["vega_lite"]["mark"]["type"] == "circle"


def test_tampered_beta_fails_integrity():
    b = _reg_bundle()
    bundle = b.build()
    assert _fatal(bundle) == []  # clean first
    # Corrupt a shipped beta well beyond the 0.02 recompute tolerance.
    preds = bundle["visuals"][0]["stats"]["model"]["predictors"]
    target = next(p for p in preds if p["name"] == "meat_consumption")
    target["beta_std"] = target["beta_std"] + 0.5
    assert _fatal(bundle), "tampering a beta must produce a fatal stat-verification finding"


def test_tampered_r2_fails_integrity():
    b = _reg_bundle()
    bundle = b.build()
    bundle["visuals"][0]["stats"]["model"]["r2"] = 0.01
    assert _fatal(bundle), "tampering r2 must fail integrity"


def test_regression_lead_override_features_chosen_predictor():
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["health"])
    b.set_expectation("hypothesis stated up front.")
    b.add_regression(_OUTCOME, _PREDS, year="auto", lead="alcohol-consumption")
    vis = b.build()["visuals"][0]
    assert vis["vega_lite"]["encoding"]["x"]["field"] == "resid_alcohol_consumption"


# --- add_bubble ----------------------------------------------------------------------

def test_bubble_encodings_and_badge():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    b.add_bubble(
        ds, x="meat_consumption", y="obesity_adults",
        size="alcohol_consumption", color="gdp_per_capita",
        caption="bubble", stats_from=("meat_consumption", "obesity_adults"),
        robustness="survives drop-top-outlier.",
    )
    vis = b.build()["visuals"][-1]
    enc = vis["vega_lite"]["encoding"]
    assert enc["x"]["field"] == "meat_consumption"
    assert enc["y"]["field"] == "obesity_adults"
    assert enc["size"]["field"] == "alcohol_consumption"
    assert enc["size"]["type"] == "quantitative"
    assert enc["color"]["field"] == "gdp_per_capita"
    assert enc["color"]["type"] == "quantitative"  # continuous => exempt from legend cap
    assert vis["stats"]["relationship"] == "correlation"
    assert vis["stats"]["value_columns"] == ["meat_consumption", "obesity_adults"]


def test_bubble_without_stats_has_no_badge():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    b.add_bubble(ds, x="meat_consumption", y="obesity_adults",
                 size="alcohol_consumption", caption="c")
    vis = b.build()["visuals"][-1]
    assert "stats" not in vis or vis.get("stats") is None
    # A pure-descriptive bubble must still pass integrity (no unverifiable badge).
    assert _fatal(b.build()) == []


def test_bubble_rejects_unknown_field():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    with pytest.raises(ValueError):
        b.add_bubble(ds, x="nope", y="obesity_adults", size="alcohol_consumption", caption="c")


# --- add_small_multiples -------------------------------------------------------------

def test_small_multiples_is_faceted_spec():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    # Add a categorical facet column to the derived dataset.
    derived = b._dataset(ds)
    for i, r in enumerate(derived["rows"]):
        r["band"] = "A" if i % 2 == 0 else "B"
    derived["columns"].append({"name": "band", "type": "string"})
    b.add_small_multiples(ds, x="meat_consumption", y="obesity_adults", facet="band",
                          caption="sm", stats_from=("meat_consumption", "obesity_adults"),
                          robustness="survives drop-top-outlier.")
    vis = b.build()["visuals"][-1]
    spec = vis["vega_lite"]
    assert spec["facet"]["field"] == "band"
    assert spec["spec"]["encoding"]["x"]["field"] == "meat_consumption"
    assert spec["spec"]["encoding"]["y"]["field"] == "obesity_adults"
    assert vis["stats"]["relationship"] == "correlation"


def test_small_multiples_line_mark():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    derived = b._dataset(ds)
    for r in derived["rows"]:
        r["band"] = "A"
    derived["columns"].append({"name": "band", "type": "string"})
    b.add_small_multiples(ds, x="meat_consumption", y="obesity_adults", facet="band",
                          mark="line", caption="sm")
    spec = b.build()["visuals"][-1]["vega_lite"]
    assert spec["spec"]["mark"]["type"] == "line"


def test_small_multiples_rejects_bad_mark():
    b = _reg_bundle()
    ds = b._last_regression["source_dataset_id"]
    with pytest.raises(ValueError):
        b.add_small_multiples(ds, x="meat_consumption", y="obesity_adults",
                              facet="country", mark="bar", caption="c")
