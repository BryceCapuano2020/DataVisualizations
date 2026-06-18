#!/usr/bin/env python3
"""Submit-path tests: the market-research payload_validator is WIRED + AUTHORITATIVE.

submit.structural_validate (and therefore validate()) must run the resolved genre's
payload_validator. For a market-research bundle that means
validate_market_research_payload runs locally, key-free, in BOTH --dry-run and real
submit — and a payload-broken bundle FAILS structural validation.

Guards covered:
  1. PASS — the committed market-research fixture validates cleanly (no payload errors).
  2. FAIL — a deep-copied fixture with a broken payload (missing as_of / dangling
     visual_id / no payload at all) yields structural errors NAMING the payload problem.
     These would not appear unless payload_validator were actually called.
  3. JOURNALIST UNTOUCHED — the journalist example (no agent_type) still validates with
     no payload-validator interference (journalist's payload_validator is None).
  4. END-TO-END (subprocess) — `python3 -m agents.journalist.submit <fixture> --dry-run`
     exits 0 on the good fixture and non-zero on a payload-broken copy, key-free (no
     AUTH_TOKEN). Confirms both genres get registered in the real submit process and the
     payload validator runs there. (Plain --dry-run, not --strict: --strict promotes the
     fixture's unrelated integrity/editorial WARNINGS to fatal, which is orthogonal to the
     payload-shape check this commit wires.)

Stdlib-only unittest, no network (mirrors the scheduled-agent env; repo root on sys.path).
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PKG_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_PKG_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from agents.journalist import submit  # noqa: E402
import agents.journalist.genre  # noqa: E402,F401  (registers the default genre)
import agents.market_research.genre  # noqa: E402,F401  (registers the market-research genre)

_EXAMPLES = os.path.join(_REPO_ROOT, "schema", "examples")
_MR_FIXTURE = os.path.join(_EXAMPLES, "market-research-explainer.json")
_JOURNALIST_FIXTURE = os.path.join(_EXAMPLES, "example-story.json")


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _payload_errors(errors):
    """Subset of structural errors that mention the payload (the validator's signature)."""
    return [e for e in errors if "payload" in e]


class MarketResearchSubmitPayloadTest(unittest.TestCase):
    def setUp(self):
        self.mr = _load(_MR_FIXTURE)

    def test_fixture_passes_structural_validate(self):
        # The committed fixture is well-formed: the payload validator finds nothing.
        errors = submit.structural_validate(self.mr)
        self.assertEqual(errors, [], f"expected clean fixture, got: {errors}")

    def test_fixture_passes_validate(self):
        # validate() (the function main() drives) also passes the fixture.
        ok, errors = submit.validate(self.mr, schema={})
        self.assertTrue(ok, f"expected validate() to pass, errors: {errors}")
        self.assertEqual(_payload_errors(errors), [])

    def test_missing_as_of_fails(self):
        broken = copy.deepcopy(self.mr)
        del broken["payload"]["as_of"]
        errors = submit.structural_validate(broken)
        self.assertTrue(
            any("payload.as_of is required" in e for e in errors),
            f"expected a payload.as_of error, got: {errors}",
        )

    def test_dangling_visual_id_fails(self):
        broken = copy.deepcopy(self.mr)
        # Point a section at a visual id that does not exist in top-level visuals[].
        broken["payload"]["sections"][0]["visual_ids"] = ["does-not-exist-vid"]
        errors = submit.structural_validate(broken)
        self.assertTrue(
            any("does-not-exist-vid" in e and "unknown visual id" in e for e in errors),
            f"expected an unknown-visual-id payload error, got: {errors}",
        )

    def test_missing_payload_entirely_fails(self):
        broken = copy.deepcopy(self.mr)
        del broken["payload"]
        errors = submit.structural_validate(broken)
        self.assertTrue(
            any("must carry a top-level payload object" in e for e in errors),
            f"expected a missing-payload error, got: {errors}",
        )

    def test_journalist_bundle_untouched(self):
        # No agent_type => journalist => payload_validator None => no payload errors,
        # and the journalist example still validates structurally.
        journalist = _load(_JOURNALIST_FIXTURE)
        self.assertNotIn("agent_type", journalist)
        errors = submit.structural_validate(journalist)
        self.assertEqual(errors, [], f"journalist example should validate clean: {errors}")
        self.assertEqual(_payload_errors(errors), [])


class MarketResearchSubmitDryRunE2ETest(unittest.TestCase):
    """End-to-end: run submit.py as a module with --dry-run, key-free.

    Plain --dry-run (not --strict): the committed fixture carries unrelated integrity /
    editorial WARNINGS that --strict promotes to fatal, which is orthogonal to the payload
    structural check this commit wires. A missing payload field is a hard structural FAILURE
    that fails --dry-run regardless of --strict, so it still proves the validator is wired.
    """

    def _run_dry_run(self, bundle_path):
        env = dict(os.environ)
        env.pop("AUTH_TOKEN", None)  # prove key-free
        return subprocess.run(
            [sys.executable, "-m", "agents.journalist.submit",
             bundle_path, "--dry-run"],
            cwd=_REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_good_fixture_exits_zero(self):
        result = self._run_dry_run(_MR_FIXTURE)
        self.assertEqual(
            result.returncode, 0,
            f"expected exit 0; stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )

    def test_broken_payload_exits_nonzero(self):
        broken = _load(_MR_FIXTURE)
        del broken["payload"]["as_of"]
        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as tf:
            json.dump(broken, tf)
            tmp_path = tf.name
        try:
            result = self._run_dry_run(tmp_path)
            self.assertNotEqual(
                result.returncode, 0,
                f"expected non-zero exit for broken payload; stdout:\n{result.stdout}",
            )
            self.assertIn("payload.as_of", result.stdout + result.stderr)
        finally:
            os.unlink(tmp_path)


if __name__ == "__main__":
    unittest.main()
