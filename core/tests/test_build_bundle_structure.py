#!/usr/bin/env python3
"""Tests for the STRUCTURE-FIRST helpers on agent/build_bundle.py:
add_residual_plot / add_typology.

The load-bearing promises mirrored here:
  * add_residual_plot ships a residuals-as-subject dataset (per-entity
    predicted/residual/residual_z computed by catalog.derive.residuals_from_rows on the
    EXACT shipped values) + the certified model badge, so the integrity gate RECOMPUTES
    both the model AND the residuals clean (no fatal findings) by construction;
  * tampering a shipped residual makes the gate FAIL (the recompute is authoritative);
  * add_typology ships a derived dataset whose ONLY numeric columns are the raw feature
    columns plus a string `cluster` label, computed by catalog.derive.cluster_entities on
    the EXACT shipped feature values, so the gate certifies the partition via same_partition;
  * the shipped cluster labels ARE the deterministic partition (re-run cluster_entities +
    same_partition), and >= 2 clusters are formed.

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
from catalog.derive import (  # noqa: E402
    cluster_entities, same_partition, _is_right_skewed,
)

_OUTCOME = "obesity-adults"
_PREDS = ["meat-consumption", "gdp-per-capita", "alcohol-consumption"]
_FEATURES = ["gdp-per-capita", "life-expectancy", "fertility-rate"]


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


_HAS_REG = _has(_OUTCOME) and all(_has(p) for p in _PREDS)
_HAS_TYP = all(_has(f) for f in _FEATURES)


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


# --- add_residual_plot ---------------------------------------------------------------

def _resid_bundle():
    b = BundleBuilder(slug="defiers-test", title="T", dek="D", topic_tags=["health"])
    b.set_expectation("We expected the joint model to explain most countries.")
    b.add_residual_plot(_OUTCOME, _PREDS, year="auto")
    return b


@pytest.mark.skipif(not _HAS_REG, reason="catalog data not materialised")
def test_residual_plot_recompute_passes_integrity():
    bundle = _resid_bundle().build()
    assert _fatal(bundle) == [], (
        "a clean residuals dataset + engine-built model badge must pass integrity")


@pytest.mark.skipif(not _HAS_REG, reason="catalog data not materialised")
def test_residual_plot_ships_residual_columns_and_badge_resolves():
    b = _resid_bundle()
    bundle = b.build()
    vis = bundle["visuals"][0]
    stats = vis["stats"]
    assert stats["relationship"] == "regression"
    src_id = stats["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert src_id == b._last_residual_plot["source_dataset_id"]
    cols = {c["name"]: c["type"] for c in src["columns"]}
    # The three residual columns are present and declared numeric.
    for rc in ("predicted", "residual", "residual_z"):
        assert cols.get(rc) == "number", f"{rc} must be a declared number column"
    # The RAW outcome + predictor columns the badge recomputes from are present too.
    assert cols.get("obesity_adults") == "number"
    for f in ("meat_consumption", "gdp_per_capita", "alcohol_consumption"):
        assert cols.get(f) == "number"
    # The badge's model.outcome is the shipped outcome column.
    assert stats["model"]["outcome"] == "obesity_adults"


@pytest.mark.skipif(not _HAS_REG, reason="catalog data not materialised")
def test_residual_plot_default_visual_is_actual_vs_predicted():
    bundle = _resid_bundle().build()
    spec = bundle["visuals"][0]["vega_lite"]
    # Layered: a 45-degree reference rule + the points.
    assert "layer" in spec
    point_enc = spec["layer"][-1]["encoding"]
    assert point_enc["x"]["field"] == "predicted"
    assert point_enc["y"]["field"] == "obesity_adults"


@pytest.mark.skipif(not _HAS_REG, reason="catalog data not materialised")
def test_tampered_residual_fails_integrity():
    b = _resid_bundle()
    bundle = b.build()
    assert _fatal(bundle) == []  # clean first
    src_id = bundle["visuals"][0]["stats"]["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    # Corrupt a shipped residual_z far beyond the recompute tolerance.
    src["rows"][0]["residual_z"] = src["rows"][0]["residual_z"] + 5.0
    assert _fatal(bundle), "tampering a residual must produce a fatal finding"


# --- add_typology --------------------------------------------------------------------

def _typ_bundle(k=None):
    b = BundleBuilder(slug="typology-test", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected the countries to form no clean groups.")
    b.add_typology(_FEATURES, year="auto", k=k)
    return b


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_recompute_passes_integrity():
    bundle = _typ_bundle().build()
    assert _fatal(bundle) == [], (
        "a clean cluster partition must certify via same_partition (no fatal findings)")


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_dataset_shape():
    b = _typ_bundle()
    bundle = b.build()
    src_id = b._last_typology["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert ds.get("derived_from")  # must be DERIVED to be a typology
    cols = {c["name"]: c["type"] for c in ds["columns"]}
    assert cols.get("cluster") == "string"
    # EXACTLY the feature columns are numeric (no m49/year/etc. declared number).
    numeric = [c["name"] for c in ds["columns"] if c["type"] == "number"]
    assert set(numeric) == {"gdp_per_capita", "life_expectancy", "fertility_rate"}
    # >= 2 clusters formed.
    distinct = {r["cluster"] for r in ds["rows"]}
    assert len(distinct) >= 2


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_labels_are_the_deterministic_partition():
    b = _typ_bundle()
    bundle = b.build()
    src_id = b._last_typology["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    features = [c["name"] for c in ds["columns"] if c["type"] == "number"]
    shipped_labels = [r["cluster"] for r in ds["rows"]]
    k = len(set(shipped_labels))
    # Recompute with the gate's exact transform rule + cluster_entities.
    specs = []
    for f in features:
        col = [r[f] for r in ds["rows"]]
        positive = all(v > 0 for v in col)
        specs.append((f, "log" if (positive and _is_right_skewed(col)) else "raw"))
    rec = cluster_entities(ds["rows"], specs, k)
    assert rec is not None
    assert same_partition(shipped_labels, rec["labels"]), (
        "shipped cluster labels must reproduce the deterministic partition")


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_methodology_note_records_silhouette_and_verdict():
    """The note must surface the FINAL partition's cluster quality (silhouette + a verdict
    phrase) so a reviewer can tell a real split from a trivial rich/poor 2-way — and the
    `cluster` column / rows must be unchanged by adding that prose."""
    import re
    from catalog.screen import silhouette_verdict
    b = _typ_bundle()
    bundle = b.build()
    src_id = b._last_typology["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    note = ds["methodology_note"]
    # Cluster quality is recorded: a recognised verdict phrase + the resolved-k label
    # (k=N (silhouette|explicit|fallback(3))) are present.
    assert "silhouette" in note.lower()
    assert any(phrase in note for phrase in (
        "clear separation", "moderate separation", "weak separation",
        "no valid silhouette")), f"note lacks a verdict phrase: {note!r}"
    assert re.search(r"k=\d+ \((silhouette|explicit|fallback\(3\))\)", note), note

    # The verdict wording matches the shared helper recomputed from the shipped partition,
    # so the note is consistent with the CLI. (This default fixture happens to be a
    # degenerate partition — exactly the signal the note must surface.)
    features = [c["name"] for c in ds["columns"] if c["type"] == "number"]
    specs = []
    for f in features:
        col = [r[f] for r in ds["rows"]]
        positive = all(v > 0 for v in col)
        specs.append((f, "log" if (positive and _is_right_skewed(col)) else "raw"))
    from catalog.screen import _silhouette as _sil, _standardized_points as _sp
    k = len({r["cluster"] for r in ds["rows"]})
    cl = cluster_entities(ds["rows"], specs, k)
    sil = _sil(_sp(ds["rows"], cl), cl["labels"], k)
    assert silhouette_verdict(sil) in note
    # When the final partition has a defined silhouette, the signed value is printed too.
    if sil is not None:
        assert f"{sil:+.2f}" in note, note

    # The prose did NOT touch the partition: shipped cluster labels still reproduce the
    # deterministic recompute, unchanged.
    shipped_labels = [r["cluster"] for r in ds["rows"]]
    assert same_partition(shipped_labels, cl["labels"]), (
        "recording the silhouette must not change the cluster column / rows")


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_explicit_k():
    b = _typ_bundle(k=4)
    bundle = b.build()
    ds = next(d for d in bundle["datasets"]
              if d["id"] == b._last_typology["source_dataset_id"])
    assert len({r["cluster"] for r in ds["rows"]}) == 4
    assert _fatal(bundle) == []


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_no_stats_badge():
    """A typology ships as data, within contract — no stats badge on the visual."""
    bundle = _typ_bundle().build()
    vis = bundle["visuals"][0]
    assert "stats" not in vis or vis.get("stats") is None


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_rejects_too_few_features():
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_typology(["gdp-per-capita"])


# --- cluster_label default & profile_labels ------------------------------------------

@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_ships_cluster_label_column_by_default():
    """By default, _emit_typology must add a 'cluster_label' string column with human-
    readable 'Profile N' values — legend must never show bare integers."""
    b = _typ_bundle()
    bundle = b.build()
    src_id = b._last_typology["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    cols = {c["name"]: c["type"] for c in ds["columns"]}
    # cluster_label column is declared as string.
    assert cols.get("cluster_label") == "string", (
        "cluster_label string column must be declared in the dataset by default")
    # All rows have a non-empty cluster_label.
    assert all(r.get("cluster_label") for r in ds["rows"]), (
        "every row must have a non-empty cluster_label")
    # Labels are human-readable "Profile N" strings (not bare integer strings).
    label_vals = {r["cluster_label"] for r in ds["rows"]}
    assert all(lv.startswith("Profile ") for lv in label_vals), (
        f"default labels must be 'Profile N' strings, got {label_vals!r}")
    # The bare 'cluster' integer-string column is still present (integrity gate needs it).
    assert cols.get("cluster") == "string", "bare 'cluster' column must still be present"


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_color_encoding_uses_cluster_label_by_default():
    """The default scatter's color channel must bind 'cluster_label', not 'cluster'."""
    b = _typ_bundle()
    bundle = b.build()
    vis = bundle["visuals"][0]
    spec = vis["vega_lite"]
    enc = spec.get("encoding", {})
    color = enc.get("color", {})
    assert color.get("field") == "cluster_label", (
        f"color channel must use 'cluster_label', not {color.get('field')!r}")


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_profile_labels_param_overrides_default():
    """Caller-supplied profile_labels (int -> str) override auto-generated 'Profile N'."""
    b = BundleBuilder(slug="typology-custom-labels", title="T", dek="D",
                      topic_tags=["economy"])
    b.set_expectation("We expected the countries to form no clean groups.")
    custom = {0: "Low development", 1: "High development", 2: "Mid development",
              3: "Very high", 4: "Emerging", 5: "Other"}
    b.add_typology(_FEATURES, year="auto", profile_labels=custom)
    bundle = b.build()
    src_id = b._last_typology["source_dataset_id"]
    ds = next(d for d in bundle["datasets"] if d["id"] == src_id)
    label_vals = {r["cluster_label"] for r in ds["rows"]}
    # Every shipped label_val must be one of the caller-supplied values.
    assert label_vals.issubset(set(custom.values())), (
        f"cluster_label values must come from profile_labels, got {label_vals!r}")
    # No "Profile N" auto-labels when caller supplies labels.
    assert not any(lv.startswith("Profile ") for lv in label_vals), (
        "auto 'Profile N' labels must not appear when profile_labels supplied")


