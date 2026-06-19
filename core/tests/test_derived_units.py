#!/usr/bin/env python3
"""Tests that the derived-dataset emitters carry the PARENT column `unit` forward.

A fresh dataset stamps an optional `unit` on its numeric columns (consumed by the
frontend formatter for axis/badge/tooltip titles). The within / categorical /
change-point transforms rebuild their output columns from scratch, so the unit must
be re-stamped from the parent. These tests build parents with add_fresh_dataset
(no catalog data) carrying a unit and assert each derived numeric column keeps it.

Stdlib + pytest only; never touches catalog/data.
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

_PROV = dict(source_url="https://example.org/x", publisher="Example", license="CC0")


def _cols(builder, ds_id):
    ds = next(d for d in builder._datasets if d["id"] == ds_id)
    return {c["name"]: c for c in ds["columns"]}


def _b():
    return BundleBuilder(slug="units-test", title="T", dek="D", topic_tags=["climate"])


def test_within_carries_outcome_and_predictor_units():
    # A small multi-entity, multi-year panel: outcome in °F, predictor in mm.
    b = _b()
    rows = []
    for i, iso in enumerate(("USA", "CAN", "MEX", "BRA")):
        for yr in range(2000, 2006):
            rows.append({"iso3": iso, "year": str(yr),
                         "temp": 50.0 + i * 3 + (yr - 2000) * 0.7,
                         "rain": 100.0 + i * 10 - (yr - 2000) * 1.3})
    b.add_fresh_dataset(
        "panel",
        columns=[{"name": "iso3", "type": "string"},
                 {"name": "year", "type": "string"},
                 {"name": "temp", "type": "number", "unit": "°F"},
                 {"name": "rain", "type": "number", "unit": "mm"}],
        rows=rows, **_PROV)
    b.add_within_regression_from_dataset("panel", entity="iso3",
                                         outcome="temp", predictors=["rain"])
    src = b._last_within["source_dataset_id"]
    cols = _cols(b, src)
    assert cols["temp"].get("unit") == "°F"
    assert cols["rain"].get("unit") == "mm"
    # String key columns stay unit-free.
    assert "unit" not in cols["iso3"]
    assert "unit" not in cols["year"]


def test_categorical_carries_outcome_unit():
    b = _b()
    rows = []
    for grp, base in (("north", 40.0), ("south", 70.0), ("west", 55.0)):
        for k in range(6):
            rows.append({"region": grp, "temp": base + k})
    b.add_fresh_dataset(
        "obs",
        columns=[{"name": "region", "type": "string"},
                 {"name": "temp", "type": "number", "unit": "°F"}],
        rows=rows, **_PROV)
    b.add_categorical_decomposition_from_dataset("obs", outcome="temp", group="region")
    # The derived dataset is the only one carrying a `region` + `temp` pair besides the parent;
    # find it via derived_from.
    derived = next(d for d in b._datasets if d.get("derived_from") == ["obs"])
    cols = {c["name"]: c for c in derived["columns"]}
    assert cols["temp"].get("unit") == "°F"
    assert "unit" not in cols["region"]


def test_change_point_carries_value_and_fitted_units():
    # Single-entity yearly series with a clear trend break; value in inches.
    b = _b()
    rows = []
    for yr in range(2000, 2011):
        # flat then steep — a detectable change point.
        v = 10.0 if yr < 2005 else 10.0 + (yr - 2005) * 5.0
        rows.append({"year": str(yr), "snow": v})
    b.add_fresh_dataset(
        "series",
        columns=[{"name": "year", "type": "string"},
                 {"name": "snow", "type": "number", "unit": "inches"}],
        rows=rows, **_PROV)
    b.add_change_point_from_dataset("series", value="snow")
    derived = next(d for d in b._datasets if d.get("derived_from") == ["series"])
    cols = {c["name"]: c for c in derived["columns"]}
    assert cols["snow"].get("unit") == "inches"
    # `fitted` is a prediction in the same units, so it must carry the same unit.
    assert cols["fitted"].get("unit") == "inches"
