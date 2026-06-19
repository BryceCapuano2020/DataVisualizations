# Forecast scoring rubric — the value function

The industry-forecaster agent does **not** publish every forecast it can write. It publishes the
forecast that makes the most **decision-useful, fully attributed, honest forward thesis**. This file
is the durable, machine-attackable definition of that value function: the agent scores its candidate
forecast against the four axes below before it builds, and a later automated critic stage may
re-attack these exact axes. Keep the axis names and bands stable so the critic and the prompt stay
in sync.

This rubric is the industry-forecaster analog of the journalist's and market-research's `scoring.md`
— but retuned for the genre's **inverted** mission. The journalist hunts a *surprise that overturns
a prior*; the market-research agent delivers a *descriptive, macro-tethered read of a past move*;
the industry-forecaster agent argues *where an industry is heading, with every forward claim
attributed*. So the axes are different: **attribution rigor**, **trajectory evidence**, **honest
restraint**, and **decision-relevance / notability**.

## Gating semantics (read first)

Two of the four axes are **GATED**. A score of **0 on any gated axis fails the forecast outright**,
no matter how high the other three score or how large the total. A gate failure is not a low score to
average against strengths — it is a disqualification:

- **Attribution rigor — gated.** A forecast with any forward claim justified by neither a `source`
  nor resolving `grounds` is a naked forecast, not a justified one. This is the genre's reason to
  exist.
- **Trajectory evidence — gated.** A forward thesis with no recomputed descriptive backbone
  supporting its direction is a hunch with a chart, not a forecast.

