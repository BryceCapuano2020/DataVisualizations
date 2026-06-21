#!/usr/bin/env python3
"""Tests for the FRESH-DATA path on agent/build_bundle.py: add_fresh_dataset plus the
certified *_from_dataset siblings (regression / residual_plot / within_regression /
decomposition / typology / change_point) that run the SAME `*_from_rows` certified cores on
an already-in-bundle (hand-built / fresh-fetched) dataset.

The load-bearing promises mirrored here:
  * THE KEYSTONE: the same data built two ways — the catalog path (add_regression) and the
    fresh path (add_regression_from_dataset on a hand-built dataset of the SAME rows) — yields
    EQUAL certified badge numbers (r2, beta_std, partial_r within 1e-9), and BOTH bundles pass
    the integrity gate with zero fatal findings;
  * for EACH fresh device, a bundle the builder produces RECOMPUTE-PASSES integrity (the
    certified number recomputes from the shipped rows) by construction;
  * a CA-shaped county dataset (fips/county/acres/land_area/population) certifies clean and the
    population predictor carries a partial_r (the "does the population signal survive
    controlling for land area" number);
  * a non-numeric/missing value in a needed column still fits on the clean subset (n matches
    the gate's recompute), an underdetermined fresh fit raises ValueError, and a missing column
    name raises ValueError.

Run per-directory:  python3 -m pytest agent/tests -q
Stdlib + pytest only (mirrors the scheduled-agent env). Unlike the other build_bundle tests,
the fresh path needs NO materialised catalog data except the keystone equivalence test, which
is gated to skip when the catalog CSVs are absent.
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


def _has(ds_id):
    return os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{ds_id}.csv"))


# ---------------------------------------------------------------------------
# Fixtures: hand-built datasets (typed rows: string keys, float values).
# ---------------------------------------------------------------------------

# A CA-shaped county dataset with realistic spread (13 counties).
_COUNTY_COLS = [
    {"name": "fips", "type": "string"},
    {"name": "county", "type": "string"},
    {"name": "acres", "type": "number"},
    {"name": "land_area", "type": "number"},
    {"name": "population", "type": "number"},
]
_COUNTY_ROWS = [
    {"fips": "06001", "county": "Alameda", "acres": 460000.0, "land_area": 738.0, "population": 1671000.0},
    {"fips": "06013", "county": "Contra Costa", "acres": 530000.0, "land_area": 720.0, "population": 1153000.0},
    {"fips": "06019", "county": "Fresno", "acres": 3840000.0, "land_area": 5958.0, "population": 1008000.0},
    {"fips": "06029", "county": "Kern", "acres": 5210000.0, "land_area": 8132.0, "population": 900000.0},
    {"fips": "06037", "county": "Los Angeles", "acres": 2610000.0, "land_area": 4058.0, "population": 10040000.0},
    {"fips": "06059", "county": "Orange", "acres": 510000.0, "land_area": 791.0, "population": 3176000.0},
    {"fips": "06065", "county": "Riverside", "acres": 4600000.0, "land_area": 7206.0, "population": 2471000.0},
    {"fips": "06067", "county": "Sacramento", "acres": 633000.0, "land_area": 966.0, "population": 1552000.0},
    {"fips": "06071", "county": "San Bernardino", "acres": 12800000.0, "land_area": 20057.0, "population": 2180000.0},
    {"fips": "06073", "county": "San Diego", "acres": 2720000.0, "land_area": 4207.0, "population": 3338000.0},
    {"fips": "06075", "county": "San Francisco", "acres": 30000.0, "land_area": 47.0, "population": 882000.0},
    {"fips": "06085", "county": "Santa Clara", "acres": 830000.0, "land_area": 1291.0, "population": 1928000.0},
    {"fips": "06097", "county": "Marin", "acres": 332000.0, "land_area": 520.0, "population": 259000.0},
]


def _county_builder():
    b = BundleBuilder(slug="ca-counties", title="T", dek="D", topic_tags=["geography"])
    b.set_expectation("We expected county acreage to track land area, not population.")
    b.add_fresh_dataset("ca-counties", _COUNTY_COLS, _COUNTY_ROWS, _SRC, _PUB, _LIC)
    return b


def _panel_builder():
    """A small balanced entity x year panel for the within + change-point devices."""
    cols = [
        {"name": "iso3", "type": "string"},
        {"name": "country", "type": "string"},
        {"name": "year", "type": "string"},
        {"name": "y", "type": "number"},
        {"name": "x", "type": "number"},
    ]
    rows = []
    for ic, c in enumerate(["USA", "CHN", "JPN", "DEU"]):
        base = 10.0 * (ic + 1)
        for yi, yr in enumerate(range(2000, 2010)):
            rows.append({"iso3": c, "country": c, "year": str(yr),
                         "x": base + yi * 2.0, "y": base * 1.5 + yi * 1.3 + 0.1 * ic})
    b = BundleBuilder(slug="panel", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected the within slope to match the pooled one.")
    b.add_fresh_dataset("panel", cols, rows, _SRC, _PUB, _LIC)
    return b


# ---------------------------------------------------------------------------
# add_fresh_dataset structural validation.
# ---------------------------------------------------------------------------

def test_add_fresh_dataset_registers_and_ships_provenance():
    b = _county_builder()
    ds = b._dataset("ca-counties")
    assert "ca-counties" in b._dataset_ids
    assert ds["source_url"] == _SRC and ds["publisher"] == _PUB and ds["license"] == _LIC
    assert ds["retrieved_at"]  # auto-stamped RFC3339
    assert {c["name"] for c in ds["columns"]} == {"fips", "county", "acres", "land_area", "population"}


def test_add_fresh_dataset_rejects_bad_shape():
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["x"])
    # Missing provenance.
    with pytest.raises(ValueError):
        b.add_fresh_dataset("d", _COUNTY_COLS, _COUNTY_ROWS, "", _PUB, _LIC)
    # Row carrying a column not in the declared schema.
    with pytest.raises(ValueError):
        b.add_fresh_dataset("d2", [{"name": "a", "type": "number"}],
                            [{"a": 1.0, "b": 2.0}], _SRC, _PUB, _LIC)
    # Bad column type.
    with pytest.raises(ValueError):
        b.add_fresh_dataset("d3", [{"name": "a", "type": "float"}],
                            [{"a": 1.0}], _SRC, _PUB, _LIC)


def test_add_fresh_dataset_derived_from_must_resolve():
    b = _county_builder()
    with pytest.raises(ValueError):
        b.add_fresh_dataset("derived", _COUNTY_COLS, _COUNTY_ROWS, _SRC, _PUB, _LIC,
                            derived_from=["not-in-bundle"])
    # A resolvable derived_from is accepted and carries the derived_from marker.
    b.add_fresh_dataset("derived-ok", _COUNTY_COLS, _COUNTY_ROWS, _SRC, _PUB, _LIC,
                        derived_from=["ca-counties"], methodology_note="copied")
    assert b._dataset("derived-ok")["derived_from"] == ["ca-counties"]


# ---------------------------------------------------------------------------
# THE KEYSTONE equivalence test: catalog path == fresh path (same rows).
# ---------------------------------------------------------------------------

_KEY_OUT = "life-expectancy"
_KEY_PREDS = ["gdp-per-capita", "fertility-rate"]
_HAS_KEY = _has(_KEY_OUT) and all(_has(p) for p in _KEY_PREDS)


@pytest.mark.skipif(not _HAS_KEY, reason="catalog data not materialised")
def test_keystone_catalog_and_fresh_regression_are_equal():
    # (a) The catalog path.
    bc = BundleBuilder(slug="cat", title="T", dek="D", topic_tags=["health"])
    bc.set_expectation("Richer, lower-fertility countries live longer.")
    bc.add_regression(_KEY_OUT, _KEY_PREDS, year="auto")
    cat_bundle = bc.build()
    cat_model = cat_bundle["visuals"][0]["stats"]["model"]
    assert _fatal(cat_bundle) == [], "the catalog regression bundle must certify clean"

    # (b) The fresh path: hand-build an in-bundle dataset from the SAME shipped rows of the
    # catalog derived dataset and re-fit via add_regression_from_dataset with the SAME
    # transforms the catalog badge recorded (so the fits are bit-identical, not just close).
    src = next(d for d in cat_bundle["datasets"]
               if d["id"] == cat_bundle["visuals"][0]["stats"]["source_dataset_id"])
    of = cat_model["outcome"]
    pf = [p["name"] for p in cat_model["predictors"]]
    tmap = {p["name"]: p["transform"] for p in cat_model["predictors"]}
    cols = ([{"name": "iso3", "type": "string"}, {"name": "country", "type": "string"},
             {"name": of, "type": "number"}]
            + [{"name": f, "type": "number"} for f in pf])
    rows = [{"iso3": r.get("iso3", ""), "country": r.get("country", ""),
             of: r[of], **{f: r[f] for f in pf}} for r in src["rows"]]

    bf = BundleBuilder(slug="fresh", title="T", dek="D", topic_tags=["health"])
    bf.set_expectation("Richer, lower-fertility countries live longer.")
    bf.add_fresh_dataset("fresh-le", cols, rows, _SRC, _PUB, _LIC)
    bf.add_regression_from_dataset("fresh-le", outcome=of, predictors=[(f, tmap[f]) for f in pf])
    fresh_bundle = bf.build()
    fresh_model = fresh_bundle["visuals"][0]["stats"]["model"]
    assert _fatal(fresh_bundle) == [], "the fresh regression bundle must certify clean"

    # The certified badge numbers are EQUAL within 1e-9 — recomputed by the same core on the
    # same rows, so any difference would be a fabricated/edited number, not float drift.
    assert abs(cat_model["r2"] - fresh_model["r2"]) < 1e-9
    cat_p = {p["name"]: p for p in cat_model["predictors"]}
    fresh_p = {p["name"]: p for p in fresh_model["predictors"]}
    assert set(cat_p) == set(fresh_p)
    for name in cat_p:
        assert abs(cat_p[name]["beta_std"] - fresh_p[name]["beta_std"]) < 1e-9
        assert abs(cat_p[name]["partial_r"] - fresh_p[name]["partial_r"]) < 1e-9


# ---------------------------------------------------------------------------
# Per-device: each fresh helper recompute-PASSES the integrity gate.
# ---------------------------------------------------------------------------

def test_regression_from_dataset_certifies_clean():
    b = _county_builder()
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    assert _fatal(b.build()) == []


def test_residual_plot_from_dataset_certifies_clean():
    b = _county_builder()
    b.add_residual_plot_from_dataset("ca-counties", outcome="acres",
                                     predictors=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == []
    cols = {c["name"] for c in
            next(d for d in bundle["datasets"]
                 if d["id"] == bundle["visuals"][0]["stats"]["source_dataset_id"])["columns"]}
    assert {"predicted", "residual", "residual_z"} <= cols
    # Both layers (45-degree ref + points) must carry IDENTICAL axis titles, or Vega-Lite
    # merges the shared scale and joins the distinct titles -> garbled "Predicted, X, Predicted".
    ref_enc, pt_enc = (lyr["encoding"] for lyr in bundle["visuals"][0]["vega_lite"]["layer"])
    assert ref_enc["x"]["title"] == pt_enc["x"]["title"]
    assert ref_enc["y"]["title"] == pt_enc["y"]["title"]


def test_decomposition_from_dataset_certifies_clean():
    b = _county_builder()
    b.add_decomposition_from_dataset("ca-counties", outcome="acres", focal="population",
                                     adjustors=["land_area"])
    bundle = b.build()
    assert _fatal(bundle) == []
    assert bundle["visuals"][0]["stats"]["relationship"] == "decomposition"


def test_fresh_regression_labels_points_with_source_id_not_blank_country():
    # Regression/decomposition on a hand-built dataset must carry the source's own
    # identifier (here the human-readable 'county', preferred over the 'fips' key) as the
    # point label — NOT a hardcoded, always-blank 'country' column. And the residual columns
    # must ship rounded, not at full float precision.
    b = _county_builder()
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    bundle = b.build()
    vis = bundle["visuals"][0]
    ds = next(d for d in bundle["datasets"] if d["id"] == vis["dataset_id"])
    colnames = [c["name"] for c in ds["columns"]]
    assert "country" not in colnames            # no blank placeholder column
    assert "county" in colnames                 # the real source identifier, carried through
    assert all(r.get("county") for r in ds["rows"])   # populated, not empty strings
    tip_fields = [t["field"] for t in vis["vega_lite"]["encoding"]["tooltip"]]
    assert tip_fields[0] == "county"
    assert "county" in vis["provenance"]["columns"]
    # residuals are rounded to <= 4 decimals, like every other shipped number
    for r in ds["rows"]:
        for k in ("resid_land_area", "resid_acres"):
            if k in r:
                assert round(r[k], 4) == r[k]


def test_fresh_decomposition_labels_points_with_source_id():
    b = _county_builder()
    b.add_decomposition_from_dataset("ca-counties", outcome="acres", focal="population",
                                     adjustors=["land_area"])
    bundle = b.build()
    vis = bundle["visuals"][0]
    ds = next(d for d in bundle["datasets"] if d["id"] == vis["dataset_id"])
    colnames = [c["name"] for c in ds["columns"]]
    assert "country" not in colnames
    assert "county" in colnames
    assert all(r.get("county") for r in ds["rows"])


def test_typology_from_dataset_certifies_clean():
    b = _county_builder()
    b.add_typology_from_dataset("ca-counties", features=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == []
    cols = {c["name"] for c in
            next(d for d in bundle["datasets"] if d.get("derived_from"))["columns"]}
    assert "cluster" in cols


def test_within_regression_from_dataset_certifies_clean():
    b = _panel_builder()
    b.add_within_regression_from_dataset("panel", entity="iso3", outcome="y",
                                         predictors=["x"])
    bundle = b.build()
    assert _fatal(bundle) == []
    model = bundle["visuals"][0]["stats"]["model"]
    assert model["within"] is True
    assert model["n_entities"] == 4


def test_change_point_from_dataset_certifies_clean():
    # A clean V-shaped series (rise then fall) so the segmentation finds a break.
    cols = [{"name": "iso3", "type": "string"}, {"name": "country", "type": "string"},
            {"name": "year", "type": "string"}, {"name": "metric", "type": "number"}]
    rows = []
    for yi, yr in enumerate(range(1990, 2020)):
        v = 5.0 + yi * 2.0 if yi < 15 else 35.0 - (yi - 15) * 2.5
        rows.append({"iso3": "AAA", "country": "Atlantis", "year": str(yr), "metric": v})
    b = BundleBuilder(slug="cp", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("We expected one smooth trend, no breaks.")
    b.add_fresh_dataset("series", cols, rows, _SRC, _PUB, _LIC)
    b.add_change_point_from_dataset("series", value="metric")
    bundle = b.build()
    assert _fatal(bundle) == []
    cols_out = {c["name"] for c in
                next(d for d in bundle["datasets"] if d.get("derived_from"))["columns"]}
    assert {"segment", "fitted"} <= cols_out


# ---------------------------------------------------------------------------
# CA-shaped: the "does population survive controlling for land area" number.
# ---------------------------------------------------------------------------

def test_ca_county_regression_carries_population_partial_r():
    b = _county_builder()
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == [], "the CA county regression must certify clean"
    preds = {p["name"]: p for p in bundle["visuals"][0]["stats"]["model"]["predictors"]}
    assert "population" in preds
    # The headline number: population's partial r after controlling for land area.
    assert isinstance(preds["population"].get("partial_r"), (int, float))


# ---------------------------------------------------------------------------
# Negative / edge cases.
# ---------------------------------------------------------------------------

def test_fit_drops_missing_rows_and_n_matches_gate():
    """A non-numeric / missing value in a needed column on some rows still fits on the clean
    subset, and the badge n equals the number of clean rows (the gate's recompute n)."""
    rows = [dict(r) for r in _COUNTY_ROWS]
    rows[0]["population"] = ""        # blank -> dropped
    rows[1]["land_area"] = "n/a"      # non-numeric -> dropped
    b = BundleBuilder(slug="ca", title="T", dek="D", topic_tags=["geography"])
    b.set_expectation("We expected acreage to track land area.")
    b.add_fresh_dataset("ca-counties", _COUNTY_COLS, rows, _SRC, _PUB, _LIC)
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == [], "the fit on the clean subset must still certify"
    model = bundle["visuals"][0]["stats"]["model"]
    assert model["n"] == len(_COUNTY_ROWS) - 2  # exactly the two bad rows dropped


def test_underdetermined_fresh_fit_raises():
    """n <= k+1 (here 3 rows, 2 predictors) is underdetermined -> a clear ValueError."""
    cols = [{"name": "id", "type": "string"}, {"name": "y", "type": "number"},
            {"name": "a", "type": "number"}, {"name": "b", "type": "number"}]
    rows = [{"id": "p1", "y": 1.0, "a": 2.0, "b": 3.0},
            {"id": "p2", "y": 2.0, "a": 4.0, "b": 1.0},
            {"id": "p3", "y": 3.0, "a": 1.0, "b": 5.0}]
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["x"])
    b.add_fresh_dataset("tiny", cols, rows, _SRC, _PUB, _LIC)
    with pytest.raises(ValueError):
        b.add_regression_from_dataset("tiny", outcome="y", predictors=["a", "b"])


