#!/usr/bin/env python3
"""Tests for core/bundle_builder.py's leave-one-out ROBUSTNESS stamping (commit 2c).

The load-bearing promise: when the builder finalizes a visual whose `stats` carries a
RECOMPUTABLE headline statistic (the same set the gate's Checks 1h/1i handle), it attaches a
DETERMINISTIC leave-one-out (jackknife) influence summary as `stats.robustness`, computed over
the SAME rows the visual ships via catalog.derive.leave_one_out_influence, leaving out the SAME
grain the gate will recompute (per-ENTITY for within/panel regression badges, per-row otherwise).
The builder builds the `rows -> scalar` statistic by REUSING the gate's own badge->statistic
dispatch (core.integrity._ci_statistic_for_badge) AND the gate's own entity-key resolver
(core.integrity._robustness_entity_key_for_badge), so builder and gate are provably one code path.

These tests prove that agreement END-TO-END: for a correlation, a regression, a concentration, AND
a within-entity (fixed-effects) regression badge, the builder's own output round-trips through the
gate's Check 1i with NO fatal findings (the gate recomputes the SAME exhaustive jackknife and
matches to float precision). The within case is the highest-risk one — it exercises the per-entity
leave-out grain, so a clean gate there proves the entity-key grain matches. A degenerate small-n
badge (n<3, where leave_one_out_influence returns None) simply OMITS robustness and still certifies.

Stdlib + pytest only; NO materialised catalog data needed (every column lives on a fresh dataset).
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

from core import bundle_builder  # noqa: E402
from core.bundle_builder import BundleBuilder  # noqa: E402
from core import integrity  # noqa: E402

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _robustness_findings(bundle):
    """Only the Check 1i (stats.robustness) certification findings, fatal-or-not."""
    return [f for f in integrity.run_integrity_checks(bundle)
            if "stats.robustness" in f.message]


def _assert_well_formed(rob, expected_n):
    assert isinstance(rob, dict)
    for key in ("point", "n", "n_units", "n_loo_ok", "max_abs_shift",
                "most_influential_index", "loo_min", "loo_max", "sign_stable",
                "sign_meaningful", "method"):
        assert key in rob, f"robustness is missing {key!r}"
    assert rob["method"] == "leave_one_out"
    assert rob["n"] == expected_n
    assert rob["max_abs_shift"] >= 0.0
    assert rob["loo_min"] <= rob["loo_max"]
    assert isinstance(rob["sign_stable"], bool)
    assert isinstance(rob["sign_meaningful"], bool)


# ---------------------------------------------------------------------------
# Correlation (add_scatter): pearson_r badge -> robustness around r (per-row).
# ---------------------------------------------------------------------------

_SCATTER_COLS = [
    {"name": "country", "type": "string"},
    {"name": "x", "type": "number"},
    {"name": "y", "type": "number"},
]


def _scatter_rows():
    pts = [(1, 2), (2, 1), (3, 4), (4, 3), (5, 6), (6, 5), (7, 8), (8, 6)]
    return [{"country": f"C{i}", "x": float(a), "y": float(b)}
            for i, (a, b) in enumerate(pts)]


def test_correlation_badge_carries_recomputable_robustness():
    b = BundleBuilder(slug="rob-corr", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected x and y to be unrelated.")
    b.add_fresh_dataset("corr-ds", _SCATTER_COLS, _scatter_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_scatter("corr-ds", "x", "y", "x vs y", stats_from=("x", "y"))
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert "robustness" in stats, "a correlation badge must carry a robustness record"
    _assert_well_formed(stats["robustness"], expected_n=8)
    # The point estimate IS the badge's pearson_r (statistic on the full sample). The badge
    # stat is display-rounded; robustness.point keeps full precision, so compare loosely.
    assert stats["robustness"]["point"] == pytest.approx(stats["pearson_r"], abs=1e-3)
    assert stats["robustness"]["n_units"] == 8, "per-row leave-out -> one unit per row"

    assert _fatal(bundle) == [], "the builder's own robustness must round-trip the gate"
    assert _robustness_findings(bundle) == [], "Check 1i must raise no finding"


# ---------------------------------------------------------------------------
# Regression (add_regression_from_dataset): model badge -> robustness around r2 (per-row).
# ---------------------------------------------------------------------------

_REG_COLS = [
    {"name": "iso3", "type": "string"},
    {"name": "outcome", "type": "number"},
    {"name": "p1", "type": "number"},
    {"name": "p2", "type": "number"},
]


def _reg_rows():
    base = [
        ("AAA", 10, 1, 5), ("BBB", 13, 2, 4), ("CCC", 17, 3, 6), ("DDD", 19, 4, 5),
        ("EEE", 24, 5, 7), ("FFF", 27, 6, 4), ("GGG", 31, 7, 8), ("HHH", 34, 8, 5),
        ("III", 39, 9, 9), ("JJJ", 41, 10, 6),
    ]
    return [{"iso3": k, "outcome": float(o), "p1": float(a), "p2": float(c)}
            for k, o, a, c in base]


def test_regression_badge_carries_recomputable_robustness():
    b = BundleBuilder(slug="rob-reg", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected p1 not to explain the outcome.")
    b.add_fresh_dataset("reg-ds", _REG_COLS, _reg_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_regression_from_dataset("reg-ds", "outcome", ["p1", "p2"],
                                  caption="outcome on p1 + p2")
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "regression"
    assert "robustness" in stats, "a regression badge must carry a robustness record"
    _assert_well_formed(stats["robustness"], expected_n=10)
    assert stats["robustness"]["point"] == pytest.approx(stats["model"]["r2"], abs=1e-3)
    # A pooled (non-within) regression leaves out per-row: one unit per row.
    assert stats["robustness"]["n_units"] == 10

    assert _fatal(bundle) == [], "the builder's regression robustness must round-trip the gate"
    assert _robustness_findings(bundle) == []


# ---------------------------------------------------------------------------
# Concentration (add_concentration): gini badge -> robustness around gini (per-row).
# ---------------------------------------------------------------------------

_CONC_COLS = [
    {"name": "country", "type": "string"},
    {"name": "emissions", "type": "number"},
]


def test_concentration_badge_carries_recomputable_robustness():
    rows = [{"country": c, "emissions": v}
            for c, v in zip("ABCDEFGH", (1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 9.0))]
    b = BundleBuilder(slug="rob-conc", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected emissions to be spread evenly.")
    b.add_fresh_dataset("conc-ds", _CONC_COLS, rows,
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_concentration("conc-ds", "emissions", top_k=1)
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "concentration"
    assert "robustness" in stats, "a concentration badge must carry a robustness record"
    _assert_well_formed(stats["robustness"], expected_n=8)
    assert stats["robustness"]["point"] == pytest.approx(stats["concentration"]["gini"], abs=1e-9)
    # gini is magnitude-only (>= 0): sign is uninformative, so the flag records that.
    assert stats["robustness"]["sign_meaningful"] is False

    assert _fatal(bundle) == [], "the builder's concentration robustness must round-trip the gate"
    assert _robustness_findings(bundle) == []


# ---------------------------------------------------------------------------
# WITHIN-entity (add_within_regression_from_dataset): per-ENTITY leave-out — the
# highest-risk grain. A clean gate here proves the builder's entity-key grain matches
# what Check 1i recomputes.
# ---------------------------------------------------------------------------

_PANEL_COLS = [
    {"name": "iso3", "type": "string"},
    {"name": "year", "type": "string"},
    {"name": "outcome", "type": "number"},
    {"name": "driver", "type": "number"},
]


def _panel_rows():
    # 4 entities x 4 years: a within-entity link between driver and outcome, with each
    # entity offset by a fixed effect so demeaning matters. n=16, n_entities=4.
    rows = []
    for e, (off) in enumerate((0, 100, 200, 300)):
        for t in range(4):
            driver = float(t + 1 + e)          # varies within entity (time-varying)
            outcome = off + 2.0 * driver + 0.3 * t  # within slope ~2 + a tiny wobble
            rows.append({"iso3": f"E{e:02d}", "year": str(2000 + t),
                         "outcome": float(outcome), "driver": driver})
    return rows


def test_within_regression_badge_carries_per_entity_robustness():
    b = BundleBuilder(slug="rob-within", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the driver not to move the outcome within an entity.")
    b.add_fresh_dataset("panel-ds", _PANEL_COLS, _panel_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_within_regression_from_dataset("panel-ds", "iso3", "outcome", ["driver"],
                                         caption="outcome on driver, within iso3")
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["model"]["within"] is True, "must be a within/panel badge"
    assert "robustness" in stats, "a within badge must carry a robustness record"
    _assert_well_formed(stats["robustness"], expected_n=16)
    # The leave-out UNIT is the ENTITY (4 entities), NOT the 16 rows — this is the grain
    # the gate's _robustness_entity_key_for_badge reproduces. If the builder had stamped a
    # per-row jackknife (n_units==16) the gate would FAIL on the per-entity recompute.
    assert stats["robustness"]["n_units"] == 4, "per-entity leave-out -> one unit per iso3"
    assert stats["robustness"]["point"] == pytest.approx(stats["model"]["r2"], abs=1e-3)
    # most_influential_index is an ENTITY id (a string), not a row position.
    assert isinstance(stats["robustness"]["most_influential_index"], str)

    # END-TO-END: the gate recomputes the per-ENTITY jackknife and finds nothing fatal.
    # This is the load-bearing assertion — it proves builder & gate leave out the SAME grain.
    assert _fatal(bundle) == [], "the within-entity robustness must round-trip the gate"
    assert _robustness_findings(bundle) == []


# ---------------------------------------------------------------------------
# Degenerate small-n: leave_one_out_influence returns None -> robustness OMITTED, still clean.
# ---------------------------------------------------------------------------

def test_small_n_badge_omits_robustness_and_still_certifies():
    # Concentration is defined for n>=2, but the jackknife needs n>=3 -> graceful skip.
    rows = [{"country": "A", "emissions": 1.0}, {"country": "B", "emissions": 9.0}]
    b = BundleBuilder(slug="rob-small", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the two to be even.")
    b.add_fresh_dataset("sm-ds", _CONC_COLS, rows,
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_concentration("sm-ds", "emissions")
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["concentration"]["n"] == 2
    assert "robustness" not in stats, "a sub-3-row badge must NOT carry robustness (jackknife undefined)"

    assert _fatal(bundle) == []
    assert _robustness_findings(bundle) == []


# ---------------------------------------------------------------------------
# loo_values: the PER-UNIT jackknife vector attached alongside the summary (commit B2).
# ---------------------------------------------------------------------------

def test_correlation_loo_values_align_per_row():
    """Per-ROW badge -> loo_values has one entry per shipped row, and its finite
    min/max equal the summary's loo_min / loo_max (the same exhaustive jackknife)."""
    b = BundleBuilder(slug="loo-corr", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected x and y to be unrelated.")
    b.add_fresh_dataset("corr-ds", _SCATTER_COLS, _scatter_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_scatter("corr-ds", "x", "y", "x vs y", stats_from=("x", "y"))
    bundle = b.build()

    rob = bundle["visuals"][0]["stats"]["robustness"]
    assert "loo_values" in rob, "a per-row badge under the cap must carry loo_values"
    vals = rob["loo_values"]
    # Per-row alignment: one value per shipped row (n_units == row count for correlation).
    assert len(vals) == rob["n"] == rob["n_units"] == 8
    finite = [v for v in vals if v is not None]
    assert finite, "the jackknife must produce finite recomputes"
    # Cross-check the vector against the summary range it was distilled from.
    assert min(finite) == pytest.approx(rob["loo_min"])
    assert max(finite) == pytest.approx(rob["loo_max"])

    # Round-trips clean: the gate now recomputes loo_values element-wise and certifies them.
    assert _fatal(bundle) == []
    assert _robustness_findings(bundle) == []


def test_within_loo_values_align_per_entity():
    """Per-ENTITY (within) badge -> loo_values length is the ENTITY count, not the row count."""
    b = BundleBuilder(slug="loo-within", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the driver not to move the outcome within an entity.")
    b.add_fresh_dataset("panel-ds", _PANEL_COLS, _panel_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_within_regression_from_dataset("panel-ds", "iso3", "outcome", ["driver"],
                                         caption="outcome on driver, within iso3")
    bundle = b.build()

    rob = bundle["visuals"][0]["stats"]["robustness"]
    assert "loo_values" in rob
    # The unit is the ENTITY (4 iso3 values), NOT the 16 rows.
    assert len(rob["loo_values"]) == rob["n_units"] == 4
    assert rob["n"] == 16, "row count is still 16; loo_values aligns to entities, not rows"

    assert _fatal(bundle) == []
    assert _robustness_findings(bundle) == []


def test_loo_values_omitted_and_logged_past_cap(monkeypatch, capsys):
    """When the unit count exceeds MAX_LOO_VALUES the vector is OMITTED (never truncated)
    and a one-line bloat note is logged to stderr — the summary still attaches."""
    monkeypatch.setattr(bundle_builder, "MAX_LOO_VALUES", 2)

    b = BundleBuilder(slug="loo-cap", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected x and y to be unrelated.")
    # 8 per-row units > the patched cap of 2.
    b.add_fresh_dataset("corr-ds", _SCATTER_COLS, _scatter_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_scatter("corr-ds", "x", "y", "x vs y", stats_from=("x", "y"))
    bundle = b.build()

    rob = bundle["visuals"][0]["stats"]["robustness"]
    assert isinstance(rob, dict), "the summary must still attach when the vector is omitted"
    assert "loo_values" not in rob, "past the cap the vector is OMITTED, not partially truncated"

    err = capsys.readouterr().err
    assert "omitting loo_values" in err
    assert "MAX_LOO_VALUES=2" in err

    # Omission keeps the bundle clean: with loo_values absent the element-wise check is a no-op
    # and the gate certifies the summary alone.
    assert _fatal(bundle) == []
    assert _robustness_findings(bundle) == []


def test_small_n_badge_omits_loo_values_with_robustness():
    """Degenerate small-n -> no robustness AT ALL (so no loo_values either), no crash."""
    rows = [{"country": "A", "emissions": 1.0}, {"country": "B", "emissions": 9.0}]
    b = BundleBuilder(slug="loo-small", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the two to be even.")
    b.add_fresh_dataset("sm-ds", _CONC_COLS, rows,
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_concentration("sm-ds", "emissions")
    bundle = b.build()

    assert "robustness" not in bundle["visuals"][0]["stats"]
    assert _fatal(bundle) == []
