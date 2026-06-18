# Explainer scoring rubric — the value function

The market-research agent does **not** publish every move it can describe. It publishes the
move that makes the most **decision-useful, honest descriptive explainer**. This file is the
durable, machine-attackable definition of that value function: the agent scores its candidate
explainer against the four axes below before it builds, and a later automated critic stage may
re-attack these exact axes. Keep the axis names and bands stable so the critic and the prompt
stay in sync.

This rubric is the market-research analog of the journalist's `scoring.md` — but retuned for
the genre's mission. The journalist hunts a *surprise that overturns a prior*; the
market-research agent delivers a *timely, honest, macro-tethered description of a real move*.
So the axes are different: **freshness**, **decision-relevance**, **macro-tethering rigor**,
and **honest restraint**.

## Gating semantics (read first)

Two of the four axes are **GATED**. A score of **0 on any gated axis fails the explainer
outright**, no matter how high the other three score or how large the total. A gate failure is
not a low score to average against strengths — it is a disqualification:

- **Recency / freshness — gated.** A stale or undated move is not a market explainer.
- **Macro-tethering rigor — gated.** A lone move with no certified macro tether is a chart, not
  an explainer.

The other two axes (**Decision-relevance**, **Honest restraint**) are scored 0–3 and weighted
into the composite but do not gate on their own. (Note, though: **Honest restraint 0 means the
honesty lint will fire fatally at submit** — so a 0 there is effectively fatal downstream even
though the rubric doesn't gate on it.)

## The four axes (score each candidate 0–3)

### 1. Recency / freshness — GATED

Is the move **genuinely recent**, and is the data stamped **as of a real, current timestamp**?
A market explainer is worthless if it describes a move that is weeks stale or carries no as-of.

| Score | Meaning |
|---|---|
| 0 | **Stale or undated.** The move is old news, or `payload.as_of` is missing/invalid. **Auto-fail (gated).** |
| 1 | The data is current but the "move" is unremarkable — no notable recent change to explain. |
| 2 | A real, recent move; as-of is a current timestamp; mild staleness in one supporting series. |
| 3 | A notable move inside the last few sessions/weeks, every series freshly fetched, `as_of` exact. |

**+ Passes:** *"The S&P 500 fell 4.2% over the trailing week; FRED `SP500` retrieved today,
`as_of` = 2026-06-17T21:00:00Z."* — recent, notable, stamped. **Score 3.**

**− Fails (gate):** *"The index's big move in March …"* run in June with `as_of` left null. The
move is stale **and** undated — `mr-as-of` will also fire fatally. **Score 0, gate-fail.**

### 2. Decision-relevance — scored (not gated)

Does the explainer answer **"what happened and how unusual is it"** in a way a reader actually
cares about? An explainer of a 0.1% drift in an obscure series no one is watching is technically
correct and useless.

| Score | Meaning |
|---|---|
| 0 | Trivial move on a subject no reader is tracking; the "so what" is empty. |
| 1 | A real subject but a forgettable move; the percentile read adds little. |
| 2 | A move a reader of this market would want contextualized; clear magnitude + history read. |
| 3 | A move that is the day/week's story for this subject, framed so its size AND its rarity land. |

**+ Passes:** *"The 10-year yield's weekly jump sold off bonds to their 9th-percentile worst
week since 2016"* — a watched subject, a magnitude, and a rarity read a reader uses. **Score 3.**

**− Low:** *"The S&P 500 closed up 0.08%, near the median of its daily moves."* Technically an
explainer; nothing to contextualize. **Score 1.**

### 3. Macro-tethering rigor — GATED

Is the move **tethered to macro context with a REAL, recomputed co-movement statistic** — a
certified `correlation` or `regression` badge — rather than a hand-waved "amid rate worries"?
This is the analytical core of the genre, and the scoring gate that backstops the
`mr-macro-tether` nudge: where the lint only *warns*, this rubric **fails** a lone untethered
move.

| Score | Meaning |
|---|---|
| 0 | **A lone move with no macro tether** — no macro-backdrop/co-movement section AND no certified correlation/regression visual. **Auto-fail (gated).** |
| 1 | A macro-backdrop section in prose only; no certified co-movement statistic. |
| 2 | One certified co-movement (a `correlation` badge) tying the move to one macro series. |
| 3 | A certified co-movement (correlation or a multi-driver `regression`) plus a descriptive macro-backdrop that frames it; the tether is quantified and contextual. |

**+ Passes:** *"Over the window the index moved inversely with the 10-year yield (r = −0.6,
n = 21)"* shipped as an `add_scatter(..., stats_from=(...))` `correlation` badge, beside a
`macro-backdrop` section on the rate move. Recomputed from the shipped rows. **Score 3.**

**− Fails (gate):** A `period_return` line and a `historical_percentile` tick, and nothing
else — no co-movement visual, no macro-backdrop section. The move floats free of any context.
`mr-macro-tether` warns; the rubric **gates it to 0**. **Gate-fail.**

### 4. Honest restraint — scored (not gated, but fatal at submit if 0)

Does the explainer stay **strictly descriptive** — no forecast, no advice, no causal claim —
**flag its own limits and coverage gaps** honestly, and **source every number from an
authoritative source that actually measures the claim**? This is the genre's character. The kind
of sentence that passes is past-tense and measured; the kind that fails is the kind the lint
kills.