def test_missing_column_name_raises():
    b = _county_builder()
    with pytest.raises(ValueError):
        b.add_regression_from_dataset("ca-counties", outcome="acres",
                                      predictors=["land_area", "nope"])
    with pytest.raises(ValueError):
        b.add_regression_from_dataset("ca-counties", outcome="not_a_col",
                                      predictors=["land_area"])


def test_fresh_column_unit_preserved():
    """A `unit` on a fresh numeric column is shipped verbatim on the dataset's column
    (the frontend formatter consumes column.unit); columns without a unit stay {name,type}."""
    cols = [{"name": "id", "type": "string"},
            {"name": "capacity", "type": "number", "unit": "GW"},
            {"name": "count", "type": "number"}]
    rows = [{"id": "a", "capacity": 1.0, "count": 2.0},
            {"id": "b", "capacity": 3.0, "count": 4.0}]
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["x"])
    b.add_fresh_dataset("d", cols, rows, _SRC, _PUB, _LIC)
    ds = next(d for d in b._datasets if d["id"] == "d")
    shipped = {c["name"]: c for c in ds["columns"]}
    assert shipped["capacity"].get("unit") == "GW"
    assert "unit" not in shipped["count"]  # unstamped column carries no empty unit key
    assert "unit" not in shipped["id"]
