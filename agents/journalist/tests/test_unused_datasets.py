#!/usr/bin/env python3
"""Regression tests for the unused-dataset advisory in agents/journalist/submit.py::advisory_notes().

Three contract promises pinned here:

  1. A bundle with a truly-unused dataset fires the advisory.
  2. A bundle where every dataset is directly visualized stays clean (no unused advisory).
  3. A dataset used only as a derived_from source for a visualized derived dataset does
     NOT fire — it is reachable transitively and earns its place in the bundle.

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

# ---------------------------------------------------------------------------
# Minimal dataset / visual fixture builders
# ---------------------------------------------------------------------------

def _ds(did, *, derived_from=None):
    """Minimal raw dataset (or derived if derived_from provided)."""
    d = {
        "id": did,
        "columns": [{"name": "iso3", "type": "string"}, {"name": "v", "type": "number"}],
        "rows": [{"iso3": "A", "v": 1}],
        "source_url": "https://example.org/data.csv",
        "publisher": "Example",
        "license": "CC BY 4.0",
        "retrieved_at": "2026-06-14T00:00:00Z",
    }
    if derived_from is not None:
        d["derived_from"] = derived_from
        d["methodology_note"] = "inner join on iso3"
    return d


def _vis(dataset_id, caption="A chart."):
    return {
        "id": f"vis-{dataset_id}",
        "dataset_id": dataset_id,
        "caption": caption,
        "vega_lite": {"mark": "point", "encoding": {}},
    }


def _bundle(datasets, visuals):
    """Minimal bundle skeleton suitable for advisory_notes()."""
    return {
        "slug": "test",
        "title": "T",
        "dek": "A dek that is long enough to pass other checks.",
        "topic_tags": ["x"],
        "status": "draft",
        "published_at": None,
        "datasets": datasets,
        "visuals": visuals,
        "articles": [],
    }


def _unused_notes(bundle):
    """Return only the unused-dataset advisory lines (if any) from advisory_notes()."""
    return [n for n in submit.advisory_notes(bundle) if "Unused dataset" in n]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestUnusedDatasetAdvisory(unittest.TestCase):

    def test_unused_dataset_fires(self):
        """A dataset that is neither visualized nor a derived_from source fires."""
        ds_a = _ds("ds-a")
        ds_orphan = _ds("ds-orphan")           # not visualized, not derived_from
        vis_a = _vis("ds-a", caption="Country A values over time.")
        bundle = _bundle([ds_a, ds_orphan], [vis_a, vis_a])  # two visuals to pass arc check

        notes = _unused_notes(bundle)
        self.assertTrue(
            notes,
            "Expected an unused-dataset advisory for 'ds-orphan' but got none.",
        )
        self.assertIn("ds-orphan", notes[0])

    def test_all_visualized_stays_clean(self):
        """A bundle where every dataset backs at least one visual fires no unused advisory."""
        ds_a = _ds("ds-a")
        ds_b = _ds("ds-b")
        ds_c = _ds("ds-c")
        visuals = [
            _vis("ds-a", caption="Caption for chart one."),
            _vis("ds-b", caption="Caption for chart two."),
            _vis("ds-c", caption="Caption for chart three."),
        ]
        bundle = _bundle([ds_a, ds_b, ds_c], visuals)

        notes = _unused_notes(bundle)
        self.assertEqual(
            notes, [],
            f"Expected no unused-dataset advisory but got: {notes}",
        )

    def test_derived_from_source_not_flagged(self):
        """A raw dataset used as derived_from source for a visualized derived dataset
        is reachable and must NOT fire."""
        ds_raw_a = _ds("raw-a")
        ds_raw_b = _ds("raw-b")
        ds_joined = _ds("joined", derived_from=["raw-a", "raw-b"])
        # Only the derived dataset is directly visualized; raw parents are NOT directly
        # referenced by any visual but feed the one that is.
        visuals = [
            _vis("joined", caption="Scatter of A vs B per country."),
            _vis("joined", caption="Same joined dataset, second beat."),
            _vis("joined", caption="Third beat on the same join."),
        ]
        bundle = _bundle([ds_raw_a, ds_raw_b, ds_joined], visuals)

        notes = _unused_notes(bundle)
        self.assertEqual(
            notes, [],
            f"Expected no unused-dataset advisory (raw parents feed visualized join) "
            f"but got: {notes}",
        )

    def test_multi_hop_transitive_chain_not_flagged(self):
        """A two-hop derived chain: raw -> intermediate (derived) -> final (derived+visualized).
        The raw source and intermediate should both be considered reachable."""
        ds_raw = _ds("raw")
        ds_mid = _ds("mid", derived_from=["raw"])
        ds_final = _ds("final", derived_from=["mid"])
        visuals = [
            _vis("final", caption="Final derived dataset, beat one."),
            _vis("final", caption="Final derived dataset, beat two."),
            _vis("final", caption="Final derived dataset, beat three."),
        ]
        bundle = _bundle([ds_raw, ds_mid, ds_final], visuals)

        notes = _unused_notes(bundle)
        self.assertEqual(
            notes, [],
            f"Expected no unused-dataset advisory for multi-hop chain but got: {notes}",
        )

    def test_mixed_used_and_unused(self):
        """A bundle with one used and one unused dataset: only the unused one is named."""
        ds_used = _ds("used")
        ds_unused = _ds("unused")
        visuals = [
            _vis("used", caption="This one is wired to a visual."),
            _vis("used", caption="Second beat on same dataset."),
            _vis("used", caption="Third beat on same dataset."),
        ]
        bundle = _bundle([ds_used, ds_unused], visuals)

        notes = _unused_notes(bundle)
        self.assertTrue(notes, "Expected an advisory for 'unused' but got none.")
        self.assertIn("'unused'", notes[0])   # dataset id 'unused' (quoted) appears
        self.assertNotIn("'used'", notes[0])  # dataset id 'used' (quoted) does not appear


if __name__ == "__main__":
    unittest.main()
