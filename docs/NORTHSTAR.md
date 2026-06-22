# North Star

> **A hosted, interactive proof that an AI cannot sneak a fabricated number past a deterministic gate — graspable in under a minute, by anyone, at near-zero hosting cost.**

This document states what the project is *for* and the one build that gets it there. It is scoped as
tightly as the gate itself, because the project whose entire premise is *"I don't let an AI overclaim"*
cannot afford to overclaim about itself. Where the demo has limits, they are named here and surfaced on
the page — the honesty *is* the senior-engineer signal.

---

## The goal

This is a **portfolio piece for AI-engineering job applications** — a general AI-engineering artifact
that demonstrates determinism-thinking, full-stack execution, and an AI-safety-adjacent frame
(verifying untrusted AI output). Every decision below serves three constraints, in priority order:

1. **Impressive in under a minute — to both audiences.** A non-technical viewer must *feel* the wow
   without explanation; a technical reviewer must be able to lean in and find real engineering. The
   hook is built **mobile-first** — most link traffic arrives on a phone.
2. **Cheap to host, forever.** It will run as a public site with a handful of pre-written stories. A
   visitor must cost essentially nothing — no per-visit LLM calls, no heavy backend, ideally static.
3. **Undeniably real.** Nothing faked or hand-waved. The thing that impresses must be the thing that
   actually runs — and where it stops working, the page says so.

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

## The interaction model: what is fixed, what moves (read this first)

The entire persuasive force of the demo depends on one thing being unambiguous: **the shipped rows are
the immovable ground truth, and only the *claimed* statistic is ever tampered.** If the data itself
moved, recomputing from the moved data would *confirm* the lie, not reject it — and the whole point
collapses. So the contract, enforced in the UI and in tests:

- **Fixed, always:** the data points on the chart and the rows behind them. They never move when you
  interact. They are rendered as the visibly stable substrate.
- **Tampered by the visitor:** the *claimed* statistic only (e.g. the asserted `r`). As you drag,
  **the claimed regression line swings to match your lie** — clearly labeled as the *claim*, not the
  data. The points stay exactly where they were.
- **The gate's move:** it recomputes the statistic from the *unchanged* rows and compares to your
  claim. The claimed line is then snapped back to the line the real rows actually support.

State sequence for one tamper, precisely:
1. **Rest** — real chart, real certified value, green CERTIFIED.
2. **Tamper** — visitor drags the *claim*; the claimed line swings; the data points hold still; a
   "claimed vs. certified" delta appears.
3. **Recompute** — the gate re-derives from the fixed rows (a brief scan over the *same* points).
4. **Verdict** — red **REJECTED** stamp + the real `Finding` message
   (`actual r=−0.5387, |Δ|=0.30 > tol 0.02`); the claimed line snaps to the true line; a
   **session-local** "lies caught" counter ticks up (no global counter — that would reintroduce the
   backend we designed away).

---

## What we are building: an interactive verification layer

Every load-bearing number in a published story becomes a **live, tamperable object**, on top of the
fixed-ground-truth model above. Aimed at both audiences, all LLM-free:

### Depth 1 — Tamper studio (the <60s hook, for everyone)
A slider/lever on a real chart — the committed flagship is the child-mortality-vs-income correlation
(`schema/examples/example-story-annotated.json`, visual `vis-rate-vs-income`, real r = −0.5387):
*Inflate the correlation · Flip the sign · Fabricate the Gini.* Per the interaction model, the data
points hold still, the **claimed** line swings to your lie, the gate recomputes from the unchanged
rows, and the verdict slams. "I cheated and it caught me" lands in five seconds, no prose required.

### Real fabrication, real run (the anti-"it's circular" anchor)
A synthetic slider alone invites the critique *"you manufactured the very thing you then catch."* The
answer sits beside it as a first-class element: a **real fabrication a real agent shipped** — a caption
claiming Pearson r = −0.93 when the real r on its rows was −0.958 (commit `2ea7364`). Framed honestly:
this one **slipped the structured gate because it was stated only in prose, with no badge to
recompute**, and was caught in human review. That miss is *why* the system now requires every
load-bearing number to be a recomputed badge — and why the prose gap below is a named limit, not a
hidden one. The slider makes you *feel* it; the real incident proves agents actually do this and that
the design was forged by a real failure, not staged.

### Depth 2 — Recompute-it-yourself (the credibility layer, for technical viewers)
Click any number and it expands: the actual rows light up, the math steps through (mean → covariance →
r), the value reproduces, and the tolerance + verdict show. "Show your work," made interactive — where
a technical reviewer confirms the verifier is genuine, not decorative.

### Depth 3 — Find-the-limit (the sophistication flourish, for technical viewers)
Let a visitor try to route a false claim through **prose** and discover the gate *honestly cannot* catch
it — surfacing the project's own documented boundary, the same one the real incident above exposed. A
candidate who ships a verifier that says "here is exactly where I stop working" reads as far more
credible than a wall of green checkmarks.

### How the gate actually behaves (the rigor panel — for technical viewers)
Catches are the wow; the **false-positive rate is the rigor.** The first thing a skeptical engineer asks
any detector is "how often does it cry wolf?" — so a small panel surfaces the *measured* numbers from
the adversarial eval: the **catch-rate over injected failure modes** and the **false-positive rate over
clean inputs** (the baked pipeline already shows 0 false positives across the clean baselines). "Curated
stories that passed" is not the same as a measured FP rate; this panel makes the distinction explicit.

