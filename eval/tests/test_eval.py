"""Fast, deterministic self-test of the adversarial eval harness.

Asserts the eval's load-bearing claims against the REAL gate + real corpus:
  (a) every CATCHABLE injector that is exercised on a supporting bundle raises its expected finding;
  (b) the clean corpus (committed examples + certified eval fixtures) has zero fatal findings
      (the FP baseline holds → FP rate 0);
  (c) the two DOCUMENTED-BOUNDARY modes are NOT caught;
  (d) the two fixture-backed modes (decomposition / eta^2) are now exercised and catch at 100%.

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


class CorpusLoadingTest(unittest.TestCase):
    """Regression: load_corpus() must yield ONLY Story-bundle objects. The fixtures dir also holds
    recompute_parity.json (a LIST of TS<->Python parity cases) — globbing it into the corpus fed a
    list into the gate and crashed setUpClass with `'list' object has no attribute 'get'`."""

    def test_corpus_is_only_dict_bundles(self):
        corpus = load_corpus()
        self.assertTrue(corpus, "corpus is empty")
        for name, bundle in corpus.items():
            self.assertIsInstance(
                bundle, dict, f"{name} loaded into the corpus is not a Story-bundle object")

    def test_non_bundle_parity_artifact_excluded(self):
        self.assertNotIn("recompute_parity.json", load_corpus(),
                         "the recompute-parity artifact must not be loaded as a corpus bundle")


class EvalHarnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = load_corpus()
        cls.results = evaluate(cls.corpus)

    # The certified fixtures must be part of the clean corpus (so the decomposition / eta^2
    # mutators have a supporting bundle to perturb).
    _FIXTURE_BUNDLES = ("decomposition-fixture.json", "eta2-fixture.json")

    # (b) FP baseline: zero fatal on every clean bundle (examples + fixtures), FP rate 0.
    def test_clean_corpus_has_no_fatal_findings(self):
        for name in self._FIXTURE_BUNDLES:
            self.assertIn(name, self.corpus, f"fixture {name} not loaded into the corpus")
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

    # (d) The two fixture-backed modes are now exercised (cases > 0) and catch at 100%.
    def test_fixture_backed_modes_are_exercised(self):
        modes = self.results["modes"]
        for mode in ("mediation-language-decomposition", "categorical-causal-eta2"):
            self.assertIn(mode, modes, f"{mode} missing from results modes")
            r = modes[mode]
            self.assertGreater(
                r["cases"], 0,
                f"{mode} is not exercised (no supporting fixture) — corpus wiring regression?")
            self.assertEqual(
                r["caught"], r["cases"],
                f"{mode} caught {r['caught']}/{r['cases']} (expected all); detail={r['detail']}")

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
