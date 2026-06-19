#!/usr/bin/env python3
"""Tests for the OPTIONAL narrative spine (set_spine) and per-visual beat_id.

Load-bearing promises:
  * PURE ADDITIVE / BACK-COMPAT: a bundle with no spine emits NO `spine` key, and a visual
    with no beat_id carries NO `beat_id` key;
  * set_spine + add_visual(beat_id=...) stamps the normalized spine shape on the bundle and
    the beat reference on the visual;
  * set_spine validates eagerly: a non-empty thesis/beats, non-empty id + question per beat,
    and UNIQUE beat ids — bad input raises ValueError.

Needs NO materialised catalog data (hand-built dataset + add_visual). Stdlib + pytest only.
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

_SRC, _PUB, _LIC = "https://example.gov/data", "Example Bureau", "CC0"

_COLS = [{"name": "x", "type": "number"}, {"name": "y", "type": "number"}]
_ROWS = [{"x": 1.0, "y": 2.0}, {"x": 3.0, "y": 4.0}]
_SPEC = {"mark": "point", "encoding": {"x": {"field": "x", "type": "quantitative"},
                                       "y": {"field": "y", "type": "quantitative"}}}


def _builder():
    b = BundleBuilder(slug="s", title="T", dek="D", topic_tags=["x"])
    b.add_fresh_dataset("d", _COLS, _ROWS, _SRC, _PUB, _LIC)
    return b


def test_no_spine_is_byte_clean():
    b = _builder()
    b.add_visual("d", "A chart.", _SPEC)
    bundle = b.build()
    assert "spine" not in bundle
    assert "beat_id" not in bundle["visuals"][0]


def test_spine_and_beat_id_stamped():
    b = _builder()
    b.set_spine(
        "Wealth tracks land, not population.",
        [{"id": "b1", "question": "Does acreage scale with area?", "claim": "Yes."},
         {"id": "b2", "question": "Does population matter once area is held fixed?"}],
    )
    b.add_visual("d", "A chart.", _SPEC, beat_id="b1")
    bundle = b.build()
    assert bundle["spine"] == {
        "thesis": "Wealth tracks land, not population.",
        "beats": [
            {"id": "b1", "question": "Does acreage scale with area?", "claim": "Yes."},
            {"id": "b2", "question": "Does population matter once area is held fixed?"},
        ],
    }
    assert bundle["visuals"][0]["beat_id"] == "b1"


def test_set_spine_rejects_duplicate_beat_ids():
    b = _builder()
    with pytest.raises(ValueError):
        b.set_spine("T", [{"id": "b1", "question": "Q1?"},
                          {"id": "b1", "question": "Q2?"}])


def test_set_spine_rejects_missing_question():
    b = _builder()
    with pytest.raises(ValueError):
        b.set_spine("T", [{"id": "b1"}])


def test_set_spine_rejects_empty_thesis_or_beats():
    b = _builder()
    with pytest.raises(ValueError):
        b.set_spine("", [{"id": "b1", "question": "Q?"}])
    with pytest.raises(ValueError):
        b.set_spine("T", [])
