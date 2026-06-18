#!/usr/bin/env python3
"""Tests for agents/market_research/editorial_market_research.py — the genre's honesty lint.

The market-research genre DESCRIBES past moves, so the anti-cry-wolf guarantee is central: clean,
past-tense market prose ("the index fell 4%", "sellers dominated", "sold off", "buyers returned")
must produce NO fatal findings. FATAL only on clear forecasts / explicit advice / causal prose /
missing as_of; WARN on ambiguous wording and a thin (un-tethered) move. Also covers the genre.py
wiring and the descriptive-vs-advice word-form discrimination.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_MR_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(os.path.dirname(_MR_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import integrity  # noqa: E402
from core import genre as genre_core  # noqa: E402
import agents.journalist.genre  # noqa: E402,F401  (registers default genre)
import agents.market_research.genre  # noqa: E402,F401  (registers market-research genre)
from agents.market_research import editorial_market_research as emr  # noqa: E402

_EXAMPLE_PATH = os.path.join(
    _REPO_ROOT, "schema", "examples", "market-research-explainer.json")

_VALID_AS_OF = "2026-06-12T21:00:00Z"


def _run(bundle):
    return emr.run_editorial_checks(bundle, integrity.Finding)


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _checks(findings):
    return [f.check for f in findings]


def _base_bundle(sections, *, as_of=_VALID_AS_OF, dek="A descriptive read of the move.",
                 visuals=None, watch_items=None, limits="Descriptive only."):
    """Minimal structurally-plausible market-research bundle for lint tests."""
    return {
        "dek": dek,
        "visuals": visuals if visuals is not None else [],
        "agent_type": "market-research",
        "payload": {
            "as_of": as_of,
            "sections": sections,
            "limits": limits,
            "watch_items": watch_items if watch_items is not None else [],
        },
    }


def _section(prose, kind="move", heading="The move"):
    return {"kind": kind, "heading": heading, "prose": prose}


def _visual(relationship, caption="A chart."):
    return {"id": "vx", "caption": caption, "stats": {"relationship": relationship}}


# ---------------------------------------------------------------------------
# PASS fixtures — descriptive past-tense prose must be clean (no fatals).
# ---------------------------------------------------------------------------
class TestDescriptivePassesClean(unittest.TestCase):
    def test_example_fixture_no_fatal(self):
        with open(_EXAMPLE_PATH) as fh:
            bundle = json.load(fh)
        findings = _run(bundle)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])

    def test_descriptive_past_tense_clean(self):
        # A macro-backdrop section keeps the tether warn from firing, so this is fully clean.
        prose = (
            "The index fell 4% over the week as sellers dominated. The stock sold off into "
            "the close, then buyers returned and it rose to a record. Selling pressure eased "
            "and the level climbed off its lows."
        )
        bundle = _base_bundle(
            [_section(prose, kind="move"),
             _section("Rates and the dollar set the backdrop.", kind="macro-backdrop")],
            visuals=[_visual("correlation")],
        )
        findings = _run(bundle)
        self.assertEqual(findings, [], msg=[repr(f) for f in findings])


# ---------------------------------------------------------------------------
# FATAL fixtures — each clear ban fires the specific fatal check.
# ---------------------------------------------------------------------------
class TestFatalChecks(unittest.TestCase):
    def test_forecast_will_rise(self):
        b = _base_bundle([_section("The index will rise next week.")])
        self.assertIn("mr-forecast", [f.check for f in _fatals(_run(b))])

    def test_forecast_we_expect(self):
        b = _base_bundle([_section("We expect a rebound from here.")])
        self.assertIn("mr-forecast", [f.check for f in _fatals(_run(b))])

    def test_forecast_price_target(self):
        b = _base_bundle([_section("Our price target of 5000 implies upside.")])
        self.assertIn("mr-forecast", [f.check for f in _fatals(_run(b))])

    def test_forecast_projected_to_climb(self):
        b = _base_bundle([_section("It is projected to climb through the quarter.")])
        self.assertIn("mr-forecast", [f.check for f in _fatals(_run(b))])

    def test_advice_we_recommend_buying(self):
        b = _base_bundle([_section("We recommend buying the dip.")])
        self.assertIn("mr-advice", [f.check for f in _fatals(_run(b))])

    def test_advice_investors_should_overweight(self):
        b = _base_bundle([_section("Investors should overweight tech here.")])
        fatal_checks = [f.check for f in _fatals(_run(b))]
        self.assertIn("mr-advice", fatal_checks)

    def test_advice_add_to_position(self):
        b = _base_bundle([_section("Add to position on weakness.")])
        self.assertIn("mr-advice", [f.check for f in _fatals(_run(b))])

    def test_causal_driven_by(self):
        b = _base_bundle([_section("The drop was driven by rate fears.")])
        self.assertIn("mr-causal-language", [f.check for f in _fatals(_run(b))])

    def test_causal_because(self):
        b = _base_bundle([_section("It rose because of earnings.")])
        self.assertIn("mr-causal-language", [f.check for f in _fatals(_run(b))])

    def test_as_of_missing(self):
        b = _base_bundle([_section("The index fell 2%.")], as_of=None)
        self.assertIn("mr-as-of", [f.check for f in _fatals(_run(b))])

    def test_as_of_invalid(self):
        b = _base_bundle([_section("The index fell 2%.")], as_of="last Tuesday")
        self.assertIn("mr-as-of", [f.check for f in _fatals(_run(b))])


# ---------------------------------------------------------------------------
# WARN fixtures — the warn check fires and is NOT fatal.
# ---------------------------------------------------------------------------
class TestWarnChecks(unittest.TestCase):
    def test_ambiguous_forecast_outlook(self):
        # macro-backdrop + correlation suppress the tether warn so we isolate the forecast warn.
        b = _base_bundle(
            [_section("The outlook is uncertain.", kind="macro-backdrop")],
            visuals=[_visual("correlation")],
        )
        findings = _run(b)
        self.assertIn("mr-forecast-ambiguous", _checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_ambiguous_forecast_could_rise(self):
        b = _base_bundle(
            [_section("It could rise from here.", kind="macro-backdrop")],
            visuals=[_visual("correlation")],
        )
        findings = _run(b)
        self.assertIn("mr-forecast-ambiguous", _checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_ambiguous_advice_bare_buy(self):
        # "buy" with no clear construction is a warn, not fatal.
        b = _base_bundle(
            [_section("Volume spiked when the buy orders cleared.", kind="macro-backdrop")],
            visuals=[_visual("correlation")],
        )
        findings = _run(b)
        self.assertIn("mr-advice-ambiguous", _checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_macro_tether_warn(self):
        # A move section + a period_return visual but no macro section / correlation visual.
        b = _base_bundle(
            [_section("The index fell 3% over the week.")],
            visuals=[_visual("period_return")],
        )
        findings = _run(b)
        self.assertIn("mr-macro-tether", _checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_macro_tether_suppressed_by_section(self):
        b = _base_bundle(
            [_section("Rates framed the move.", kind="co-movement")],
            visuals=[_visual("period_return")],
        )
        self.assertNotIn("mr-macro-tether", _checks(_run(b)))

    def test_macro_tether_suppressed_by_visual(self):
        b = _base_bundle(
            [_section("The index fell 3%.")],
            visuals=[_visual("regression")],
        )
        self.assertNotIn("mr-macro-tether", _checks(_run(b)))


# ---------------------------------------------------------------------------
# Word-form discrimination — descriptive forms must not trip the advice lint;
# explicit advice constructions must.
# ---------------------------------------------------------------------------
class TestWordFormDiscrimination(unittest.TestCase):
    def _advice_checks(self, prose):
        b = _base_bundle(
            [_section(prose, kind="macro-backdrop")],
            visuals=[_visual("correlation")],
        )
        return _checks(_run(b))

    def test_sold_off_not_advice(self):
        checks = self._advice_checks("The stock sold off into the close.")
        self.assertNotIn("mr-advice", checks)
        self.assertNotIn("mr-advice-ambiguous", checks)

    def test_selling_pressure_not_advice(self):
        checks = self._advice_checks("Selling pressure built through the session.")
        self.assertNotIn("mr-advice", checks)
        self.assertNotIn("mr-advice-ambiguous", checks)

    def test_buyers_not_advice(self):
        checks = self._advice_checks("Buyers returned at the lows.")
        self.assertNotIn("mr-advice", checks)
        self.assertNotIn("mr-advice-ambiguous", checks)

    def test_we_recommend_buying_is_fatal_advice(self):
        b = _base_bundle([_section("We recommend buying the dip.")])
        self.assertIn("mr-advice", [f.check for f in _fatals(_run(b))])

    def test_should_sell_is_fatal_advice(self):
        b = _base_bundle([_section("Traders should sell into strength.")])
        self.assertIn("mr-advice", [f.check for f in _fatals(_run(b))])


# ---------------------------------------------------------------------------
# Overlap-exclusion — a clear match suppresses the overlapping ambiguous one.
# ---------------------------------------------------------------------------
class TestOverlapExclusion(unittest.TestCase):
    def test_we_expect_no_bare_expect_warn(self):
        b = _base_bundle([_section("We expect a rebound.")])
        checks = _checks(_run(b))
        self.assertIn("mr-forecast", checks)
        # bare "expect" must NOT also warn-fire on the span "we expect" already covered.
        self.assertNotIn("mr-forecast-ambiguous", checks)

    def test_a_buy_no_bare_buy_warn(self):
        b = _base_bundle([_section("Analysts flagged it as a buy.")])
        checks = _checks(_run(b))
        self.assertIn("mr-advice", checks)  # "a buy" clear
        self.assertNotIn("mr-advice-ambiguous", checks)


# ---------------------------------------------------------------------------
# Wiring — the genre resolves with a non-None editorial_checks hook.
# ---------------------------------------------------------------------------
class TestWiring(unittest.TestCase):
    def test_editorial_checks_wired(self):
        ge = genre_core.resolve("market-research")
        self.assertIsNotNone(ge.editorial_checks)

    def test_wired_hook_on_example_no_fatal(self):
        with open(_EXAMPLE_PATH) as fh:
            bundle = json.load(fh)
        ge = genre_core.resolve("market-research")
        findings = ge.editorial_checks(bundle, integrity.Finding)
        self.assertEqual(_fatals(findings), [], msg=[repr(f) for f in _fatals(findings)])


# ---------------------------------------------------------------------------
# Source-vetting (mr-source-*) — the adversarial source-appropriateness layer.
# A well-provenanced authoritative source passes clean; thin / claim-mismatched /
# non-authoritative sources flag as WARN (never fatal under the default policy).
# ---------------------------------------------------------------------------
def _dataset(ds_id="ds1", *, source_url="https://fred.stlouisfed.org/series/SP500",
             publisher="Federal Reserve Bank of St. Louis (FRED)",
             license="Public domain (U.S. Government work)",
             retrieved_at=_VALID_AS_OF, derived_from=None, methodology_note=None):
    ds = {
        "id": ds_id,
        "columns": [{"name": "date", "type": "date"}, {"name": "close", "type": "number"}],
        "rows": [],
        "source_url": source_url,
        "publisher": publisher,
        "license": license,
        "retrieved_at": retrieved_at,
    }
    if derived_from is not None:
        ds["derived_from"] = derived_from
    if methodology_note is not None:
        ds["methodology_note"] = methodology_note
    return ds


def _vis_with_stats(vis_id="v1", dataset_id="ds1", source_dataset_id="ds1",
                    relationship="period_return"):
    return {
        "id": vis_id,
        "dataset_id": dataset_id,
        "caption": "A chart.",
        "stats": {"relationship": relationship, "source_dataset_id": source_dataset_id},
    }


def _source_bundle(datasets, visuals):
    """A structurally-plausible bundle carrying datasets + visuals for source-vetting tests."""
    b = _base_bundle(
        [_section("The index fell 3% over the week.", kind="move"),
         _section("Rates set the backdrop.", kind="macro-backdrop")],
        visuals=visuals,
    )
    b["datasets"] = datasets
    return b


def _source_checks(findings):
    return [f.check for f in findings if f.check.startswith("mr-source-")]


class TestSourceVetting(unittest.TestCase):
    def test_well_provenanced_authoritative_source_clean(self):
        # A complete, authoritative, claim-linked dataset raises NO source findings.
        b = _source_bundle([_dataset("ds1")], [_vis_with_stats("v1", "ds1", "ds1")])
        findings = _run(b)
        self.assertEqual(_source_checks(findings), [], msg=[repr(f) for f in findings])
        self.assertEqual(_fatals(findings), [])

    def test_example_fixture_no_source_findings(self):
        with open(_EXAMPLE_PATH) as fh:
            bundle = json.load(fh)
        self.assertEqual(_source_checks(_run(bundle)), [])

    def test_missing_publisher_warns(self):
        b = _source_bundle([_dataset("ds1", publisher="")], [_vis_with_stats()])
        findings = _run(b)
        self.assertIn("mr-source-provenance", _source_checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_unfetchable_source_url_warns(self):
        b = _source_bundle([_dataset("ds1", source_url="see internal notes")], [_vis_with_stats()])
        findings = _run(b)
        self.assertIn("mr-source-provenance", _source_checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_bad_retrieved_at_warns(self):
        b = _source_bundle([_dataset("ds1", retrieved_at="last Tuesday")], [_vis_with_stats()])
        self.assertIn("mr-source-provenance", _source_checks(_run(b)))

    def test_derived_without_methodology_warns(self):
        b = _source_bundle(
            [_dataset("ds1"),
             _dataset("ds2", derived_from=["ds1"], methodology_note=None)],
            [_vis_with_stats("v1", "ds1", "ds1")])
        self.assertIn("mr-source-provenance", _source_checks(_run(b)))

    def test_derived_with_methodology_clean(self):
        b = _source_bundle(
            [_dataset("ds1"),
             _dataset("ds2", derived_from=["ds1"], methodology_note="Per-day pct change of ds1.")],
            [_vis_with_stats("v1", "ds1", "ds1")])
        self.assertEqual(_source_checks(_run(b)), [])

    def test_stat_cites_unshipped_dataset_warns(self):
        # source_dataset_id resolves to nothing shipped.
        b = _source_bundle([_dataset("ds1")], [_vis_with_stats("v1", "ds1", "ghost")])
        findings = _run(b)
        self.assertIn("mr-source-claim-link", _source_checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_stat_dataset_mismatch_warns(self):
        # The chart plots ds1 but the certified stat is computed from ds2 — proxy mismatch.
        b = _source_bundle(
            [_dataset("ds1"), _dataset("ds2")],
            [_vis_with_stats("v1", "ds1", "ds2")])
        self.assertIn("mr-source-claim-link", _source_checks(_run(b)))

    def test_stat_without_source_dataset_id_no_link_warn(self):
        # Absent source_dataset_id is the recompute gate's concern, not a link warn.
        vis = {"id": "v1", "dataset_id": "ds1", "caption": "c", "stats": {"relationship": "correlation"}}
        b = _source_bundle([_dataset("ds1")], [vis])
        self.assertNotIn("mr-source-claim-link", _source_checks(_run(b)))

    def test_non_authoritative_host_warns(self):
        b = _source_bundle(
            [_dataset("ds1", source_url="https://someanalyst.medium.com/my-take")],
            [_vis_with_stats()])
        findings = _run(b)
        self.assertIn("mr-source-authority", _source_checks(findings))
        self.assertEqual(_fatals(findings), [])

    def test_authoritative_lookalike_host_not_flagged(self):
        # A legitimate host that merely contains a flagged token as a substring is NOT matched.
        b = _source_bundle(
            [_dataset("ds1", source_url="https://data.max.com/series")],
            [_vis_with_stats()])
        self.assertNotIn("mr-source-authority", _source_checks(_run(b)))

    def test_source_checks_promote_to_fatal_under_strict(self):
        # The whole point: --strict makes these bite. Simulate by overriding the severity table.
        strict_sev = dict(emr.MR_SEVERITY)
        for k in ("mr-source-provenance", "mr-source-claim-link", "mr-source-authority"):
            strict_sev[k] = "fatal"
        b = _source_bundle([_dataset("ds1", publisher="")], [_vis_with_stats()])
        findings = emr.run_editorial_checks(b, integrity.Finding, severity=strict_sev)
        self.assertTrue(any(f.check == "mr-source-provenance" for f in _fatals(findings)))


if __name__ == "__main__":
    unittest.main()