@pytest.mark.skipif(not _HAS_TYP, reason="catalog data not materialised")
def test_typology_cluster_label_does_not_break_integrity():
    """Adding cluster_label as a display-only string column must not confuse the integrity
    gate — the gate checks the 'cluster' partition, ignores string columns."""
    b = _typ_bundle()
    bundle = b.build()
    assert _fatal(bundle) == [], (
        "cluster_label display column must not cause any fatal integrity findings")


# --- submit.py structural validation (end to end through the real validator) ----------

@pytest.mark.skipif(not (_HAS_REG and _HAS_TYP), reason="catalog data not materialised")
def test_combined_bundle_passes_submit_dry_run_strict(tmp_path):
    import subprocess
    b = BundleBuilder(slug="structure-first-combined", title="Structure first",
                      dek="Who defies the model, and what profiles the world splits into.",
                      topic_tags=["health", "economy"])
    b.set_expectation("We expected the joint model to explain most countries and the "
                      "population to form no clean groups.")
    # gdp-per-capita is a parent of BOTH the residual plot and the typology, whose auto
    # years differ. Pre-add it FULL so add_catalog_dataset's year precedence keeps one full
    # panel (a superset covering both years) instead of two helpers fighting to trim the
    # same id to different single years (which the conflict guard would reject).
    b.add_catalog_dataset("gdp-per-capita")
    b.add_residual_plot(_OUTCOME, _PREDS, year="auto")
    b.add_typology(_FEATURES, year="auto")
    bundle = b.build()
    assert _fatal(bundle) == []
    path = tmp_path / "bundle.json"
    b.write(str(path))
    r = subprocess.run(
        [sys.executable, "agents/journalist/submit.py", "--dry-run", "--strict", str(path)],
        cwd=_REPO_ROOT, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "VALIDATION PASSED" in r.stdout
