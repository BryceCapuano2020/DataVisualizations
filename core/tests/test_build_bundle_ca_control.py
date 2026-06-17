#!/usr/bin/env python3
"""The journalist's #1 ask, made concrete: CONTROL acreage for county land area on FRESH data
and read — off the CERTIFIED badge the integrity gate recomputes from the shipped rows —
whether the population signal SURVIVES once land area is held constant.

This is the California-wildfire confound spelled out as a hand-built county dataset and run
through the real fresh-data path (`add_fresh_dataset` + `add_regression_from_dataset` /
`add_decomposition_from_dataset`). Two regimes prove the machinery reports BOTH honest
outcomes, not just the one we hoped for:

  (A) CONFOUND / NULL-SURVIVES — acres is driven by land_area alone; population is correlated
      with acres ONLY through land_area (population has a real RAW association with acres, but
      it collapses to ~0 once land_area is controlled). Population's certified partial_r is
      near zero and the decomposition's adjusted_r attenuates to ~0 from a substantial
      total_r: the apparent population signal WAS the land area. The null SURVIVES.

  (B) SIGNAL-SURVIVES — the same construction PLUS a genuine independent population term on
      acres. Population's certified partial_r stays substantial after controlling for
      land_area: the null is overturned.

Every asserted number is read off `bundle["visuals"][...]["stats"]` — the badge the gate
recomputes from rows — and we SEPARATELY assert the integrity gate passes with zero fatal
findings. The test never recomputes the statistic itself for the assertion of truth; it
trusts only the certified badge.

The data is constructed DETERMINISTICALLY (fixed land_area ramp + two orthogonal repeating
pseudo-noise patterns — no Math.random / Date / time; the repo bans nondeterminism). The
noise patterns have different periods (5 and 4 over 20 rows), so they are exactly orthogonal
— that is what keeps land_area/population from going collinear (VIF stays ~1.9, well under
the gate's bands) while still giving population a non-trivial raw association with acres for
the decomposition to attenuate.

Run per-directory:  python3 -m pytest agent/tests -q
Stdlib + pytest only; needs NO materialised catalog data (the rows are hand-built).
"""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.bundle_builder import BundleBuilder  # noqa: E402
from core import integrity  # noqa: E402

_SRC = "https://example.gov/county-acreage"
_PUB = "Example Bureau"
_LIC = "CC0"

_COUNTY_COLS = [
    {"name": "fips", "type": "string"},
    {"name": "county", "type": "string"},
    {"name": "land_area", "type": "number"},
    {"name": "population", "type": "number"},
    {"name": "acres", "type": "number"},
]

# Two zero-mean repeating pseudo-noise patterns with DIFFERENT periods (5 and 4). Over the
# 20 rows they are exactly orthogonal (correlation 0.0), which is the lever that keeps
# population and land_area from collapsing into collinearity once both carry their own
# variation — VIF stays ~1.9. No randomness: fully deterministic, byte-reproducible.
_ACRES_NOISE = [-2.0, -1.0, 0.0, 1.0, 2.0]   # period 5
_POP_NOISE = [-1.0, 1.0, 2.0, -2.0]          # period 4
_RESID_NOISE = [-1.0, 0.0, 1.0]              # period 3, regime-B acres residual only


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _confound_rows():
    """Regime A — the CONFOUND. For 20 deterministic counties:

      land_area  ramps 100 -> 860 (the underlying driver: bigger, fuel-rich rural counties)
      population = 5000 + 6*land_area + (independent variation)
                   -> population is correlated with land_area but carries its OWN variation,
                      so it is NOT a perfect function of land_area (keeps VIF low).
      acres      = 200 + 7*land_area + (small noise)
                   -> acres depends on land_area ONLY. Population appears associated with
                      acres in RAW terms (both track land_area), but contributes NOTHING once
                      land_area is held constant. The population null SURVIVES.
    """
    rows = []
    for i in range(20):
        land_area = 100.0 + i * 40.0
        population = 5000.0 + 6.0 * land_area + _POP_NOISE[i % 4] * 900.0
        acres = 200.0 + 7.0 * land_area + _ACRES_NOISE[i % 5] * 8.0
        rows.append({
            "fips": f"060{i:02d}", "county": f"County {i}",
            "land_area": land_area, "population": population, "acres": acres,
        })
    return rows


def _signal_rows():
    """Regime B — SIGNAL SURVIVES. Identical to regime A, but acres ALSO carries a genuine
    independent population term (+0.30 * population) on top of the land_area driver, plus a
    small orthogonal residual. Now population predicts acres BEYOND land_area, so its certified
    partial_r stays substantial after controlling for land_area — the null is overturned.
    """
    rows = []
    for i in range(20):
        land_area = 100.0 + i * 40.0
        population = 5000.0 + 6.0 * land_area + _POP_NOISE[i % 4] * 900.0
        acres = (200.0 + 7.0 * land_area + _ACRES_NOISE[i % 5] * 8.0
                 + 0.30 * population + _RESID_NOISE[i % 3] * 40.0)
        rows.append({
            "fips": f"060{i:02d}", "county": f"County {i}",
            "land_area": land_area, "population": population, "acres": acres,
        })
    return rows


