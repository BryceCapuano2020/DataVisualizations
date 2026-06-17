#!/usr/bin/env python3
"""Tests for submit.py's always-on structural annotation-type check.

The annotation-enum contract (schema rule 5 in schema/story.schema.json) must be
enforced even when the jsonschema library is absent — which it is in the scheduled-
agent env, where a --dry-run otherwise exits 0 without ever checking the JSON Schema.
structural_validate now validates every visual's annotations:
  * an unknown/missing type -> an error naming the bad type and the allowed set;
  * a known type with a missing/None required key -> an error naming the missing key(s);
  * valid annotations -> no annotation error.

Stdlib-only unittest, no network (mirrors the scheduled-agent env).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import submit  # noqa: E402


def _bundle_with_annotations(annotations):
    """A minimal otherwise-reasonable bundle: one dataset, one visual whose annotations
    are the ones under test. Other unrelated structural errors may also appear; the tests
    only assert on the annotation-specific errors."""
    return {
        "slug": "ann-test", "title": "T", "dek": "D", "topic_tags": ["x"],
        "status": "draft", "published_at": None,
        "datasets": [{
            "id": "ds-0",
            "columns": [{"name": "value", "type": "number"}],
            "rows": [{"value": 1.0}],
            "source_url": "https://example.org/data.csv",
            "publisher": "Example", "license": "CC-BY",
            "retrieved_at": "2026-06-16T00:00:00Z",
        }],
        "visuals": [{
            "id": "v1", "dataset_id": "ds-0", "caption": "a descriptive caption here",
            "vega_lite": {"mark": "circle",
                          "encoding": {"x": {"field": "value", "type": "quantitative"}}},
            "annotations": annotations,
        }],
        "articles": [],
    }


def _annotation_errors(errors):
    return [e for e in errors if "annotation" in e.lower()]


class TestAnnotationTypeCheck(unittest.TestCase):
    def test_bogus_type_flagged(self):
        bundle = _bundle_with_annotations(
            [{"type": "diagonal", "x": 1, "y": 2, "text": "z"}]
        )
        errors = submit.structural_validate(bundle)
        ann_errs = _annotation_errors(errors)
        self.assertTrue(ann_errs, msg=f"expected an annotation error, got: {errors}")
        self.assertTrue(
            any("diagonal" in e for e in ann_errs),
            msg=f"expected the bad type named, got: {ann_errs}",
        )

    def test_valid_annotations_produce_no_annotation_error(self):
        bundle = _bundle_with_annotations([
            {"type": "x-threshold", "value": 10},
            {"type": "point", "x": 1, "y": 2, "text": "hi"},
        ])
        errors = submit.structural_validate(bundle)
        self.assertEqual(
            _annotation_errors(errors), [],
            msg=f"valid annotations should raise no annotation error, got: {errors}",
        )

    def test_point_missing_text_flagged(self):
        bundle = _bundle_with_annotations(
            [{"type": "point", "x": 1, "y": 2}]
        )
        errors = submit.structural_validate(bundle)
        ann_errs = _annotation_errors(errors)
        self.assertTrue(ann_errs, msg=f"expected a missing-key error, got: {errors}")
        self.assertTrue(
            any("text" in e for e in ann_errs),
            msg=f"expected the missing 'text' key named, got: {ann_errs}",
        )


if __name__ == "__main__":
    unittest.main()
