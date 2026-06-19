# Taste memory — THIS owner's accumulating editorial calls

This file is the pipeline agent's **long-term memory of the owner's specific taste**. The
static rubric (`agents/journalist/scoring.md`) is the *general* value function and the critic
(`agents/journalist/critique.py`) enforces it deterministically; this file is the *accumulating record of
THIS owner's concrete corrections, rejections, and publishes* — the lessons that would
otherwise evaporate between runs and force the owner to re-correct the agent every time.

**The agent reads this file at the start of every run (Stage 1) and must honor every lesson
below.** Stage 6.5 re-checks the chosen pick against these lessons ("have we been told no to
this shape before?"). A pick that violates a recorded lesson is a failed run — reframe or
pick another candidate.

This is an **append-only** log. Entries are added by `agents/journalist/record_feedback.py` (run by the
reviewer/owner on each publish/reject) or by hand. Do not rewrite history; add a new entry
that supersedes an old one if your taste changes.

---

## How to read / write this file

Each lesson is one record delimited by a `### LESSON <id>` heading followed by a fenced
`taste` block of `KEY: value` lines. The fenced block is the machine-parsable payload;
the surrounding Markdown is for humans. Fields per record:

- `date` — RFC3339 or `YYYY-MM-DD`, when the call was made.
- `slug` — the story slug the call came from (or `-` if general guidance).
- `topic` — short human topic label.
- `decision` — one of `publish` | `reject` | `note`.
- `reason` — the owner's stated reason for the decision (verbatim where possible).
- `lesson` — the **distilled, reusable preference** — the durable thing the agent must carry
  forward. A `TODO: distill lesson` placeholder is allowed when a human hasn't distilled one
  yet; the agent should treat such an entry as a raw signal, not a binding rule.

`reason` and `lesson` values are single physical lines; a literal `\n` escapes a newline.
`agents/journalist/taste.py` parses this file back into structured `Lesson` records and is the canonical
reader (`python3 agents/journalist/taste.py` lists current lessons).

---

### LESSON seed-001-news-cycle-relevance

```taste
date: 2026-06-08
slug: -
topic: meat consumption × longevity (evergreen textbook pattern)
decision: reject
reason: This isn't relevant to the current news cycle.
lesson: Timeliness is mandatory, not a bonus. An evergreen textbook pattern with no live news peg is a reject even when the correlation is large. Score Timeliness honestly off the Stage 1 harvest; a pick with Timeliness 0 must clear the evergreen floor (composite >= 9, Novelty >= 2, Synthesis >= 2) on depth alone, and even then this owner prefers a candidate pegged to a real headline from this week.
```

### LESSON seed-002-anti-confirmation

```taste
date: 2026-06-08
slug: -
topic: discovery / search discipline
decision: note
reason: Don't go looking to validate what you already want to explore.
lesson: Anti-confirmation is binding. Never run a search shaped to confirm an angle already chosen from memory. Themes must emerge from the Stage 1 news harvest (what is actually there), and every discovery query must aim to FIND what is there, never to VALIDATE a pre-chosen conclusion. If you catch yourself googling to back up a remembered topic, stop and re-observe.
```

### LESSON seed-003-synthesize-dont-display

```taste
date: 2026-06-08
slug: -
topic: chart selection / synthesis depth
decision: note
reason: More maps/graphs/sources, correlation and synthesizing — not just displaying known information.
lesson: This owner wants SYNTHESIS, not display. Prefer multiple sources joined, correlations computed, normalizations and confounder-controlled cuts over a single famous series shown as-is. Use more maps and varied chart types, more datasets, and a derived join (derived_from) as the analytical core. A story that merely re-displays known information is below this owner's bar.
```

### LESSON seed-004-no-overclaim-on-weak-r

```taste
date: 2026-06-08
slug: -
topic: an r=+0.17 framed as a link that "vanished"
decision: reject
reason: A weak correlation (r=+0.17) was framed as a relationship that "vanished" — you cannot lose a link that was never established. That is an overclaim.
lesson: The wording must match the r magnitude. A weak r (|r| < 0.3) is essentially NO relationship — report it as such; never as a link that "vanished", "collapsed", "decoupled", or "reversed", and never as "tracks"/"in lockstep". Only a strong r earns strong/coupling language. (critique.py enforces this; honor it before the critic has to.)
```

### LESSON seed-005-no-circular-findings

```taste
date: 2026-06-08
slug: -
topic: "Gulf oil producers are oil-intensive"
decision: reject
reason: "Gulf oil producers are oil-intensive" is circular — producers consuming their own cheap output is true by construction.
lesson: Reject true-by-construction / definitional findings. If the punchline follows from the variables' definitions with no data (producer-is-intensive, size-implies-total, rich-implies-rich, coastal-implies-ports), Non-circularity is 0 and the pick is disqualified no matter how clean the data. The relationship must be one that could plausibly have come out otherwise.
```

### LESSON seed-006-no-single-driver-on-collinear-data

```taste
date: 2026-06-16
slug: -
topic: crowning one "driver" among collinear predictors (e.g. macronutrient shares that sum to 1, fat↔carb r≈−0.99)
decision: note
reason: On collinear observational data no single coefficient is separately interpretable, so picking one as THE driver is arbitrary and dishonest — the model literally cannot tell the predictors apart.
lesson: On collinear observational data, do NOT crown a single "driver". When the multivariate model shows high VIF (multi_regress/screen.py flag >5 moderate, >10 severe), a single predictor's beta is not separately interpretable — headlining it is a synthesis/honesty failure, not a finding. Reframe to the STRUCTURE of the population instead: a typology (the population falls into N distinct profiles — screen.py --typology / build_bundle.add_typology, ships a cluster data column, no stats badge) or who-defies-the-model (rank the entities that most break the certified joint fit by |residual_z| — screen.py --defiers / build_bundle.add_residual_plot, ships the certified model badge + an actual-vs-predicted defiers scatter). The single-driver framing is allowed ONLY when predictors are NOT collinear (low VIF). Trust the integrity gate's recompute of the residual columns / cluster partition; never hand-edit predicted/residual/residual_z or the cluster label.
```

### LESSON 2026-06-16-note-001

```taste
date: 2026-06-16
slug: -
topic: timeliness is a weighted bonus, not a gate (supersedes seed-001)
decision: note
reason: An 11/12-composite, novel, structure-first evergreen finding was forced to fake a news peg to satisfy the timeliness mandate. Timeliness should strengthen a pick, not gate it.
lesson: Timeliness is a weighted BONUS, not a gate. A live news peg strengthens a pick but its absence never disqualifies a strong finding; what kills an evergreen story is low NOVELTY (a textbook/ecological-fallacy chestnut — the Novelty gate's job), not the lack of a peg. NEVER bolt a thin or fake timeliness peg onto an otherwise-strong, novel, deep finding — especially a structure-first one (defiers/typology, Synthesis 3): a pick that clears the evergreen floor (composite >= 9, Novelty >= 2, Synthesis >= 2) on structural depth is fully publishable with no headline. Keep starting every run from the Stage-1 news harvest for OBSERVATION / anti-confirmation (that is still binding) — only the SCORING weight of timeliness changes. Supersedes seed-001-news-cycle-relevance's 'timeliness is mandatory' framing; the real intent of that reject (kill evergreen TEXTBOOK patterns) is preserved by the Novelty gate.
```

### LESSON 2026-06-16-note-002

```taste
date: 2026-06-16
slug: -
topic: control for the obvious size/exposure confound before shipping a null OR a relationship
decision: note
reason: A count/total outcome (e.g. acres burned) correlated with — or shown as NOT correlated with — a driver is a size artifact until size is held constant; the "does the null survive?" check must be the default, not an afterthought.
lesson: Before you ship a relationship OR a null whose outcome is a COUNT / TOTAL / EXTENT (acres, deaths, cases, total emissions), control for the obvious SIZE / EXPOSURE confound — land area, population, the denominator, time at risk. Bigger units have more of everything, so a raw count-vs-driver correlation AND a raw "no relationship" null are both size artifacts until you hold size constant. Run the control by DEFAULT: residualize/normalize on the size variable and read the partial r — on catalog ids `catalog/derive.py residualize`, on fresh/in-bundle rows `add_regression_from_dataset(ds, outcome=Y, predictors=[size, predictor])` (read the predictor's certified partial_r; ≈0 ⇒ it was size, the null survives; still substantial ⇒ a genuine finding). A null shipped WITHOUT this control is the textbook trap, not a finding. The certified analytical helpers now run on fresh-fetched / hand-built rows too (add_fresh_dataset + the add_*_from_dataset twins), so there is no excuse to skip the control just because the data isn't a catalog id. When the real story is how UNEVENLY a quantity is spread (a few units carry most of the total), ship the certified add_concentration badge (Gini + top-k share, recomputed from rows) rather than an uncertified caption number.
```

### LESSON 2026-06-19-note-001

```taste
date: 2026-06-19
slug: -
topic: a single-source bare correlation is a draft, not a finding (synthesis floor)
decision: note
reason: A relationship story whose whole throughline traces to one root source and shows nothing but a raw bivariate scatter is thin synthesis; the value is in the join nobody computed and the mechanism cut, not the correlation itself.
lesson: A bare bivariate correlation off ONE root source is a DRAFT, never a finding. A relationship throughline must clear two structural bars (the `single-source-no-mechanism` gate, scoring.md Axis 4): >= 2 DISTINCT ROOT SOURCES (publisher + source_url, traced through derived_from; a derived join folds its second source in and counts) AND >= 1 MECHANISM BEAT (a decomposition / categorical-eta² / concentration / within-entity fixed-effects / defiers-residual / typology cut — a plain `correlation` or ordinary `regression` is NOT a mechanism). A single-source raw-correlation display fails both and caps at Synthesis 1 — it cannot win. Prefer the one-call synthesis primitives: `join_sources(ids, year=, normalize_by=)` for the unreasonable join (combine sources nobody bothers to put together), `control_for(outcome, predictor, confounds, year=)` to partial out a confound (the mechanism beat for a tempting pair), `screen_universe(outcome)` / `screen.py --universe` to scan the whole field for what survives and who defies it.
```

### LESSON 2026-06-19-note-002

```taste
date: 2026-06-19
slug: -
topic: when a pair looks interesting, decompose it or scan the universe for its defiers
decision: note
reason: The owner wants exhaustiveness and mechanism, not a lone tempting scatter — interrogate the whole field for an outcome and surface who breaks the rule rather than crowning one pair.
lesson: When a pair looks interesting, do ONE of two things before it counts as a finding — never ship the raw scatter alone. (1) DECOMPOSE it: `control_for(id_outcome, id_predictor, confound_ids, year=)` partials a confound out in one call and returns the decomposition badge (total_r / adjusted_r / partial_r / share) + a lineage-carrying derived dataset — does the link survive the obvious driver or collapse? (2) SCAN THE UNIVERSE for who defies it: `screen_universe(outcome_id)` / `screen.py --universe <Y>` ranks every joinable candidate net of the wealth/size control, surfaces the top defiers by |residual_z|, and flags any Simpson's reversal touching the outcome — the exhaustive-scan-then-defier shape, where the exhaustiveness IS the authority. The defiers / decomposition / typology cut is the mechanism beat that lifts a relationship off the synthesis floor.
```

### LESSON 2026-06-19-note-003

```taste
date: 2026-06-19
slug: -
topic: spine-first orchestration is the default for multi-source pieces; the join is the unit
decision: note
reason: An ambitious multi-source piece holds one voice on one throughline only when the lead editor commits the thesis and a beat skeleton FIRST, fans out one researcher per beat to return certified evidence, then JOINS sources answering the same beat into shared panels — never one chart per source.
lesson: Spine-first orchestration is the DEFAULT for any ambitious multi-source piece. Commit the spine before deep research: a one-sentence thesis + an ordered beat skeleton where EACH BEAT IS A QUESTION the thesis must answer (3-5 beats), persisted via set_spine(thesis, beats). Then fan out one researcher subagent per beat (in parallel) with a tight brief — answer THIS beat's question: find/fetch the raw data, compute a CERTIFIED relationship via the catalog primitives, and return the dataset(s) + certified relationship + a one-line candidate claim; do NOT write narrative, do NOT submit. Researchers return EVIDENCE, not prose; the lead editor owns the single voice. Integrate by JOINING the sources that answer the same beat into ONE panel (join_sources / control_for / screen_universe) and attaching each surviving visual to its beat via beat_id — the unit is the JOIN (many sources → a few rich joined panels), never the source. The coherence gate (core/coherence.py, runs in submit when a spine is present) enforces this: coherence-dangling-beat is FATAL, and coherence-orphan-visual / coherence-empty-beat / coherence-orphan-source / coherence-thin-synthesis are WARNs to fix before submit.
```

### LESSON 2026-06-19-note-004

```taste
date: 2026-06-19
slug: -
topic: source/chart count is an outcome of the thesis, never a target — padding beats to inflate breadth is a reject
decision: reject
reason: Breadth-for-breadth's-sake is slop. A thesis that genuinely needs four sources ships four; padding the spine with off-thesis beats to inflate source/chart count manufactures filler that dilutes the throughline.
lesson: Source/chart count is an OUTCOME of a genuinely multi-faceted thesis, never a target. A thesis that needs 4 sources ships 4 — do not pad the spine with extra beats to hit a number. Every beat must advance the ONE thesis; an interesting but off-thesis beat is CUT, not narrated, and a beat with no certified evidence is CUT, not narrated. Breadth-for-breadth's-sake is a reject (coherence-thin-synthesis flags many sources but nothing joined). The richness comes from JOINING sources on one spine (the JOIN is the unit), not from accumulating sources or charts.
```
