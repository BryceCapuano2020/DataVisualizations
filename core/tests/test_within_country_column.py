#!/usr/bin/env python3
"""Regression guard for the within-transform `country` column.

`_emit_within_regression` ships a `country` column ONLY when the panel rows actually carry
a non-empty entity name (the catalog path's `label`, or the fresh path's `country`). The
fresh `add_within_regression_from_dataset` path carries `country` only when the source
dataset declares one, so on a country-free panel no spurious all-empty column must ship.

  * NEGATIVE: a fips-keyed panel with NO country/label column → the derived within dataset
    has no `country` column and no row carries a `country` key.
  * POSITIVE: an iso3-keyed panel that DOES carry a non-empty `country` column → the derived
    dataset KEEPS the `country` column and the values round-trip.

Stdlib + pytest only; catalog-data-free (all rows hand-built via add_fresh_dataset).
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

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"


def _panel_rows(entities):
    """A small estimable entity x year panel (within slope ≈ pooled slope)."""
    rows = []
    for ic, e in enumerate(entities):
        base = 10.0 * (ic + 1)
        for yi, yr in enumerate(range(2000, 2010)):
            rows.append({"key": e, "name": e, "year": str(yr),
                         "x": base + yi * 2.0, "y": base * 1.5 + yi * 1.3 + 0.1 * ic})
    return rows


def _derived_within(b):
    """The within-derived dataset the last add_within_regression_from_dataset emitted."""
    return b._dataset(b._last_within["source_dataset_id"])


def test_country_column_omitted_when_panel_has_no_country():
    cols = [
        {"name": "fips", "type": "string"},
        {"name": "year", "type": "string"},
        {"name": "y", "type": "number"},
        {"name": "x", "type": "number"},
    ]
    rows = [{"fips": r["key"], "year": r["year"], "x": r["x"], "y": r["y"]}
            for r in _panel_rows(["06001", "06013", "06037", "06075"])]
    b = BundleBuilder(slug="no-country", title="T", dek="D", topic_tags=["geography"])
    b.set_expectation("Within counties over time, x tracks y.")
    b.add_fresh_dataset("panel", cols, rows, _SRC, _PUB, _LIC)
    b.add_within_regression_from_dataset("panel", entity="fips", outcome="y",
                                         predictors=[("x", "raw")])
    ds = _derived_within(b)

    assert "country" not in {c["name"] for c in ds["columns"]}
    assert all("country" not in r for r in ds["rows"])


def test_country_column_kept_and_round_trips_when_panel_has_country():
    cols = [
        {"name": "iso3", "type": "string"},
        {"name": "country", "type": "string"},
        {"name": "year", "type": "string"},
        {"name": "y", "type": "number"},
        {"name": "x", "type": "number"},
    ]
    entities = ["USA", "CHN", "JPN", "DEU"]
    rows = [{"iso3": r["key"], "country": r["name"], "year": r["year"],
             "x": r["x"], "y": r["y"]} for r in _panel_rows(entities)]
    b = BundleBuilder(slug="with-country", title="T", dek="D", topic_tags=["economy"])
    b.set_expectation("Within countries over time, x tracks y.")
    b.add_fresh_dataset("panel", cols, rows, _SRC, _PUB, _LIC)
    b.add_within_regression_from_dataset("panel", entity="iso3", outcome="y",
                                         predictors=[("x", "raw")])
    ds = _derived_within(b)

    assert "country" in {c["name"] for c in ds["columns"]}
    # Every row carries its source country name (values round-trip via the entity key).
    by_key = {r["key"]: r["name"] for r in _panel_rows(entities)}
    assert all(r["country"] == by_key[r["iso3"]] for r in ds["rows"])
    assert set(entities) == {r["country"] for r in ds["rows"]}
