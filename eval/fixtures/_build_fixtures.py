#!/usr/bin/env python3
"""_build_fixtures.py — generate the two certified eval fixtures the registered
decomposition / eta^2 mutators need.

The adversarial eval (eval/run_eval.py) registers two injectors —
`mediation-language-decomposition` and `categorical-causal-eta2` — that only fire on a
bundle carrying, respectively, a `decomposition` stats badge and a `categorical_decomposition`
(eta^2) badge. None of the committed schema/examples bundles carries either, so the modes were
registered-but-unexercised. This script builds two SMALL, synthetic-but-internally-consistent
fixtures with the real `core.bundle_builder.BundleBuilder`, so every load-bearing number is
COMPUTED from the shipped rows (never hand-typed) and the gate's recompute matches by
construction.

Both fixtures must pass the FULL composed gate CLEAN (zero FATAL findings). The row designs are
chosen to clear the gate's hard guards:

  * decomposition: the focal predictor has a CLEAR association with the outcome
    (total_r well above the 0.1 degeneracy floor) that only PARTIALLY attenuates after adjusting
    for one mildly-correlated adjustor (VIF well below the 10.0 collinearity ceiling).
  * categorical (eta^2): three groups with genuinely different outcome means, so eta^2 is
    meaningfully > 0 (real between-group variance to decompose).

The captions are left to the builder's strictly-descriptive defaults (no banned mediation /
causal-determination phrase) so the clean fixtures pass the claim-integrity lint; the mutators
are what inject the banned phrase at eval time.

Deterministic, stdlib only. Run from the repo root:  python3 eval/fixtures/_build_fixtures.py
"""

from __future__ import annotations

import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.bundle_builder import BundleBuilder  # noqa: E402

_FIXTURES_DIR = os.path.dirname(os.path.abspath(__file__))

# Shared synthetic provenance for the fresh root datasets. The data is invented but the
# provenance fields are required and must be well-formed; a clearly-labelled synthetic source
# keeps the fixture honest about what it is.
_SOURCE = dict(
    source_url="https://example.org/eval-fixtures/synthetic",
    publisher="Throughline eval (synthetic fixture)",
    license="CC0-1.0 (synthetic, public-domain dedication)",
    retrieved_at="2026-06-18T00:00:00Z",
)


def _round(x: float, places: int = 4) -> float:
    return round(x, places)


def _pin_timestamps(bundle: dict) -> dict:
    """Pin every dataset.retrieved_at to the fixed _SOURCE stamp so the committed fixture is
    byte-deterministic across rebuilds. The builder stamps DERIVED datasets (the decomposition /
    eta^2 output) with a fresh `now`; pinning it keeps the recompute-driven stats intact while
    making the bundle reproducible (retrieved_at is provenance metadata, not a gated stat)."""
    for ds in bundle.get("datasets", []):
        if isinstance(ds, dict) and "retrieved_at" in ds:
            ds["retrieved_at"] = _SOURCE["retrieved_at"]
    return bundle


