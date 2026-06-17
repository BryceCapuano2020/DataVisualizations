#!/usr/bin/env python3
"""taste.py — the canonical reader/writer for the agent's taste memory (`agents/journalist/TASTE.md`).

Taste memory is the pipeline agent's durable, repo-resident, append-only record of THIS
owner's concrete editorial calls. It is the compounding layer ON TOP of the static rubric
(`agents/journalist/scoring.md`) and the deterministic critic (`agents/journalist/critique.py`): the rubric is the
*general* value function; taste memory is the *accumulating record of this owner's specific
corrections* so the agent converges on the owner's taste over runs without re-guidance.

This module is shared infrastructure:
  - `load_lessons()`  parses `agents/journalist/TASTE.md` into a list of structured `Lesson` records.
  - `append_lesson()` appends a new well-formed record (used by `record_feedback.py`).
  - `format_lesson_block()` renders a `Lesson` to the on-disk record format.

The file is BOTH human-readable Markdown AND trivially machine-parsable: every lesson is a
`### LESSON <id>` heading followed by a fenced ```taste block of `KEY: value` lines. We parse
only the fenced blocks, so prose around them is free to be as rich as a human wants.

CLI:
    python3 agents/journalist/taste.py            # list current lessons (human-readable)
    python3 agents/journalist/taste.py --json     # machine-readable list of lessons

Exit codes:
    0  parsed and listed (even if zero lessons — a valid empty state).
    1  TASTE.md missing/unreadable, or a malformed record (parse error).

Stdlib only (runs in the scheduled agent env, no pip).
"""

import json
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TASTE_PATH = os.path.join(_REPO_ROOT, "agents", "journalist", "TASTE.md")

# Decisions the owner can record. Kept here as the single source of truth so the CLI and
# the parser agree.
VALID_DECISIONS = ("publish", "reject", "note")

# The fields a record carries, in canonical write order.
FIELDS = ("date", "slug", "topic", "decision", "reason", "lesson")

# Placeholder a record uses when no human-distilled lesson exists yet.
LESSON_TODO = "TODO: distill lesson"

_FENCE = "```"
_FENCE_LANG = "taste"


class TasteError(Exception):
    """Raised on a malformed taste-memory file or record."""


class Lesson:
    """One structured taste-memory record. Attributes mirror FIELDS plus `lesson_id` (the
    `### LESSON <id>` slug). `reason`/`lesson` may contain `\\n` escapes for newlines; the
    `.reason_text`/`.lesson_text` properties unescape them for display."""

    __slots__ = ("lesson_id", "date", "slug", "topic", "decision", "reason", "lesson")

    def __init__(self, lesson_id, date, slug, topic, decision, reason, lesson):
        self.lesson_id = lesson_id
        self.date = date
        self.slug = slug
        self.topic = topic
        self.decision = decision
        self.reason = reason
        self.lesson = lesson

    @property
    def reason_text(self):
        return _unescape(self.reason)

    @property
    def lesson_text(self):
        return _unescape(self.lesson)

    @property
    def has_distilled_lesson(self):
        return bool(self.lesson) and not self.lesson.strip().startswith("TODO")

    def to_dict(self):
        return {
            "lesson_id": self.lesson_id,
            "date": self.date,
            "slug": self.slug,
            "topic": self.topic,
            "decision": self.decision,
            "reason": self.reason_text,
            "lesson": self.lesson_text,
            "has_distilled_lesson": self.has_distilled_lesson,
        }

    def fingerprint(self):
        """A normalized identity tuple used to detect duplicate appends. Two records with the
        same slug + decision + reason + lesson are 'the same lesson' regardless of date/id."""
        return (
            (self.slug or "").strip().lower(),
            (self.decision or "").strip().lower(),
            (self.reason or "").strip(),
            (self.lesson or "").strip(),
        )


# ---------------------------------------------------------------------------
# Escaping (records are single physical lines; \n escapes an embedded newline).
# ---------------------------------------------------------------------------

def _escape(value):
    """Collapse a multi-line value to a single physical line by escaping newlines."""
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("\r\n", "\n").replace("\n", "\\n")


def _unescape(value):
    if value is None:
        return ""
    out = []
    i = 0
    s = str(value)
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "\\":
                out.append("\\")
                i += 2
                continue
        out.append(c)
        i += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Parsing.
# ---------------------------------------------------------------------------

