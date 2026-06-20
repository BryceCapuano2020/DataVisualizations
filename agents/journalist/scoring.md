# Candidate scoring rubric — the value function

The pipeline agent does **not** pick the topic with the highest correlation. It picks the
topic with the highest **composite value to an informed reader**. A high `pearson_r` on a
textbook pattern is worth nothing. This file is the durable, machine-attackable definition of
that value function: Stage 2 scores every candidate against it explicitly, Stage 3 selects by
the composite and the hard gates, and a later automated critic stage may re-attack these exact
axes. Keep the axis names and bands stable so the critic and the prompt stay in sync.

## Why this exists (the failure it prevents)

Collapsing everything into one fuzzy "surprise" score lets a high-`r`, evergreen, news-irrelevant,
textbook finding masquerade as a good pick. The canonical trap: **meat consumption × life
expectancy, r=+0.67, n=10138** — picked on a live run, stopped by the owner. The number is real
and big, but the finding is the *textbook ecological-fallacy chestnut* ("both track national
wealth"), informed readers already know it, and there is no news peg. The single criterion hid a
low-novelty pick instead of penalizing it. The four axes below split out what the owner actually
values so each can be scored — and gated — on its own.

## The four axes (score each candidate 0–3)

For every candidate, assign an integer 0–3 on each axis. Higher is better. Write the scores down
(Stage 2 fills the table below per candidate).

### 1. Novelty to an *informed* reader — gated
Would someone who actively follows this topic still **guess wrong** before seeing the data? Not
"is it surprising to a random person" — is it surprising to a reader who knows the domain?

| Score | Meaning |
|---|---|
| 0 | **Textbook / canonical pattern.** A known chestnut an informed reader recites on sight. **Auto-disqualify (see gates).** |
| 1 | Known to anyone following the topic; mild reframing at best. |
| 2 | An informed reader would hesitate or get the *magnitude/direction* partly wrong. |
| 3 | An informed reader confidently predicts the opposite (or assumes no relationship where a strong one exists). |

**Known-pattern penalty (force to 0).** If the finding reduces to any of these, score Novelty 0
regardless of `r`:
- **Ecological-fallacy "both track wealth" correlations** — X correlates with longevity / health /
  literacy / internet use because X and the outcome both rise with GDP per capita (meat
  consumption × life expectancy is the archetype; also sugar, calories, cars, electricity,
  air-conditioning × any development outcome).
- **Richer-emits-more / bigger-is-more** tautological size effects ("richer countries emit more",
  "bigger countries have more total deaths").
- **Stock Simpson's-paradox chestnuts** taught in every stats course (e.g. Berkeley admissions,
  kidney-stone treatments, batting-average reversals) presented as if novel.
- Anything whose punchline you could have written from memory **before** fetching the data.

### 2. Timeliness — a weighted BONUS
Is there a **live news peg in roughly the last 7 days** that makes a reader ask this question
*now*? This axis adds composite weight when present — but it is a **bonus, not a gate**: its
absence never disqualifies a strong finding.

| Score | Meaning |
|---|---|
| 0 | Pure evergreen — no peg; the question is equally (un)interesting any week of any year. |
| 1 | Loosely topical — the theme recurs in the news but no specific recent event. |
| 2 | A relevant story ran in the **last ~30 days**. |
| 3 | A specific event/report/release in the **last ~7 days** makes the question live right now. |