**Source-appropriateness is part of honest restraint (not a fixed provider list).** The agent
chooses whichever authoritative source fits the question — FRED, a national statistical agency, a
central bank, a regulator/exchange, an established data provider, a primary release — there is no
default and no closed allowlist. But a freely-chosen source is only honest if it clears the bar:
**authoritative** for the domain, **verifiably fetched** (the `source_url` actually pulls and
parses), **fully provenanced**, and **fit for the claim** — the series must measure the thing the
prose asserts, never a proxy quietly standing in for it. Citing a thin/unprovenanced page, or a
proxy series to assert something it doesn't measure, is a restraint failure even when the prose is
otherwise descriptive. The agent vets this adversarially before building (name the source, why
it's authoritative, why it fits); the submit-time `mr-source-*` warn checks (provenance quality,
claim-to-source linkage, non-authoritative-host heuristic) backstop it and go fatal under
`--strict`.

| Score | Meaning |
|---|---|
| 0 | Contains a forecast, a recommendation, or a causal claim; `limits`/`coverage` thin or absent; OR a number rests on a non-authoritative / unverifiable source or a proxy that doesn't measure the claim. **The honesty / source lint fires at submit.** |
| 1 | Descriptive but limits are perfunctory, a gap that should be flagged is silently omitted, or a source's fit-for-claim is shaky. |
| 2 | Descriptive throughout; honest `limits`; gaps mostly flagged; sources authoritative and provenanced. |
| 3 | Strictly descriptive; `limits` states what it does NOT establish; every unfetched slice is a dated `coverage.gaps` entry; `watch_items` are non-predictive; every source is authoritative, verifiably fetched, fully provenanced, and measures exactly what its claim asserts. |

**+ Passes:** *"This is a descriptive read of a short level series; it attributes nothing to any
cause and makes no claim about what comes next."* + a dated gap for the constituent breadth
Stooq couldn't reach. **Score 3.**

**− Kills the bundle:** *"The drop was driven by rate fears, and the index should rebound — a
buy here."* Three fatal hits at once: `mr-causal-language` (*driven by*), `mr-forecast`
(*should rebound*), `mr-advice` (*a buy*). **Score 0; the lint fails it fatally.**

## Composite and gates

**Gates (apply first — a gate failure disqualifies regardless of total):**
- **Recency / freshness == 0 → disqualified.** A stale or undated move is not an explainer.
- **Macro-tethering rigor == 0 → disqualified.** A lone untethered move is not an explainer.

**Composite (only for candidates that pass both gates):**
```
composite = Recency + Decision-relevance + Macro-tethering + Honest-restraint   (max 12)
```
Pick the **highest composite**. Tie-breakers, in order: higher Recency, then higher
Macro-tethering, then higher Decision-relevance.

**Restraint floor.** Even though Honest restraint does not gate in the rubric, an explainer that
would score **Honest restraint 0 cannot ship** — the submit-time honesty lint
(`mr-forecast`/`mr-advice`/`mr-causal-language`/`mr-as-of`) fails it fatally. Treat a 0 here as a
hard rewrite, not a tradeoff: pull the forecast/advice/causal sentence and re-state the fact
descriptively.

## Worked example — what clears the bar

> **Candidate: the S&P 500's weekly drop, as of today.** Subject `{kind:"index",
> name:"S&P 500", ticker:"SP500", source:"FRED SP500"}`. Period return + historical percentile
> off `fred-sp500`; co-movement with `fred-dgs10`; constituent breadth unavailable (Stooq
> blocked → dated gap).

| Axis | Score | Why |
|---|---|---|
| Recency / freshness | 3 | Move inside the last week; `fred-sp500` retrieved today; `as_of` exact. |
| Decision-relevance | 3 | The index's weekly drop is the story; magnitude + percentile rarity both land. |
| Macro-tethering rigor | 3 | Certified `correlation` badge vs the 10-year yield + a macro-backdrop section. |
| Honest restraint | 3 | Strictly descriptive; `limits` disclaims cause + horizon; breadth gap dated honestly. |
| **Composite** | **12 / 12** | Passes both gates; top composite. **Selectable.** |

## Worked negative example — the trap to recognize

> **Candidate: "Why the S&P 500 will rebound."** A `period_return` line, a prose paragraph that
> the sell-off was *driven by* rate fears, and a closing line that the index *should rebound* —
> *a buy here*. No co-movement badge. `as_of` stamped.

| Axis | Score | Why |
|---|---|---|
| Recency / freshness | 3 | The move and the data are current and stamped. |
| Decision-relevance | 2 | A watched subject, but the value is fake — it's a view, not a description. |
| Macro-tethering rigor | **0** | No certified correlation/regression and no macro-backdrop section — a lone move. **Gate-fail.** |
| Honest restraint | **0** | `mr-causal-language` (*driven by*) + `mr-forecast` (*should rebound*) + `mr-advice` (*a buy*) — all fatal. |
| **Composite** | **— (disqualified)** | — |

**Verdict: DISQUALIFIED.** The Macro-tethering gate fails it on its own (a lone move with no
certified tether), and the honesty lint would fail it at submit three times over. The fix is not
a different chart of the same move — it is a different *bundle*: tether the move to a recomputed
co-movement, and re-state the prose as what *happened* ("the index fell 4.2%; it moved inversely
with the 10-year yield, r = −0.6"), with no forecast, no advice, and no cause.
