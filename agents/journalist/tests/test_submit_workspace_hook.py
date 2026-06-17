#!/usr/bin/env python3
"""Tests for submit.py's post-submit workspace hook (finalize_workspace).

After a successful POST the submitter copies the certified bundle into its
reports/<slug>/ workspace and finalizes the manifest. The contract verified here:
  * a normal bundle is finalized into the given reports_root (status=submitted,
    agent_type carried through);
  * the hook is BEST-EFFORT — a bad/slug-less bundle is swallowed (a warning is
    printed) and never raises, so it can never flip a successful submit to failure.

Stdlib-only unittest, no network (mirrors the scheduled-agent env).
"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import submit  # noqa: E402
from core import report_workspace  # noqa: E402


class TestFinalizeWorkspaceHook(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.reports_root = os.path.join(self._tmp.name, "reports")
        self.addCleanup(self._tmp.cleanup)

    def test_finalizes_submitted_bundle(self):
        bundle = {"slug": "hook-demo", "title": "Hook Demo", "datasets": []}
        submit.finalize_workspace(bundle, reports_root=self.reports_root)
        ws = report_workspace.ReportWorkspace.resolve("hook-demo", reports_root=self.reports_root)
        m = ws.read_manifest()
        self.assertEqual(m["status"], report_workspace.STATUS_SUBMITTED)
        self.assertIsNotNone(m["bundle"])
        self.assertTrue(os.path.isfile(ws.bundle_path))

    def test_carries_agent_type(self):
        bundle = {"slug": "hook-c", "title": "C", "agent_type": "data-engineer", "datasets": []}
        submit.finalize_workspace(bundle, reports_root=self.reports_root)
        ws = report_workspace.ReportWorkspace.resolve("hook-c", reports_root=self.reports_root)
        self.assertEqual(ws.read_manifest()["agent_type"], "data-engineer")

    def test_slugless_bundle_is_swallowed_not_raised(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            submit.finalize_workspace({"title": "no slug"}, reports_root=self.reports_root)  # must not raise
        self.assertIn("could not finalize report workspace", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
