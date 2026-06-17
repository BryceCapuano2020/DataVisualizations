#!/usr/bin/env python3
"""Tests for core/bundle_builder.py::add_period_return — the CERTIFIED descriptive
period-return finding (ordered %-change series + total period return).

The load-bearing promise: a period_return bundle the builder produces RECOMPUTE-PASSES the
integrity gate (which recomputes the return series from the shipped price/period columns via
catalog.derive.period_return_from_rows), carries a `period_return` badge (relationship
"period_return", price_field + period_field + total_return + n + returns present,
source_dataset_id pointing at the in-bundle dataset whose columns it measures), and matches a
hand-computed total return for a tiny fixture. Degenerate inputs (single period, zero prior
price, missing column) raise ValueError.

Stdlib + pytest only; NO materialised catalog data needed (the columns live on a hand-built
fresh dataset).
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

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"

_COLS = [
    {"name": "date", "type": "string"},
    {"name": "price", "type": "number"},
]


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


# Prices 100 -> 110 -> 121 over three dates: pct_changes [0.10, 0.10], total 0.21.
def _price_rows():
    return [
        {"date": "2024-01-01", "price": 100.0},
        {"date": "2024-02-01", "price": 110.0},
        {"date": "2024-03-01", "price": 121.0},
    ]


def _builder_with_dataset(rows, ds_id="pr-ds"):
    b = BundleBuilder(slug="pr-test", title="T", dek="D", topic_tags=["markets"])
    b.set_expectation("We expected the level to be flat over the window.")
    b.add_fresh_dataset(ds_id, _COLS, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    return b


def test_period_return_certifies_clean_and_matches_hand_total():
    b = _builder_with_dataset(_price_rows())
    b.add_period_return("pr-ds", "price", "date")
    bundle = b.build()

    assert _fatal(bundle) == [], "the period_return bundle must certify clean"

    badge = bundle["visuals"][0]["stats"]
    assert badge["relationship"] == "period_return"
    assert badge["source_dataset_id"] == "pr-ds"
    pr = badge["period_return"]
    assert pr["price_field"] == "price"
    assert pr["period_field"] == "date"
    assert pr["n"] == 3
    assert pr["first_period"] == "2024-01-01"
    assert pr["last_period"] == "2024-03-01"
    assert pr["total_return"] == pytest.approx(0.21, abs=1e-9)
    assert len(pr["returns"]) == 2
    assert pr["returns"][0]["pct_change"] == pytest.approx(0.10, abs=1e-9)
    assert pr["returns"][1]["pct_change"] == pytest.approx(0.10, abs=1e-9)


def test_missing_column_raises():
    b = _builder_with_dataset(_price_rows())
    with pytest.raises(ValueError):
        b.add_period_return("pr-ds", "not_a_column", "date")
    with pytest.raises(ValueError):
        b.add_period_return("pr-ds", "price", "not_a_column")


def test_single_period_raises():
    b = _builder_with_dataset([{"date": "2024-01-01", "price": 100.0}])
    with pytest.raises(ValueError):
        b.add_period_return("pr-ds", "price", "date")


def test_zero_prior_price_raises():
    rows = [
        {"date": "2024-01-01", "price": 100.0},
        {"date": "2024-02-01", "price": 0.0},
        {"date": "2024-03-01", "price": 50.0},
    ]
    b = _builder_with_dataset(rows)
    with pytest.raises(ValueError):
        b.add_period_return("pr-ds", "price", "date")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
