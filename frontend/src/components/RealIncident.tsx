import React from 'react';
import { site } from '../content/site';

/**
 * REAL-INCIDENT ANCHOR — the anti-"it's circular" element (NORTHSTAR:
 * "Real fabrication, real run (the anti-'it's circular' anchor)").
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  HONESTY CONTRACT (load-bearing — overclaiming here is self-defeating)
 *  This recounts a REAL fabrication a real agent shipped: a caption claiming
 *  Pearson r = −0.93 when the real r on its rows was −0.958 (commit 2ea7364).
 *  It must be framed EXACTLY as it happened: the miss SLIPPED the structured
 *  gate because it was stated only in prose with NO badge to recompute, and was
 *  caught in HUMAN REVIEW — not by the gate. We never imply the gate caught it.
 *  That miss is precisely why every load-bearing number must now be a recomputed
 *  badge, and why the prose gap is a NAMED limit (ties forward to Depth-3).
 * ───────────────────────────────────────────────────────────────────────────
 *
 * A static informational card — no interaction. All prose lives in
 * `site.realIncident`; the figures are fixed because the incident is fixed.
 * Mounted ADJACENT to the tamper studio, gated to the flagship correlation
 * visual via the same `pickTamperDataset` seam (see VisualBlock).
 */

/** A fixed receipt figure rendered in the publication's serif tabular-nums voice. */
const Figure: React.FC<{ label: string; value: string; tone?: 'claim' | 'truth' }> = ({
  label,
  value,
  tone,
}) => (
  <div className="flex flex-col gap-0.5">
    <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
      {label}
    </span>
    <span
      className={`font-serif text-[15px] font-semibold tabular-nums ${
        tone === 'claim' ? 'text-red-600 line-through decoration-red-600/40' : 'text-ink'
      }`}
    >
      {value}
    </span>
  </div>
);

export const RealIncident: React.FC = () => {
  const copy = site.realIncident;
  return (
    <section
      className="mt-5 rounded-lg border border-surface-border bg-surface-inset px-4 py-4"
      aria-label={copy.label}
      data-testid="real-incident"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-red-600/40 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-red-600">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-red-600" />
        {copy.label}
      </span>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>

      {/* The fixed receipt: claimed vs. real, with the commit reference. */}
      <div className="mt-3 flex flex-wrap items-end gap-x-6 gap-y-2 rounded-md border border-surface-border bg-surface-card px-3.5 py-3">
        <Figure label={copy.claimedLabel} value={copy.claimedValue} tone="claim" />
        <Figure label={copy.actualLabel} value={copy.actualValue} tone="truth" />
        <div className="flex flex-col gap-0.5">
          <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
            {copy.commitLabel}
          </span>
          <code className="font-mono text-[12px] tabular-nums text-ink-light">
            {copy.commitValue}
          </code>
        </div>
      </div>

      <p className="mt-3 text-[12px] leading-relaxed text-ink-muted">{copy.body}</p>

      <p className="mt-2.5 border-t border-surface-border pt-2.5 text-[11px] italic leading-relaxed text-ink-muted">
        {copy.lesson}
      </p>
    </section>
  );
};