A score of 0 is **not** a kill and is **not** a license — or a demand — to invent a peg. What
kills an evergreen story is low **Novelty** (the textbook / ecological-fallacy chestnut — that is
the Novelty gate's job), not the mere lack of a headline. A genuinely novel, deep finding with
Timeliness 0 is fully publishable; never bolt a thin or fake peg onto it to manufacture weight it
does not need. The bonus rewards a peg that is honestly there; it never penalizes its honest
absence.

### 3. Non-circularity / non-tautology — gated
Is the finding **true by construction** or **confounded by definition** — i.e. the two variables
are the same thing measured twice, or one mechanically contains the other?

| Score | Meaning |
|---|---|
| 0 | **Tautological / definitional.** The relationship cannot fail to hold. **Auto-disqualify (see gates).** |
| 1 | Heavily mechanical — mostly a definitional artifact with thin independent content. |
| 2 | Some shared construction, but the relationship could plausibly have come out otherwise. |
| 3 | The two variables are genuinely independent in construction; the relationship is a real empirical fact. |

**Tautology examples (force to 0):** "oil-producing economies are oil-intensive", "coastal
countries have more ports", "countries with more cars have more car traffic", "high-income
countries have high GDP per capita", "populous countries have large total X". If you can derive the
finding from the *definitions* of the variables without any data, score 0.

### 4. Synthesis depth — weighted, with a FLOOR for relationship stories
Is this a **derived, multi-source, or confounder-controlled** insight, or a single known series
displayed?

| Score | Meaning |
|---|---|
| 0 | A single, already-famous series shown as-is (one chart of a number everyone has seen). |
| 1 | One series with light reframing (a normalization or a single annotation), **or a bare bivariate `correlation`/`regression` between two metrics from a SINGLE root source** — a raw scatter with no second source and no mechanism cut. |
| 2 | A genuine cross-source join (>= 2 distinct root sources) or a normalization flip that re-ranks a famous leaderboard. |
| 3 | Derived insight that *controls for or exposes a confounder* — e.g. the relationship survives after partialling out the obvious driver, the per-capita/per-dollar cut reverses the raw one, **or a structure-first insight on a multivariate system: a typology (the population falls into N distinct profiles), the defiers of a certified joint model (residuals-as-subject), or a joint model honestly reported on collinear data.** |

**Synthesis FLOOR for any relationship throughline (the `single-source-no-mechanism` gate).** A
relationship story — one whose spine is a `correlation` / `regression` / `decomposition` /
`concentration` / categorical-eta² / `within` badge — must clear TWO structural bars before it can
win, mirroring the WARN-tier `single-source-no-mechanism` editorial gate (`critique.py`):
1. **>= 2 DISTINCT ROOT SOURCES.** Source identity is `publisher + source_url`, traced through
   `derived_from` lineage; a derived join folds its second input in and **counts as the second
   source** (the canonical "GDP joined onto mortality" shape). A whole throughline that traces to
   ONE root source is below the bar.
2. **>= 1 MECHANISM BEAT.** At least one beat must be a decomposition / categorical-eta² /
   concentration / within-entity fixed-effects / defiers-residual / typology cut. **A bare
   bivariate `correlation` (or ordinary `regression`) is NOT a mechanism** — it is a draft, not a
   finding.
A single-source raw-correlation display fails both and **caps at Synthesis 1** — it cannot be a
winning candidate. The fix is structural: JOIN a second independently-sourced metric (`join_sources`)
AND earn a mechanism beat — `control_for` to partial out a confounder, or `screen_universe` /
`--universe` to scan the whole field for who defies the relationship. (One source-join with a
mechanism beat earns 2; a confounder-controlled or structure-first cut earns 3.)

**Obvious-confound control for a relationship OR a null (required before either scores).** Before
a relationship or a null counts as a derived finding you must hold the OUTCOME's obvious confound
constant — and which confound is obvious depends on the outcome:
- a COUNT / TOTAL / EXTENT outcome (acres burned, deaths, cases, total emissions) is a SIZE /
  EXPOSURE artifact — land area, population, the denominator, time at risk: bigger units have more
  of everything;
- a SHARE / RATE / PROPORTION outcome (women in parliament, a per-capita rate, a percentage) has
  ALREADY divided out size, so size is the wrong control — its obvious confound is usually a domain
  COVARIATE: which may be wealth/development, but consider geography, policy regime, demographics,
  baseline level, or era — pick the one the topic actually suggests.
A raw driver-vs-outcome correlation is a likely confound artifact, and so is a raw "no relationship"
**null** ("population doesn't predict acres"; "wealth doesn't predict women in parliament") — the
null can be the confound hiding the signal, or the signal can be the confound masquerading as a
relationship. Neither scores as a derived finding until you hold that confound constant (residualize
on / adjust for it and read the partial r; on fresh rows `add_regression_from_dataset` with the
confound column as a covariate). A null shipped WITHOUT that control is the textbook trap, not a
finding; a relationship that survives the control, or a null that survives it, is the level-3
synthesis move. "Populous/large units have large total X" (the tautology row above) is the
uncontrolled COUNT version of exactly this; "rich units do X more" is the uncontrolled RATE version.

**Collinearity-honesty failure (caps Synthesis below the top band — and on collinear data is
actively misleading).** When the candidate predictors are collinear (the multivariate model
reports high VIF — `multi_regress`/`screen.py` flag VIF>5 moderate, >10 severe), crowning ONE
coefficient as "the driver" is a synthesis/honesty failure: the fit cannot tell those
predictors apart, so the single beta is not separately interpretable. It does **not** earn a 3
— and presenting it as "the driver" is *misleading*, not merely shallow. The high-synthesis
move on collinear data is structure-first: report the joint model's fit plus its **defiers**
(`--defiers` / `add_residual_plot`), or a **typology** (`--typology` / `add_typology`). Those
score 3. A **descriptive association-decomposition** (`--decompose` / `add_decomposition`) —
reporting how an observed focal–outcome association attenuates after adjusting for an adjustor
set, and the share accounted for — is likewise a valid structure-first lens; keep it strictly
descriptive (an observed association under adjustment, never a mediation/pathway/channel or
causal-mechanism claim).

**Multi-lens depth (the top of the band).** Because certification is per-visual, a single
throughline can carry **two or more** structural lenses as consecutive beats — e.g. defiers +
typology + a within-entity time beat — each recomputed from its own shipped rows. Layering
structural lenses on ONE population is the richest honest synthesis and sits at the top of the
3 band; "more complex" means **more structural lenses**, never more predictors crammed into one
badge. A single structure-first device still scores 3; stacking complementary lenses that
interrogate the same question from different angles is what distinguishes a deep arc from a
competent one.

**Multi-source spine (the top of the band — the lead-editor shape).** Synthesis 3's fullest
form is a **multi-beat spine**: one thesis whose ordered beats each pose a question, with
multiple independently-sourced datasets **JOINED into shared panels** (`join_sources` /
`control_for` / `screen_universe`) and **every visual attached to a beat** (`beat_id`). The
score follows the JOINS, not the source count: a spine where many sources fan into a few rich
joined panels on one throughline scores 3; the same sources shown one-chart-per-source (nothing
joined) does not. **Source/chart count is an outcome of a genuinely multi-faceted thesis, never
a target** — padding the spine with off-thesis beats to inflate breadth is breadth-for-breadth's-
sake and pulls the Synthesis score DOWN, not up (the `coherence-thin-synthesis` WARN flags many
sources with nothing joined). The unit is the join, not the source.

**Interlock (the top of the band is one argument, not parallel threads).** Beyond joins-per-beat,
the top band asks whether the beats **interlock**. A spine whose beats stay PARALLEL — each
independently joining sources but never reconnecting — sits BELOW one with a **convergence/payoff
beat** that reconnects >= 2 prior threads into a single joined claim (the `coherence-no-convergence`
WARN flags a >= 4-beat spine where no beat draws on >= 2 others). Likewise a spine carrying a bare
display-only beat past the establishing one (no second lens/cut/join) sits below a uniformly
multi-lens one (the `coherence-shallow-beat` WARN). Convergence is still an outcome of a genuinely
interlocking thesis, never a target.

## Composite and hard gates

**Hard gates (apply first — a gate failure disqualifies the candidate no matter how high `r` or the
composite is):**
- **Novelty == 0 → disqualified.** A textbook/canonical pattern is never a valid pick.
- **Non-circularity == 0 → disqualified.** A true-by-construction finding is never a valid pick.
- **Synthesis floor on a relationship throughline → cannot win.** A relationship story (stats
  spine: correlation / regression / decomposition / concentration / categorical-eta² / within) that
  draws on **< 2 distinct root sources** OR carries **no mechanism beat** is capped at Synthesis 1
  and is not a winning candidate (the `single-source-no-mechanism` gate, Axis 4). A single-source
  raw correlation is a draft — join a second source and earn a mechanism cut, or pick another.
- **Spine coherence (when a spine is present) → structural fatal on dangling.** The genre-neutral
  coherence gate (`core/coherence.py`, runs in submit when the bundle carries a `spine`) makes a
  **`coherence-dangling-beat` FATAL** — a visual whose `beat_id` matches no spine beat fails the
  bundle. Its WARNs — `coherence-orphan-visual` (a visual on no beat), `coherence-empty-beat` (a
  beat with no evidence), `coherence-orphan-source` (a source serving no beat),
  `coherence-thin-synthesis` (many sources but nothing joined), `coherence-shallow-beat` (a
  non-establishing beat carried by one bare display chart, no second lens), and
  `coherence-no-convergence` (a >= 4-beat spine whose beats never reconnect on shared data) — are
  not fatal, but each is a structural defect that should **pull the Synthesis score down**: an
  orphan/empty/thin/shallow/non-converging spine is a
  chart-dump masquerading as a multi-beat synthesis, not the joined-panels-on-one-thesis shape that
  earns a 3.
- (Either lowest-band score is fatal on its own. These mirror Prime directive 1: surprise is the
  product, and a tautology isn't a surprise.)

**Composite (only for candidates that pass both gates):**
```
composite = Novelty + Timeliness + Non-circularity + Synthesis-depth   (max 12)
```
Pick the **highest composite**. Tie-breakers, in order: higher Novelty, then higher Synthesis
depth, then higher Timeliness.

**Evergreen floor.** If the chosen candidate scored **Timeliness == 0**, it must reach **composite
≥ 9** with **Novelty ≥ 2** and **Synthesis-depth ≥ 2** — i.e. a no-news-peg story is only worth a
run when it is strongly novel and genuinely synthetic. Otherwise prefer a timelier candidate or go
back and generate more. The floor is about **depth, not news**: a **structure-first finding
(defiers or a typology, Synthesis 3) that clears it needs NO peg — do not invent one.** Clearing
the floor on structural depth is the whole justification; a manufactured headline adds nothing and
violates the no-fake-peg rule above.

`r` (and `n`, robustness) are **inputs to Stages 4/6 integrity**, not selection axes. A finding can
have r=0.67 and still be disqualified here; a finding with a modest r can win if it is novel,
timely, non-circular, and deep. **Statistical robustness is a floor you must clear in Stage 6, not a
score you maximize in Stage 3.**

## Worked negative example — the trap to recognize

> **Candidate: meat consumption × life expectancy** (catalog join, r=+0.67, n=10138)
> Expectation: "Eating more meat shortens lives." Finding: "Countries that eat more meat live
> longer."

| Axis | Score | Why |
|---|---|---|
| Novelty (informed) | **0** | Textbook ecological-fallacy chestnut — both variables track GDP per capita; any informed reader recites this. **Gate-fail.** |
| Timeliness | 0 | Evergreen, no news peg. |
| Non-circularity | 2 | Not definitional, but the relationship is a pure wealth confounder. |
| Synthesis depth | 1 | A single famous cross-section displayed; no confounder controlled. |
| **Composite** | **3 / 12** | — |

**Verdict: DISQUALIFIED.** It is **Novelty == 0 (textbook)** that trips the hard gate — *not* its
Timeliness 0. Evergreen is not a reject; a novel, deep evergreen finding clears the floor with no
peg. High `r` does not rescue this one because the pattern is a known chestnut. The fix is
not a different chart of the same pair — it is a different *question*: either control for the
confounder (does the meat↔longevity tie survive after partialling out GDP per capita? If it
vanishes, *that* — "the link is entirely wealth" — is the novel, deep finding), or pick a pair where
an informed reader's prior is genuinely wrong.

## Worked positive example — what clears the bar

> **Candidate: per-capita CO₂ re-ranking of the famous total-emissions leaderboard**, pegged to a
> recent COP/emissions-report release.

| Axis | Score | Why |
|---|---|---|
| Novelty (informed) | 2 | The per-person leaderboard inverts the one everyone cites; informed readers get the top entries wrong. |
| Timeliness | 3 | A specific emissions report ran in the last week. |
| Non-circularity | 3 | Emissions and population are independently measured. |
| Synthesis depth | 3 | Normalization flip that re-ranks a famous leaderboard and exposes the population confounder. |
| **Composite** | **11 / 12** | Passes both gates; high composite. **Selectable.** |

## Worked positive example — structure-first on collinear data

> **Candidate: who defies the diet-vs-longevity model** — fit life expectancy on the
> macronutrient mix (fat / carb / protein supply, which sum to ~1 and are mutually collinear,
> fat↔carb r≈−0.99) + calories + GDP, then headline the countries whose longevity most breaks
> that joint fit, pegged to a recent diet/health report.
> Expectation: "Every country sits on one smooth wealth-and-diet curve." Finding: "A handful
> of countries live far longer (or shorter) than the joint model predicts — they're the story."

| Axis | Score | Why |
|---|---|---|
| Novelty (informed) | 2 | An informed reader expects the smooth curve and would not predict the specific defiers. |
| Timeliness | 3 | Pegged to a diet/health report from the last week. |
| Non-circularity | 3 | Longevity and diet/wealth are independently measured. |
| Synthesis depth | 3 | Structure-first: a certified joint model on collinear predictors, headlined by its residuals-as-subject defiers — NOT a single arbitrary beta. |
| **Composite** | **11 / 12** | Passes both gates. **Selectable.** Note: crowning "fat is the driver" here would be a Synthesis/honesty failure (VIF severe) — the defiers framing is what earns the 3. |
