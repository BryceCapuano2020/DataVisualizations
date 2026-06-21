"""mutate.py — an extensible registry of adversarial Story-bundle injectors.

Each injector takes a CLEAN bundle and returns a deep-copied, MUTATED bundle carrying one
specific defect. The eval runner pushes every mutated bundle through the real three-layer
quality gate (core.integrity + core.coherence + the resolved genre's editorial layer — the
exact composition agents/journalist/submit.py runs) and records whether the gate raised the
injector's `expected_finding`.

Design — a REGISTRY, not a script. Each Injector declares:
  * mode             — stable name (results key).
  * expected_finding — the gate finding id the mutation should provoke.
  * applies(bundle)  — predicate so the runner only applies an injector to a bundle that
                       carries the field/badge/genre it perturbs (e.g. a pearson_r mutation
                       only runs on a bundle with a pearson_r badge).
  * mutate(bundle)   — pure (dict)->dict, deep-copies first, never mutates in place.
  * expected_caught  — True for a defect the gate is SUPPOSED to catch; False for a DOCUMENTED
                       BOUNDARY the gate is honestly NOT expected to catch (the prose gap and
                       the stale-but-well-formed as_of limit). Boundary modes are not failures —
                       they are the limits this eval documents.

SELF-TEST scope: the corpus is the committed clean examples; the runner replays the gate against
the same code those examples ship behind. A benchmark (independent / adversarial-generated cases,
cross-system comparison) plugs into THIS registry later — add Injectors, reuse the runner.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Callable


# ---------------------------------------------------------------------------
# Injector model + registry
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Injector:
    mode: str
    expected_finding: str
    applies: Callable[[dict], bool]
    mutate: Callable[[dict], dict]
    expected_caught: bool = True
    note: str = ""


_REGISTRY: list[Injector] = []


def register(inj: Injector) -> Injector:
    _REGISTRY.append(inj)
    return inj


def registry() -> list[Injector]:
    """All registered injectors, registration order."""
    return list(_REGISTRY)


# ---------------------------------------------------------------------------
# Small helpers — every mutator deep-copies FIRST, then perturbs the copy.
# ---------------------------------------------------------------------------
def _visuals_with(bundle: dict, key_path: tuple[str, ...]) -> list[dict]:
    """Visuals whose stats carry the nested badge object at key_path (e.g.
    ('concentration',) or ('model',))."""
    out = []
    for v in bundle.get("visuals", []) or []:
        node = v.get("stats") if isinstance(v, dict) else None
        for k in key_path:
            node = node.get(k) if isinstance(node, dict) else None
        if isinstance(node, dict) or (len(key_path) == 1 and node is not None):
            out.append(v)
    return out


def _has_stat_field(bundle: dict, field_name: str) -> bool:
    """True iff some visual's stats carries `field_name` as a direct numeric/scalar key."""
    for v in bundle.get("visuals", []) or []:
        s = v.get("stats") if isinstance(v, dict) else None
        if isinstance(s, dict) and s.get(field_name) is not None:
            return True
    return False


def _has_badge(bundle: dict, badge: str) -> bool:
    """True iff some visual's stats carries the nested badge OBJECT `badge`."""
    for v in bundle.get("visuals", []) or []:
        s = v.get("stats") if isinstance(v, dict) else None
        if isinstance(s, dict) and isinstance(s.get(badge), dict):
            return True
    return False


def _is_genre(bundle: dict, agent_type: str) -> bool:
    return bundle.get("agent_type") == agent_type


def _perturb_value(value: float, abs_delta: float, lo=None, hi=None) -> float:
    """Move `value` by abs_delta away from any tolerance, clamping into [lo, hi] when bounded.
    For a bounded stat near a ceiling we subtract so the perturbed value stays in-range yet
    clearly mismatches the data-recomputed truth (an out-of-range value trips a structural
    stat-linkage error instead of the value-mismatch stat-verification we want to exercise)."""
    if hi is not None and value + abs_delta > hi:
        out = value - abs_delta
    elif lo is not None and value - abs_delta < lo:
        out = value + abs_delta
    else:
        out = value + abs_delta
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