def _parse_block(lesson_id, block_lines):
    """Parse one fenced taste block (list of `KEY: value` lines) into a Lesson."""
    fields = {}
    for raw in block_lines:
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        if ":" not in line:
            raise TasteError(
                f"lesson {lesson_id!r}: malformed line (no 'KEY: value'): {line!r}"
            )
        key, _, val = line.partition(":")
        key = key.strip().lower()
        val = val.strip()
        if key not in FIELDS:
            raise TasteError(f"lesson {lesson_id!r}: unknown field {key!r}")
        fields[key] = val
    missing = [f for f in FIELDS if f not in fields]
    if missing:
        raise TasteError(
            f"lesson {lesson_id!r}: missing required field(s): {', '.join(missing)}"
        )
    if fields["decision"] not in VALID_DECISIONS:
        raise TasteError(
            f"lesson {lesson_id!r}: invalid decision {fields['decision']!r} "
            f"(must be one of {', '.join(VALID_DECISIONS)})"
        )
    return Lesson(
        lesson_id=lesson_id,
        date=fields["date"],
        slug=fields["slug"],
        topic=fields["topic"],
        decision=fields["decision"],
        reason=fields["reason"],
        lesson=fields["lesson"],
    )


def parse_lessons(text):
    """Parse the full TASTE.md text into a list of Lesson records, in file order."""
    lessons = []
    lines = text.splitlines()
    i = 0
    n = len(lines)
    current_id = None
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("### LESSON "):
            current_id = stripped[len("### LESSON "):].strip()
            i += 1
            continue
        # A fenced taste block opens with ```taste.
        if stripped == _FENCE + _FENCE_LANG:
            if current_id is None:
                raise TasteError(
                    "found a ```taste block with no preceding '### LESSON <id>' heading"
                )
            block = []
            i += 1
            closed = False
            while i < n:
                if lines[i].strip() == _FENCE:
                    closed = True
                    i += 1
                    break
                block.append(lines[i])
                i += 1
            if not closed:
                raise TasteError(f"lesson {current_id!r}: unterminated ```taste block")
            lessons.append(_parse_block(current_id, block))
            current_id = None
            continue
        i += 1
    return lessons


def load_lessons(path=None):
    """Load and parse taste memory from disk. Returns list[Lesson] (possibly empty).
    Raises TasteError if the file is missing/unreadable or any record is malformed."""
    path = path or TASTE_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        raise TasteError(f"taste memory not found: {path}")
    except OSError as e:
        raise TasteError(f"could not read taste memory {path}: {e}")
    return parse_lessons(text)


# ---------------------------------------------------------------------------
# Writing.
# ---------------------------------------------------------------------------

def format_lesson_block(lesson):
    """Render a Lesson to its on-disk record (heading + fenced block). Single-line values."""
    lines = [f"### LESSON {lesson.lesson_id}", "", _FENCE + _FENCE_LANG]
    lines.append(f"date: {_escape(lesson.date)}")
    lines.append(f"slug: {_escape(lesson.slug)}")
    lines.append(f"topic: {_escape(lesson.topic)}")
    lines.append(f"decision: {_escape(lesson.decision)}")
    lines.append(f"reason: {_escape(lesson.reason)}")
    lines.append(f"lesson: {_escape(lesson.lesson)}")
    lines.append(_FENCE)
    return "\n".join(lines)


def append_lesson(lesson, path=None):
    """Append a Lesson record to the end of TASTE.md. Returns the rendered block written.
    Caller is responsible for duplicate checking (see Lesson.fingerprint)."""
    path = path or TASTE_PATH
    block = format_lesson_block(lesson)
    # Ensure exactly one blank line separates the new record from prior content.
    with open(path, "r", encoding="utf-8") as f:
        existing = f.read()
    sep = "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    with open(path, "a", encoding="utf-8") as f:
        f.write(sep + block + "\n")
    return block


def next_lesson_id(lessons, decision, date):
    """Generate a stable, unique lesson id for a new record: '<date>-<decision>-NNN' where
    NNN disambiguates against existing ids that share the prefix."""
    base = f"{date}-{decision}"
    existing = {l.lesson_id for l in lessons}
    n = 1
    while True:
        candidate = f"{base}-{n:03d}"
        if candidate not in existing:
            return candidate
        n += 1


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------

def _print_lessons(lessons):
    print("TASTE MEMORY — this owner's accumulated editorial calls")
    print(f"  source: {TASTE_PATH}")
    if not lessons:
        print("  (no lessons recorded yet — empty is a valid state)")
        return
    print(f"  {len(lessons)} lesson(s):\n")
    for l in lessons:
        flag = "" if l.has_distilled_lesson else "  [needs distilled lesson]"
        print(f"  - {l.lesson_id}  [{l.decision}]  {l.date}  slug={l.slug or '-'}{flag}")
        print(f"      topic : {l.topic}")
        print(f"      reason: {l.reason_text}")
        print(f"      lesson: {l.lesson_text}")
        print()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if argv:
        print(__doc__)
        return 1
    try:
        lessons = load_lessons()
    except TasteError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps([l.to_dict() for l in lessons], indent=2))
    else:
        _print_lessons(lessons)
    return 0


if __name__ == "__main__":
    sys.exit(main())
