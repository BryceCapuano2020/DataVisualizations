#!/usr/bin/env python3
"""Tests for core/bundle_builder.py::add_historical_percentile — the CERTIFIED descriptive
historical-percentile finding (where an observed value sits within a column's distribution).

The load-bearing promise: a historical_percentile bundle the builder produces RECOMPUTE-PASSES
the integrity gate (which recomputes the rank of the badge's claimed observed value from the
shipped move column via catalog.derive.historical_percentile_from_rows), carries a
`historical_percentile` badge (relationship "historical_percentile", move_field + observed +
percentile_rank + n present, source_dataset_id pointing at the in-bundle dataset whose column it
measures), and matches a hand-computed rank for a tiny fixture. An explicit observed is persisted
in the badge. Degenerate inputs (single value, missing column) raise ValueError.

Stdlib + pytest only; NO materialised catalog data needed (the column lives on a hand-built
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
    {"name": "move", "type": "number"},
]


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


# Distribution [1,2,3,4,5]; last value 5 -> default observed rank (4 + 0.5)/5 = 0.9.
def _move_rows():
    return [{"move": v} for v in (1.0, 2.0, 3.0, 4.0, 5.0)]


def _builder_with_dataset(rows, ds_id="hp-ds"):
    b = BundleBuilder(slug="hp-test", title="T", dek="D", topic_tags=["markets"])
    b.set_expectation("We expected today's move to be unremarkable in history.")
    b.add_fresh_dataset(ds_id, _COLS, rows, source_url=_SRC, publisher=_PUB, license=_LIC)
    return b


def test_historical_percentile_certifies_clean_and_matches_hand_rank():
    b = _builder_with_dataset(_move_rows())
    # Default observed = last row's move (5.0) -> rank 0.9.
    b.add_historical_percentile("hp-ds", "move")
    bundle = b.build()

    assert _fatal(bundle) == [], "the historical_percentile bundle must certify clean"

    badge = bundle["visuals"][0]["stats"]
    assert badge["relationship"] == "historical_percentile"
    assert badge["source_dataset_id"] == "hp-ds"
    hp = badge["historical_percentile"]
    assert hp["move_field"] == "move"
    assert hp["n"] == 5
    assert hp["observed"] == pytest.approx(5.0, abs=1e-9)
    assert hp["percentile_rank"] == pytest.approx(0.9, abs=1e-9)
    assert hp["min"] == pytest.approx(1.0, abs=1e-9)
    assert hp["max"] == pytest.approx(5.0, abs=1e-9)


def test_explicit_observed_persisted_and_ranked():
    b = _builder_with_dataset(_move_rows())
    # Explicit observed=4 -> rank (3 + 0.5)/5 = 0.7.
    b.add_historical_percentile("hp-ds", "move", observed=4.0)
    bundle = b.build()

    assert _fatal(bundle) == [], "the explicit-observed bundle must certify clean"
    hp = bundle["visuals"][0]["stats"]["historical_percentile"]
    assert hp["observed"] == pytest.approx(4.0, abs=1e-9)
    assert hp["percentile_rank"] == pytest.approx(0.7, abs=1e-9)


def test_missing_column_raises():
    b = _builder_with_dataset(_move_rows())
    with pytest.raises(ValueError):
        b.add_historical_percentile("hp-ds", "not_a_column")


def test_single_value_raises():
    b = _builder_with_dataset([{"move": 1.0}])
    with pytest.raises(ValueError):
        b.add_historical_percentile("hp-ds", "move")


def test_default_spec_has_no_inline_data_and_no_phantom_field():
    """The observed marker is a CONSTANT rule (datum), not a dataset field, and the
    spec carries no inline data — so it passes the backend's encoding-field check
    (every encoding field must be a real dataset column) and the no-inline-data
    render invariant. Regression for the early build where the rule referenced a
    phantom 'observed' field via an inline data layer."""
    b = _builder_with_dataset(_move_rows())
    b.add_historical_percentile("hp-ds", "move")
    bundle = b.build()
    visual = bundle["visuals"][0]
    spec = visual["vega_lite"]
    columns = {c["name"] for c in bundle["datasets"][0]["columns"]}

    for layer in spec["layer"]:
        assert "data" not in layer, "no layer may carry inline data"
        x = layer["encoding"]["x"]
        if "field" in x:
            assert x["field"] in columns, f"encoding field {x['field']!r} must be a real column"
        else:
            # the observed marker is a constant datum, not a field
            assert "datum" in x, "the rule marker must use a datum constant, not a phantom field"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