### Optional — vs. the industry, scoped precisely (the contrast narrative, zero runtime cost)
Run an LLM-as-judge **once, offline**, over the same tampered cases; cache its hedged "~71% maybe?"
responses; replay them (labeled *recorded*) beside the deterministic verdict. **The comparison must be
scrupulously fair or it self-immolates:** a deterministic recompute and an LLM judge are not doing the
same task. The honest, devastating claim is *"for the subclass of claims that are recomputable
statistics, determinism dominates probabilistic detection"* — **never** the general "deterministic
verification beats LLM judges." The page must scope it to recomputable statistics explicitly.

---

## Reader-toggled, universal verification mode (shipped)

The elements above are no longer always-on or flagship-only — they ship behind a **reader toggle** and
generalize to **every story**, with no agent involvement:

- **Reading by default, flip into verification.** A story renders as a clean article; a genre-agnostic
  toggle flips it into verification mode (revealing the interactive layer). `?verify=1` deep-links
  straight in (the résumé link opens hot); the choice persists in `localStorage`; a share button copies
  the verification URL. The toggle is **self-gating** — it appears only when a story has verifiable
  content.
- **Universal, agent-agnostically.** Coverage is driven entirely off the explicit dataset linkage the
  gate *already forces* the agent to ship (an unverifiable stat is fatal), so any new story lights up
  automatically — the journalist agent needs no knowledge of this layer. Two tiers, by device:
  - **Live recompute** (in-browser, from the fixed rows): correlation, Gini/concentration, percentile,
    period-return — drag the claim, the gate recomputes and rejects. TS cores are a parity-tested subset
    of the Python (`frontend/src/lib/recompute.ts`).
  - **Certified-offline** (read-only): regression (R²/β), η², decomposition — too heavy to re-implement
    faithfully in the browser (`integrity.py` imports, not reimplements, these cores), so the page shows
    the gate's offline-certified figures + the exact rows, plainly labeled read-only.
- **Per-visual vs. page furniture.** Each verifiable chart gets its own tamper/proof; the
  *about-the-gate* furniture (real-incident anchor, find-the-limit on the story's own data, rigor panel)
  renders once per story.

---

## Architecture (cheap, static, honest)

The recompute must be both **real** and **free to serve**. We get both by splitting it:

- **Bake the scripted verdicts.** Run the *actual* Python gate (`run_integrity_checks`) offline over
  the curated stories and a fixed set of attacks; ship the genuine `Finding` output as static JSON
  (`eval/bake_verdicts.py` → `frontend/src/content/verdicts.json`). The flagship demo is instant, free,
  and honestly the gate's own output.
- **Port the tiny cores to the client.** The pure math behind free-form sliders (`pearson`, `gini`,
  `topKShare`) runs in-browser as TypeScript (`frontend/src/lib/recompute.ts`). A test asserts the TS
  cores match the Python source of truth on shared fixtures, so the port cannot silently drift.
  **The client cores are a documented *subset* of the real gate's coverage** — the browser recomputes
  the few primitives the interactive surface needs, never the full verifier. The page must never imply
  the browser port *is* the gate; the baked verdicts and the rigor panel come from the real, full gate.
- **Net: a static site.** No database, no per-visit backend, no LLM at runtime, no global counter.
  Cheap to host, always up, infinitely scalable — *because* it is deterministic.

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
- **It stands in an unoccupied position, scoped honestly.** The commercial field (Vectara, Galileo,
  Lakera, et al.) ships *probabilistic* hallucination detection at ~85–92% agreement. For the subclass
  of claims that are recomputable statistics, a deterministic *semantic* recompute is a different
  category — and almost no one is building it.

---

## Tight artifact, big narrative

Scope the *build* tight; do not shrink the *story.* Deferring the library, the benchmark, and the
service (below) is the right call — a shipped, undeniable demo beats a sprawling platform. But the pitch
on the page, and in the README, stays at the level of the category: **this is the visible proof of a
general verification primitive — journalism is genre one.** The genre registry (`core/genre.py` + four
seams) is the standing evidence it generalizes. The demo is the proof point, not the ceiling.

---

## What shipped

The full interactive layer is **landed and on `main`**, browser-verified at each step:

- **Cores + baked verdicts** — `recompute.ts` (pearson / gini / topKShare + percentile / period-return),
  parity-tested against the Python; `eval/bake_verdicts.py` → genuine gate output as static JSON.
- **The five elements** — tamper studio, recompute-it-yourself proof, real-fabrication anchor,
  find-the-limit, rigor panel (17/17 caught, 0/7 false positives).
- **Reader toggle + universal coverage** — reading-default verification mode across both device tiers
  (live recompute + certified-offline), generalized agent-agnostically to every story, mobile-first
  with a `?verify=1` deep-link and a share button.

The **vs-judge contrast column** was deliberately dropped (the one LLM-dependent piece and the highest
overclaim risk). Authoring opt-out hooks remain optional/deferred.

---

## Explicitly out of scope (deferred, on purpose)

Named so the absences read as decisions, not gaps:

- **Accounts, multi-tenancy, user data upload, a "data lake."** Months of undifferentiated plumbing
  plus the crowded auto-dashboard problem; they would bury the moat. If persistence is ever wanted, the
  store is already a swappable seam (`internal/store`, bundle opaque to the column), so deferring costs
  nothing.
- **Any per-visit LLM call, and any global/server-side state** (including a global "lies caught"
  counter). The model runs once at authoring time; the hosted artifact is static.
- **A real-time verification service / public library / cross-system benchmark.** Packaging is deferred
  until external demand pulls for it; the internal seam staying ready costs nothing.

The through-line: **make the deterministic catch visible, interactive, and free — keep the rows the
fixed ground truth, anchor it in a real failure, show the false-positive number, and let the honesty,
including the limits, be the thing that impresses.**
