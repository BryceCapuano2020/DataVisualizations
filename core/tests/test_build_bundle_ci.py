#!/usr/bin/env python3
"""Tests for core/bundle_builder.py's bootstrap-CI stamping (commit 1c).

The load-bearing promise: when the builder finalizes a visual whose `stats` carries a
RECOMPUTABLE headline statistic (the same set the integrity gate's Check 1h handles), it
attaches a DETERMINISTIC percentile-bootstrap CI as `stats.ci`, computed over the SAME rows
the visual ships via catalog.derive.bootstrap_ci at the shared BOOTSTRAP_LEVEL /
BOOTSTRAP_ITERATIONS. The builder builds the `rows -> scalar` statistic by REUSING the gate's
own badge->statistic dispatch (core.integrity._ci_statistic_for_badge), so the two are
provably the same code path.

These tests prove that agreement END-TO-END: for a correlation, a regression, and a
concentration badge, the builder's own output round-trips through the integrity gate's Check
1h with NO fatal findings (the gate recomputes the SAME interval and matches to ~1e-6). A
degenerate small-n badge (n<3, where bootstrap_ci returns None) simply OMITS ci and still
certifies clean — absent ci is valid and a gate no-op.

Stdlib + pytest only; NO materialised catalog data needed (every column lives on a hand-built
fresh dataset).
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
from catalog.derive import BOOTSTRAP_LEVEL, BOOTSTRAP_ITERATIONS  # noqa: E402

_SRC = "https://example.gov/data"
_PUB = "Example Bureau"
_LIC = "CC0"


def _fatal(bundle):
    findings = integrity.run_integrity_checks(bundle)
    return [f for f in findings if f.is_fatal(strict=True)]


def _ci_findings(bundle):
    """Only the Check 1h (stats.ci) certification findings, fatal-or-not."""
    return [f for f in integrity.run_integrity_checks(bundle)
            if "stats.ci" in f.message]


def _assert_well_formed_ci(ci, expected_n):
    assert isinstance(ci, dict)
    for key in ("point", "low", "high", "level", "iterations", "n_resamples_ok", "n", "method"):
        assert key in ci, f"ci is missing {key!r}"
    assert ci["method"] == "percentile_bootstrap"
    assert ci["level"] == pytest.approx(BOOTSTRAP_LEVEL)
    assert ci["iterations"] == BOOTSTRAP_ITERATIONS
    assert ci["n"] == expected_n
    assert ci["low"] <= ci["point"] <= ci["high"]
    assert 1 <= ci["n_resamples_ok"] <= BOOTSTRAP_ITERATIONS


# ---------------------------------------------------------------------------
# Correlation (add_scatter): pearson_r badge -> CI around r.
# ---------------------------------------------------------------------------

_SCATTER_COLS = [
    {"name": "country", "type": "string"},
    {"name": "x", "type": "number"},
    {"name": "y", "type": "number"},
]


def _scatter_rows():
    # A loosely-positive cloud, n=8 (>= 3 so a CI is computable).
    pts = [(1, 2), (2, 1), (3, 4), (4, 3), (5, 6), (6, 5), (7, 8), (8, 6)]
    return [{"country": f"C{i}", "x": float(a), "y": float(b)}
            for i, (a, b) in enumerate(pts)]


def test_correlation_badge_carries_recomputable_ci():
    b = BundleBuilder(slug="ci-corr", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected x and y to be unrelated.")
    b.add_fresh_dataset("corr-ds", _SCATTER_COLS, _scatter_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_scatter("corr-ds", "x", "y", "x vs y", stats_from=("x", "y"))
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert "ci" in stats, "a correlation badge must carry a bootstrap ci"
    _assert_well_formed_ci(stats["ci"], expected_n=8)
    # The point estimate IS the badge's pearson_r (statistic on the full sample).
    assert stats["ci"]["point"] == pytest.approx(stats["pearson_r"], abs=0.02)

    # END-TO-END: the gate recomputes the SAME interval and finds nothing fatal.
    assert _fatal(bundle) == [], "the builder's own ci must round-trip the integrity gate"
    assert _ci_findings(bundle) == [], "Check 1h must raise no finding on the builder's ci"


# ---------------------------------------------------------------------------
# Regression (add_regression_from_dataset): model badge -> CI around r2.
# ---------------------------------------------------------------------------

_REG_COLS = [
    {"name": "iso3", "type": "string"},
    {"name": "outcome", "type": "number"},
    {"name": "p1", "type": "number"},
    {"name": "p2", "type": "number"},
]


def _reg_rows():
    # outcome ~ p1 (strong) + p2 (weak), n=10.
    base = [
        ("AAA", 10, 1, 5), ("BBB", 13, 2, 4), ("CCC", 17, 3, 6), ("DDD", 19, 4, 5),
        ("EEE", 24, 5, 7), ("FFF", 27, 6, 4), ("GGG", 31, 7, 8), ("HHH", 34, 8, 5),
        ("III", 39, 9, 9), ("JJJ", 41, 10, 6),
    ]
    return [{"iso3": k, "outcome": float(o), "p1": float(a), "p2": float(c)}
            for k, o, a, c in base]


def test_regression_badge_carries_recomputable_ci():
    b = BundleBuilder(slug="ci-reg", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected p1 not to explain the outcome.")
    b.add_fresh_dataset("reg-ds", _REG_COLS, _reg_rows(),
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_regression_from_dataset("reg-ds", "outcome", ["p1", "p2"],
                                  caption="outcome on p1 + p2")
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "regression"
    assert "ci" in stats, "a regression badge must carry a bootstrap ci"
    _assert_well_formed_ci(stats["ci"], expected_n=10)
    # The point estimate IS the model r2.
    assert stats["ci"]["point"] == pytest.approx(stats["model"]["r2"], abs=0.02)

    assert _fatal(bundle) == [], "the builder's own regression ci must round-trip the gate"
    assert _ci_findings(bundle) == []


# ---------------------------------------------------------------------------
# Concentration (add_concentration): gini badge -> CI around gini.
# ---------------------------------------------------------------------------

_CONC_COLS = [
    {"name": "country", "type": "string"},
    {"name": "emissions", "type": "number"},
]


def test_concentration_badge_carries_recomputable_ci():
    rows = [{"country": c, "emissions": v}
            for c, v in zip("ABCDE", (1.0, 1.0, 1.0, 1.0, 6.0))]
    b = BundleBuilder(slug="ci-conc", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected emissions to be spread evenly.")
    b.add_fresh_dataset("conc-ds", _CONC_COLS, rows,
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_concentration("conc-ds", "emissions", top_k=1)
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["relationship"] == "concentration"
    assert "ci" in stats, "a concentration badge must carry a bootstrap ci"
    _assert_well_formed_ci(stats["ci"], expected_n=5)
    assert stats["ci"]["point"] == pytest.approx(stats["concentration"]["gini"], abs=1e-6)

    assert _fatal(bundle) == [], "the builder's own concentration ci must round-trip the gate"
    assert _ci_findings(bundle) == []


# ---------------------------------------------------------------------------
# Degenerate small-n: bootstrap_ci returns None -> ci is OMITTED, still clean.
# ---------------------------------------------------------------------------

def test_small_n_badge_omits_ci_and_still_certifies():
    # Concentration is defined for n>=2, but bootstrap_ci needs n>=3 -> graceful skip.
    rows = [{"country": "A", "emissions": 1.0}, {"country": "B", "emissions": 9.0}]
    b = BundleBuilder(slug="ci-small", title="T", dek="D", topic_tags=["x"])
    b.set_expectation("We expected the two to be even.")
    b.add_fresh_dataset("sm-ds", _CONC_COLS, rows,
                        source_url=_SRC, publisher=_PUB, license=_LIC)
    b.add_concentration("sm-ds", "emissions")
    bundle = b.build()

    stats = bundle["visuals"][0]["stats"]
    assert stats["concentration"]["n"] == 2
    assert "ci" not in stats, "a sub-3-row badge must NOT carry a ci (bootstrap is undefined)"

    # Absent ci is valid and a gate NO-OP — the bundle still certifies clean.
    assert _fatal(bundle) == []
    assert _ci_findings(bundle) == []
