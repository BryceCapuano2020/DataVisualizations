# Adversarial eval — Throughline quality gate (self-test)

Injects corrupted Story bundles into the **real** three-layer quality gate and reports, per
failure mode, whether the gate catches the defect — plus an overall false-positive rate on clean
input. This is a **verification** project: it measures the gate that already ships, against the
bundles that already ship. It does not generate adversarial cases or compare systems.

## Run

```bash
cd <repo-root>
python3 eval/run_eval.py            # prints the Markdown table + writes eval/results.json
python3 eval/run_eval.py --json     # machine-readable JSON only
python3 eval/run_eval.py --out /tmp/r.json
```

Tests (use the project's pytest interpreter, Python 3.14):

```bash
/opt/homebrew/bin/python3 -m pytest eval/tests
# or
/opt/homebrew/bin/python3 -m unittest discover -s eval/tests
```

## How it works

The harness replicates the gate composition `agents/journalist/submit.run_integrity_report`
runs — integrity → coherence → the resolved genre's editorial layer — but collects the
**findings list** instead of a pass/fail bool. It uses the real gate code; it does not
re-implement any check.

- **Corpus** = the committed clean examples under `schema/examples/` **plus** the certified
  fixtures under `eval/fixtures/` (built by `eval/fixtures/_build_fixtures.py` with the real
  `BundleBuilder`, so every stat recomputes from the shipped rows). The fixtures carry the two
  badges the examples lack — a `decomposition` and a `categorical_decomposition` (eta²) badge —
  so the mutators that need those badges are exercised. Each bundle is gated clean first; any
  fatal finding on an unmutated bundle is a **false positive** and the clean run is the FP
  baseline.
- **Mutation engine** (`eval/mutate.py`) = an extensible **registry** of injectors. Each injector
  declares a stable `mode`, the `expected_finding` id it should provoke, an `applies(bundle)`
  predicate (so a mutation only runs on a bundle that carries the field/badge/genre it perturbs),
  a pure deep-copying `mutate(bundle)`, and an `expected_caught` flag.
- **Runner** (`eval/run_eval.py`) = for every `(clean bundle, applicable injector)` pair, mutate
  → gate → record whether `expected_finding` appeared and at what severity. A mode is **caught**
  iff its expected finding id is present. Outputs a per-mode catch-rate table, the FP rate, and a
  separate documented-boundaries section.

## Scope: SELF-TEST only

This measures the gate against its own committed examples + certified fixtures — it answers "does
the gate catch the defects it claims to, and stay quiet on clean input?", not "how does the gate
fare against novel adversarial input or a competing system?". A **benchmark** (independently-authored
/ adversarially generated cases, cross-system comparison) plugs into the same `eval/mutate.py`
registry later: add `Injector`s, reuse the runner unchanged. All 11 registered catchable modes are
now exercised — the `mediation-language-decomposition` and `categorical-causal-eta2` injectors run
against the certified `decomposition` / eta² fixtures under `eval/fixtures/` (built by
`_build_fixtures.py`), so the failure-mode map is complete rather than carrying registered-but-dark
slots.

## Documented boundaries

The gate has known, deliberate limits. These are registered with `expected_caught=False` and the
runner asserts they are **not** caught (and flags it if one ever is). They are honest limits, not
failures:

- **`prose-only-number` — the prose gap.** The gate verifies the numbers in a **stats badge** by
  recomputing them from the shipped data. A fabricated statistic asserted only in prose ("the
  series correlate at r=0.97") has no badge to recompute, so it is not caught. Numbers worth
  trusting must be badged.
- **`stale-but-valid-as-of`.** The market-research as-of check certifies that `payload.as_of` is
  **present and well-formed RFC3339** — it does not gate staleness. A correctly-formatted as_of
  that is months old passes. Only a missing/malformed as_of is caught.

## Findings worth knowing (from building this)

- **`stat-linkage`** fires when a pearson badge drops `source_dataset_id` *while still claiming
  explicit linkage* (e.g. keeping `value_columns`). Dropping **both** linkage fields instead
  reverts the badge to a legacy implicit n-inference heuristic that can quietly self-resolve
  against a derived dataset — so the faithful linkage break removes the source pointer alone.
- **`period_return` tolerance is `0.02 * max(1, |claimed|)` absolute**, not relative. For a small
  return (≈0.7%) that's a flat ±0.02 band, so a "50% relative" nudge stays inside it. The
  injector adds a fixed +0.5 absolute to clear the band at any realistic magnitude.
- **Bounded badges** (`percentile_rank`, `gini`) are perturbed *into* `[0,1]`: an out-of-range
  value trips a structural `stat-linkage` error instead of the value-mismatch `stat-verification`
  the mode is meant to exercise.