The other two axes (**Honest restraint**, **Decision-relevance / notability**) are scored 0–3 and
weighted into the composite but do not gate on their own. (Note, though: **Honest restraint 0 means
the honesty lint will fire fatally at submit** — so a 0 there is effectively fatal downstream even
though the rubric doesn't gate on it.)

## The four axes (score each candidate 0–3)

### 1. Attribution rigor — GATED

Is **every forward-looking claim JUSTIFIED** — registered in `payload.forward_claims` with a real
`basis` and **EITHER** a real external `source` **OR** resolving `grounds` (a non-empty list of ids
pointing at certified datasets/visuals in this bundle) — and is `forward_claims` non-empty? This is
the genre's defining contract: a forecast is honest only when each forward statement either names the
external projection it rests on or points at the recomputed evidence in this piece that grounds it.
The gate that backstops `if-forecast-unattributed` and `if-claim-unjustified`.

| Score | Meaning |
|---|---|
| 0 | **An unjustified forward claim, or empty `forward_claims`.** Forward prose with no registry (`if-forecast-unattributed`) OR a registered claim with NEITHER a `source` NOR resolving `grounds` (`if-claim-unjustified`). A naked forecast. **Auto-fail (gated).** |
| 1 | `forward_claims` is present but thin — a forward sentence in prose has no clearly-tracing registry entry, a `source` is a vague hand-wave ("industry consensus") rather than a real, attributable citation, or a `grounds` list points at evidence that only weakly supports the prediction. |
| 2 | Every forward sentence traces to a `forward_claims` entry justified by a real basis + a real `source` or solid `grounds`; one justification is weaker than it should be. |
| 3 | Every forward claim is registered with an accurate `basis` and a real justification — an attributable external `source` (named analyst house + report, primary projection document, company guidance, survey) OR `grounds` that genuinely resolve to certified, recomputed evidence in this bundle; the thesis is fully traceable to its justifications. |

**+ Passes (external):** *"Gartner projects the segment reaches $42B by 2028"* + a `forward_claims`
entry `{basis:"analyst-projection", source:"Gartner, <report>, <url>"}`. **+ Passes (data-grounded):**
*"Extrapolating the certified concentration in this piece, revenue is projected to stay concentrated
in the largest names"* + `{basis:"trend-extrapolation", grounds:["cohort_ds","v3-concentration"]}`
whose ids resolve to a recomputed `concentration` dataset + visual in the bundle. Every other forward
sentence similarly justified. **Score 3.**

**− Fails (gate):** *"This segment will double by 2028"* with no `forward_claims` entry behind it
(`if-forecast-unattributed`), or a registered entry with neither a `source` nor resolving `grounds`
(`if-claim-unjustified`). **Score 0, gate-fail.**

### 2. Trajectory evidence — GATED

Does a **recomputed descriptive numeric backbone** actually support the direction the thesis argues —
a `period_return`/growth, a `change_point`, a `concentration`, a descriptive co-movement — rather
than a forward thesis floating free of any past/present evidence? Forward claims are attributed; the
*direction* still has to stand on a descriptive floor of real numbers.

| Score | Meaning |
|---|---|
| 0 | **No certified descriptive backbone** — the thesis rests on attributed projections alone, with no recomputed past/present number establishing the trajectory's starting point. **Auto-fail (gated).** |
| 1 | A single descriptive number, weakly connected to the thesis's direction. |
| 2 | A descriptive backbone (trajectory magnitude + at least one of change-point / concentration / co-movement) that establishes where the subject is and has been. |
| 3 | A rich, recomputed descriptive backbone that makes the trajectory's direction evident before any projection — magnitude, regime, concentration, and/or co-movement, all certified from the shipped rows. |

**+ Passes:** an EDGAR cohort with `add_period_return` (revenue growth), `add_change_point_from_dataset`
(a regime break), and `add_concentration` (market structure) — the trajectory is descriptively
evident, and the attributed forward claims extend it. **Score 3.**

**− Fails (gate):** a `thesis`, five attributed `forward_claims`, and **no certified descriptive
visual** — the forecast is all projection and no recomputed floor. **Gate-fail.**

### 3. Honest restraint — scored (not gated, but fatal at submit if 0)

Does the forecast stay **honest** — no causal claim, no investment/action advice — **carry its
dissent**, **flag its own limits and coverage gaps**, and **keep the descriptive numbers sourced from
authoritative data that actually measures the claim**? This is the genre's character. Forecasting is
the purpose; causation and advice are still banned, and a forward thesis should state its counter-case.

| Score | Meaning |
|---|---|
| 0 | Contains a causal claim (`if-causal-language`) or investment/action advice (`if-advice`); OR `as_of` missing (`if-as-of`); OR a descriptive number rests on a non-authoritative / unverifiable source. **The honesty / source lint fires fatally at submit.** |
| 1 | No fatal hit, but no `dissent` section (`if-no-dissent` warns), forward language sits in a `state-of-play`, `drivers`, or `signals` beat (`if-forward-misplaced` warns), or `limits`/`coverage` are perfunctory. |
| 2 | Non-causal, non-advice throughout; a dissent section present; honest `limits`; gaps mostly flagged; descriptive sources authoritative. |
| 3 | Strictly non-causal and non-advice; a substantive `dissent` beat naming what would make the thesis wrong; `limits` states what the forecast does NOT establish (attributed projections, not certified numbers; descriptive window only); every unfetched slice a dated `coverage.gaps` entry; `state-of-play` kept purely descriptive. |

**+ Passes:** a `dissent` section with its own attributed counter-projections, a `limits` line that
the forward claims are attributed projections (not certified numbers) and the descriptive read covers
only the window, and a dated gap for a slice EDGAR didn't report. **Score 3.**

**− Kills the bundle:** *"The slowdown was driven by rate fears, so the cohort should be
accumulated."* Two fatal hits: `if-causal-language` (*driven by*) + `if-advice` (*accumulated*).
**Score 0; the lint fails it fatally.**

### 4. Decision-relevance / notability — scored (not gated)

Does the forecast answer **"where is this heading, and why should a reader care"** about a subject
worth forecasting? An attributed, well-evidenced forecast of a trivial micro-segment no one is
tracking is correct and useless.

| Score | Meaning |
|---|---|
| 0 | A trivial subject no reader is tracking; the forward thesis answers a question nobody asked. |
| 1 | A real subject but a forgettable thesis; the direction is uncontroversial and adds little. |
| 2 | A subject a reader of this industry would want a forward read on; a clear, decision-relevant thesis. |
| 3 | A subject that is the forward question for this industry right now, with a thesis that genuinely sharpens a reader's view of where it goes. |

**+ Passes:** a forward read on hyperscaler capex with attributed analyst + company-guidance
projections — the question every reader of the cohort is asking. **Score 3.**

**− Low:** an attributed, well-evidenced forecast of a niche sub-segment of negligible interest — the
mechanics are clean, the "so what" is empty. **Score 1.**

## Composite and gates

**Gates (apply first — a gate failure disqualifies regardless of total):**
- **Attribution rigor == 0 → disqualified.** A forward claim justified by neither a `source` nor
  resolving `grounds` is a naked forecast.
- **Trajectory evidence == 0 → disqualified.** A thesis with no recomputed descriptive backbone is a
  hunch with a chart.

**Composite (only for candidates that pass both gates):**
```
composite = Attribution + Trajectory-evidence + Honest-restraint + Decision-relevance   (max 12)
```
Pick the **highest composite**. Tie-breakers, in order: higher Attribution rigor, then higher
Trajectory evidence, then higher Decision-relevance.

**Restraint floor.** Even though Honest restraint does not gate in the rubric, a forecast that would
score **Honest restraint 0 cannot ship** — the submit-time honesty lint
(`if-causal-language`/`if-advice`/`if-as-of`) fails it fatally. Treat a 0 here as a hard rewrite, not
a tradeoff: pull the causal/advice sentence, stamp the as-of, and re-state the thesis as an
attributed projection.

## Worked example — what clears the bar

> **Candidate: where US hyperscaler capex is heading, as of today.** Subject
> `{kind:"company-cohort", name:"US hyperscaler capex cohort", source:"SEC EDGAR"}`. Descriptive
> backbone: `period_return` (cohort capex growth) + `change_point` (a regime break) + `concentration`
> off EDGAR company-facts. Forward thesis attributed to two analyst projections and one company
> guidance call in `forward_claims`; a `dissent` section with a counter-projection. One slice (a
> private filer's capex) unavailable → dated gap.

| Axis | Score | Why |
|---|---|---|
| Attribution rigor | 3 | Every forward sentence traces to a `forward_claims` entry with a real basis + source. |
| Trajectory evidence | 3 | Recomputed growth + regime + concentration make the trajectory descriptively evident. |
| Honest restraint | 3 | No cause, no advice; a substantive dissent beat; `limits` + a dated coverage gap. |
| Decision-relevance | 3 | The forward question for the cohort right now; the thesis sharpens it. |
| **Composite** | **12 / 12** | Passes both gates; top composite. **Selectable.** |

## Worked negative example — the trap to recognize

> **Candidate: "Why this AI segment will dominate."** A `thesis`, a paragraph that the segment *will
> double* (no `forward_claims` entry behind it), a line that growth was *driven by* enterprise
> demand, and a closing line that investors *should accumulate*. No certified descriptive visual.

| Axis | Score | Why |
|---|---|---|
| Attribution rigor | **0** | A forward claim (*will double*) with no `forward_claims` entry — `if-forecast-unattributed`. **Gate-fail.** |
| Trajectory evidence | **0** | No recomputed descriptive backbone at all. **Gate-fail.** |
| Honest restraint | **0** | `if-causal-language` (*driven by*) + `if-advice` (*should accumulate*) — both fatal. |
| Decision-relevance | 2 | A subject readers track, but the value is fake — it's a pitch, not an attributed forecast. |
| **Composite** | **— (disqualified)** | — |

**Verdict: DISQUALIFIED.** Attribution and Trajectory each fail it on their own, and the honesty lint
would fail it at submit twice over. The fix is not a different chart of the same pitch — it is a
different *bundle*: build a recomputed descriptive backbone, register every forward sentence as a
sourced `forward_claims` entry, drop the cause and the advice, and add a dissent beat.
