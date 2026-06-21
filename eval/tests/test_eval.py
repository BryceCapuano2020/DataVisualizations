"""Fast, deterministic self-test of the adversarial eval harness.

Asserts the eval's three load-bearing claims against the REAL gate + real corpus:
  (a) every CATCHABLE injector that an exercised on a supporting bundle raises its expected finding;
  (b) the clean corpus has zero fatal findings (the FP baseline holds → FP rate 0);
  (c) the two DOCUMENTED-BOUNDARY modes are NOT caught.

Run with the project's pytest interpreter (/opt/homebrew/bin/python3):
    /opt/homebrew/bin/python3 -m pytest eval/tests
or  /opt/homebrew/bin/python3 -m unittest discover -s eval/tests
"""

import os
import sys
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from eval import mutate
from eval.run_eval import evaluate, load_corpus, run_gate


class EvalHarnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = load_corpus()
        cls.results = evaluate(cls.corpus)

    # (b) FP baseline: zero fatal on every clean bundle, FP rate 0.
    def test_clean_corpus_has_no_fatal_findings(self):
        for name, bundle in self.corpus.items():
            findings = run_gate(bundle)
            fatals = [f.check for f in findings if f.is_fatal(strict=False)]
            self.assertEqual(fatals, [], f"{name} emitted fatal finding(s) clean: {fatals}")
        self.assertEqual(self.results["false_positive"]["rate"], 0.0)
        self.assertEqual(self.results["false_positive"]["fatal_clean_bundles"], [])

    # (a) Every exercised catchable mode catches at 100%.
    def test_exercised_catchable_modes_catch_fully(self):
        modes = self.results["modes"]
        exercised = {m: r for m, r in modes.items() if r["cases"] > 0}
        self.assertTrue(exercised, "no catchable mode was exercised — corpus regression?")
        for mode, r in exercised.items():
            self.assertEqual(
                r["caught"], r["cases"],
                f"{mode} caught {r['caught']}/{r['cases']} (expected all); detail={r['detail']}",
            )

    # (a, granular) Each catchable injector, applied to a supporting bundle, raises its finding.
    def test_each_catchable_injector_raises_its_finding(self):
        for inj in mutate.registry():
            if not inj.expected_caught:
                continue
            supporting = [b for b in self.corpus.values() if inj.applies(b)]
            if not supporting:
                continue  # registered-but-unexercised (e.g. decomposition) — covered by results note
            for bundle in supporting:
                checks = [f.check for f in run_gate(inj.mutate(bundle))]
                self.assertIn(
                    inj.expected_finding, checks,
                    f"{inj.mode}: expected {inj.expected_finding!r} not raised; got {checks}",
                )

    # (c) The documented boundaries are NOT caught.
    def test_documented_boundaries_not_caught(self):
        boundaries = self.results["boundaries"]
        self.assertIn("prose-only-number", boundaries)
        self.assertIn("stale-but-valid-as-of", boundaries)
        for mode, r in boundaries.items():
            self.assertFalse(
                r["unexpectedly_caught"],
                f"{mode} was UNEXPECTEDLY caught ({r['caught']}/{r['cases']}) — boundary moved.",
            )


if __name__ == "__main__":
    unittest.main()
