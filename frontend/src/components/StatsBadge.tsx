import React from 'react';
import type { VisualStats } from '../types/story';

interface StatsBadgeProps {
  stats: VisualStats;
}

function fmt(n: number): string {
  // Keep a clean two-decimal correlation read, trimming a trailing zero pair.
  const s = n.toFixed(2);
  return s.replace(/\.00$/, '');
}

/**
 * "Curiosity, not causation" — a deliberate editorial badge for a relationship
 * chart. Surfaces the correlation, sample size, optional 95% CI, a robustness
 * note, and an honest reminder that this is an association, not a cause.
 */
export const StatsBadge: React.FC<StatsBadgeProps> = ({ stats }) => {
  const hasR = typeof stats.pearson_r === 'number';
  const hasN = typeof stats.n === 'number';
  const hasCi = typeof stats.ci_low === 'number' && typeof stats.ci_high === 'number';

  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          Correlation
        </span>
        {hasR && (
          <span className="font-serif text-[15px] text-ink">
            r&nbsp;=&nbsp;
            <span className="font-semibold tabular-nums">{fmt(stats.pearson_r as number)}</span>
          </span>
        )}
        {hasN && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{stats.n}</span>
          </span>
        )}
        {hasCi && (
          <span className="text-[12px] text-ink-muted">
            95% CI{' '}
            <span className="tabular-nums">
              [{fmt(stats.ci_low as number)}, {fmt(stats.ci_high as number)}]
            </span>
          </span>
        )}
      </div>
      {stats.robustness && (
        <p className="mt-2 text-[12.5px] leading-relaxed text-ink-muted">
          <span className="font-semibold text-ink-light">Robustness:</span> {stats.robustness}
        </p>
      )}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        An association, not proof of cause — the two measures move together, but this chart
        does not establish that one drives the other.
      </p>
    </div>
  );
};
