#!/usr/bin/env python3
"""Tests for agents/journalist/taste.py + agents/journalist/record_feedback.py — the durable taste memory loop.

Run from the repo root with either:

    python3 -m unittest discover -s agents/journalist/tests
    python3 -m unittest agents.journalist.tests.test_taste

Covers:
  - record_feedback appends a well-formed, round-trippable entry;
  - it rejects bad input (unknown decision, empty reason);
  - it does not duplicate an identical entry (idempotent-ish);
  - a missing --lesson stores the TODO placeholder (non-interactive / --yes);
  - taste memory parses back into structured Lesson records;
  - the SEED entries load and carry the expected lessons;
  - the real on-disk agents/journalist/TASTE.md parses cleanly and includes the seeds;
  - the taste.py CLI lists lessons and exits 0; --json is valid JSON.

Stdlib only (mirrors the scheduled-agent env — no pip), no network.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOURNALIST_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_JOURNALIST_DIR))
for p in (_JOURNALIST_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import taste  # noqa: E402
import record_feedback  # noqa: E402


_MINIMAL_HEADER = """# Taste memory (test fixture)

Some human prose that the parser must ignore.

### LESSON seed-x

```taste
date: 2026-01-01
slug: -
topic: a seed topic
decision: note
reason: a seed reason
lesson: a seed lesson
```
"""


class TempTasteMixin(unittest.TestCase):
    """Each test runs against an isolated temp TASTE.md so the real file is never mutated."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="taste-test-")
        self.path = os.path.join(self.tmpdir, "TASTE.md")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(_MINIMAL_HEADER)
        # Point both modules at the temp file.
        self._orig_path = taste.TASTE_PATH
        taste.TASTE_PATH = self.path

    def tearDown(self):
        taste.TASTE_PATH = self._orig_path
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class ParseTests(TempTasteMixin):

    def test_seed_fixture_parses(self):
        lessons = taste.load_lessons()
        self.assertEqual(len(lessons), 1)
        l = lessons[0]
        self.assertEqual(l.lesson_id, "seed-x")
        self.assertEqual(l.decision, "note")
        self.assertEqual(l.reason, "a seed reason")
        self.assertTrue(l.has_distilled_lesson)

    def test_prose_outside_blocks_ignored(self):
        # Adding free prose between records must not break parsing.
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("\n\nMore prose, a list:\n- item one\n- item two\n")
        lessons = taste.load_lessons()
        self.assertEqual(len(lessons), 1)

    def test_newline_escape_roundtrips(self):
        lesson = taste.Lesson(
            lesson_id="multi", date="2026-02-02", slug="s", topic="t",
            decision="reject", reason="line one\nline two", lesson="do\nthis",
        )
        taste.append_lesson(lesson)
        loaded = {l.lesson_id: l for l in taste.load_lessons()}["multi"]
        self.assertEqual(loaded.reason_text, "line one\nline two")
        self.assertEqual(loaded.lesson_text, "do\nthis")
        # The on-disk form keeps it on a single physical line.
        with open(self.path, encoding="utf-8") as f:
            self.assertIn("reason: line one\\nline two", f.read())

    def test_missing_field_raises(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("### LESSON bad\n\n```taste\ndate: 2026-01-01\nslug: -\n```\n")
        with self.assertRaises(taste.TasteError):
            taste.load_lessons()

    def test_invalid_decision_raises(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(
                "### LESSON bad\n\n```taste\ndate: 2026-01-01\nslug: -\ntopic: t\n"
                "decision: maybe\nreason: r\nlesson: l\n```\n"
            )
        with self.assertRaises(taste.TasteError):
            taste.load_lessons()

    def test_unterminated_block_raises(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("### LESSON bad\n\n```taste\ndate: 2026-01-01\n")
        with self.assertRaises(taste.TasteError):
            taste.load_lessons()

    def test_missing_file_raises(self):
        with self.assertRaises(taste.TasteError):
            taste.load_lessons(path=os.path.join(self.tmpdir, "does-not-exist.md"))


class RecordFeedbackTests(TempTasteMixin):

    def test_appends_wellformed_entry(self):
        rc = record_feedback.run(
            ["--slug", "my-story", "--decision", "reject",
             "--reason", "too circular", "--lesson", "avoid tautologies"],
            interactive=False,
        )
        self.assertEqual(rc, 0)
        lessons = taste.load_lessons()
        self.assertEqual(len(lessons), 2)  # seed + new
        new = lessons[-1]
        self.assertEqual(new.slug, "my-story")
        self.assertEqual(new.decision, "reject")
        self.assertEqual(new.reason_text, "too circular")
        self.assertEqual(new.lesson_text, "avoid tautologies")
        self.assertTrue(new.has_distilled_lesson)
        self.assertIn("reject", new.lesson_id)

    def test_empty_reason_rejected(self):
        rc = record_feedback.run(
            ["--slug", "x", "--decision", "note", "--reason", "   "],
            interactive=False,
        )
        self.assertEqual(rc, 2)
        self.assertEqual(len(taste.load_lessons()), 1)  # nothing appended

    def test_unknown_decision_rejected(self):
        # argparse raises SystemExit(2) on an invalid choice.
        with self.assertRaises(SystemExit) as cm:
            record_feedback.run(
                ["--slug", "x", "--decision", "bogus", "--reason", "r"],
                interactive=False,
            )
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(len(taste.load_lessons()), 1)

    def test_duplicate_is_noop(self):
        args = ["--slug", "dup", "--decision", "note",
                "--reason", "same reason", "--lesson", "same lesson"]
        self.assertEqual(record_feedback.run(args, interactive=False), 0)
        self.assertEqual(len(taste.load_lessons()), 2)
        # Re-running the identical command appends nothing.
        self.assertEqual(record_feedback.run(args, interactive=False), 0)
        self.assertEqual(len(taste.load_lessons()), 2)

    def test_missing_lesson_stores_todo_noninteractive(self):
        rc = record_feedback.run(
            ["--slug", "x", "--decision", "note", "--reason", "raw signal only"],
            interactive=False,
        )
        self.assertEqual(rc, 0)
        new = taste.load_lessons()[-1]
        self.assertFalse(new.has_distilled_lesson)
        self.assertTrue(new.lesson.startswith("TODO"))

    def test_general_slug_defaults_topic(self):
        record_feedback.run(
            ["--decision", "note", "--reason", "standing preference"],
            interactive=False,
        )
        new = taste.load_lessons()[-1]
        self.assertEqual(new.slug, "-")
        self.assertEqual(new.topic, "(general)")

    def test_ids_are_unique_across_same_day(self):
        for i in range(3):
            record_feedback.run(
                ["--decision", "note", "--reason", f"reason {i}",
                 "--lesson", f"lesson {i}", "--date", "2026-03-03"],
                interactive=False,
            )
        ids = [l.lesson_id for l in taste.load_lessons() if l.date == "2026-03-03"]
        self.assertEqual(len(ids), len(set(ids)))


class RealSeedFileTests(unittest.TestCase):
    """The actual committed agents/journalist/TASTE.md must parse and carry the seeded owner lessons."""

    def test_real_taste_md_parses_with_seeds(self):
        lessons = taste.load_lessons(path=os.path.join(_JOURNALIST_DIR, "TASTE.md"))
        self.assertGreaterEqual(len(lessons), 5)
        ids = {l.lesson_id for l in lessons}
        for seed in (
            "seed-001-news-cycle-relevance",
            "seed-002-anti-confirmation",
            "seed-003-synthesize-dont-display",
            "seed-004-no-overclaim-on-weak-r",
            "seed-005-no-circular-findings",
        ):
            self.assertIn(seed, ids)
        # Every seed must carry a distilled (non-TODO) lesson and a known decision.
        seeds = [l for l in lessons if l.lesson_id.startswith("seed-")]
        for l in seeds:
            self.assertTrue(l.has_distilled_lesson, f"{l.lesson_id} missing distilled lesson")
            self.assertIn(l.decision, taste.VALID_DECISIONS)


class CliTests(unittest.TestCase):
    """Black-box CLI: list + --json over the real file."""

    def _run(self, args):
        return subprocess.run(
            [sys.executable, os.path.join(_JOURNALIST_DIR, "taste.py")] + args,
            capture_output=True, text=True, cwd=_REPO_ROOT,
        )

    def test_list_exits_zero(self):
        r = self._run([])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("TASTE MEMORY", r.stdout)
        self.assertIn("seed-001-news-cycle-relevance", r.stdout)

    def test_json_is_valid(self):
        r = self._run(["--json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertIsInstance(payload, list)
        self.assertTrue(any(d["lesson_id"] == "seed-001-news-cycle-relevance" for d in payload))


if __name__ == "__main__":
    unittest.main()
