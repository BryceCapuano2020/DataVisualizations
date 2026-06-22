import React, { useMemo, useState } from 'react';
import type { Dataset, VisualStats } from '../types/story';
import { site } from '../content/site';
import { formatFixed } from '../lib/format';
import { judgeClaim, TAMPER_TOLERANCE } from '../lib/tamper';

/**
 * FIND-THE-LIMIT — the prose-gap discovery interaction (NORTHSTAR Depth 3).
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  HONESTY CONTRACT (load-bearing — the whole point is to NOT overclaim)
 *  This is the interactive counterpart of the real-incident anchor: it lets a
 *  visitor route the SAME false number through two channels and watch the
 *  outcomes diverge.
 *    • BADGE channel  → a structured number the gate recomputes from the fixed
 *      rows (`judgeClaim` → `pearson`) → REJECTED, in the gate's Finding voice.
 *    • PROSE channel  → the identical lie, living only in a sentence. There is
 *      no structured number to recompute, so the gate is SILENT and the lie
 *      PASSES. We say this plainly: it is the boundary, stated not hidden.
 *  Never imply the prose gap is small, solved, or closed — shipping "here is
 *  exactly where I stop working" is the credibility feature.
 * ───────────────────────────────────────────────────────────────────────────
 *
 * Client-side only — no backend, no model, no global state. The recompute reuses
 * the same fixed-rows core as the tamper studio. Gated to the flagship
 * recomputable-correlation visual via the shared `pickTamperDataset` seam.
 */

interface FindTheLimitProps {
  stats: VisualStats;
  /** The dataset named by `stats.source_dataset_id` — its rows are the ground truth. */
  dataset: Dataset;
}

type Channel = 'badge' | 'prose';

/** Signed r to 2dp, e.g. "+0.42" / "−0.54". */
const fmtR = (n: number): string => formatFixed(n, 2, true);

export const FindTheLimit: React.FC<FindTheLimitProps> = ({ stats, dataset }) => {
  const copy = site.findTheLimit;

  // ── The FIXED ground-truth columns. value_columns is [x, y]. ──
  const [xField, yField] = stats.value_columns as [string, string];
  const { xs, ys } = useMemo(() => {
    const xs: number[] = [];
    const ys: number[] = [];
    for (const row of dataset.rows) {
      const x = row[xField];
      const y = row[yField];
      if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
        xs.push(x);
        ys.push(y);
      }
    }
    return { xs, ys };
  }, [dataset.rows, xField, yField]);

  // The certified value recomputed ONCE from the fixed rows — the truth both
  // channels carry the SAME lie against. Also the badge channel's snap-back.
  const certified = useMemo(() => judgeClaim(xs, ys, 0).recomputed, [xs, ys]);

  // A single fabricated number, fixed so the comparison is honest: it is the
  // identical lie down both channels. Picked far from the truth (and clamped to
  // a valid r) so the badge channel unambiguously rejects.
  const lie = useMemo(() => {
    if (certified === null) return 0;
    const inflated = certified >= 0 ? 0.95 : -0.95;
    return Math.max(-1, Math.min(1, inflated));
  }, [certified]);

  const [channel, setChannel] = useState<Channel>('badge');

  if (xs.length < 3 || certified === null) return null;

  // Badge channel: the gate recomputes from the fixed rows and rejects the lie.
  const verdict = judgeClaim(xs, ys, lie);
  const tol = TAMPER_TOLERANCE.toFixed(2);

  const isBadge = channel === 'badge';

  return (
    <section
      className="mt-5 rounded-lg border border-surface-border bg-surface-inset px-4 py-4"
      aria-label={copy.label}
      data-testid="find-the-limit"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-surface-border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-ink-light">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-ink-muted" />
        {copy.label}
      </span>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>

      {/* The fixed lie being routed both ways. */}
      <div className="mt-3 flex flex-wrap items-center gap-x-2 text-[12px] text-ink-muted">
        {copy.theLie}&nbsp;
        <span className="font-serif text-[14px] font-semibold tabular-nums text-red-600 line-through decoration-red-600/40">
          r = {fmtR(lie)}
        </span>
        <span className="text-ink-muted">
          {copy.truthAside}&nbsp;
          <span className="font-serif tabular-nums text-ink-light">r = {fmtR(certified)}</span>
        </span>
      </div>

      {/* Two-path channel toggle. */}
      <div
        className="mt-3.5 inline-flex rounded-md border border-surface-border p-0.5"
        role="tablist"
        aria-label={copy.channelGroupLabel}
      >
        {(['badge', 'prose'] as Channel[]).map((c) => {
          const active = channel === c;
          return (
            <button
              key={c}
              type="button"
              role="tab"
              aria-selected={active}
              data-testid={`channel-${c}`}
              onClick={() => setChannel(c)}
              className={`rounded px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.1em] transition-colors ${
                active ? 'bg-surface-card text-ink' : 'text-ink-muted hover:text-ink-light'
              }`}
            >
              {c === 'badge' ? copy.asBadge : copy.asProse}
            </button>
          );
        })}
      </div>

      {/* The routed claim, rendered as it would actually ship in each channel. */}
      <div className="mt-3 rounded-md border border-surface-border bg-surface-card px-3.5 py-3">
        {isBadge ? (
          <span className="inline-flex items-center gap-2 rounded-md border border-surface-border px-2.5 py-1 text-[12px]">
            <span className="text-[9px] font-bold uppercase tracking-[0.14em] text-ink-muted">
              {copy.badgeChipLabel}
            </span>
            <span className="font-serif font-semibold tabular-nums text-ink">r = {fmtR(lie)}</span>
          </span>
        ) : (
          <p className="font-serif text-[13px] italic leading-relaxed text-ink-light">
            {copy.proseSentence(fmtR(lie))}
          </p>
        )}
      </div>

      {/* The gate's outcome — opposite by channel. */}
      <div className="mt-3.5" aria-live="polite">
        {isBadge ? (
          <div className="flex flex-col gap-2">
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-red-600 bg-red-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-red-600"
              data-testid="ftl-verdict-rejected"
            >
              {copy.rejected}
            </span>
            <p className="font-mono text-[12px] leading-relaxed text-ink-light" data-testid="ftl-finding">
              {copy.rejectedFinding(
                fmtR(lie),
                fmtR(certified),
                (verdict.delta ?? 0).toFixed(2),
                tol,
              )}
            </p>
            <p className="text-[12px] leading-relaxed text-ink-muted">{copy.badgeExplain}</p>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-amber-500/70 bg-amber-500/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-amber-600"
              data-testid="ftl-verdict-slips"
            >
              {copy.slips}
            </span>
            <p className="text-[12px] leading-relaxed text-ink-light" data-testid="ftl-boundary">
              {copy.boundary}
            </p>
          </div>
        )}
      </div>

      <p className="mt-3 border-t border-surface-border pt-2.5 text-[11px] italic leading-relaxed text-ink-muted">
        {copy.footnote}
      </p>
    </section>
  );
};
