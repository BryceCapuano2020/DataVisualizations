#!/usr/bin/env python3
"""run_eval.py — adversarial self-test of the Throughline three-layer quality gate.

WHAT IT DOES
  1. Loads the committed CLEAN corpus (schema/examples/*.json). Runs the REAL composed gate on
     each unmutated bundle — any fatal finding on a clean bundle is a FALSE POSITIVE, and the
     clean run is the false-positive baseline.
  2. For every (clean bundle, applicable injector) pair from eval/mutate.py, deep-copies the
     bundle, applies the mutation, runs the gate, and records whether the injector's
     expected_finding appeared (and at what severity). A mode is CAUGHT iff its expected finding
     id is present.
  3. Aggregates: per-mode catch-rate, an overall false-positive rate, and a separate
     DOCUMENTED-BOUNDARIES section for the expected_caught=False modes (assert they are NOT
     caught; if one IS, surface it).

THE GATE — replicated EXACTLY as agents/journalist/submit.run_integrity_report composes it
(integrity -> coherence -> the resolved genre's editorial layer), but collecting the FINDINGS
list rather than a pass/fail bool. Real gate code; no duplication of the checks themselves.

Run from the repo root:  python3 eval/run_eval.py [--json] [--out PATH]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from collections import defaultdict

# Make the repo root importable so `from core import ...` / `import agents...` resolve when this
# entrypoint runs as `python3 eval/run_eval.py` (mirrors submit.py's sys.path bootstrap).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import integrity, coherence
from core import genre as genre_core

# Register the known genres so genre_core.resolve() finds the editorial hooks (side-effect
# imports, exactly as submit.py does).
import agents.journalist.genre        # noqa: F401
import agents.market_research.genre   # noqa: F401
import agents.industry_forecaster.genre  # noqa: F401

from eval import mutate

_EXAMPLES_DIR = os.path.join(_REPO_ROOT, "schema", "examples")
_CORPUS_FILES = [
    "example-story.json",
    "example-story-annotated.json",
    "market-research-explainer.json",
    "industry-forecaster-story.json",
    "map-comparison-story.json",
]
# Certified eval fixtures (built by eval/fixtures/_build_fixtures.py with the real
# BundleBuilder, so every stat recomputes from the shipped rows). They carry badges the
# committed schema/examples lack — a `decomposition` and a `categorical_decomposition`
# (eta^2) badge — so the two registered mutators that need those badges get exercised.
_FIXTURES_DIR = os.path.join(_REPO_ROOT, "eval", "fixtures")
_DEFAULT_OUT = os.path.join(_REPO_ROOT, "eval", "results.json")

# Non-bundle artifacts that legitimately live alongside the story fixtures in eval/fixtures/ but
# are NOT corpus bundles. recompute_parity.json is the TS<->Python recompute-parity fixture (a LIST
# of {fn, args, expected} cases emitted by gen_recompute_parity.py) consumed by the frontend parity
# test — not a Story. Excluding it keeps the corpus story-bundles-only; feeding its list shape into
# the gate is what crashed eval setUpClass with `'list' object has no attribute 'get'`.
_NON_BUNDLE_FIXTURES = {"recompute_parity.json"}


# ---------------------------------------------------------------------------
# The composed gate — EXACT composition from submit.run_integrity_report, returning findings.
# ---------------------------------------------------------------------------
def run_gate(bundle: dict) -> list:
    """Run the full three-layer gate and return the list of Findings (not a bool)."""
    findings = integrity.run_integrity_checks(bundle)
    findings += coherence.run_coherence_checks(bundle)
    genre = genre_core.resolve(bundle.get("agent_type") if isinstance(bundle, dict) else None)
    if genre.editorial_checks is not None:
        findings += genre.editorial_checks(bundle, integrity.Finding)
    return findings


def load_corpus() -> dict[str, dict]:
    """The clean corpus: the committed schema/examples bundles PLUS the certified
    eval/fixtures/*.json. Fixtures are keyed by their basename and gated exactly like the
    examples — each must pass the full gate clean (zero fatal) to keep the FP baseline at 0."""
    corpus = {}
    for fname in _CORPUS_FILES:
        path = os.path.join(_EXAMPLES_DIR, fname)
        with open(path, "r", encoding="utf-8") as f:
            corpus[fname] = json.load(f)
    for path in sorted(glob.glob(os.path.join(_FIXTURES_DIR, "*.json"))):
        name = os.path.basename(path)
        if name in _NON_BUNDLE_FIXTURES:
            continue
        with open(path, "r", encoding="utf-8") as f:
            bundle = json.load(f)
        # Clear guard: a corpus bundle is always a Story OBJECT. A non-dict fixture here is either a
        # known non-bundle artifact (excluded above) or a genuinely malformed bundle — fail loudly
        # rather than silently feed a non-bundle into the gate.
        if not isinstance(bundle, dict):
            raise TypeError(
                f"eval fixture {name!r} is a {type(bundle).__name__}, not a Story-bundle object. "
                f"If it is a non-bundle artifact, add it to _NON_BUNDLE_FIXTURES; otherwise fix the file."
            )
        corpus[name] = bundle
    return corpus


# ---------------------------------------------------------------------------
# Eval
# ---------------------------------------------------------------------------
def evaluate(corpus: dict[str, dict]) -> dict:
    # --- false-positive baseline: gate every CLEAN bundle ---
    clean = {}
    fatal_clean = []
    for name, bundle in corpus.items():
        findings = run_gate(bundle)
        fatals = [f for f in findings if f.is_fatal(strict=False)]
        clean[name] = {
            "fatal": [f.check for f in fatals],
            "findings": [f.check for f in findings],
        }
        if fatals:
            fatal_clean.append(name)

    fp_rate = (len(fatal_clean) / len(corpus)) if corpus else 0.0
    clean_corpus = [n for n in corpus if n not in fatal_clean]  # FP baseline must hold

    # --- per-mode adversarial runs over the clean corpus ---
    per_mode = {}
    boundaries = {}
    for inj in mutate.registry():
        cases = []
        for name in clean_corpus:
            bundle = corpus[name]
            if not inj.applies(bundle):
                continue
            mutated = inj.mutate(bundle)
            findings = run_gate(mutated)
            checks = [f.check for f in findings]
            hit = inj.expected_finding in checks
            severities = sorted({f.severity for f in findings if f.check == inj.expected_finding})
            cases.append({
                "bundle": name,
                "caught": hit,
                "severity": severities,
            })

        n_cases = len(cases)
        n_caught = sum(1 for c in cases if c["caught"])
        severities = sorted({s for c in cases for s in c["severity"]})
        record = {
            "expected_finding": inj.expected_finding,
            "expected_caught": inj.expected_caught,
            "cases": n_cases,
            "caught": n_caught,
            "catch_rate": (n_caught / n_cases) if n_cases else None,
            "severity": severities,
            "note": inj.note,
            "detail": cases,
        }
        if inj.expected_caught:
            per_mode[inj.mode] = record
        else:
            # Documented boundary: assert it is NOT caught. Caught-here is noteworthy.
            record["unexpectedly_caught"] = n_caught > 0
            boundaries[inj.mode] = record

    return {
        "corpus_size": len(corpus),
        "clean_baseline": clean,
        "false_positive": {
            "fatal_clean_bundles": fatal_clean,
            "rate": fp_rate,
        },
        "modes": per_mode,
        "boundaries": boundaries,
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _rate_str(r) -> str:
    return "n/a" if r is None else f"{r * 100:.0f}%"


def render_markdown(results: dict) -> str:
    lines = []
    lines.append("# Throughline gate — adversarial self-test")
    lines.append("")
    lines.append(f"Corpus: {results['corpus_size']} clean committed bundles.")
    lines.append("")

    lines.append("## Catch-rate per failure mode")
    lines.append("")
    lines.append("| failure mode | expected finding | cases | caught | catch-rate | severity |")
    lines.append("|---|---|---:|---:|---:|---|")
    not_exercised = []
    for mode, r in results["modes"].items():
        if r["cases"] == 0:
            not_exercised.append((mode, r))
            continue
        sev = ", ".join(r["severity"]) or "-"
        lines.append(
            f"| {mode} | {r['expected_finding']} | {r['cases']} | {r['caught']} "
            f"| {_rate_str(r['catch_rate'])} | {sev} |"
        )
    lines.append("")

    fp = results["false_positive"]
    lines.append(f"**Overall false-positive rate:** {_rate_str(fp['rate'])} "
                 f"({len(fp['fatal_clean_bundles'])}/{results['corpus_size']} clean bundles emitted a fatal finding).")
    if fp["fatal_clean_bundles"]:
        lines.append("")
        lines.append(f"Clean bundles that emitted a fatal finding: {', '.join(fp['fatal_clean_bundles'])}")
    lines.append("")

    if not_exercised:
        lines.append("## Registered but not exercised (no corpus bundle supports them)")
        lines.append("")
        for mode, r in not_exercised:
            lines.append(f"- `{mode}` (expects `{r['expected_finding']}`) — {r['note']}")
        lines.append("")

    lines.append("## Documented boundaries (expected NOT caught)")
    lines.append("")
    lines.append("| boundary mode | cases | caught | NOT-caught (as expected) |")
    lines.append("|---|---:|---:|---|")
    for mode, r in results["boundaries"].items():
        ok = "yes" if not r["unexpectedly_caught"] else "NO — UNEXPECTEDLY CAUGHT"
        lines.append(f"| {mode} | {r['cases']} | {r['caught']} | {ok} |")
    lines.append("")
    for mode, r in results["boundaries"].items():
        lines.append(f"- `{mode}`: {r['note']}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Adversarial self-test of the Throughline gate.")
    parser.add_argument("--json", action="store_true", help="Print results JSON only (no table).")
    parser.add_argument("--out", default=_DEFAULT_OUT, help="Path to write machine-readable results.json.")
    args = parser.parse_args()

    corpus = load_corpus()
    results = evaluate(corpus)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, sort_keys=True)
        f.write("\n")

    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True))
    else:
        print(render_markdown(results))
        print(f"\nWrote machine-readable results to {args.out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
