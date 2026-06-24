import React, { useMemo, useState } from 'react';
import demoStory from '../data/demo-story.json';
import type { Story, Visual } from '../types/story';
import { site } from '../content/site';
import { resolveVerification } from '../lib/verification';
import { Term } from './Term';

/**
 * SPOT THE LIE (Act 2) — the signature demo moment. The SAME finding is shown two ways:
 * a fluent "Generic AI" column that states a FABRICATED correlation (r = −0.80) as fact,
 * and the "Throughline" column where that same number is a tappable RECEIPT flagged as the
 * suspect. The visitor presses one button and the gate's Pearson core recomputes the real r
 * LIVE in the browser from the FIXED shipped rows — stamping the lie REJECTED.
 *
 * TRUST CONTRACT (load-bearing): the fabricated −0.80 is clearly-framed demo content — what a
 * generic AI would let you publish. The CATCH is REAL: the REJECTED verdict, the recomputed
 * value (the certified −0.24), and the delta ALL come from `descriptor.recompute()` (the same
 * core the gate uses), never hardcoded. The lie is an inflated CORRELATION magnitude, kept
 * strictly correlational.
 *
 * OFFLINE-ONLY: reads the bundled broadband story directly (no API), like VerificationHero.
 */

/** The demo lie — a fabricated "tight link" foil; the real r on these rows is −0.24, so it rejects. */
const FABRICATED_R = -0.8;

const story = demoStory as unknown as Story;

/** The story's correlation visual: relationship === 'correlation' with a numeric pearson_r. */
function findCorrelationVisual(s: Story): Visual | undefined {
  return s.visuals.find(
    (v) => v.stats?.relationship === 'correlation' && typeof v.stats?.pearson_r === 'number',
  );
}

/**
 * A clickable inline "receipt" for a headline number — a number you can TAP to check. Renders a
 * keyboard-accessible <button> (tabular-nums, subtle underline); when `flagged`, a suspect amber
 * tint + a "?" glyph signal "tap to check". Presentation-only — the parent supplies behavior.
 * Exported for reuse (Act 6).
 */
export const ReceiptNumber: React.FC<{
  value: React.ReactNode;
  flagged?: boolean;
  onClick?: () => void;
  ariaLabel?: string;
}> = ({ value, flagged = false, onClick, ariaLabel }) => {
  const base =
    'inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-semibold tabular-nums transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2';
  const tone = flagged
    ? 'border border-amber-500/60 bg-amber-500/10 text-amber-700 hover:bg-amber-500/20'
    : 'border border-green-600/50 bg-green-600/10 text-green-700';
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!onClick}
      aria-label={ariaLabel}
      className={`${base} ${tone} ${onClick ? 'cursor-pointer' : 'cursor-default'} border-b-2 border-dotted`}
    >
      <span>{value}</span>
      {flagged && <span aria-hidden className="text-[0.85em] font-bold opacity-80">?</span>}
    </button>
  );
};

/** A column header chip + tagline, shared by both newsroom columns. */
const ColumnHead: React.FC<{ label: string; tagline: string; muted?: boolean }> = ({
  label,
  tagline,
  muted = false,
}) => (
  <div className="flex flex-col gap-1.5">
    <span
      className={`inline-flex w-fit items-center rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] ${
        muted ? 'bg-surface-inset text-ink-muted' : 'bg-accent-tint text-accent'
      }`}
    >
      {label}
    </span>
    <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
      {tagline}
    </span>
  </div>
);

/** `embedded` drops the full-bleed `border-y … py-12` wrapper so the act renders as plain
    modal-panel content. The two columns, the Check button, and the live recompute are untouched. */
