#!/usr/bin/env python3
"""Tests for agent/build_bundle.py::add_scatter's x_scale/y_scale axis-scale passthrough.

The agent can request a log (or other) axis WITHOUT post-build spec patching — and the
statistics stay recomputed from the RAW shipped columns regardless of the display scale (a log
axis is a rendering choice, not a transform of the correlated data). These tests assert the
scale is injected into the encoding, accepts both a string and a dict, defaults off, validates
its argument, and never changes pearson_r/n. Stdlib + pytest only.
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

_COLS = [{"name": "country", "type": "string"}, {"name": "gdp", "type": "number"},
         {"name": "life", "type": "number"}]
# A right-skewed gdp column — the kind a log axis suits.
_ROWS = [{"country": f"C{i}", "gdp": float(10 ** (i % 5)), "life": 60.0 + i}
         for i in range(12)]


def _builder():
    b = BundleBuilder(slug="scale-test", title="T", dek="D", topic_tags=["economy"])
    b.add_fresh_dataset("d", _COLS, _ROWS, source_url="u", publisher="p", license="l")
    return b


def _scatter_spec(b):
    return b.build()["visuals"][0]["vega_lite"]


def _scatter_stats(b):
    return b.build()["visuals"][0]["stats"]


def test_no_scale_leaves_axes_linear():
    b = _builder()
    b.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"))
    enc = _scatter_spec(b)["encoding"]
    assert "scale" not in enc["x"]
    assert "scale" not in enc["y"]


def test_string_scale_injects_type():
    b = _builder()
    b.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"), x_scale="log")
    enc = _scatter_spec(b)["encoding"]
    assert enc["x"]["scale"] == {"type": "log"}
    assert "scale" not in enc["y"]


def test_dict_scale_passed_through():
    b = _builder()
    b.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"),
                  y_scale={"type": "log", "base": 10})
    enc = _scatter_spec(b)["encoding"]
    assert enc["y"]["scale"] == {"type": "log", "base": 10}


def test_stats_unchanged_by_scale():
    raw = _builder()
    raw.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"))
    logged = _builder()
    logged.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"), x_scale="log")
    rs, ls = _scatter_stats(raw), _scatter_stats(logged)
    assert rs["pearson_r"] == ls["pearson_r"]
    assert rs["n"] == ls["n"]
    assert rs["value_columns"] == ls["value_columns"] == ["gdp", "life"]


def test_invalid_scale_raises():
    b = _builder()
    with pytest.raises(ValueError):
        b.add_scatter("d", "gdp", "life", "c", stats_from=("gdp", "life"), x_scale=5)


if __name__ == "__main__":
    import pytest as _p
    _p.main([__file__, "-v"])
