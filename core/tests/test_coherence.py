#!/usr/bin/env python3
"""Tests for core/coherence.py — the narrative-spine integrity gate.

Hand-built plain-dict bundles (no catalog/data/builder dependency). Covers: no-spine
no-op; dangling beat_id (fatal); orphan visual / empty beat / orphan source (warn);
thin-synthesis fires on many unjoined sources and is silent when a join exists; and a
clean well-formed spine bundle yielding nothing. Asserts on f.check / f.severity.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import os
import sys
import unittest

# Make core/ and the repo root importable (so `from core import coherence`).
_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import coherence  # noqa: E402


def _checks(findings):
    return [f.check for f in findings]


def _of(findings, check):
    return [f for f in findings if f.check == check]


# --- minimal bundle factories -------------------------------------------------

def _source(i):
    return {"id": f"ds{i}", "publisher": f"pub{i}", "source_url": f"https://ex/{i}"}


def _clean_bundle():
    """One thesis, two beats, two visuals each on a beat, each binding a real source.
    b1 is the exempt establishing beat; b2's visual carries a stats badge (a certified
    analytical cut) so it is deep, not a shallow lone display chart."""
    return {
        "spine": {
            "thesis": "a clear throughline",
            "beats": [
                {"id": "b1", "question": "q1?"},
                {"id": "b2", "question": "q2?"},
            ],
        },
        "datasets": [_source(1), _source(2)],
        "visuals": [
            {"id": "v1", "beat_id": "b1", "dataset_id": "ds1"},
            {"id": "v2", "beat_id": "b2", "dataset_id": "ds2",
             "stats": {"relationship": "regression"}},
        ],
    }


class TestNoSpineNoOp(unittest.TestCase):
    def test_no_spine_returns_empty(self):
        self.assertEqual(coherence.run_coherence_checks({"visuals": [], "datasets": []}), [])

    def test_falsy_spine_returns_empty(self):
        self.assertEqual(coherence.run_coherence_checks({"spine": None}), [])
        self.assertEqual(coherence.run_coherence_checks({"spine": {}}), [])

    def test_non_dict_returns_empty(self):
        self.assertEqual(coherence.run_coherence_checks(None), [])


class TestCleanBundle(unittest.TestCase):
    def test_well_formed_spine_yields_nothing(self):
        self.assertEqual(coherence.run_coherence_checks(_clean_bundle()), [])


class TestDanglingBeat(unittest.TestCase):
    def test_dangling_beat_id_is_one_fatal(self):
        b = _clean_bundle()
        b["visuals"][0]["beat_id"] = "nope"
        out = _of(coherence.run_coherence_checks(b), "coherence-dangling-beat")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "fatal")
        self.assertEqual(out[0].where, "v1")


class TestOrphanVisual(unittest.TestCase):
    def test_visual_without_beat_id_warns(self):
        b = _clean_bundle()
        del b["visuals"][0]["beat_id"]
        out = _of(coherence.run_coherence_checks(b), "coherence-orphan-visual")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")
        self.assertEqual(out[0].where, "v1")


class TestEmptyBeat(unittest.TestCase):
    def test_beat_no_visual_references_warns(self):
        b = _clean_bundle()
        # Drop v2 so beat b2 is answered by nothing.
        b["visuals"] = [b["visuals"][0]]
        out = _of(coherence.run_coherence_checks(b), "coherence-empty-beat")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")
        self.assertEqual(out[0].where, "b2")


class TestOrphanSource(unittest.TestCase):
    def test_root_source_no_visual_uses_warns(self):
        b = _clean_bundle()
        # ds3 is cited but bound by no visual and derived from by nothing.
        b["datasets"].append(_source(3))
        out = _of(coherence.run_coherence_checks(b), "coherence-orphan-source")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")
        self.assertEqual(out[0].where, "ds3")

    def test_transitively_feeding_source_is_not_orphan(self):
        b = _clean_bundle()
        # ds3 is a root; a derived dataset joins it; a visual binds the derived one.
        b["datasets"].append(_source(3))
        b["datasets"].append({"id": "joined", "derived_from": ["ds1", "ds3"]})
        b["visuals"][0]["dataset_id"] = "joined"
        out = _of(coherence.run_coherence_checks(b), "coherence-orphan-source")
        self.assertEqual(out, [])


class TestThinSynthesis(unittest.TestCase):
    def _five_source_unjoined(self):
        return {
            "spine": {"thesis": "t", "beats": [{"id": "b1"}]},
            "datasets": [_source(i) for i in range(1, 6)],
            "visuals": [{"id": f"v{i}", "beat_id": "b1", "dataset_id": f"ds{i}"}
                        for i in range(1, 6)],
        }

    def test_fires_with_five_unjoined_sources(self):
        out = _of(coherence.run_coherence_checks(self._five_source_unjoined()),
                  "coherence-thin-synthesis")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")
        self.assertEqual(out[0].where, "")

    def test_silent_when_a_multi_source_join_exists(self):
        b = self._five_source_unjoined()
        # Add a derived dataset joining two distinct roots, bound by a visual.
        b["datasets"].append({"id": "joined", "derived_from": ["ds1", "ds2"]})
        b["visuals"].append({"id": "vj", "beat_id": "b1", "dataset_id": "joined"})
        out = _of(coherence.run_coherence_checks(b), "coherence-thin-synthesis")
        self.assertEqual(out, [])

    def test_silent_below_threshold(self):
        b = self._five_source_unjoined()
        b["datasets"] = b["datasets"][:4]
        b["visuals"] = b["visuals"][:4]
        out = _of(coherence.run_coherence_checks(b), "coherence-thin-synthesis")
        self.assertEqual(out, [])


class TestShallowBeat(unittest.TestCase):
    def test_first_beat_lone_bare_chart_is_exempt(self):
        # Strip b2's badge so b1 (first) and b2 are both lone bare single-source charts.
        b = _clean_bundle()
        del b["visuals"][1]["stats"]
        out = _of(coherence.run_coherence_checks(b), "coherence-shallow-beat")
        # Only the non-first beat warns; the first establishing beat is exempt.
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].where, "b2")

    def test_non_first_lone_bare_single_source_chart_warns(self):
        b = _clean_bundle()
        del b["visuals"][1]["stats"]  # b2 becomes a lone bare display chart.
        out = _of(coherence.run_coherence_checks(b), "coherence-shallow-beat")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")
        self.assertEqual(out[0].where, "b2")

    def test_two_visuals_on_beat_is_not_shallow(self):
        b = _clean_bundle()
        del b["visuals"][1]["stats"]
        # A second lens on b2 — deep by construction.
        b["visuals"].append({"id": "v3", "beat_id": "b2", "dataset_id": "ds1"})
        out = _of(coherence.run_coherence_checks(b), "coherence-shallow-beat")
        self.assertEqual(out, [])

    def test_lone_visual_on_derived_dataset_is_not_shallow(self):
        # b2's lone visual binds a single-source DERIVED device (e.g. a change-point /
        # typology series) with no stats badge — an analytical cut, not a bare display.
        b = _clean_bundle()
        del b["visuals"][1]["stats"]
        b["datasets"].append({"id": "derived", "derived_from": ["ds2"]})
        b["visuals"][1]["dataset_id"] = "derived"
        out = _of(coherence.run_coherence_checks(b), "coherence-shallow-beat")
        self.assertEqual(out, [])

    def test_lone_visual_with_stats_badge_is_not_shallow(self):
        # _clean_bundle's b2 visual already carries stats.relationship — a certified cut.
        out = _of(coherence.run_coherence_checks(_clean_bundle()), "coherence-shallow-beat")
        self.assertEqual(out, [])

    def test_no_spine_no_shallow_finding(self):
        out = _of(coherence.run_coherence_checks({"visuals": [], "datasets": []}),
                  "coherence-shallow-beat")
        self.assertEqual(out, [])


class TestConvergence(unittest.TestCase):
    def _four_beats(self, visuals):
        return {
            "spine": {"thesis": "t", "beats": [{"id": f"b{i}"} for i in range(1, 5)]},
            "datasets": [_source(i) for i in range(1, 5)],
            "visuals": visuals,
        }

    def test_four_disjoint_beats_warn_once(self):
        # Each beat draws a different source; no beat shares with any other.
        b = self._four_beats([
            {"id": f"v{i}", "beat_id": f"b{i}", "dataset_id": f"ds{i}"}
            for i in range(1, 5)
        ])
        out = _of(coherence.run_coherence_checks(b), "coherence-no-convergence")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, "warn")

    def test_hub_beat_joining_two_others_is_silent(self):
        # b4's visual binds a dataset derived from b1's and b2's sources — a hub
        # sharing source identity with >= 2 other beats.
        b = self._four_beats([
            {"id": "v1", "beat_id": "b1", "dataset_id": "ds1"},
            {"id": "v2", "beat_id": "b2", "dataset_id": "ds2"},
            {"id": "v3", "beat_id": "b3", "dataset_id": "ds3"},
            {"id": "v4", "beat_id": "b4", "dataset_id": "joined"},
        ])
        b["datasets"].append({"id": "joined", "derived_from": ["ds1", "ds2"]})
        out = _of(coherence.run_coherence_checks(b), "coherence-no-convergence")
        self.assertEqual(out, [])

    def test_three_disjoint_beats_below_threshold_silent(self):
        b = {
            "spine": {"thesis": "t", "beats": [{"id": f"b{i}"} for i in range(1, 4)]},
            "datasets": [_source(i) for i in range(1, 4)],
            "visuals": [{"id": f"v{i}", "beat_id": f"b{i}", "dataset_id": f"ds{i}"}
                        for i in range(1, 4)],
        }
        out = _of(coherence.run_coherence_checks(b), "coherence-no-convergence")
        self.assertEqual(out, [])

    def test_no_spine_no_convergence_finding(self):
        out = _of(coherence.run_coherence_checks({"visuals": [], "datasets": []}),
                  "coherence-no-convergence")
        self.assertEqual(out, [])


class TestSourceIdentityDiagnostic(unittest.TestCase):
    """The build-time identity model must be discoverable: source_identity_report
    resolves each dataset id to its (publisher, url) tuple, so a fragmented publisher
    is visibly a DISTINCT identity (the thing that breaks convergence/thin-synthesis)."""

    def test_reports_resolved_tuple_per_dataset(self):
        b = _clean_bundle()
        report = dict(coherence.source_identity_report(b))
        self.assertEqual(set(report), {"ds1", "ds2"})
        self.assertEqual(report["ds1"], ("pub1", "https://ex/1"))
        self.assertEqual(report["ds2"], ("pub2", "https://ex/2"))

    def test_fragmented_publisher_is_a_distinct_identity(self):
        # Same url, but one publisher is fragmented — the two resolve to DISTINCT
        # identity tuples, so they count as two sources (the silent footgun).
        b = {
            "datasets": [
                {"id": "clean", "publisher": "OWID", "source_url": "https://owid"},
                {"id": "frag", "publisher": "OWID ; World Bank", "source_url": "https://owid"},
            ],
        }
        report = dict(coherence.source_identity_report(b))
        self.assertNotEqual(report["clean"], report["frag"])
        self.assertEqual(len({report["clean"], report["frag"]}), 2)

    def test_id_fallback_when_no_publisher_or_url(self):
        b = {"datasets": [{"id": "bare"}]}
        self.assertEqual(coherence.source_identity_report(b), [("bare", ("bare",))])


def _run_cli(bundle, *flags):
    """Write `bundle` to a temp file, run the CLI as a subprocess (the real entrypoint),
    return (exit_code, stdout)."""
    import json as _json
    import subprocess
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        _json.dump(bundle, fh)
        path = fh.name
    try:
        proc = subprocess.run(
            [sys.executable, os.path.join(_CORE_DIR, "coherence.py"), *flags, path],
            cwd=_REPO_ROOT, capture_output=True, text=True,
        )
        return proc.returncode, proc.stdout
    finally:
        os.unlink(path)


class TestCLI(unittest.TestCase):
    def test_clean_bundle_exits_zero(self):
        code, out = _run_cli(_clean_bundle())
        self.assertEqual(code, 0)
        self.assertIn("Clean", out)

    def test_convergence_failure_under_strict_exits_nonzero(self):
        # Four parallel beats, no converging hub -> coherence-no-convergence (warn).
        b = {
            "spine": {"thesis": "t", "beats": [{"id": f"b{i}"} for i in range(1, 5)]},
            "datasets": [_source(i) for i in range(1, 5)],
            "visuals": [{"id": f"v{i}", "beat_id": f"b{i}", "dataset_id": f"ds{i}"}
                        for i in range(1, 5)],
        }
        self.assertEqual(_run_cli(b)[0], 0)              # warn does not block by default
        self.assertEqual(_run_cli(b, "--strict")[0], 1)  # promoted to fatal under --strict

    def test_identity_diagnostic_is_printed(self):
        _, out = _run_cli(_clean_bundle())
        self.assertIn("SOURCE IDENTITY", out)
        self.assertIn("ds1 -> ", out)
        self.assertIn("ds2 -> ", out)

    def test_json_mode_includes_source_identity(self):
        import json as _json
        _, out = _run_cli(_clean_bundle(), "--json")
        payload = _json.loads(out)
        self.assertIn("source_identity", payload)
        ids = {e["dataset_id"] for e in payload["source_identity"]}
        self.assertEqual(ids, {"ds1", "ds2"})

    def test_missing_file_exits_nonzero(self):
        import subprocess
        proc = subprocess.run(
            [sys.executable, os.path.join(_CORE_DIR, "coherence.py"), "/no/such/bundle.json"],
            cwd=_REPO_ROOT, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
