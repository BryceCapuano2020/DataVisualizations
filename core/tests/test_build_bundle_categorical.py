#!/usr/bin/env python3
"""Tests for agent/build_bundle.py::add_categorical_decomposition[_from_dataset] — the
DESCRIPTIVE between-group variance-decomposition (eta^2) finding.

The load-bearing promise: a categorical-decomposition bundle the builder produces RECOMPUTE-
PASSES the integrity gate (which recomputes eta^2 and k from the shipped rows via
catalog.derive.eta_squared_from_rows), carries a `categorical_decomposition` badge
(relationship "categorical_decomposition", outcome + group + eta_squared + k + n), declares the
outcome (number) + group (string) columns, and ships a strictly descriptive default caption.

Includes the fresh-matches-catalog cross-check: the fresh-data builder path and the catalog
engine compute the SAME eta^2 on equivalent data. The fresh path is exercised end-to-end (no
catalog data needed) so it runs deterministically. Stdlib + pytest only.
"""

import csv
import os
import sys
import tempfile
from pathlib import Path

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.bundle_builder import BundleBuilder  # noqa: E402
from core import integrity  # noqa: E402
from catalog.derive import categorical_decompose  # noqa: E402

# Determination/causal words that must NEVER appear in a categorical-decomposition caption.
_BANNED = ["drives", "drive", "determines", "determine", "driver of", "responsible for",
           "dictates", "because", "causes", "caused by"]

# Hand-computable fixture: group "Has quota" = [1,2,3,2.5], "No quota" = [7,8,9,8.5].
_ROWS = (
    [{"country": f"A{v}", "share": v, "regime": "Has quota"} for v in (1.0, 2.0, 3.0, 2.5)]
    + [{"country": f"B{v}", "share": v, "regime": "No quota"} for v in (7.0, 8.0, 9.0, 8.5)]
)


def _fresh_bundle(rows=_ROWS):
    b = BundleBuilder(slug="catdecomp-test", title="T", dek="D", topic_tags=["politics"])
    b.set_expectation("We expected the quota regime not to line up with the share at all.")
    b.set_finding("The quota regime accounts for most of the spread in the share.")
    b.add_fresh_dataset(
        "women-quota", [{"name": "country", "type": "string"},
                        {"name": "share", "type": "number"},
                        {"name": "regime", "type": "string"}],
        rows, source_url="u", publisher="p", license="l")
    b.add_categorical_decomposition_from_dataset("women-quota", "share", "regime")
    return b


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def test_fresh_recompute_passes_integrity():
    bundle = _fresh_bundle().build()
    assert _fatal(bundle) == [], "a clean categorical decomposition must pass integrity"


def test_badge_shape_and_value():
    b = _fresh_bundle()
    stats = b.build()["visuals"][0]["stats"]
    assert stats["relationship"] == "categorical_decomposition"
    cd = stats["categorical_decomposition"]
    assert cd["outcome"] == "share"
    assert cd["group"] == "regime"
    assert cd["k"] == 2
    assert cd["n"] == 8
    assert abs(cd["eta_squared"] - 72.0 / 76.375) < 1e-6  # hand-computed eta^2
    assert b._last_categorical_decomposition["source_dataset_id"] == stats["source_dataset_id"]


def test_dataset_declares_columns():
    bundle = _fresh_bundle().build()
    src_id = bundle["visuals"][0]["stats"]["source_dataset_id"]
    src = next(d for d in bundle["datasets"] if d["id"] == src_id)
    assert src.get("derived_from") == ["women-quota"]
    cols = {c["name"]: c["type"] for c in src["columns"]}
    assert cols.get("share") == "number"
    assert cols.get("regime") == "string"  # the group ships as a categorical string


def test_default_caption_is_causal_word_free():
    caption = _fresh_bundle().build()["visuals"][0]["caption"].lower()
    assert "accounts for" in caption
    for word in _BANNED:
        assert word not in caption, f"banned word {word!r} in default caption: {caption!r}"


def test_default_visual_is_boxplot_by_group():
    spec = _fresh_bundle().build()["visuals"][0]["vega_lite"]
    assert spec["mark"]["type"] == "boxplot"
    assert spec["encoding"]["x"]["field"] == "regime"
    assert spec["encoding"]["x"]["type"] == "nominal"
    assert spec["encoding"]["y"]["field"] == "share"


def test_fresh_matches_catalog_engine():
    # The fresh builder path and the catalog engine must compute the SAME eta^2 on the same data.
    fresh_eta = _fresh_bundle().build()["visuals"][0]["stats"]["categorical_decomposition"][
        "eta_squared"]
    with tempfile.TemporaryDirectory() as td:
        with open(Path(td) / "outcome.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["iso3", "share"])
            for r in _ROWS:
                w.writerow([r["country"], r["share"]])
        with open(Path(td) / "regime.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["iso3", "regime"])
            for r in _ROWS:
                w.writerow([r["country"], r["regime"]])
        cat = categorical_decompose("outcome", "regime", data_dir=td)
    assert abs(fresh_eta - cat["stats"]["eta_squared"]) < 1e-6
    assert abs(fresh_eta - 72.0 / 76.375) < 1e-6


def test_single_group_raises():
    rows = [{"country": f"C{i}", "share": float(i), "regime": "Has quota"} for i in range(6)]
    b = BundleBuilder(slug="catdecomp-bad", title="T", dek="D", topic_tags=["politics"])
    b.add_fresh_dataset(
        "one-group", [{"name": "country", "type": "string"},
                      {"name": "share", "type": "number"},
                      {"name": "regime", "type": "string"}],
        rows, source_url="u", publisher="p", license="l")
    with pytest.raises(ValueError):
        b.add_categorical_decomposition_from_dataset("one-group", "share", "regime")


def test_undeclared_column_raises():
    bb = BundleBuilder(slug="catdecomp-col", title="T", dek="D", topic_tags=["politics"])
    bb.add_fresh_dataset(
        "d", [{"name": "country", "type": "string"}, {"name": "share", "type": "number"},
              {"name": "regime", "type": "string"}],
        _ROWS, source_url="u", publisher="p", license="l")
    with pytest.raises(ValueError):
        bb.add_categorical_decomposition_from_dataset("d", "share", "nope")


if __name__ == "__main__":
    import pytest as _p
    _p.main([__file__, "-v"])
