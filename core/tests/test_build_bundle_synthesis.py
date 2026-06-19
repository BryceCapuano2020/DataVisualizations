#!/usr/bin/env python3
"""Tests for BundleBuilder.add_joined_sources / add_control_for — the one-call synthesis
helpers that consume catalog.derive.join_sources / control_for envelopes and AUTO-STAMP
lineage + methodology_note (the friction the manual stamping used to add).

The load-bearing promise: a bundle built from either envelope RECOMPUTE-PASSES the integrity
gate, carries `derived_from` (root source ids) + a methodology_note on the derived dataset,
provenance.n == len(rows) / provenance.columns ⊆ dataset columns on the visual, and (for
control_for) a `decomposition` badge that recomputes from the shipped rows.

Driven primarily with small IN-MEMORY envelopes (no catalog dependency) so the helpers' own
stamping/wiring is exercised deterministically; one real-catalog smoke runs the actual gate
end-to-end when the data is materialised. Stdlib + pytest only.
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
from core import integrity  # noqa: E402


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


def _fatal(bundle):
    return [f for f in integrity.run_integrity_checks(bundle)
            if f.is_fatal(strict=True)]


# --- small synthetic envelopes (no catalog) ---------------------------------

def _join_envelope():
    """A 4-row join_sources envelope: two value fields on iso3+year, with labels."""
    rows = [
        {"iso3": "AAA", "year": "2020", "metric_x": 10.0, "metric_y": 1.0, "label": "Aland"},
        {"iso3": "BBB", "year": "2020", "metric_x": 20.0, "metric_y": 2.0, "label": "Bland"},
        {"iso3": "CCC", "year": "2020", "metric_x": 30.0, "metric_y": 3.1, "label": "Cland"},
        {"iso3": "DDD", "year": "2020", "metric_x": 40.0, "metric_y": 3.8, "label": "Dland"},
    ]
    return {
        "op": "join_sources",
        "ids": ["src-x", "src-y"],
        "derived_from": ["src-x", "src-y"],
        "on": ["iso3", "year"],
        "value_fields": ["metric_x", "metric_y"],
        "normalize_by": None,
        "normalized_field": None,
        "year": "2020",
        "columns": ["iso3", "year", "metric_x", "metric_y", "label"],
        "rows": rows,
        "n": len(rows),
    }


def test_add_joined_sources_stamps_lineage_and_note():
    b = BundleBuilder(slug="syn-join", title="T", dek="D", topic_tags=["economy"])
    # The first source id must resolve to a real catalog dataset (provenance copy).
    env = _join_envelope()
    env["derived_from"] = ["life-expectancy", "gdp-per-capita"]
    if not _has("life-expectancy"):
        pytest.skip("catalog data not materialised (provenance copy needs the first source)")
    ds_id = b.add_joined_sources(env)
    ds = next(d for d in b._datasets if d["id"] == ds_id)
    assert ds["derived_from"] == ["life-expectancy", "gdp-per-capita"]
    assert ds["methodology_note"] and "join_sources" in ds["methodology_note"]
    assert ds["source_url"] and ds["publisher"] and ds["license"]
    cols = {c["name"]: c["type"] for c in ds["columns"]}
    assert cols == {"iso3": "string", "year": "string", "metric_x": "number",
                    "metric_y": "number", "label": "string"}


def test_add_joined_sources_rejects_wrong_envelope():
    b = BundleBuilder(slug="syn-bad", title="T", dek="D", topic_tags=["economy"])
    with pytest.raises(ValueError):
        b.add_joined_sources({"op": "control_for"})


# --- real-catalog end-to-end (runs the integrity gate) ----------------------

_JOIN_HAS = _has("life-expectancy") and _has("gdp-per-capita")
_CTRL_HAS = _JOIN_HAS and _has("co2-per-capita")


@pytest.mark.skipif(not _JOIN_HAS, reason="catalog data not materialised")
def test_joined_sources_bundle_passes_integrity():
    from catalog.derive import join_sources
    env = join_sources(["life-expectancy", "gdp-per-capita"], year="auto")
    b = BundleBuilder(slug="join-real", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected national income to track how long people live.")
    ds = b.add_joined_sources(env)
    b.add_scatter(ds, x="gdp_per_capita", y="life_expectancy",
                  caption="Across countries, higher GDP per capita lines up with longer lives.",
                  stats_from=("gdp_per_capita", "life_expectancy"),
                  tooltip=[{"field": "label", "type": "nominal"}])
    bundle = b.build()
    assert _fatal(bundle) == [], "a join_sources-derived scatter must pass integrity"
    vis = bundle["visuals"][0]
    src = next(d for d in bundle["datasets"] if d["id"] == ds)
    # Provenance stamps: n == rows, columns ⊆ dataset columns.
    assert vis["provenance"]["n"] == len(src["rows"])
    assert set(vis["provenance"]["columns"]) <= {c["name"] for c in src["columns"]}


@pytest.mark.skipif(not _CTRL_HAS, reason="catalog data not materialised")
def test_control_for_bundle_passes_integrity_and_badge_recomputes():
    from catalog.derive import control_for
    env = control_for("life-expectancy", "co2-per-capita", ["gdp-per-capita"])
    b = BundleBuilder(slug="ctrl-real", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected CO2 per capita to track life expectancy even after "
                      "adjusting for wealth.")
    vid = b.add_control_for(env)
    bundle = b.build()
    assert _fatal(bundle) == [], "a control_for decomposition must pass integrity"

    stats = next(v for v in bundle["visuals"] if v["id"] == vid)["stats"]
    assert stats["relationship"] == "decomposition"
    dec = stats["decomposition"]
    assert dec["outcome"] == env["outcome_field"]
    assert dec["focal"]["name"] == env["predictor_field"]
    assert [a["name"] for a in dec["adjustors"]] == env["confound_fields"]
    # The badge mirrors the engine envelope, and the link genuinely attenuates.
    assert abs(dec["adjusted_r"]) < abs(dec["total_r"])

    src = next(d for d in bundle["datasets"] if d["id"] == stats["source_dataset_id"])
    assert src["derived_from"] == env["derived_from"]
    assert src["methodology_note"] and "control_for" in src["methodology_note"]
