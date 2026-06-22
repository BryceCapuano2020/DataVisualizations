#!/usr/bin/env python3
"""bake_verdicts.py — bake the REAL gate's verdicts into a static JSON artifact.

The Throughline quality gate (core.integrity + core.coherence + the resolved genre's
editorial layer) is deterministic: it recomputes every shipped statistic from the shipped
rows and rejects mismatches. This script runs that EXACT composed gate (reusing
eval/run_eval.run_gate and the eval/mutate.py attack registry — NO gate logic reimplemented
here) over each curated story bundle, both clean and under every applicable injected attack,
and serialises the genuine Finding output so the frontend can replay real verdicts offline
with zero runtime cost.

Output: frontend/src/content/verdicts.json — committed, shipped demo data. Shape:

    {
      "generated_by": "eval/bake_verdicts.py",
      "gate": "core.integrity + core.coherence + genre editorial (submit-path composition)",
      "stories": [
        {
          "story_id", "slug", "agent_type", "title",
          "clean": { "verdict": "clean"|"rejected", "findings": [Finding...] },
          "attacks": [
            {
              "mode", "label", "expected_finding", "expected_caught",
              "verdict": "rejected"|"clean",
              "target": { "visual_id", "visual_title", "where" } | null,
              "claimed", "recomputed",          # when a stat finding exposes them
              "findings": [ { check, severity, message, where } ... ]
            }, ...
          ]
        }, ...
      ]
    }

Run from the repo root:  /opt/homebrew/bin/python3 eval/bake_verdicts.py
Stdlib only (the gate is stdlib).
"""

from __future__ import annotations

import json
import os
import re
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Reuse the eval harness: run_gate is the EXACT submit-path 3-layer composition, load_corpus
# is the curated clean corpus, mutate.registry() is the fixed attack set. No gate duplication.
from eval.run_eval import run_gate, load_corpus
from eval import mutate

_OUT = os.path.join(_REPO_ROOT, "frontend", "src", "content", "verdicts.json")

# Human labels for the registry modes (UI copy; falls back to the mode name).
_LABELS = {
    "fabricated-pearson-r": "Fabricated correlation (Pearson r)",
    "fabricated-gini": "Fabricated concentration (Gini)",
    "fabricated-period-return": "Fabricated period return",
    "fabricated-percentile-rank": "Fabricated historical percentile",
    "broken-stat-linkage": "Broken statistic linkage (no source)",
    "causal-language-journalist": "Banned causal language in dek",
    "mr-forecast-prose": "Forward-looking prose in a market explainer",
    "mr-advice-prose": "Investment advice in a market explainer",
    "malformed-as-of": "Malformed as-of timestamp",
    "mediation-language-decomposition": "Mediation language on a decomposition",
    "categorical-causal-eta2": "Causal language on an eta-squared grouping",
    "prose-only-number": "Fabricated number asserted only in prose (boundary)",
    "stale-but-valid-as-of": "Stale but well-formed as-of (boundary)",
}

# Pull "claimed=X ... actual=Y" out of a stat-verification message. The integrity gate writes
# the recomputed truth into the message text (signed 4dp); these patterns harvest it for the UI
# without re-running any math. Patterns are tried in order; first match wins.
_CLAIMED_RE = re.compile(r"=\s*([+-]?\d+(?:\.\d+)?)\b")
_ACTUAL_RE = re.compile(r"actual(?:\s+\w+)?\s*[=:]?\s*([+-]?\d+(?:\.\d+)?)", re.IGNORECASE)
_RECOMP_RE = re.compile(r"recomputed[^=]*=\s*([+-]?\d+(?:\.\d+)?)", re.IGNORECASE)
_WHERE_IDX_RE = re.compile(r"visuals\[(\d+)\]")


def _story_meta(bundle: dict) -> dict:
    return {
        "story_id": bundle.get("id") or bundle.get("slug"),
        "slug": bundle.get("slug"),
        "agent_type": bundle.get("agent_type") or "journalist",
        "title": bundle.get("hed") or bundle.get("title") or bundle.get("slug"),
    }


def _resolve_target(bundle: dict, where: str) -> dict | None:
    """Map a finding's `where` (e.g. 'visuals[1].stats') to the targeted visual's id/title."""
    if not where:
        return None
    m = _WHERE_IDX_RE.search(where)
    if not m:
        return {"visual_id": None, "visual_title": None, "where": where}
    idx = int(m.group(1))
    visuals = bundle.get("visuals") or []
    v = visuals[idx] if 0 <= idx < len(visuals) else {}
    return {
        "visual_id": v.get("id"),
        "visual_title": v.get("title") or v.get("caption"),
        "where": where,
    }


def _extract_values(message: str) -> tuple:
    """Best-effort (claimed, recomputed) extraction from a stat finding's message; both may be
    None when the finding doesn't expose numbers (e.g. linkage/prose findings)."""
    actual = _ACTUAL_RE.search(message) or _RECOMP_RE.search(message)
    recomputed = actual.group(1) if actual else None
    claimed = None
    first = _CLAIMED_RE.search(message)
    if first and (not actual or first.start() < actual.start()):
        claimed = first.group(1)
    return claimed, recomputed


def _serialize_finding(f) -> dict:
    return {"check": f.check, "severity": f.severity, "message": f.message, "where": f.where}


def _verdict(findings) -> str:
    return "rejected" if any(f.is_fatal(strict=False) for f in findings) else "clean"


def bake() -> dict:
    corpus = load_corpus()
    stories = []
    for name, bundle in corpus.items():
        meta = _story_meta(bundle)

        clean_findings = run_gate(bundle)
        clean = {
            "verdict": _verdict(clean_findings),
            "findings": [_serialize_finding(f) for f in clean_findings],
        }

        attacks = []
        for inj in mutate.registry():
            if not inj.applies(bundle):
                continue
            findings = run_gate(inj.mutate(bundle))
            # Locate the finding the attack is meant to provoke (for target/values context).
            primary = next((f for f in findings if f.check == inj.expected_finding), None)
            target = _resolve_target(bundle, primary.where) if primary else None
            claimed, recomputed = _extract_values(primary.message) if primary else (None, None)
            attacks.append({
                "mode": inj.mode,
                "label": _LABELS.get(inj.mode, inj.mode),
                "expected_finding": inj.expected_finding,
                "expected_caught": inj.expected_caught,
                "caught": primary is not None,
                "verdict": _verdict(findings),
                "target": target,
                "claimed": claimed,
                "recomputed": recomputed,
                "findings": [_serialize_finding(f) for f in findings],
            })

        stories.append({**meta, "source_bundle": name, "clean": clean, "attacks": attacks})

    return {
        "generated_by": "eval/bake_verdicts.py",
        "gate": "core.integrity + core.coherence + genre editorial (submit-path composition)",
        "note": "Genuine deterministic gate output, baked offline for zero-cost UI replay. "
                "Do not hand-edit — regenerate via eval/bake_verdicts.py.",
        "stories": stories,
    }


def main() -> int:
    artifact = bake()
    os.makedirs(os.path.dirname(_OUT), exist_ok=True)
    with open(_OUT, "w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=2, sort_keys=False)
        fh.write("\n")
    n_attacks = sum(len(s["attacks"]) for s in artifact["stories"])
    print(f"Wrote {_OUT}")
    print(f"  stories: {len(artifact['stories'])}  baked attacks: {n_attacks}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
