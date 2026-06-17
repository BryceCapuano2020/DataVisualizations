#!/usr/bin/env python3
"""Tests for agent/build_bundle.py::add_within_regression — the within-entity (fixed-
effects) panel finding.

The load-bearing promise: a within bundle the builder produces RECOMPUTE-PASSES the
integrity gate (which demeans the shipped columns by the entity key and refits the within
model), carries a within model badge (within=True, n_entities), declares the entity key +
outcome + predictor columns and NO residual columns, and ships an IN-SPEC demeaned within-
transformation scatter (a plain point cloud, no per-entity color/detail) that lints clean
under render_lint --strict. Tampering the badge r2 must produce a fatal finding; a non-
panel pair must raise ValueError.

Mirrors test_build_bundle_structure.py's real-_DATA_DIR sourcing (gated to skip when the
catalog data isn't materialised). Stdlib + pytest only.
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
from core import render_lint  # noqa: E402
from catalog.derive import within_regress  # noqa: E402

_OUTCOME = "happiness"
_PRED = "gdp-per-capita"
# Entities verified to fit the within panel (n_entities == 8).
_ENTITIES = ["USA", "CHN", "JPN", "IND", "DEU", "BRA", "KOR", "MEX"]


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


_HAS_WITHIN = _has(_OUTCOME) and _has(_PRED)


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _within_bundle():
    b = BundleBuilder(slug="within-test", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected wealth to track happiness within countries as strongly "
                      "as it does across them.")
    b.add_within_regression(_OUTCOME, [_PRED], entities=_ENTITIES)
    return b


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_recompute_passes_integrity():
    bundle = _within_bundle().build()
    assert _fatal(bundle) == [], (
        "a clean within panel + engine-built within badge must pass integrity")


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_badge_carries_within_and_n_entities():
    b = _within_bundle()
    bundle = b.build()
    vis = bundle["visuals"][0]
    stats = vis["stats"]
    assert stats["relationship"] == "regression"
    model = stats["model"]
    assert model["within"] is True
    assert model["n_entities"] == 8
    assert model["pooled"] is False  # within fits never set pooled
    assert model["outcome"] == "happiness"
    assert b._last_within["source_dataset_id"] == stats["source_dataset_id"]
    assert b._last_within["n_entities"] == 8


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_badge_carries_pooled_beta_std_contrast():
    # The within badge must additively certify the POOLED (cross-entity) standardized beta
    # per predictor — the within-vs-pooled contrast — equal to within_regress's own
    # stats["pooled_betas"][field]["beta_std"] on the same outcome/predictors/entities, and
    # the built bundle must still round-trip integrity clean with the new field present.
    b = _within_bundle()
    bundle = b.build()
    preds = bundle["visuals"][0]["stats"]["model"]["predictors"]
    res = within_regress(_OUTCOME, [_PRED], entities=_ENTITIES)
    pooled_betas = res["stats"]["pooled_betas"]
    assert pooled_betas, "within_regress must emit pooled_betas for the contrast"
    pred_field = next(iter(pooled_betas))  # the single derived predictor field
    entry = next(p for p in preds if p["name"] == pred_field)
    assert isinstance(entry.get("pooled_beta_std"), (int, float)), (
        "within badge predictor must carry a numeric pooled_beta_std")
    assert entry["pooled_beta_std"] == pytest.approx(
        pooled_betas[pred_field]["beta_std"], abs=1e-6), (
        "pooled_beta_std on the badge must equal within_regress's pooled beta")
    assert _fatal(bundle) == [], (
        "the within bundle must still pass integrity clean with pooled_beta_std present")


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_dataset_declares_keys_no_residual_columns():
    b = _within_bundle()
    bundle = b.build()
    src_id = bundle["visuals"][0]["stats"]["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert src.get("derived_from") == [_OUTCOME, _PRED]
    cols = {c["name"]: c["type"] for c in src["columns"]}
    # entity key + year + outcome + predictor declared; country label is a string.
    assert cols.get("iso3") == "string"
    assert cols.get("year") == "string"
    assert cols.get("country") == "string"
    assert cols.get("happiness") == "number"
    assert cols.get("gdp_per_capita") == "number"
    # NO residual columns (this is a within model badge, not a residuals-as-subject ship).
    for rc in ("predicted", "residual", "residual_z"):
        assert rc not in cols, f"{rc} must NOT be shipped on a within dataset"


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_visual_is_demeaned_scatter():
    bundle = _within_bundle().build()
    spec = bundle["visuals"][0]["vega_lite"]
    # A plain circle-mark point cloud (no connected line).
    assert spec["mark"]["type"] == "circle"
    # In-spec demean: a joinaggregate grouped by the entity key + calculate(s) producing
    # the *_within fields (no Python-precomputed columns).
    transform = spec["transform"]
    assert isinstance(transform, list) and transform
    joinaggs = [t for t in transform if "joinaggregate" in t]
    assert len(joinaggs) == 1
    assert joinaggs[0]["groupby"] == ["iso3"]   # grouped by the entity key
    calc_as = {t["as"] for t in transform if "calculate" in t}
    assert "gdp_per_capita_within" in calc_as
    assert "happiness_within" in calc_as
    enc = spec["encoding"]
    assert enc["x"]["field"] == "gdp_per_capita_within"
    assert enc["y"]["field"] == "happiness_within"
    # NO color/detail keyed on the entity — the point cloud IS the within relationship.
    assert "color" not in enc or enc["color"]["field"] != "country"
    assert "detail" not in enc or enc["detail"]["field"] != "country"


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_within_default_visual_passes_render_lint_strict():
    bundle = _within_bundle().build()
    findings = render_lint.run_render_checks(bundle)
    assert [f for f in findings if f.is_fatal(strict=True)] == [], (
        "the default within visual must lint clean under render_lint --strict "
        f"(got: {findings})")


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_tampered_badge_r2_fails_integrity():
    b = _within_bundle()
    bundle = b.build()
    assert _fatal(bundle) == []  # clean first
    model = bundle["visuals"][0]["stats"]["model"]
    # Corrupt the certified within r2 far beyond the recompute tolerance.
    model["r2"] = (model["r2"] or 0.0) + 0.5
    assert _fatal(bundle), "tampering the within badge r2 must produce a fatal finding"


@pytest.mark.skipif(not _HAS_WITHIN, reason="catalog data not materialised")
def test_non_panel_pair_raises_value_error():
    # gdp-per-capita as the OUTCOME with a single-cross-section predictor is fine, but a
    # genuinely non-estimable within panel must raise. Use a predictor that is time-
    # invariant within entity is hard from the catalog, so test the clear non-panel signal:
    # restricting to a single entity (n_entities < 2) makes within undefined -> None -> raise.
    b = BundleBuilder(slug="within-bad", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_within_regression(_OUTCOME, [_PRED], entities=["USA"])