export const SpotTheLie: React.FC<{ embedded?: boolean }> = ({ embedded = false }) => {
  const copy = site.spotTheLie;
  const visual = useMemo(() => findCorrelationVisual(story), []);
  const descriptor = useMemo(() => {
    if (!visual) return null;
    const desc = resolveVerification(visual.stats, story.datasets);
    return desc && desc.mode === 'live' && desc.device === 'correlation' ? desc : null;
  }, [visual]);

  const [checked, setChecked] = useState(false);

  if (!descriptor) return null; // defensive: nothing to demo

  // ── THE CATCH — every figure here is REAL, recomputed live from the FIXED shipped rows. ──
  const recomputed = descriptor.recompute();
  const fabricated = FABRICATED_R;
  const band = descriptor.tolerance;
  const reproduces = recomputed !== null && Math.abs(fabricated - recomputed) <= band;
  const delta = recomputed !== null ? Math.abs(fabricated - recomputed) : null;
  // The shipped-row count, woven into the reveal so the catch names its real sample size.
  const rowCount = descriptor.dataset.rows.length.toLocaleString('en-US');

  return (
    <div className={embedded ? '' : 'border-y border-surface-border bg-surface-card/30 py-12 sm:py-16'}>
      {/* Eyebrow + prompt. The eyebrow is suppressed in the modal (the progress rail names the act). */}
      {!embedded && (
        <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">{copy.label}</p>
      )}
      <p className={`max-w-3xl font-serif text-[1.0rem] leading-relaxed text-ink-light sm:text-[1.075rem] ${embedded ? '' : 'mt-2'}`}>
        {copy.prompt}
      </p>

      {/* The two newsrooms, side by side (stack on mobile). */}
      <div className="mt-7 grid gap-5 lg:grid-cols-2 lg:items-stretch">
        {/* LEFT — Generic AI: fluent, confident, the fabricated −0.80 as ordinary prose. */}
        <div className="flex flex-col gap-3 rounded-lg border border-surface-border bg-surface-inset/60 p-5 opacity-90">
          <ColumnHead label={copy.genericLabel} tagline={copy.genericTagline} muted />
          <p className="font-serif text-[15px] leading-relaxed text-ink-muted">{copy.genericProse}</p>
          <p className="mt-auto text-[11px] italic leading-relaxed text-ink-muted">{copy.genericFootnote}</p>
        </div>

        {/* RIGHT — Throughline: same finding, the correlation is a flagged receipt. */}
        <div className="flex flex-col gap-3 rounded-lg border border-accent/30 bg-surface-card p-5">
          <ColumnHead label={copy.throughlineLabel} tagline={copy.throughlineTagline} />
          <p className="font-serif text-[15px] leading-relaxed text-ink-light">
            {copy.throughlineProse}{' '}
            <span className="whitespace-nowrap">
              <Term name="pearson_r">correlation</Term>{' '}
              <ReceiptNumber
                value={descriptor.format(fabricated)}
                flagged
                onClick={() => setChecked(true)}
                ariaLabel={copy.suspectHint}
              />
            </span>
          </p>
          <p className="text-[11px] leading-relaxed text-ink-muted">{copy.suspectHint}</p>

          {/* THE CTA — recomputes live in the browser and stamps the verdict. */}
          {!checked && (
            <button
              type="button"
              onClick={() => setChecked(true)}
              className="mt-1 inline-flex min-h-[44px] w-fit items-center justify-center rounded-md bg-accent px-4 py-2 text-[13px] font-bold uppercase tracking-[0.14em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
              data-testid="spot-check"
            >
              {copy.checkCta}
            </button>
          )}

          {/* THE REVEAL — the verdict is DERIVED from the live recompute (reproduces?), never a
              constant stamp: REJECTED when the claim doesn't reproduce, CERTIFIED when it does.
              For this demo's fabricated −0.80 it rejects, but the branch is genuinely computed. */}
          {checked && recomputed !== null && delta !== null && (
            <div className="mt-1 flex flex-col gap-2.5" data-testid="spot-reveal" aria-live="polite">
              {reproduces ? (
                <>
                  <span
                    className="inline-flex w-fit items-center rounded-md border-2 border-green-600/70 bg-green-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-green-600"
                    data-testid="spot-certified"
                  >
                    {copy.reproduced}
                  </span>
                  <p className="text-[12.5px] leading-relaxed text-ink-light">
                    {copy.revealReproduced(descriptor.format(recomputed))}
                  </p>
                </>
              ) : (
                <>
                  <span
                    className="inline-flex w-fit items-center rounded-md border-2 border-red-600 bg-red-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-red-600"
                    data-testid="spot-rejected"
                  >
                    {copy.rejected}
                  </span>
                  <p className="text-[12.5px] leading-relaxed text-ink-light">
                    {copy.revealRejected(
                      descriptor.format(fabricated),
                      descriptor.format(recomputed),
                      delta.toFixed(2),
                      rowCount,
                    )}
                  </p>
                </>
              )}
              {/* The now-corrected Throughline number, as a certified (green) receipt. */}
              <p className="flex flex-wrap items-center gap-2 text-[12px] text-ink-muted">
                <span>{copy.certifiedReceiptLabel}</span>
                <ReceiptNumber
                  value={<span data-testid="spot-recomputed">{descriptor.format(recomputed)}</span>}
                />
              </p>
              <p className="text-[11px] italic leading-relaxed text-ink-muted">{copy.recomputedNote}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
