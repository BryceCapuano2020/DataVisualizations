import React from 'react';
import { site } from '../content/site';
import { RealIncident } from './RealIncident';
import { RigorPanel } from './RigorPanel';
import { Term } from './Term';

/**
 * THE HONEST LIMITS (Act 5) — "where it works, and where it stops".
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  COMPOSITION, NOT REINVENTION (load-bearing)
 *  This is the credibility close: it mounts the two existing verification-
 *  furniture pieces UNCHANGED under one plain-language frame —
 *    • <RealIncident /> — the real fabrication the gate did NOT catch (2ea7364),
 *    • <RigorPanel />    — the catch-rate / false-positive numbers, every one
 *      DERIVED from verdicts.json at render (never hardcoded here),
 *  and adds the third honest boundary in between: the gate certifies the
 *  CORRELATION, never the causal claim Act 1's pull-quote asserts. That bullet's
 *  text comes from site.honestLimits.causalLimit(site.stakes.quote) so Act 1 and
 *  Act 5 quote the same single source of truth.
 *
 *  This component is layout + the new intro + the causal bullet. It owns no
 *  numbers and reimplements nothing — overclaiming or recomputing here would
 *  undo the honesty the section is selling.
 * ───────────────────────────────────────────────────────────────────────────
 */
export const HonestLimits: React.FC = () => {
  const copy = site.honestLimits;
  // The canonical causal-limit text embeds Act 1's pull-quote (single source of
  // truth). Split it around the first "correlation" so that one word can carry an
  // inline gloss without changing the sentence.
  const causalText = copy.causalLimit(site.stakes.quote);
  const at = causalText.toLowerCase().indexOf('correlation');
  const causalParts =
    at === -1
      ? { before: causalText, term: '', after: '' }
      : {
          before: causalText.slice(0, at),
          term: causalText.slice(at, at + 'correlation'.length),
          after: causalText.slice(at + 'correlation'.length),
        };
  return (
    <section className="flex flex-col gap-5" aria-label={copy.label} data-testid="honest-limits">
      <div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-surface-border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-ink-light">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-ink-muted" />
          {copy.label}
        </span>
        <h2 className="mt-2.5 font-display text-[20px] font-semibold leading-tight text-ink">
          {copy.heading}
        </h2>
        <p className="mt-2 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>
      </div>

      {/* The real miss — mounted unchanged. */}
      <RealIncident />

      {/* The causal-overreach boundary — recomputable correlation, uncertifiable cause.
          Text is the single-source-of-truth string embedding Act 1's pull-quote; the
          word "correlation" is glossed inline via <Term> without altering the prose. */}
      <div
        className="rounded-lg border border-amber-500/40 bg-amber-500/[0.06] px-4 py-3.5"
        data-testid="causal-limit"
      >
        <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
          {copy.label}
        </span>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink-light">
          {causalParts.before}
          {causalParts.term ? <Term name="pearson_r">{causalParts.term}</Term> : null}
          {causalParts.after}
        </p>
      </div>

      {/* The measured rigor numbers — derived from verdicts.json, not hardcoded. */}
      <RigorPanel />
    </section>
  );
};
