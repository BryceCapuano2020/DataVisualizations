#!/usr/bin/env python3
"""record_feedback.py — append an owner/reviewer decision to taste memory.

This is the durable feedback loop that lets the pipeline agent converge on THIS owner's
taste over runs WITHOUT re-guidance. When the reviewer publishes or rejects a draft (or
just wants to record a standing preference), they run this CLI; it appends a structured,
machine-parsable record to `agents/journalist/TASTE.md` (read by `agents/journalist/taste.py`). The agent reads
those lessons at the start of every run (Stage 1) and honors them; Stage 6.5 re-checks the
pick against them.

Usage:
    python3 agents/journalist/record_feedback.py --slug <slug> --decision {publish|reject|note} \\
        --reason "<owner's reason>" [--lesson "<distilled durable preference>"] \\
        [--topic "<short label>"] [--date YYYY-MM-DD]

  --slug      The story slug the call came from. Use '-' (or omit) for general guidance.
  --decision  One of publish | reject | note.
  --reason    REQUIRED, non-empty. The owner's stated reason (verbatim where possible).
  --lesson    The distilled, reusable preference the agent must carry forward. If omitted,
              you are prompted to type one (or press Enter to store a 'TODO: distill lesson'
              placeholder the agent treats as a raw signal, not a binding rule).
  --topic     Short human topic label (defaults to the slug, or '(general)').
  --date      Override the date (defaults to today, UTC). RFC3339 or YYYY-MM-DD.
  --yes       Don't prompt for a missing --lesson; store the TODO placeholder directly.

Idempotent-ish: an append whose (slug, decision, reason, lesson) exactly matches an existing
record is refused (exit 0, no duplicate written) so re-running the same command is safe.

Exit codes:
    0  Appended a new lesson, or refused an exact duplicate (no-op).
    2  Bad input (unknown decision, empty reason, malformed taste memory).
    1  Unexpected I/O error.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import argparse
import datetime
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import taste  # noqa: E402


def _today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def _build_parser():
    p = argparse.ArgumentParser(
        prog="record_feedback.py",
        description="Append an owner/reviewer decision to taste memory (agents/journalist/TASTE.md).",
    )
    p.add_argument("--slug", default="-", help="story slug, or '-' for general guidance")
    p.add_argument("--decision", required=True, choices=list(taste.VALID_DECISIONS))
    p.add_argument("--reason", required=True, help="the owner's stated reason (non-empty)")
    p.add_argument("--lesson", default=None, help="distilled durable preference")
    p.add_argument("--topic", default=None, help="short human topic label")
    p.add_argument("--date", default=None, help="override date (default: today UTC)")
    p.add_argument("--yes", action="store_true",
                   help="store a TODO placeholder for a missing --lesson without prompting")
    return p


def _resolve_lesson(args, interactive):
    """Return the distilled lesson text: the flag, or a prompted value, or the TODO
    placeholder. Never returns empty string."""
    if args.lesson is not None:
        lesson = args.lesson.strip()
        if lesson:
            return lesson
        # Explicit empty --lesson "" falls through to the placeholder logic below.
    if args.yes or not interactive:
        return taste.LESSON_TODO
    try:
        print("No --lesson given. Distill the durable, reusable preference this teaches the")
        print("agent (or press Enter to store a 'TODO: distill lesson' placeholder):")
        typed = input("  lesson> ").strip()
    except (EOFError, KeyboardInterrupt):
        typed = ""
    return typed if typed else taste.LESSON_TODO


def run(argv, interactive=None):
    """Core logic; returns an exit code. `interactive` defaults to stdin being a TTY."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    reason = (args.reason or "").strip()
    if not reason:
        print("ERROR: --reason must be non-empty.", file=sys.stderr)
        return 2

    # argparse already enforces the decision choices, but guard for direct run() callers.
    if args.decision not in taste.VALID_DECISIONS:
        print(
            f"ERROR: unknown decision {args.decision!r} "
            f"(must be one of {', '.join(taste.VALID_DECISIONS)}).",
            file=sys.stderr,
        )
        return 2

    slug = (args.slug or "-").strip() or "-"
    date = (args.date or _today()).strip()
    topic = (args.topic or "").strip()
    if not topic:
        topic = slug if slug != "-" else "(general)"

    if interactive is None:
        interactive = sys.stdin.isatty()
    lesson_text = _resolve_lesson(args, interactive)

    try:
        lessons = taste.load_lessons()
    except taste.TasteError as e:
        print(f"ERROR: taste memory is unreadable: {e}", file=sys.stderr)
        return 2

    candidate = taste.Lesson(
        lesson_id="(pending)", date=date, slug=slug, topic=topic,
        decision=args.decision, reason=reason, lesson=lesson_text,
    )

    # Idempotent-ish: refuse an exact-content duplicate.
    fp = candidate.fingerprint()
    for existing in lessons:
        if existing.fingerprint() == fp:
            print(
                f"No-op: an identical lesson already exists ({existing.lesson_id}); "
                f"nothing appended."
            )
            return 0

    candidate.lesson_id = taste.next_lesson_id(lessons, args.decision, date)
    try:
        taste.append_lesson(candidate)
    except OSError as e:
        print(f"ERROR: could not write taste memory: {e}", file=sys.stderr)
        return 1

    print(f"Recorded lesson {candidate.lesson_id} -> {taste.TASTE_PATH}")
    print(f"  decision: {candidate.decision}   slug: {candidate.slug}")
    print(f"  reason  : {candidate.reason_text}")
    print(f"  lesson  : {candidate.lesson_text}")
    if not candidate.has_distilled_lesson:
        print("  NOTE: stored a TODO placeholder — distill a durable lesson when you can.")
    return 0


def main():
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
