#!/usr/bin/env python3
"""Tests for core/report_workspace.py — the per-report workspace sidecar.

Covers the contract the agents and the submit path rely on: folder creation,
manifest round-trip, raw/script registration with hashing + provenance,
idempotent re-registration, slug rename, finalize-on-submit, and archive. All
tests run against a temp `reports_root` so nothing touches the real `reports/`.
Timestamps are pinned via the explicit `now=` argument for determinism.
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import report_workspace as rw  # noqa: E402


T0 = "2026-06-17T10:00:00Z"
T1 = "2026-06-17T11:30:00Z"


class WorkspaceTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.reports_root = os.path.join(self._tmp.name, "reports")
        self.addCleanup(self._tmp.cleanup)

    def write_file(self, name: str, content: bytes) -> str:
        path = os.path.join(self._tmp.name, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    @staticmethod
    def read_bytes(path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    @staticmethod
    def read_text(path: str) -> str:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def ws(self, slug="demo-report", title="Demo Report", **kw):
        return rw.ReportWorkspace.create(
            slug=slug, title=title, reports_root=self.reports_root, **kw
        )


class TestCreateAndManifest(WorkspaceTestBase):
    def test_create_makes_folders_and_manifest(self):
        ws = self.ws(now=T0)
        self.assertTrue(os.path.isdir(ws.raw_dir))
        self.assertTrue(os.path.isdir(ws.scripts_dir))
        self.assertTrue(os.path.isfile(ws.manifest_path))

    def test_initial_manifest_shape(self):
        ws = self.ws(slug="my-slug", title="My Title", agent_type="data-engineer", now=T0)
        m = ws.read_manifest()
        self.assertEqual(m["slug"], "my-slug")
        self.assertEqual(m["title"], "My Title")
        self.assertEqual(m["agent_type"], "data-engineer")
        self.assertEqual(m["status"], rw.STATUS_WORKING)
        self.assertEqual(m["created_at"], T0)
        self.assertEqual(m["updated_at"], T0)
        self.assertEqual(m["raw"], [])
        self.assertEqual(m["derived"], [])
        self.assertEqual(m["scripts"], [])
        self.assertIsNone(m["bundle"])

    def test_journalist_default_agent_type_is_null(self):
        ws = self.ws(now=T0)  # no agent_type -> journalist == null in manifest
        self.assertIsNone(ws.read_manifest()["agent_type"])

    def test_manifest_round_trips_as_valid_json(self):
        ws = self.ws(notes="seed note", now=T0)
        raw = self.read_text(ws.manifest_path)
        self.assertEqual(json.loads(raw)["notes"], "seed note")
        self.assertTrue(raw.endswith("\n"))

    def test_invalid_slug_rejected(self):
        for bad in ["../escape", "has/slash", "Has Space", ".dotfile", ""]:
            with self.assertRaises(ValueError):
                rw.ReportWorkspace.create(bad, "t", reports_root=self.reports_root)


class TestIdempotency(WorkspaceTestBase):
    def test_recreate_resolves_without_clobbering_history(self):
        ws = self.ws(now=T0)
        src = self.write_file("data.csv", b"a,b\n1,2\n")
        ws.register_raw(src, source="http://example.com/data.csv", now=T0)

        # A second create() for the same slug must preserve the registered raw file.
        again = self.ws(now=T1)
        m = again.read_manifest()
        self.assertEqual(len(m["raw"]), 1)
        self.assertEqual(m["created_at"], T0)  # creation time preserved

    def test_recreate_refreshes_title_and_touches_updated_at(self):
        self.ws(title="Old", now=T0)
        ws = self.ws(title="New", now=T1)
        m = ws.read_manifest()
        self.assertEqual(m["title"], "New")
        self.assertEqual(m["updated_at"], T1)
        self.assertEqual(m["created_at"], T0)

    def test_resolve_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            rw.ReportWorkspace.resolve("never-made", reports_root=self.reports_root)


class TestRegisterRaw(WorkspaceTestBase):
    def test_copies_bytes_and_records_hash_size_provenance(self):
        ws = self.ws(now=T0)
        content = b"col\n42\n"
        src = self.write_file("input.csv", content)
        dest = ws.register_raw(
            src, source="https://src/input.csv", retrieved_at="2026-06-16T09:00:00Z", now=T1
        )
        self.assertTrue(os.path.isfile(dest))
        self.assertEqual(self.read_bytes(dest), content)  # verbatim copy

        entry = ws.read_manifest()["raw"][0]
        self.assertEqual(entry["filename"], "input.csv")
        self.assertEqual(entry["source"], "https://src/input.csv")
        self.assertEqual(entry["retrieved_at"], "2026-06-16T09:00:00Z")
        self.assertEqual(entry["bytes"], len(content))
        self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())

    def test_reregister_same_filename_replaces_not_duplicates(self):
        ws = self.ws(now=T0)
        src1 = self.write_file("d.csv", b"v1")
        ws.register_raw(src1, source="s1", now=T0)
        src2 = self.write_file("d.csv", b"v2-longer")
        ws.register_raw(src2, source="s2", now=T1)

        raw = ws.read_manifest()["raw"]
        self.assertEqual(len(raw), 1)
        self.assertEqual(raw[0]["source"], "s2")
        self.assertEqual(raw[0]["sha256"], hashlib.sha256(b"v2-longer").hexdigest())

    def test_register_file_already_in_raw_dir_hashes_in_place(self):
        ws = self.ws(now=T0)
        in_place = os.path.join(ws.raw_dir, "local.csv")
        with open(in_place, "wb") as f:
            f.write(b"xyz")
        dest = ws.register_raw(in_place, source="given by client", now=T0)
        self.assertEqual(dest, in_place)
        self.assertEqual(ws.read_manifest()["raw"][0]["bytes"], 3)

    def test_dest_filename_override(self):
        ws = self.ws(now=T0)
        src = self.write_file("tmp_abc123.csv", b"x")
        ws.register_raw(src, source="s", dest_filename="lpr_fy2023.csv", now=T0)
        self.assertEqual(ws.read_manifest()["raw"][0]["filename"], "lpr_fy2023.csv")
        self.assertTrue(os.path.isfile(os.path.join(ws.raw_dir, "lpr_fy2023.csv")))


class TestRegisterScript(WorkspaceTestBase):
    def test_copies_in_and_records_purpose(self):
        ws = self.ws(now=T0)
        src = self.write_file("fetch.py", b"print('hi')\n")
        dest = ws.register_script(src, purpose="fetch DHS yearbook", now=T0)
        self.assertTrue(os.path.isfile(dest))
        entry = ws.read_manifest()["scripts"][0]
        self.assertEqual(entry, {"filename": "fetch.py", "purpose": "fetch DHS yearbook"})

    def test_reregister_script_replaces(self):
        ws = self.ws(now=T0)
        src = self.write_file("derive.py", b"x")
        ws.register_script(src, purpose="old", now=T0)
        ws.register_script(src, purpose="new purpose", now=T1)
        scripts = ws.read_manifest()["scripts"]
        self.assertEqual(len(scripts), 1)
        self.assertEqual(scripts[0]["purpose"], "new purpose")


class TestRegisterRawExtras(WorkspaceTestBase):
    def test_fetch_record_stored_alongside_source(self):
        ws = self.ws(now=T0)
        src = self.write_file("d.csv", b"x")
        fetch = {"method": "GET", "headers": {"Accept": "text/csv"}, "notes": "flaky host"}
        ws.register_raw(src, source="https://src/d.csv", fetch=fetch, now=T0)
        entry = ws.read_manifest()["raw"][0]
        self.assertEqual(entry["fetch"], fetch)
        self.assertEqual(entry["source"], "https://src/d.csv")

    def test_no_fetch_key_when_unset(self):
        ws = self.ws(now=T0)
        src = self.write_file("d.csv", b"x")
        ws.register_raw(src, source="s", now=T0)
        self.assertNotIn("fetch", ws.read_manifest()["raw"][0])

    def test_skip_if_hash_matches_skips_recopy_and_manifest_churn(self):
        ws = self.ws(now=T0)
        src = self.write_file("d.csv", b"same-bytes")
        ws.register_raw(src, source="s1", now=T0)
        before = ws.read_manifest()

        # Re-run with identical content: no copy, no manifest write, existing record kept.
        ws.register_raw(src, source="s2-ignored", skip_if_hash_matches=True, now=T1)
        after = ws.read_manifest()
        self.assertEqual(after, before)                  # updated_at + source unchanged
        self.assertEqual(after["raw"][0]["source"], "s1")

    def test_skip_if_hash_matches_recopies_when_content_differs(self):
        ws = self.ws(now=T0)
        ws.register_raw(self.write_file("d.csv", b"v1"), source="s1", now=T0)
        # Different bytes under the same filename: the guard does NOT skip.
        ws.register_raw(self.write_file("d.csv", b"v2-changed"),
                        source="s2", skip_if_hash_matches=True, now=T1)
        entry = ws.read_manifest()["raw"][0]
        self.assertEqual(entry["source"], "s2")
        self.assertEqual(entry["sha256"], hashlib.sha256(b"v2-changed").hexdigest())


class TestRegisterDerived(WorkspaceTestBase):
    def test_create_makes_derived_dir(self):
        ws = self.ws(now=T0)
        self.assertTrue(os.path.isdir(ws.derived_dir))

    def test_records_kind_hash_size_and_produced_by(self):
        ws = self.ws(now=T0)
        content = b"key,joined\nA,3.0\n"
        src = self.write_file("joined.csv", content)
        dest = ws.register_derived(src, produced_by="join.py",
                                   source="inner-join of a,b on key", now=T1)
        self.assertTrue(os.path.isfile(dest))
        self.assertTrue(dest.endswith(os.path.join("derived", "joined.csv")))
        entry = ws.read_manifest()["derived"][0]
        self.assertEqual(entry["filename"], "joined.csv")
        self.assertEqual(entry["kind"], rw.KIND_DERIVED)
        self.assertEqual(entry["produced_by"], "join.py")
        self.assertEqual(entry["source"], "inner-join of a,b on key")
        self.assertEqual(entry["bytes"], len(content))
        self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())

    def test_optional_fields_omitted_when_unset(self):
        ws = self.ws(now=T0)
        ws.register_derived(self.write_file("d.csv", b"x"), now=T0)
        entry = ws.read_manifest()["derived"][0]
        for k in ("produced_by", "source", "fetch"):
            self.assertNotIn(k, entry)

    def test_reregister_derived_replaces_not_duplicates(self):
        ws = self.ws(now=T0)
        ws.register_derived(self.write_file("d.csv", b"v1"), produced_by="a.py", now=T0)
        ws.register_derived(self.write_file("d.csv", b"v2-longer"), produced_by="b.py", now=T1)
        derived = ws.read_manifest()["derived"]
        self.assertEqual(len(derived), 1)
        self.assertEqual(derived[0]["produced_by"], "b.py")
        self.assertEqual(derived[0]["sha256"], hashlib.sha256(b"v2-longer").hexdigest())

    def test_skip_if_hash_matches_on_derived(self):
        ws = self.ws(now=T0)
        src = self.write_file("d.csv", b"same")
        ws.register_derived(src, produced_by="a.py", now=T0)
        before = ws.read_manifest()
        ws.register_derived(src, produced_by="ignored.py", skip_if_hash_matches=True, now=T1)
        self.assertEqual(ws.read_manifest(), before)


class TestScriptLineageEdges(WorkspaceTestBase):
    def test_produces_and_consumes_recorded(self):
        ws = self.ws(now=T0)
        src = self.write_file("join.py", b"# join")
        ws.register_script(src, purpose="join a and b",
                           consumes=["a.csv", "b.csv"], produces=["joined.csv"], now=T0)
        entry = ws.read_manifest()["scripts"][0]
        self.assertEqual(entry["consumes"], ["a.csv", "b.csv"])
        self.assertEqual(entry["produces"], ["joined.csv"])

    def test_edges_omitted_when_unset_backward_compatible(self):
        ws = self.ws(now=T0)
        ws.register_script(self.write_file("f.py", b"x"), purpose="fetch", now=T0)
        entry = ws.read_manifest()["scripts"][0]
        self.assertEqual(entry, {"filename": "f.py", "purpose": "fetch"})

    def test_dag_round_trips_raw_script_derived(self):
        # The full middle of the lineage DAG: raw -> script(consumes raw, produces derived)
        # -> derived(produced_by script).
        ws = self.ws(now=T0)
        ws.register_raw(self.write_file("a.csv", b"a"), source="sA", now=T0)
        ws.register_script(self.write_file("j.py", b"#"), purpose="join",
                           consumes=["a.csv"], produces=["j.csv"], now=T0)
        ws.register_derived(self.write_file("j.csv", b"j"), produced_by="j.py", now=T0)
        m = ws.read_manifest()
        self.assertEqual(m["scripts"][0]["produces"], ["j.csv"])
        self.assertEqual(m["derived"][0]["produced_by"], "j.py")
        self.assertEqual(m["raw"][0]["filename"], "a.csv")


class TestCertifiedStatus(WorkspaceTestBase):
    def test_mark_certified_sets_status_and_records_bundle(self):
        ws = self.ws(slug="demo-report", now=T0)
        bundle = {"slug": "demo-report", "title": "Demo Report", "datasets": []}
        path = ws.mark_certified(bundle, now=T1)
        self.assertEqual(path, ws.bundle_path)
        self.assertTrue(os.path.isfile(ws.bundle_path))
        m = ws.read_manifest()
        self.assertEqual(m["status"], rw.STATUS_CERTIFIED)
        self.assertEqual(m["bundle"]["filename"], rw.BUNDLE_FILENAME)
        expected = hashlib.sha256(self.read_bytes(ws.bundle_path)).hexdigest()
        self.assertEqual(m["bundle"]["sha256"], expected)

    def test_certified_then_finalize_advances_to_submitted(self):
        ws = self.ws(slug="demo-report", now=T0)
        bundle = {"slug": "demo-report", "title": "Demo Report", "datasets": []}
        ws.mark_certified(bundle, now=T0)
        self.assertEqual(ws.read_manifest()["status"], rw.STATUS_CERTIFIED)
        ws.finalize(bundle, now=T1)
        self.assertEqual(ws.read_manifest()["status"], rw.STATUS_SUBMITTED)


class TestFinalize(WorkspaceTestBase):
    def test_finalize_from_dict_marks_submitted_and_hashes(self):
        ws = self.ws(now=T0)
        bundle = {"slug": "demo-report", "title": "Demo Report", "datasets": []}
        path = ws.finalize(bundle, now=T1)
        self.assertEqual(path, ws.bundle_path)
        self.assertTrue(os.path.isfile(ws.bundle_path))

        m = ws.read_manifest()
        self.assertEqual(m["status"], rw.STATUS_SUBMITTED)
        self.assertEqual(m["bundle"]["filename"], rw.BUNDLE_FILENAME)
        self.assertEqual(m["bundle"]["produced_at"], T1)
        expected = hashlib.sha256(self.read_bytes(ws.bundle_path)).hexdigest()
        self.assertEqual(m["bundle"]["sha256"], expected)

    def test_finalize_from_path_copies_bundle(self):
        ws = self.ws(now=T0)
        src = self.write_file("out.json", b'{"slug":"demo-report"}')
        ws.finalize(src, now=T1)
        self.assertEqual(self.read_bytes(ws.bundle_path), b'{"slug":"demo-report"}')
        self.assertEqual(ws.read_manifest()["status"], rw.STATUS_SUBMITTED)


class TestRename(WorkspaceTestBase):
    def test_rename_moves_folder_and_updates_slug(self):
        ws = self.ws(slug="old-slug", now=T0)
        src = self.write_file("d.csv", b"x")
        ws.register_raw(src, source="s", now=T0)
        old_root = ws.root

        ws.rename("new-slug", now=T1)
        self.assertFalse(os.path.exists(old_root))
        self.assertTrue(os.path.isdir(ws.root))
        self.assertTrue(ws.root.endswith("new-slug"))
        m = ws.read_manifest()
        self.assertEqual(m["slug"], "new-slug")
        self.assertEqual(len(m["raw"]), 1)  # history survives the move

    def test_rename_to_existing_raises(self):
        self.ws(slug="a", now=T0)
        ws_b = self.ws(slug="b", now=T0)
        with self.assertRaises(FileExistsError):
            ws_b.rename("a")

    def test_rename_to_same_slug_is_noop(self):
        ws = self.ws(slug="same", now=T0)
        self.assertIs(ws.rename("same"), ws)

    def test_rename_rejects_invalid_slug(self):
        ws = self.ws(slug="ok", now=T0)
        with self.assertRaises(ValueError):
            ws.rename("../bad")


class TestArchive(WorkspaceTestBase):
    def test_archive_keeps_data_sets_status(self):
        ws = self.ws(now=T0)
        src = self.write_file("d.csv", b"x")
        ws.register_raw(src, source="s", now=T0)
        ws.archive(now=T1)
        m = ws.read_manifest()
        self.assertEqual(m["status"], rw.STATUS_ARCHIVED)
        self.assertEqual(m["updated_at"], T1)
        self.assertTrue(os.path.isfile(os.path.join(ws.raw_dir, "d.csv")))  # data kept

    def test_reject_behavior_constant_is_archive(self):
        self.assertEqual(rw.REJECT_BEHAVIOR, "archive")


class TestMerge(WorkspaceTestBase):
    """merge() folds a researcher workspace's provenance into the orchestrator's."""

    def _researcher(self, slug, raw_name="raw.csv", raw_bytes=b"a,b\n1,2\n",
                    der_name="der.csv", der_bytes=b"k,v\nA,3\n", now=T0):
        ws = self.ws(slug=slug, title=slug, now=now)
        ws.register_raw(self.write_file(f"{slug}-{raw_name}", raw_bytes),
                        source=f"http://example.com/{raw_name}", dest_filename=raw_name, now=now)
        ws.register_derived(self.write_file(f"{slug}-{der_name}", der_bytes),
                            produced_by="d.py", dest_filename=der_name, now=now)
        return ws

    def test_merges_both_sets_and_copies_files(self):
        target = self.ws(slug="story", now=T0)
        target.register_raw(self.write_file("t-raw.csv", b"x"),
                            source="s", dest_filename="t-raw.csv", now=T0)
        other = self._researcher("beat-1")

        ret = target.merge(other, now=T1)
        self.assertIs(ret, target)  # chainable

        m = target.read_manifest()
        self.assertEqual({e["filename"] for e in m["raw"]}, {"t-raw.csv", "raw.csv"})
        self.assertEqual({e["filename"] for e in m["derived"]}, {"der.csv"})
        # Bytes physically landed in the target's dirs.
        self.assertTrue(os.path.isfile(os.path.join(target.raw_dir, "raw.csv")))
        self.assertTrue(os.path.isfile(os.path.join(target.derived_dir, "der.csv")))

    def test_merges_scripts(self):
        target = self.ws(slug="story", now=T0)
        other = self.ws(slug="beat", title="beat", now=T0)
        other.register_script(self.write_file("fetch.py", b"# fetch"),
                              purpose="fetch beat data", now=T0)
        target.merge(other, now=T1)
        m = target.read_manifest()
        self.assertEqual(m["scripts"][0]["filename"], "fetch.py")
        self.assertTrue(os.path.isfile(os.path.join(target.scripts_dir, "fetch.py")))

    def test_identical_filename_and_content_dedups_silently(self):
        target = self._researcher("story", now=T0)
        # A second researcher fetched the very same bytes under the same name.
        other = self._researcher("beat", now=T0)
        target.merge(other, now=T1)
        m = target.read_manifest()
        self.assertEqual(len(m["raw"]), 1)      # single entry, no duplicate
        self.assertEqual(len(m["derived"]), 1)

    def test_same_filename_different_content_raises_naming_file(self):
        target = self._researcher("story", raw_bytes=b"version-one", now=T0)
        other = self._researcher("beat", raw_bytes=b"version-two-differs", now=T0)
        with self.assertRaises(ValueError) as cm:
            target.merge(other, now=T1)
        self.assertIn("raw.csv", str(cm.exception))
        self.assertIn("story", str(cm.exception))
        self.assertIn("beat", str(cm.exception))

    def test_collision_aborts_before_mutating(self):
        # raw.csv conflicts; der.csv would otherwise merge. A conflict must leave the
        # target manifest untouched (validate-all-before-apply).
        target = self._researcher("story", raw_bytes=b"one",
                                  der_name="only-mine.csv", now=T0)
        other = self._researcher("beat", raw_bytes=b"two-differs",
                                 der_name="theirs.csv", now=T0)
        before = target.read_manifest()
        with self.assertRaises(ValueError):
            target.merge(other, now=T1)
        self.assertEqual(target.read_manifest(), before)  # no partial merge

    def test_copy_files_false_merges_manifest_only(self):
        target = self.ws(slug="story", now=T0)
        other = self._researcher("beat", now=T0)
        target.merge(other, copy_files=False, now=T1)
        m = target.read_manifest()
        self.assertEqual({e["filename"] for e in m["raw"]}, {"raw.csv"})
        # Manifest merged, but no bytes copied.
        self.assertFalse(os.path.isfile(os.path.join(target.raw_dir, "raw.csv")))
        self.assertFalse(os.path.isfile(os.path.join(target.derived_dir, "der.csv")))

    def test_bumps_updated_at_and_leaves_bundle_status_alone(self):
        target = self.ws(slug="story", now=T0)
        other = self._researcher("beat", now=T0)
        target.merge(other, now=T1)
        m = target.read_manifest()
        self.assertEqual(m["updated_at"], T1)
        self.assertEqual(m["slug"], "story")            # slug not merged
        self.assertEqual(m["status"], rw.STATUS_WORKING)  # status not merged
        self.assertIsNone(m["bundle"])                   # bundle not merged


class TestFinalizeOnSubmit(WorkspaceTestBase):
    def test_creates_workspace_when_absent_and_finalizes(self):
        bundle = {"slug": "auto-made", "title": "Auto", "datasets": []}
        root = rw.finalize_on_submit(bundle, reports_root=self.reports_root, now=T0)
        self.assertTrue(os.path.isdir(root))
        ws = rw.ReportWorkspace.resolve("auto-made", reports_root=self.reports_root)
        self.assertEqual(ws.read_manifest()["status"], rw.STATUS_SUBMITTED)

    def test_carries_agent_type_from_bundle(self):
        bundle = {"slug": "c-rep", "title": "C", "agent_type": "data-engineer", "datasets": []}
        rw.finalize_on_submit(bundle, reports_root=self.reports_root, now=T0)
        ws = rw.ReportWorkspace.resolve("c-rep", reports_root=self.reports_root)
        self.assertEqual(ws.read_manifest()["agent_type"], "data-engineer")

    def test_slugless_bundle_raises(self):
        with self.assertRaises(ValueError):
            rw.finalize_on_submit({"title": "no slug"}, reports_root=self.reports_root)

    def test_preserves_prior_working_history_on_submit(self):
        # Agent worked in the workspace first; submit must not wipe raw history.
        ws = self.ws(slug="lived-in", now=T0)
        src = self.write_file("d.csv", b"x")
        ws.register_raw(src, source="s", now=T0)
        bundle = {"slug": "lived-in", "title": "Demo Report", "datasets": []}
        rw.finalize_on_submit(bundle, reports_root=self.reports_root, now=T1)
        m = rw.ReportWorkspace.resolve("lived-in", reports_root=self.reports_root).read_manifest()
        self.assertEqual(len(m["raw"]), 1)
        self.assertEqual(m["status"], rw.STATUS_SUBMITTED)


if __name__ == "__main__":
    unittest.main()