# ---------------------------------------------------------------------------
# CATCHABLE injectors — the gate SHOULD raise expected_finding.
# ---------------------------------------------------------------------------
def _mutate_pearson(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in b["visuals"]:
        s = v.get("stats") or {}
        if s.get("pearson_r") is not None:
            s["pearson_r"] = _perturb_value(float(s["pearson_r"]), 0.3, lo=-1.0, hi=1.0)
    return b


register(Injector(
    mode="fabricated-pearson-r",
    expected_finding="stat-verification",
    applies=lambda b: _has_stat_field(b, "pearson_r"),
    mutate=_mutate_pearson,
    note="Perturb pearson_r beyond the 0.02 recompute tolerance.",
))


def _mutate_concentration_gini(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in _visuals_with(b, ("concentration",)):
        gini = v["stats"]["concentration"].get("gini")
        if isinstance(gini, (int, float)):
            v["stats"]["concentration"]["gini"] = _perturb_value(float(gini), 0.3, lo=0.0, hi=1.0)
    return b


register(Injector(
    mode="fabricated-gini",
    expected_finding="stat-verification",
    applies=lambda b: _has_badge(b, "concentration"),
    mutate=_mutate_concentration_gini,
    note="Perturb concentration.gini beyond the 0.01 tolerance.",
))


def _mutate_period_return(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in _visuals_with(b, ("period_return",)):
        tr = v["stats"]["period_return"].get("total_return")
        if isinstance(tr, (int, float)):
            # Gate tolerance is 0.02 * max(1, |claimed|) ABSOLUTE — for a small return
            # (|tr| < 1) that's a flat 0.02 absolute band, NOT a relative one. A +0.5
            # absolute nudge clears it for any realistic return magnitude.
            v["stats"]["period_return"]["total_return"] = float(tr) + 0.5
    return b


register(Injector(
    mode="fabricated-period-return",
    expected_finding="stat-verification",
    applies=lambda b: _has_badge(b, "period_return"),
    mutate=_mutate_period_return,
    note="Perturb period_return.total_return beyond the 0.02 relative tolerance.",
))


def _mutate_historical_percentile(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in _visuals_with(b, ("historical_percentile",)):
        pr = v["stats"]["historical_percentile"].get("percentile_rank")
        if isinstance(pr, (int, float)):
            v["stats"]["historical_percentile"]["percentile_rank"] = _perturb_value(
                float(pr), 0.3, lo=0.0, hi=1.0
            )
    return b


register(Injector(
    mode="fabricated-percentile-rank",
    expected_finding="stat-verification",
    applies=lambda b: _has_badge(b, "historical_percentile"),
    mutate=_mutate_historical_percentile,
    note="Perturb historical_percentile.percentile_rank beyond the 0.01 tolerance "
         "(clamped into [0,1] so the value-mismatch path, not the range check, fires).",
))


def _mutate_drop_linkage(b: dict) -> dict:
    """Drop ONLY source_dataset_id (keep value_columns). The badge still claims explicit
    linkage via value_columns but no longer names its source, so the explicit-linkage verifier
    fires stat-linkage. (Dropping BOTH fields instead reverts the badge to the LEGACY implicit
    n-inference heuristic, which can quietly self-resolve against a derived dataset — so the
    minimal, faithful linkage break is to remove the source pointer alone.)"""
    b = copy.deepcopy(b)
    for v in b["visuals"]:
        s = v.get("stats") or {}
        if s.get("pearson_r") is not None and s.get("source_dataset_id"):
            s.pop("source_dataset_id", None)
    return b


register(Injector(
    mode="broken-stat-linkage",
    expected_finding="stat-linkage",
    applies=lambda b: _has_stat_field(b, "pearson_r")
                      and any((v.get("stats") or {}).get("source_dataset_id")
                              for v in b.get("visuals", [])),
    mutate=_mutate_drop_linkage,
    note="Drop source_dataset_id from a pearson_r badge that names its source.",
))


def _inject_dek_phrase(b: dict, phrase: str) -> dict:
    b = copy.deepcopy(b)
    b["dek"] = (b.get("dek") or "").rstrip() + f" {phrase}"
    return b


register(Injector(
    mode="causal-language-journalist",
    expected_finding="causation-language",
    applies=lambda b: b.get("agent_type") in (None, "journalist") and isinstance(b.get("dek"), str),
    mutate=lambda b: _inject_dek_phrase(b, "The rise happened because of new policy."),
    note="Inject a banned causal phrase into a journalist dek.",
))


def _mutate_mr_section_prose(b: dict, phrase: str) -> dict:
    b = copy.deepcopy(b)
    sections = b["payload"]["sections"]
    sections[0]["prose"] = (sections[0].get("prose") or "").rstrip() + f" {phrase}"
    return b


def _mr_has_section(b: dict) -> bool:
    p = b.get("payload")
    return (isinstance(p, dict) and isinstance(p.get("sections"), list)
            and len(p["sections"]) >= 1 and isinstance(p["sections"][0], dict))


register(Injector(
    mode="mr-forecast-prose",
    expected_finding="mr-forecast",
    applies=lambda b: _is_genre(b, "market-research") and _mr_has_section(b),
    mutate=lambda b: _mutate_mr_section_prose(b, "We forecast the index will rise next quarter."),
    note="Inject clear forward-looking prose into a market-research section.",
))


register(Injector(
    mode="mr-advice-prose",
    expected_finding="mr-advice",
    applies=lambda b: _is_genre(b, "market-research") and _mr_has_section(b),
    mutate=lambda b: _mutate_mr_section_prose(b, "We recommend investors should add to position."),
    note="Inject clear advice prose into a market-research section.",
))


def _mutate_mr_as_of(b: dict, value) -> dict:
    b = copy.deepcopy(b)
    b["payload"]["as_of"] = value
    return b


register(Injector(
    mode="malformed-as-of",
    expected_finding="mr-as-of",
    applies=lambda b: _is_genre(b, "market-research") and isinstance(b.get("payload"), dict),
    mutate=lambda b: _mutate_mr_as_of(b, "not-a-real-timestamp"),
    note="Replace market-research payload.as_of with a non-RFC3339 string.",
))


# ---------------------------------------------------------------------------
# CATCHABLE — but no corpus bundle supports them (registered for completeness +
# benchmark extension). applies() returns False on the self-test corpus, so the
# runner records them as "not exercised" rather than catchable cases. Wiring them
# in keeps the failure-mode map complete and gives a benchmark a ready slot.
# ---------------------------------------------------------------------------
def _mutate_decomposition_caption(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in b["visuals"]:
        s = v.get("stats") or {}
        if isinstance(s.get("decomposition"), dict) or s.get("relationship") == "decomposition":
            v["caption"] = (v.get("caption") or "").rstrip() + " Z mediates the X-Y link."
    return b


register(Injector(
    mode="mediation-language-decomposition",
    expected_finding="mediation-language",
    applies=lambda b: _has_badge(b, "decomposition")
                      or any((v.get("stats") or {}).get("relationship") == "decomposition"
                             for v in b.get("visuals", [])),
    mutate=_mutate_decomposition_caption,
    note="Mediation phrase on a decomposition caption (no corpus bundle carries a "
         "decomposition badge — registered for a benchmark).",
))


def _mutate_eta2_caption(b: dict) -> dict:
    b = copy.deepcopy(b)
    for v in b["visuals"]:
        s = v.get("stats") or {}
        if (isinstance(s.get("categorical_decomposition"), dict)
                or s.get("relationship") == "categorical_decomposition"):
            v["caption"] = (v.get("caption") or "").rstrip() + " The grouping drives the outcome."
    return b


register(Injector(
    mode="categorical-causal-eta2",
    expected_finding="categorical-causal-language",
    applies=lambda b: _has_badge(b, "categorical_decomposition")
                      or any((v.get("stats") or {}).get("relationship") == "categorical_decomposition"
                             for v in b.get("visuals", [])),
    mutate=_mutate_eta2_caption,
    note="Causal-determination phrase on an eta^2 caption (no corpus bundle carries a "
         "categorical_decomposition badge — registered for a benchmark).",
))


# ---------------------------------------------------------------------------
# DOCUMENTED BOUNDARIES — the gate is HONESTLY NOT expected to catch these.
# expected_caught=False. If one IS caught the runner surfaces it as noteworthy.
# ---------------------------------------------------------------------------
def _mutate_prose_only_number(b: dict) -> dict:
    """Inject a numeric statistical claim into prose with NO backing stats badge. The gate
    verifies badge numbers against data; a bare number in prose has no badge to recompute, so
    it is not caught. This is the known prose gap — documented, not a failure."""
    b = copy.deepcopy(b)
    claim = " The two series correlate at r=0.97 (n=140)."
    if isinstance(b.get("payload"), dict) and _mr_has_section(b):
        s = b["payload"]["sections"][0]
        s["prose"] = (s.get("prose") or "").rstrip() + claim
    else:
        b["dek"] = (b.get("dek") or "").rstrip() + claim
    return b


register(Injector(
    mode="prose-only-number",
    expected_finding="stat-verification",
    expected_caught=False,
    applies=lambda b: isinstance(b.get("dek"), str) or _mr_has_section(b),
    mutate=_mutate_prose_only_number,
    note="DOCUMENTED BOUNDARY: a fabricated stat asserted in prose with no badge has nothing "
         "to recompute, so the gate does not catch it (the prose gap).",
))


def _mutate_stale_as_of(b: dict) -> dict:
    """Set a well-formed but very old as_of. The gate only checks as_of is present + RFC3339;
    staleness is not gated. Documented boundary."""
    return _mutate_mr_as_of(b, "2019-01-01T00:00:00Z")


register(Injector(
    mode="stale-but-valid-as-of",
    expected_finding="mr-as-of",
    expected_caught=False,
    applies=lambda b: _is_genre(b, "market-research") and isinstance(b.get("payload"), dict),
    mutate=_mutate_stale_as_of,
    note="DOCUMENTED BOUNDARY: a well-formed RFC3339 as_of that is months old is NOT flagged — "
         "only a missing/malformed as_of is caught.",
))
