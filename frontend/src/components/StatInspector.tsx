import React from 'react';
import type { ConfidenceInterval, Robustness, SourceFingerprint } from '../types/story';
import { site } from '../content/site';
import { formatConfidenceLevel, formatRange } from '../lib/format';

/**
 * Integrity-certified confidence interval, rendered inline as understated,
 * secondary copy next to the badge's headline statistic. `fmt` is the badge's
 * OWN value formatter, so the interval reads in the same unit/magnitude as the
 * headline (a correlation CI like a correlation, a percent CI like a percent).
 * Renders nothing when `ci` is absent — badges without one are unchanged.
 */
export const CiLine: React.FC<{ ci?: ConfidenceInterval; fmt: (n: number) => string }> = ({ ci, fmt }) => {
  if (!ci || typeof ci.low !== 'number' || typeof ci.high !== 'number') return null;
  const level = formatConfidenceLevel(ci.level);
  const range = formatRange(ci.low, ci.high, fmt);
  return (
    <span className="text-[12px] text-ink-muted" aria-label={site.statsBadges.ci.ariaLabel(level, range)}>
      {site.statsBadges.ci.prefix(level)} <span className="tabular-nums">{range}</span>
    </span>
  );
};

/**
 * Integrity-certified leave-one-out robustness, rendered inline as understated,
 * secondary copy next to the badge's headline statistic — consistent with
 * `CiLine`. `fmt` is the badge's OWN value formatter, so the LOO range reads in
 * the same unit/magnitude as the headline. Surfaces the compact, honest signal:
 * the range the estimate spans across all single-point leave-outs, plus — only
 * for a SIGNED stat whose sign reverses (`sign_meaningful && !sign_stable`) — a
 * short factual "sign flips" marker. Renders nothing when `robustness` is absent.
 */
export const RobustnessLine: React.FC<{ robustness?: Robustness; fmt: (n: number) => string }> = ({
  robustness,
  fmt,
}) => {
  if (
    !robustness ||
    typeof robustness.loo_min !== 'number' ||
    typeof robustness.loo_max !== 'number'
  )
    return null;
  const range = formatRange(robustness.loo_min, robustness.loo_max, fmt);
  const fragile = robustness.sign_meaningful === true && robustness.sign_stable === false;
  return (
    <span className="text-[12px] text-ink-muted" aria-label={site.statsBadges.robustness.ariaLabel(range)}>
      {site.statsBadges.robustness.prefix} <span className="tabular-nums">{range}</span>
      {fragile && (
        <span className="italic"> · {site.statsBadges.robustness.signFragile}</span>
      )}
    </span>
  );
};

/** Characters of the source-byte digest shown before the ellipsis. */
const FINGERPRINT_DIGEST_CHARS = 12;

interface StatInspectorProps {
  /** Short label for the headline statistic, e.g. "r", "η²", "R²". */
  valueLabel: string;
  /** The certified headline value, already formatted for display. */
  certifiedValue: React.ReactNode;
  /** Rows the statistic was certified over. */
  n?: number;
  /** Source-byte fingerprint of those rows (root datasets only). */
  fingerprint?: SourceFingerprint;
  /** Future slot for interactive controls (drop-outlier, control-swap). */
  children?: React.ReactNode;
}

/**
 * Presentational host for a certified statistic. It surfaces the headline
 * value, the rows it was certified over, a truncated source-byte fingerprint
 * reference, and a "recomputed by the gate" trust affordance — then renders a
 * `children` slot a later commit will fill with interactive controls. It does
 * NO computation: every value is passed in pre-formatted. Matches the badge's
 * understated visual language (12px muted, tabular numerals, a thin inset).
 */
export const StatInspector: React.FC<StatInspectorProps> = ({
  valueLabel,
  certifiedValue,
  n,
  fingerprint,
  children,
}) => {
  const digest =
    fingerprint && typeof fingerprint.digest === 'string'
      ? `${fingerprint.digest.slice(0, FINGERPRINT_DIGEST_CHARS)}…`
      : null;
  return (
    <div className="rounded-md border border-surface-border bg-surface-inset px-3 py-2 text-[12px] text-ink-muted">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <span className="text-ink-light">
          {valueLabel}&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums text-ink">{certifiedValue}</span>
        </span>
        {typeof n === 'number' && (
          <span>
            {site.statsBadges.inspector.rowsPrefix}&nbsp;=&nbsp;
            <span className="tabular-nums">{n}</span>
          </span>
        )}
        {digest && (
          <span title={fingerprint?.digest}>
            {site.statsBadges.inspector.fingerprintPrefix}{' '}
            <span className="font-mono tabular-nums">{digest}</span>
          </span>
        )}
        <span className="italic">{site.statsBadges.inspector.recomputedByGate}</span>
      </div>
      {children}
    </div>
  );
};
