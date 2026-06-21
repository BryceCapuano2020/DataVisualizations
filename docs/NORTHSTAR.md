# North Star

> **Throughline is a certification layer for untrusted-AI analytical output. Journalism is genre one.**

This document states the lofty-but-achievable version of the project, and — because this is a
verification project — states it scoped exactly as tightly as the gate actually is. The one project
that cannot afford to overclaim is the one whose entire premise is *"I don't let an AI overclaim."*
So the open edges below are named, not buried.

---

## The missing primitive

Every "AI analyst" — every agent that hands a number to a decision-maker — has the same unsolved
problem: **you cannot ship a statistic that might be hallucinated.** The industry's current answers
are "a human checks it" or "we trust the model." Neither scales, and neither is independent of the
thing that produced the number.

The real answer is a **deterministic recompute-or-reject gate**: an independent verifier that takes
an agent's claims *and the rows behind them*, re-derives every load-bearing number from those rows,
and rejects anything it cannot reproduce — plus anything that overclaims cause, forecasts, or asserts
a number with no source. Almost no one is building this. That absence is the position Throughline
takes.

**Why independence is the whole point.** A verifier's value is that it is *not* the generator — the
same reason an auditor is not the company and a compiler is not the programmer. A model checking its
own output inherits its own blind spots. A deterministic gate, model-independent by construction,
does not. That independence is the durable property; it is what makes this a layer in the stack
rather than a feature of one vendor's model.

---

## What is already true (the ground this stands on)

This vision is achievable because the load-bearing pieces already exist and are test-backed:

- **Recompute-or-reject works today.** `core/integrity.py` re-runs the same deterministic math cores
  from `catalog/derive.py` that built each statistic, on the exact rows shipped in the bundle. A
  fabricated `r`, `β`, `R²`, Gini, return, or percentile is fatal by construction — not by prompting.
- **The verifier is already decoupled from the application.** `core/` is import-clean of `agents/*`;
  the gate is genre-blind. The genre registry (`core/genre.py` + four seams) is, in effect, the
  extension API a second consumer would adopt. The architecture already treats the verifier as the
  product and journalism as a demo of it.
- **Provenance re-fetch is partially closed.** `catalog/reverify.py` re-fetches each root source and
  diffs a SHA-256 fingerprint of the raw bytes against the one stamped at ingest — turning
  "recomputed from shipped rows" into "recomputed *and* re-fetched against source," at the byte level.
- **The honest primitive, stated precisely:** Throughline verifies **structured statistical claims**
  (a known menu of recomputable devices — correlation, multivariate/VIF, typology, change-point,
  fixed-effects, decomposition, eta², concentration, return, percentile) **recomputed from the tidy
  rows shipped with them**, and rejects mismatch, causal overclaim, and unsourced numbers. That is
  narrower than "verify any number an AI emits" — and still a strong, mostly-unoccupied position.

---

## The lofty version: three ways to own it

Each reuses work already planned. None is net-new busywork.

### 1. Own the primitive — ship the verifier, not just the app
Extract the recompute gate plus the Story-bundle contract into something any LLM-analytics pipeline
can adopt: feed it an agent's claims and the rows, get back certified-or-rejected. The genre registry
becomes the public extension API. *Sequencing note:* the seam already exists, so this is packaging,
not a rewrite — which is exactly why it should stay **internal until external demand pulls for it.**
Stabilizing a public API for a library nobody has asked for is the trap; the seam is the asset, and
it costs nothing to keep it ready.

### 2. Own the problem — turn the eval into a benchmark
The adversarial eval (catch-rate / false-positive-rate over injected failure modes) is the seed of a
public **benchmark for how well any system catches hallucinated or overclaimed statistics in
LLM-generated analysis.** Benchmarks define and own a problem; they get cited and attract
contributors. The honest gap to close: the eval tests *our* gate; a benchmark tests *the problem
across systems*. A credible benchmark needs cases generated **independently of the defense** (ideally
an adversarial agent genuinely trying to evade) and a **comparison axis** (run raw model-as-analyst
and other approaches through the same cases). Build the eval harness as the seed of that from day one,
not as a self-graded test. **This is the moat** — the verifier code is replicable; owning the
problem's definition is not.

### 3. Own the proof — run it for real
A continuously operating outlet that publishes verified stories and builds an audience is living
proof: *"every statistic is machine-verified before it can publish."* The discipline: the journalist
mandate is **earn the surprise**, and surprising true findings do not arrive on a schedule. Run it
**curated / demand-triggered, never on a volume quota** — cadence pressure would publish obvious
stories to hit a number and dilute the one thing that makes the outlet worth watching.

---

## The technical ceiling (named open edges)

Today the gate verifies *internal consistency*: shipped numbers against shipped rows. The frontier,
stated as open problems rather than implied as solved:

- **The prose-number gap.** Only numbers expressed as structured badges are recomputed; a statistic
  stated only in prose is not. This is the honest boundary (and the obvious evasion path). Closing it
  well is hard — knowing *which* numerals in prose are load-bearing claims is near-NLP-complete — so
  the near-term move is to *bound and document* it, not to fail every numeral.
- **Value-level provenance.** Re-fetch fingerprinting proves the bytes still match; it does not yet
  re-derive the statistic from freshly re-fetched data. The full loop is re-fetch → re-parse →
  re-recompute.
- **Adversarial robustness.** The gate catches *naive* corruption (a flipped sign), not an agent that
  knows the rules and games them (e.g. smuggling a true-but-misleading claim that recomputes clean, or
  routing it through prose to dodge the badge requirement). **Verifying the output of an untrusted,
  capable system is scalable oversight in miniature — alignment-adjacent — and making the verifier
  robust to an active evader is the most interesting open problem here.** Stating it as open is more
  credible than implying it is solved.
- **Batch → service.** Today the pipeline is hand-triggered and batch. A real-time verification
  service that certifies a claim in the loop is plumbing, deferred until the value above is proven.

---

## What we are actually committing to

Not "drop everything and raise." The **minimum big version** — which keeps the startup door ajar at
roughly the cost of work already planned — is:

1. **Reframe the thesis** to the primitive (this document; top of the README) — cheap, commits to
   nothing, makes every existing piece legible as toward-a-position rather than toward-an-app.
2. **Build the eval harness *as a benchmark*** — independent cases, false-positive rate as a
   first-class axis, structured so other systems plug in. Owns the problem and ships the credibility
   number in one move.
3. **Keep one genre running, curated not cron** — living proof, quality-gated.
4. **Defer** library packaging and the real-time service until something external pulls for them. The
   seam staying internal costs nothing and keeps the option open.

The through-line of the North Star: **redirect the work already planned toward claiming a problem
instead of polishing an app** — and hold the same honesty standard for this vision that the gate
holds for every number it certifies.
