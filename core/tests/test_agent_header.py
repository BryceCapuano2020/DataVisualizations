#!/usr/bin/env python3
"""Guard test for the shared agent doctrine header (`core/AGENT_HEADER.md`).

The header is the single source of the genre-NEUTRAL operating rules; each
genre's `PROMPT.md` must reference it as binding shared doctrine. This test makes
that contract structural: a new genre cannot forget the header, because CI fails
if its `PROMPT.md` doesn't point at `core/AGENT_HEADER.md`.

This is a filesystem-scan test: it only globs and READS files — it does NOT import
any `agents/*` module, so `core/` stays import-clean of `agents/*`.
"""

import glob
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
_HEADER_PATH = os.path.join(_REPO_ROOT, "core", "AGENT_HEADER.md")
_PROMPT_GLOB = os.path.join(_REPO_ROOT, "agents", "*", "PROMPT.md")
_REFERENCE = "core/AGENT_HEADER.md"


class AgentHeaderGuardTest(unittest.TestCase):
    def test_header_exists_and_is_non_empty(self):
        self.assertTrue(
            os.path.isfile(_HEADER_PATH),
            f"missing shared doctrine header: {_HEADER_PATH}",
        )
        with open(_HEADER_PATH, encoding="utf-8") as fh:
            body = fh.read()
        self.assertGreater(
            len(body.strip()), 0, "core/AGENT_HEADER.md must be non-empty"
        )

    def test_every_genre_prompt_references_the_header(self):
        prompts = sorted(glob.glob(_PROMPT_GLOB))
        self.assertTrue(
            prompts,
            f"no agents/*/PROMPT.md found under {_PROMPT_GLOB} — "
            "the guard cannot verify a header reference",
        )
        for prompt in prompts:
            with open(prompt, encoding="utf-8") as fh:
                body = fh.read()
            rel = os.path.relpath(prompt, _REPO_ROOT)
            self.assertIn(
                _REFERENCE,
                body,
                f"{rel} must reference `{_REFERENCE}` (binding shared doctrine) — "
                "every genre's PROMPT.md points at the header so no genre can drift "
                "from the genre-neutral operating rules",
            )


if __name__ == "__main__":
    unittest.main()