def _builder(rows):
    b = BundleBuilder(slug="ca-acreage", title="County acreage vs land area",
                      dek="Does population matter once you control for land area?",
                      topic_tags=["geography"])
    b.set_expectation("We expected county acreage to track land area, not population.")
    b.add_fresh_dataset("ca-counties", _COUNTY_COLS, rows, _SRC, _PUB, _LIC)
    return b


# ---------------------------------------------------------------------------
# Regime A: the CONFOUND — controlling for land area, the population null SURVIVES.
# ---------------------------------------------------------------------------

def test_confound_regression_population_null_survives():
    """Control acreage for land area: land_area's certified partial_r is overwhelming while
    population's collapses to ~0. Read both off the badge the gate recomputes; assert the
    gate certifies clean."""
    b = _builder(_confound_rows())
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == [], "the CA-control regression must certify clean"

    preds = {p["name"]: p for p in bundle["visuals"][0]["stats"]["model"]["predictors"]}
    # land_area is the real driver -> a substantial certified partial_r (headroom: > 0.5).
    assert abs(preds["land_area"]["partial_r"]) > 0.5
    # population carries no signal once land_area is held constant -> the null SURVIVES
    # (headroom: < 0.25; the constructed value is ~0.007).
    assert abs(preds["population"]["partial_r"]) < 0.25
    # The construction is NOT collinear (orthogonal noise patterns) — the partial is stable.
    assert preds["population"]["vif"] < 5.0


def test_confound_decomposition_attenuates_to_zero():
    """The explicit unadjusted -> adjusted attenuation on the SAME confounded data: the
    population->acres association is substantial in total_r but accounted for by land area,
    so adjusted_r is materially closer to zero. Both numbers come from the certified
    decomposition badge; assert the gate certifies clean."""
    b = _builder(_confound_rows())
    b.add_decomposition_from_dataset("ca-counties", outcome="acres", focal="population",
                                     adjustors=["land_area"])
    bundle = b.build()
    assert _fatal(bundle) == [], "the CA-control decomposition must certify clean"

    dec = bundle["visuals"][0]["stats"]["decomposition"]
    total_r = dec["total_r"]
    adjusted_r = dec["adjusted_r"]
    # A non-trivial RAW association (above the gate's DECOMP_MIN_TOTAL_R=0.1 floor; the
    # constructed value is ~0.69) so there is a real association to decompose.
    assert abs(total_r) > 0.4
    # After adjusting for land_area the association attenuates to ~0 — land area accounts for
    # it. adjusted_r is materially closer to zero than total_r (constructed value ~0.007).
    assert abs(adjusted_r) < abs(total_r)
    assert abs(adjusted_r) < 0.25


# ---------------------------------------------------------------------------
# Regime B: SIGNAL SURVIVES — a genuine independent population effect is not erased.
# ---------------------------------------------------------------------------

def test_signal_regression_population_survives_control():
    """When population genuinely drives acres beyond land area, its certified partial_r stays
    substantial after controlling for land_area — the null is OVERTURNED. This proves the
    machinery reports BOTH outcomes honestly, not just the confound."""
    b = _builder(_signal_rows())
    b.add_regression_from_dataset("ca-counties", outcome="acres",
                                  predictors=["land_area", "population"])
    bundle = b.build()
    assert _fatal(bundle) == [], "the signal-survives regression must certify clean"

    preds = {p["name"]: p for p in bundle["visuals"][0]["stats"]["model"]["predictors"]}
    # population's certified partial_r stays large after controlling for land_area
    # (headroom: > 0.5; the constructed value is ~0.997) — the signal SURVIVES.
    assert abs(preds["population"]["partial_r"]) > 0.5
    # land_area remains a real driver too (both genuinely contribute here).
    assert abs(preds["land_area"]["partial_r"]) > 0.5
    # Still not collinear — both partials are stable.
    assert preds["population"]["vif"] < 5.0


def test_two_regimes_disagree_on_the_population_partial():
    """The keystone contrast: the SAME predictors on the SAME-shaped data give a near-zero
    certified population partial_r in the confound regime and a large one in the signal
    regime. The control honestly distinguishes 'the signal was the covariate' from 'the
    signal survives'."""
    bc = _builder(_confound_rows())
    bc.add_regression_from_dataset("ca-counties", outcome="acres",
                                   predictors=["land_area", "population"])
    confound = bc.build()
    assert _fatal(confound) == []

    bs = _builder(_signal_rows())
    bs.add_regression_from_dataset("ca-counties", outcome="acres",
                                   predictors=["land_area", "population"])
    signal = bs.build()
    assert _fatal(signal) == []

    conf_pop = {p["name"]: p for p in
                confound["visuals"][0]["stats"]["model"]["predictors"]}["population"]
    sig_pop = {p["name"]: p for p in
               signal["visuals"][0]["stats"]["model"]["predictors"]}["population"]
    # The certified population partial_r differs by a wide, unambiguous margin between regimes.
    assert abs(sig_pop["partial_r"]) - abs(conf_pop["partial_r"]) > 0.5
