import React, { useMemo } from 'react';
import { site } from '../content/site';
import verdicts from '../content/verdicts.json';

/**
 * THE RIGOR PANEL — "how the gate actually behaves" (NORTHSTAR: "How the gate
 * actually behaves (the rigor panel)").
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  WHY THIS EXISTS (load-bearing)
 *  Catches are the wow; the FALSE-POSITIVE rate is the rigor. A skeptical
 *  engineer's first question about any detector is "how often does it cry
 *  wolf?" — so this panel surfaces the MEASURED numbers from the offline
 *  adversarial eval (eval/bake_verdicts.py → verdicts.json):
 *    • catch-rate  — of the injected fabrications that SHOULD be caught
 *      (`expected_caught === true`), how many were (`caught === true`).
 *    • FP-rate     — of the clean baselines, how many were wrongly flagged
 *      (`clean.verdict !== 'clean'`).
 *  The documented boundaries (`expected_caught === false`) are listed
 *  separately as KNOWN LIMITS — they are correctly NOT caught, not failures.
 *
 *  Every number is DERIVED from the JSON at render time (see `deriveRigor`),
 *  never hardcoded, so the copy stays true if the corpus changes.
 * ───────────────────────────────────────────────────────────────────────────
 *
 * Mounted ONCE at page level (StoryPage) — this is aggregate gate behaviour,
 * NOT per-visual. Static, client-side only: no backend, no model, no state.
 */

/** One baked attack case, as shaped by eval/bake_verdicts.py. */
interface BakedAttack {
  mode: string;
  label: string;
  expected_caught: boolean;
  caught: boolean;
  verdict: string;
}

/** One baked story: a clean baseline + its injected attacks. */
interface BakedStory {
  clean: { verdict: string };
  attacks: BakedAttack[];
}

/** A documented boundary surfaced honestly as a known limit. */
export interface RigorBoundary {
  mode: string;
  /** A representative human label from the eval (e.g. the attack's `label`). */
  label: string;
}

/** The numbers this panel renders — all derived from the baked eval output. */
export interface RigorStats {
  /** Injected fabrications that SHOULD be caught, and how many were. */
  caught: number;
  catchTotal: number;
  /** Clean baselines wrongly flagged, and how many clean baselines there are. */
  falsePositives: number;
  cleanTotal: number;
  /** The documented boundaries — correctly NOT caught (the known limits). */
  boundaries: RigorBoundary[];
  /** Corpus size (number of stories in the eval). */
  storyCount: number;
}

/**
 * Derive the measured rigor numbers from the baked verdicts. Pure + exported so
 * a test can assert the panel reads its figures from the corpus, never hardcodes
 * them. Boundaries are de-duplicated by `mode` (one row per documented limit).
 */
export function deriveRigor(stories: BakedStory[]): RigorStats {
  let caught = 0;
  let catchTotal = 0;
  let falsePositives = 0;
  const boundaries = new Map<string, RigorBoundary>();

  for (const story of stories) {
    // FP-rate: a clean baseline that the gate did NOT leave clean is a false positive.
    if (story.clean.verdict !== 'clean') falsePositives += 1;

    for (const attack of story.attacks) {
      if (attack.expected_caught) {
        catchTotal += 1;
        if (attack.caught) caught += 1;
      } else {
        // A case the gate is documented NOT to catch — a known limit, not a miss.
        if (!boundaries.has(attack.mode)) {
          boundaries.set(attack.mode, { mode: attack.mode, label: attack.label });
        }
      }
    }
  }

  return {
    caught,
    catchTotal,
    falsePositives,
    cleanTotal: stories.length,
    boundaries: [...boundaries.values()],
    storyCount: stories.length,
  };
}

/** Whole-number percentage from a ratio (0 / total → "0%"). */
const pct = (num: number, total: number): string =>
  total === 0 ? '—' : `${Math.round((num / total) * 100)}%`;

/** A single measured metric: a big tabular-nums value over a labelled note. */
const Metric: React.FC<{
  heading: string;
  value: string;
  sub: string;
  note: string;
  tone: 'good' | 'rigor';
  testid: string;
}> = ({ heading, value, sub, note, tone, testid }) => (
  <div className="flex-1 rounded-md border border-surface-border bg-surface-card px-3.5 py-3" data-testid={testid}>
    <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
      {heading}
    </span>
    <div className="mt-1 flex items-baseline gap-2">
      <span
        className={`font-serif text-[22px] font-semibold tabular-nums ${
          tone === 'good' ? 'text-ink' : 'text-emerald-700'
        }`}
      >
        {value}
      </span>
      <span className="text-[11px] tabular-nums text-ink-muted">{sub}</span>
    </div>
    <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-muted">{note}</p>
  </div>
);

export const RigorPanel: React.FC = () => {
  const copy = site.rigorPanel;
  const stats = useMemo(() => deriveRigor(verdicts.stories as BakedStory[]), []);

  // Nothing to report if the corpus is empty — fail quiet, never assert.
  if (stats.catchTotal === 0 && stats.cleanTotal === 0) return null;

  return (
    <section
      className="rounded-lg border border-surface-border bg-surface-inset px-4 py-4"
      aria-label={copy.label}
      data-testid="rigor-panel"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-surface-border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-ink-light">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-600" />
        {copy.label}
      </span>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>

      {/* The two measured numbers, side by side: catches (wow) + FP (rigor). */}
      <div className="mt-3.5 flex flex-col gap-2.5 sm:flex-row">
        <Metric
          testid="rigor-catch-rate"
          tone="good"
          heading={copy.catchRateHeading}
          value={copy.catchRateValue(stats.caught, stats.catchTotal)}
          sub={copy.catchRatePct(pct(stats.caught, stats.catchTotal))}
          note={copy.catchRateNote}
        />
        <Metric
          testid="rigor-fp-rate"
          tone="rigor"
          heading={copy.fpRateHeading}
          value={copy.fpRateValue(stats.falsePositives, stats.cleanTotal)}
          sub={copy.fpRatePct(pct(stats.falsePositives, stats.cleanTotal))}
          note={copy.fpRateNote(stats.cleanTotal)}
        />
      </div>

      {/* Documented boundaries — correctly NOT caught, listed as known limits. */}
      {stats.boundaries.length > 0 && (
        <div className="mt-4" data-testid="rigor-boundaries">
          <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
            {copy.boundariesHeading}
          </span>
          <p className="mt-1.5 text-[12px] leading-relaxed text-ink-muted">{copy.boundariesIntro}</p>
          <ul className="mt-2 flex flex-col gap-1.5">
            {stats.boundaries.map((b) => (
              <li
                key={b.mode}
                className="flex gap-2 text-[12px] leading-relaxed text-ink-light"
                data-testid={`rigor-boundary-${b.mode}`}
              >
                <span aria-hidden className="mt-1 inline-block h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500/70" />
                <span>{copy.boundaryLabels[b.mode] ?? b.label}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] italic leading-relaxed text-ink-muted">{copy.boundariesTie}</p>
        </div>
      )}

      <p className="mt-3 border-t border-surface-border pt-2.5 text-[11px] italic leading-relaxed text-ink-muted">
        {copy.footnote(stats.storyCount)}
      </p>
    </section>
  );
};