def build_decomposition_fixture() -> dict:
    """A `decomposition` badge: outcome ~ focal partially attenuates after adjusting for one
    mildly-correlated adjustor. Rows are laid out so total_r >> 0.1 and the focal/adjustor VIF
    stays well below 10."""
    # Design for a REAL partial attenuation: the adjustor z shares variance with BOTH the focal x
    # and the outcome y, so adjusting for z attenuates the x->y association (a positive share to
    # decompose) — yet x keeps its own independent pull on y, so the link only PARTIALLY
    # attenuates (adjusted_r stays clearly non-zero). z is MILDLY correlated with x (low VIF, well
    # below 10), not collinear. A deterministic alternating wobble stands in for noise so the fit
    # is non-degenerate without randomness.
    # The focal x and the outcome y are associated LARGELY because both track the adjustor z:
    # x is z plus its own modest independent variance (x_indep), and y is driven MOSTLY by z plus
    # a small independent pull from x. So adjusting for z attenuates the x->y link by a visible,
    # sensible fraction (positive share) while x keeps enough of its own pull that the link only
    # PARTIALLY attenuates. x_indep gives x ~independent variance so the focal/adjustor r — and
    # thus VIF — stays comfortably under 10.
    units = list(range(24))
    rows = []
    for i in units:
        z = float(i) + (1.5 if i % 3 == 0 else -1.5)          # z carries its own structure
        x_indep = float((i * 5) % 24)                          # independent of z's ordering
        x = z + 0.5 * x_indep + (1.0 if i % 2 == 0 else -1.0)  # x mostly tracks z, some own variance
        y = 1.6 * z + 0.4 * x_indep + (1.5 if i % 4 == 0 else -1.5)  # y mostly z, modest indep pull
        rows.append({
            "unit": f"u{i:02d}",
            "outcome": _round(y),
            "focal": _round(x),
            "adjustor": _round(z),
        })

    b = BundleBuilder(
        slug="eval-fixture-decomposition",
        title="A partially-confounded association",
        dek="A synthetic decomposition fixture: the focal–outcome link attenuates only "
            "partly after adjusting for one mildly-correlated adjustor.",
        topic_tags=["eval", "synthetic"],
    )
    b.set_finding(
        "Across 24 synthetic units, the focal predictor's association with the outcome "
        "attenuates only partially after adjusting for the adjustor.")
    b.set_expectation(
        "The adjustor should account for some, but not most, of the focal–outcome association.")
    ds = b.add_fresh_dataset(
        "decomp-synthetic",
        columns=[
            {"name": "unit", "type": "string"},
            {"name": "outcome", "type": "number"},
            {"name": "focal", "type": "number"},
            {"name": "adjustor", "type": "number"},
        ],
        rows=rows,
        **_SOURCE,
    )
    b.add_decomposition_from_dataset(
        ds, outcome="outcome", focal="focal", adjustors=["adjustor"],
        log_skewed=False,
    )
    return _pin_timestamps(b.build())


def build_eta2_fixture() -> dict:
    """A `categorical_decomposition` (eta^2) badge: a continuous outcome grouped into three
    categories with clearly different group means, so eta^2 is meaningfully > 0."""
    # Three groups with separated means (low / mid / high) plus a small within-group spread so
    # the box plot is non-degenerate and eta^2 reflects real between-group variance.
    groups = {
        "low": 10.0,
        "mid": 20.0,
        "high": 30.0,
    }
    rows = []
    idx = 0
    for gname, base in groups.items():
        for j in range(8):
            # symmetric within-group spread (mean stays at `base`), small relative to the gap.
            offset = (j - 3.5) * 0.8
            rows.append({
                "unit": f"{gname}-{j}",
                "group": gname,
                "outcome": _round(base + offset),
            })
            idx += 1

    b = BundleBuilder(
        slug="eval-fixture-eta2",
        title="Three groups, three levels",
        dek="A synthetic categorical-decomposition fixture: a continuous outcome whose "
            "variance is largely accounted for by a three-way grouping.",
        topic_tags=["eval", "synthetic"],
    )
    b.set_finding(
        "Across 24 synthetic units, the three-way grouping accounts for most of the variance "
        "in the outcome.")
    b.set_expectation(
        "The grouping should account for a large share of the outcome's variance.")
    ds = b.add_fresh_dataset(
        "eta2-synthetic",
        columns=[
            {"name": "unit", "type": "string"},
            {"name": "group", "type": "string"},
            {"name": "outcome", "type": "number"},
        ],
        rows=rows,
        **_SOURCE,
    )
    b.add_categorical_decomposition_from_dataset(ds, outcome="outcome", group="group")
    return _pin_timestamps(b.build())


_FIXTURES = {
    "decomposition-fixture.json": build_decomposition_fixture,
    "eta2-fixture.json": build_eta2_fixture,
}


def main() -> int:
    import json
    for fname, builder in _FIXTURES.items():
        bundle = builder()
        path = os.path.join(_FIXTURES_DIR, fname)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
