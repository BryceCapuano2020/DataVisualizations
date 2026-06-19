#!/usr/bin/env python3
"""Tests for agents/industry_forecaster/editorial_industry_forecaster.py — the genre's honesty lint.

The industry-forecaster genre EXISTS to make forward-looking claims, so the central guarantee is the
INVERSE of market-research: JUSTIFIED forward prose (forward language + a non-empty forward_claims
registry where each claim carries a source OR grounds + a dissent section) must produce NO fatal
findings. FATAL on: a registered forward claim with neither source nor grounds (if-claim-unjustified —
the teeth); forward prose with no forward_claims at all (if-forecast-unattributed); causal prose;
explicit action advice; missing as_of. WARN on: a forward construction inside a descriptive/externally-
attributed beat — state-of-play, drivers, or signals (if-forward-misplaced) — and a thesis with no
dissent section (if-no-dissent). Purely descriptive past-tense prose passes clean.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PKG_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_PKG_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import integrity  # noqa: E402
from core import genre as genre_core  # noqa: E402
import agents.journalist.genre  # noqa: E402,F401  (registers default genre)
import agents.industry_forecaster.genre  # noqa: E402,F401  (registers industry-forecaster genre)
from agents.industry_forecaster import editorial_industry_forecaster as eif  # noqa: E402

_VALID_AS_OF = "2026-06-12T21:00:00Z"


def _run(bundle):
    return eif.run_editorial_checks(bundle, integrity.Finding)


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return [f.check for f in findings]


def _claim(source="BloombergNEF 2026 outlook", basis="analyst-projection",
           claim="Capacity reaches 3 TWh by 2027."):
    return {"claim": claim, "basis": basis, "source": source}


def _base_bundle(sections, *, as_of=_VALID_AS_OF,
                 thesis="Capacity is projected to outpace demand through 2027.",
                 forward_claims=None, dek="A forward read of the industry.",
                 visuals=None, limits="A projection, not a guarantee."):
    """Minimal structurally-plausible industry-forecaster bundle for lint tests."""
    return {
        "dek": dek,
        "visuals": visuals if visuals is not None else [],
        "agent_type": "industry-forecaster",
        "payload": {
            "as_of": as_of,
            "thesis": thesis,
            "forward_claims": forward_claims if forward_claims is not None else [_claim()],
            "sections": sections,
            "limits": limits,
        },
    }


def _section(prose, kind="trajectory", heading="Ahead"):
    return {"kind": kind, "heading": heading, "prose": prose}


# ---------------------------------------------------------------------------
# PASS — an ATTRIBUTED forward bundle (forward prose + sourced forward_claims +
# a dissent section) must be clean of fatals.
# ---------------------------------------------------------------------------
class TestAttributedForwardPassesClean(unittest.TestCase):
    def test_attributed_forward_clean(self):
        bundle = _base_bundle(
            [_section("Capacity is projected to climb through 2027.", kind="trajectory"),
             _section("Many announced builds slip a year.", kind="dissent")],
            forward_claims=[_claim()],
        )
        findings = _run(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_grounds_justified_forward_clean(self):
        # A claim with NO source but a non-empty grounds list (the data-grounded path) must NOT
        # fire if-claim-unjustified. (The lint checks presence; grounds-id resolution is the
        # validator's job.)
        fc = {"claim": "Capacity reaches 3 TWh by 2027.", "basis": "trend-extrapolation",
              "grounds": ["d1"]}
        bundle = _base_bundle(
            [_section("Capacity is projected to climb through 2027.", kind="trajectory"),
             _section("Many announced builds slip a year.", kind="dissent")],
            forward_claims=[fc],
        )
        findings = _run(bundle)
        self.assertNotIn("if-claim-unjustified", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_descriptive_past_tense_clean(self):
        # Purely descriptive past-tense prose, with a dissent section so no-dissent does not warn.
        bundle = _base_bundle(
            [_section("Capacity grew 12% last year.", kind="state-of-play", heading="Today"),
             _section("Some plants ramped slower than planned.", kind="dissent")],
        )
        findings = _run(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])


# ---------------------------------------------------------------------------
# FATAL — each clear ban fires the specific fatal check.
# ---------------------------------------------------------------------------
class TestFatalChecks(unittest.TestCase):
    def test_claim_unjustified_empty_source(self):
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
            forward_claims=[_claim(source="   ")],
        )
        self.assertIn("if-claim-unjustified", [f.check for f in _fatals(_run(bundle))])

    def test_claim_unjustified_no_source_no_grounds(self):
        fc = {"claim": "Capacity reaches 3 TWh.", "basis": "survey"}  # no source, no grounds
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
            forward_claims=[fc],
        )
        self.assertIn("if-claim-unjustified", [f.check for f in _fatals(_run(bundle))])

    def test_forecast_unattributed_when_no_forward_claims(self):
        # Forward prose but the registry is empty — the defining backstop fires fatal.
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
            forward_claims=[],
        )
        self.assertIn("if-forecast-unattributed", [f.check for f in _fatals(_run(bundle))])

    def test_causal_language_fatal(self):
        bundle = _base_bundle(
            [_section("Capacity is projected to climb, driven by subsidies.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
        )
        self.assertIn("if-causal-language", [f.check for f in _fatals(_run(bundle))])

    def test_advice_investors_should_buy_fatal(self):
        bundle = _base_bundle(
            [_section("Investors should buy the leaders.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
        )
        self.assertIn("if-advice", [f.check for f in _fatals(_run(bundle))])

    def test_as_of_missing_fatal(self):
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="trajectory"),
             _section("Builds slip.", kind="dissent")],
            as_of=None,
        )
        self.assertIn("if-as-of", [f.check for f in _fatals(_run(bundle))])


# ---------------------------------------------------------------------------
# WARN — the warn check fires and is NOT fatal.
# ---------------------------------------------------------------------------
class TestWarnChecks(unittest.TestCase):
    def test_no_dissent_warn(self):
        # Thesis present, but no dissent section.
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="trajectory")],
        )
        findings = _run(bundle)
        self.assertIn("if-no-dissent", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_forward_misplaced_warn_state_of_play(self):
        # Forward language inside a state-of-play section -> warn (not fatal).
        bundle = _base_bundle(
            [_section("Capacity is projected to climb.", kind="state-of-play", heading="Today"),
             _section("Builds slip.", kind="dissent")],
        )
        findings = _run(bundle)
        self.assertIn("if-forward-misplaced", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_forward_misplaced_warn_drivers(self):
        # NEW: forward language in a drivers section now warns too.
        bundle = _base_bundle(
            [_section("Subsidy support is expected to extend through 2027.", kind="drivers",
                      heading="What is acting on the industry"),
             _section("Builds slip.", kind="dissent")],
        )
        findings = _run(bundle)
        self.assertIn("if-forward-misplaced", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_forward_misplaced_warn_signals(self):
        # NEW: forward language in a signals section now warns too.
        bundle = _base_bundle(
            [_section("Orders are projected to keep rising.", kind="signals",
                      heading="What the indicators say"),
             _section("Builds slip.", kind="dissent")],
        )
        findings = _run(bundle)
        self.assertIn("if-forward-misplaced", _checks(findings))
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_forward_not_misplaced_in_trajectory_or_scenarios(self):
        # Forward language in trajectory / scenarios is the AGENT'S forward beat — NO warn.
        bundle = _base_bundle(
            [_section("Capacity is projected to climb through 2027.", kind="trajectory"),
             _section("In the bull case, capacity is expected to reach 4 TWh.", kind="scenarios",
                      heading="Scenarios"),
             _section("Builds slip.", kind="dissent")],
        )
        findings = _run(bundle)
        self.assertNotIn("if-forward-misplaced", _checks(findings))


# ---------------------------------------------------------------------------
# Defensive — non-dict / missing payload returns [] cleanly.
# ---------------------------------------------------------------------------
class TestDefensive(unittest.TestCase):
    def test_non_dict_bundle(self):
        self.assertEqual(_run("not a bundle"), [])

    def test_missing_payload(self):
        self.assertEqual(_run({"dek": "x", "visuals": []}), [])


# ---------------------------------------------------------------------------
# Wiring — the genre resolves with a non-None editorial_checks hook.
# ---------------------------------------------------------------------------
class TestWiring(unittest.TestCase):
    def test_editorial_checks_wired(self):
        ge = genre_core.resolve("industry-forecaster")
        self.assertIsNotNone(ge.editorial_checks)

    def test_wired_hook_on_attributed_bundle_no_fatal(self):
        bundle = _base_bundle(
            [_section("Capacity is projected to climb through 2027.", kind="trajectory"),
             _section("Many announced builds slip.", kind="dissent")],
        )
        ge = genre_core.resolve("industry-forecaster")
        findings = ge.editorial_checks(bundle, integrity.Finding)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])


if __name__ == "__main__":
    unittest.main()
