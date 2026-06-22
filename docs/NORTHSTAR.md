# North Star

> **A hosted, interactive proof that an AI cannot sneak a fabricated number past a deterministic gate — graspable in under a minute, by anyone, at near-zero hosting cost.**

This document states what the project is *for* and the one build that gets it there. It is scoped as
tightly as the gate itself, because the project whose entire premise is *"I don't let an AI overclaim"*
cannot afford to overclaim about itself.

---

## The goal

This is a **portfolio piece for AI-engineering job applications.** Every decision below serves three
constraints, in priority order:

1. **Impressive in under a minute — to both audiences.** A non-technical viewer must *feel* the wow
   without explanation; a technical reviewer must be able to lean in and find real engineering.
2. **Cheap to host, forever.** It will run as a public site with a handful of pre-written stories. A
   visitor must cost essentially nothing — no per-visit LLM calls, no heavy backend, ideally static.
3. **Undeniably real.** Nothing faked or hand-waved. The thing that impresses must be the thing that
   actually runs.

---

## The core insight (why this works)

**The verification gate is deterministic — pure stdlib math, no model.** Recomputing a Pearson r, a
Gini, or a regression from the shipped rows is just arithmetic. That single fact collapses the goal's
hardest tensions into one property:

- **The moat and the cost constraint are the same thing.** What makes the project special (a
  recompute-or-reject verifier, not a probabilistic "looks right to me" detector) is *also* what makes
  it free to host and infinitely interactive. Determinism means every interaction is replayable in the
  browser at zero marginal cost.
- **The LLM runs exactly once — offline, at authoring time.** Generating a story burns tokens on the
  developer's machine, once. The hosted site is 100% deterministic *replay + recompute*. No visitor
  ever triggers a model call.

This is the line to say in an interview: *"My differentiator is deterministic, so the demo costs
nothing, never rate-limits, and can't be faked — the math either reproduces or it doesn't."*

---

## What we are building: an interactive verification layer

Every load-bearing number in a published story becomes a **live, tamperable object.** Three depths,
each aimed at a different viewer, all LLM-free:

### Depth 1 — Tamper studio (the <60s hook, for everyone)
A slider/lever on a real chart: *Inflate the correlation · Flip the sign · Fabricate the Gini.* Drag
it and three things happen in sequence:
1. **The chart lies with you** — the regression line visibly snaps steeper, points migrate. The
   deception is *shown*, not described.
2. **The gate recomputes** from the rows (a brief scan over the data).
3. **The verdict slams** — a red **REJECTED** stamp, the real `Finding` message
   (`actual r=+0.13, |Δ|=0.72 > tol 0.02`), and the line snaps back to the truth. A "lies caught"
   counter ticks up.

"I cheated and it caught me" lands in five seconds, with no prose required.

### Depth 2 — Recompute-it-yourself (the credibility layer, for technical viewers)
Click any number and it expands: the actual rows light up, the math steps through (mean → covariance →
r), the value reproduces, and the tolerance + verdict show. "Show your work," made interactive. This is
where a technical reviewer confirms the verifier is genuine, not decorative.

### Depth 3 — Find-the-limit (the sophistication flourish, for technical viewers)
Let a visitor try to route a false claim through **prose** and discover the gate *honestly cannot* catch
it — surfacing the project's own documented boundary. A candidate who ships a verifier that says "here is
exactly where I stop working" reads as far more credible than a wall of green checkmarks. Honesty about
the boundary *is* the senior-engineer signal.

### Optional — vs. the industry (the contrast narrative, zero runtime cost)
Run an LLM-as-judge **once, offline**, over the same tampered cases; cache its hedged "~71% maybe?"
responses; replay them (labeled *recorded*) beside the crisp deterministic verdict. The entire field
ships probabilistic detection; this column shows, live, why recompute is categorically different.

---

## Architecture (cheap, static, honest)

The recompute must be both **real** and **free to serve**. We get both by splitting it:

- **Bake the scripted verdicts.** Run the *actual* Python gate (`run_integrity_checks`) offline over
  the curated stories and a fixed set of attacks; ship the genuine `Finding` output as static JSON. The
  flagship demo is instant, free, and honestly the gate's own output.
- **Port the tiny cores to the client.** The pure math behind free-form sliders (Pearson, Gini — ~10
  lines each) runs in-browser as TypeScript, so live tampering recomputes with no backend. A test
  asserts the TS cores match the Python source of truth on shared fixtures, so the port cannot silently
  drift.
- **Net: a static site.** No database, no per-visit backend, no LLM at runtime. Cheap to host, always
  up, infinitely scalable — *because* it is deterministic.

---

## Why this is impressive (the engineering substance)

The interaction is the surface; the substance underneath is what a technical reviewer is meant to find:

- **Recompute-or-reject, not detect-and-score.** `core/integrity.py` re-runs the *same* deterministic
  cores from `catalog/derive.py` that built each statistic, on the exact shipped rows. A fabricated r,
  β, R², Gini, return, or percentile is fatal *by construction* — and an *unverifiable* claim is fatal
  too, so you cannot dodge by deleting the evidence.
- **The verifier is decoupled from the generator.** `core/` is import-clean of the agent layer and
  genre-blind. Independence is the whole point — a model checking its own output inherits its own blind
  spots; a deterministic gate does not.
- **It stands in an unoccupied position.** The commercial field (Vectara, Galileo, Lakera, et al.)
  ships *probabilistic* hallucination detection at ~85–92% agreement. A deterministic *semantic*
  recompute of the actual statistics is a different category, and almost no one is building it.

---

## Plan (discrete commits, trunk-based)

1. **Tamper studio v1** — client-side Pearson core + slider-makes-the-chart-lie + REJECTED stamp, on
   the existing women-in-parliament correlation story. The highest-wattage piece; everything hangs off
   it.
2. **Baked verdict pipeline** — offline runner that emits genuine `run_integrity_checks` output as
   static JSON for the curated stories + scripted attacks; wire the studio to replay it.
3. **Recompute-it-yourself (Depth 2)** — the click-to-expand proof view (rows light up, math steps,
   tolerance, verdict).
4. **Find-the-limit (Depth 3)** — the prose-gap discovery interaction.
5. **TS↔Python parity test** — fixture-backed assertion the client cores match the source of truth.
6. **(Optional) vs-judge column** — offline-recorded LLM-judge replay.
7. **Polish for the <60s read** — the headline interaction must be obvious on landing; progressive
   depth for those who dig.

---

## Explicitly out of scope (deferred, on purpose)

Named so the absences read as decisions, not gaps:

- **Accounts, multi-tenancy, user data upload, a "data lake."** These are months of undifferentiated
  plumbing plus the crowded auto-dashboard problem, and they would bury the moat. If the project ever
  wants persistence, the store is already a swappable seam (`internal/store`, bundle is opaque to the
  column), so deferring costs nothing.
- **Any per-visit LLM call.** The model runs once at authoring time; the hosted artifact never calls it.
- **A real-time verification service / public library.** Packaging is deferred until external demand
  pulls for it; the internal seam staying ready costs nothing.

The through-line: **make the deterministic catch visible, interactive, and free — and let its honesty,
including its limits, be the thing that impresses.**
