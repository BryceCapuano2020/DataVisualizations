import React from 'react';
import type {
  ConfidenceInterval,
  ControlSwap,
  Dataset,
  Robustness,
  SourceFingerprint,
  VisualStats,
} from '../types/story';
import { site } from '../content/site';
import { formatConfidenceLevel, formatFixed, formatRange } from '../lib/format';
import { resolveVerification, type CertifiedOfflineDescriptor } from '../lib/verification';
import { bakedRejectionFor, type BakedRejection } from '../lib/bakedRejection';
import { Term } from './Term';

/** Display-only: a precomputed 0–1 share as a percent (mirrors the badge's fmtSharePct). */
function pctOf(fraction: number): string {
  const pct = fraction * 100;
  if (pct >= 1) return `${Math.round(pct)}%`;
  if (pct >= 0.05) return `${pct.toFixed(1)}%`;
  return pct <= 0 ? '0%' : '<0.1%';
}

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

/**
 * Interactive DROP-OUTLIER control, driven entirely by the integrity-certified
 * per-unit leave-one-out vector (`robustness.loo_values`). Stepping/selecting a unit
 * swaps the displayed headline to that unit's PRECOMPUTED leave-one-out estimate and
 * de-emphasizes the dropped unit in a compact strip — it NEVER re-fits in the browser
 * (every value is read from the certified vector). `fmt` is the badge's own value
 * formatter so the swapped estimate reads in the headline's unit/magnitude.
 *
 * Graceful degradation: renders nothing when `loo_values` (or the point) is absent —
 * the badge's static RobustnessLine range remains the read.
 */
export const DropOutlierControl: React.FC<{ robustness?: Robustness; fmt: (n: number) => string }> = ({
  robustness,
  fmt,
}) => {
  const [dropped, setDropped] = React.useState<number | null>(null);
  const loo = robustness?.loo_values;
  const point = robustness?.point;
  if (!Array.isArray(loo) || loo.length === 0 || typeof point !== 'number') return null;

  const n = loo.length;
  const copy = site.statsBadges.dropOutlier;
  // Step to the next/previous unit with a FINITE certified estimate (skip null refits).
  const step = (dir: 1 | -1): void =>
    setDropped((prev) => {
      const start = prev === null ? (dir === 1 ? -1 : n) : prev;
      let i = start;
      for (let k = 0; k < n; k++) {
        i = (i + dir + n) % n;
        if (typeof loo[i] === 'number') return i;
      }
      return prev;
    });
  const mostIdx =
    typeof robustness?.most_influential_index === 'number' &&
    typeof loo[robustness.most_influential_index] === 'number'
      ? robustness.most_influential_index
      : null;

  const current = dropped === null ? point : loo[dropped];

  return (
    <div className="mt-2.5 border-t border-surface-border pt-2.5 text-[12px] text-ink-muted">
      <p className="text-[12px] font-semibold text-ink-light">{copy.heading}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span>
          {dropped === null ? copy.fullSample : copy.dropped(dropped + 1)}&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums text-ink" data-testid="drop-outlier-value">
            {typeof current === 'number' ? fmt(current) : '—'}
          </span>
        </span>
        <span className="ml-auto inline-flex items-center gap-1">
          <button
            type="button"
            onClick={() => step(-1)}
            aria-label={copy.prev}
            className="rounded border border-surface-border px-1.5 py-0.5 leading-none hover:bg-surface-inset"
          >
            ◀
          </button>
          <button
            type="button"
            onClick={() => step(1)}
            aria-label={copy.next}
            className="rounded border border-surface-border px-1.5 py-0.5 leading-none hover:bg-surface-inset"
          >
            ▶
          </button>
          {mostIdx !== null && (
            <button
              type="button"
              onClick={() => setDropped(mostIdx)}
              className="rounded border border-surface-border px-1.5 py-0.5 leading-none hover:bg-surface-inset"
            >
              {copy.mostInfluential}
            </button>
          )}
          {dropped !== null && (
            <button
              type="button"
              onClick={() => setDropped(null)}
              className="rounded border border-surface-border px-1.5 py-0.5 leading-none hover:bg-surface-inset"
            >
              {copy.reset}
            </button>
          )}
        </span>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1" role="group" aria-label={copy.heading}>
        {loo.map((v, i) => {
          const isDropped = dropped === i;
          const isNull = typeof v !== 'number';
          return (
            <button
              key={i}
              type="button"
              disabled={isNull}
              onClick={() => setDropped(isDropped ? null : i)}
              aria-pressed={isDropped}
              aria-label={copy.dropped(i + 1)}
              title={isNull ? undefined : `${copy.dropped(i + 1)} = ${fmt(v as number)}`}
              className={[
                'h-2 w-2 rounded-full transition-opacity',
                isNull ? 'bg-surface-border opacity-40' : 'bg-accent',
                isDropped ? 'opacity-20 ring-1 ring-accent' : 'opacity-80 hover:opacity-100',
              ].join(' ')}
            />
          );
        })}
      </div>
      <p className="mt-1.5 italic leading-relaxed">
        {copy.methodLabel} (<Term name="leave_one_out">leave-one-out</Term>). {copy.note}
      </p>
    </div>
  );
};

/**
 * Interactive CONTROL-SWAP toggle, driven entirely by the integrity-certified
 * `control_swap` explorer. Switching between unadjusted and a candidate covariate
 * swaps the displayed focal–outcome association to that candidate's PRECOMPUTED
 * single-adjustor estimate (`adjusted_r`) — it NEVER re-fits in the browser. `fmt` is
 * the badge's own value formatter so the swapped association reads as a coefficient.
 *
 * Graceful degradation: renders nothing when `control_swap` (or its candidate list) is
 * absent — the badge's static headline remains the read.
 */
export const ControlSwapControl: React.FC<{ swap?: ControlSwap; fmt: (n: number) => string }> = ({
  swap,
  fmt,
}) => {
  const [active, setActive] = React.useState<string | null>(null);
  if (!swap || !Array.isArray(swap.candidates) || swap.candidates.length === 0) return null;

  const copy = site.statsBadges.controlSwap;
  const activeCandidate = active === null ? null : swap.candidates.find((c) => c.field === active) ?? null;
  const value = activeCandidate ? activeCandidate.adjusted_r : swap.total_r;
  const share = activeCandidate?.share_accounted;

  const chip = (label: string, key: string | null): React.ReactElement => {
    const selected = active === key;
    return (
      <button
        key={key ?? '__raw__'}
        type="button"
        onClick={() => setActive(key)}
        aria-pressed={selected}
        className={[
          'rounded-full px-2 py-0.5 text-[11px] leading-none transition-colors',
          selected
            ? 'bg-accent/15 font-semibold text-accent ring-1 ring-accent/30'
            : 'border border-surface-border text-ink-muted hover:bg-surface-inset',
        ].join(' ')}
      >
        {label}
      </button>
    );
  };

  return (
    <div className="mt-2.5 border-t border-surface-border pt-2.5 text-[12px] text-ink-muted">
      <p className="text-[12px] font-semibold text-ink-light">{copy.heading}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
        <span>
          {swap.focal.field}&nbsp;r&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums text-ink" data-testid="control-swap-value">
            {fmt(value)}
          </span>
        </span>
        {activeCandidate && typeof share === 'number' && (
          share > 0 ? (
            // Positive share only — a negative share means suppression, labeled below (never "0%").
            <span className="italic" data-testid="control-swap-share">({copy.accountsFor(pctOf(share))})</span>
          ) : (
            <span className="italic" data-testid="control-swap-suppression">
              ({copy.strengthens} — <Term name="suppression">suppression</Term>)
            </span>
          )
        )}
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1.5" role="group" aria-label={copy.heading}>
        {chip(copy.unadjusted, null)}
        {swap.candidates.map((c) => chip(c.field, c.field))}
      </div>
      {Array.isArray(swap.base_adjustors) && swap.base_adjustors.length > 0 && (
        <p className="mt-1.5">{copy.baseAdjustors(swap.base_adjustors.join(', '))}</p>
      )}
      <p className="mt-1.5 italic leading-relaxed">
        {copy.methodLabel} <Term name="control_swap">control for</Term>. {copy.note}
      </p>
    </div>
  );
};

/** Signed value to 2dp, e.g. "+0.42" / "−0.54" — a coefficient convention. */
const fmtR = (n: number): string => formatFixed(n, 2, true);
/** Plain value to 2dp (means/std/cov read as magnitudes, no forced sign). */
const fmt2 = (n: number): string => formatFixed(n, 2, false);

/** Whitespace-tolerant numeric coercion mirroring the gate's drop-missing intake. */
const num = (v: unknown): number | null =>
  typeof v === 'number' && Number.isFinite(v) ? v : null;

/**
 * RECOMPUTE PROOF (NORTHSTAR Depth 2) — the "show your work" panel, now DEVICE-GENERIC.
 *
 * An expandable, keyboard-accessible affordance that recomputes the device's headline value
 * LIVE in the browser from the SHIPPED rows (via the shared recompute cores `resolveVerification`
 * resolves), then shows the recomputed value REPRODUCING the certified badge within the device's
 * tolerance. It is the educational counterpart to the tamper studio: there a visitor lies and is
 * caught; here a visitor checks the truth and reproduces it.
 *
 * Scope: any CHEAP device `resolveVerification` supports (correlation / concentration /
 * historical_percentile / period_return) with explicit dataset linkage. The CORRELATION device
 * keeps its full worked arithmetic (means → covariance → std → r); the others show the shipped
 * rows, the device formula, and the reproduced value. Renders nothing when unresolvable.
 */
export const RecomputeProof: React.FC<{ stats?: VisualStats; datasets?: Dataset[] }> = ({
  stats,
  datasets,
}) => {
  const [open, setOpen] = React.useState(false);
  const copy = site.statsBadges.recomputeProof;

  // Resolve the device-generic descriptor (correlation routes through the same seam as before).
  const descriptor = React.useMemo(
    () => resolveVerification(stats, datasets ?? []),
    [stats, datasets],
  );

  // The live recompute from the FIXED rows, and whether it reproduces the certified headline.
  // CERTIFIED-OFFLINE (heavy) descriptors have no recompute closure — they render nothing here;
  // the read-only CertifiedOfflineProof handles them instead.
  const recomputed = React.useMemo(
    () => (descriptor && descriptor.mode === 'live' ? descriptor.recompute() : null),
    [descriptor],
  );
  if (!descriptor || descriptor.mode !== 'live' || recomputed === null) return null;

  const certified = descriptor.claimed;
  const band = descriptor.relativeTolerance
    ? descriptor.tolerance * Math.max(1, Math.abs(certified))
    : descriptor.tolerance;
  const reproduces = Math.abs(recomputed - certified) <= band;
  const tolLabel = descriptor.tolerance.toFixed(2);

  return (
    <div className="mt-2.5 border-t border-surface-border pt-2.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:text-accent-strong"
      >
        <span aria-hidden className="inline-block w-2.5 text-center">
          {open ? '▾' : '▸'}
        </span>
        {open ? copy.collapse : copy.toggle}
      </button>

      {open && (
        <div className="mt-2 text-[12px] leading-relaxed text-ink-muted" data-testid="recompute-proof">
          <p className="italic">{copy.intro}</p>

          {descriptor.device === 'correlation' ? (
            <CorrelationWork descriptor={descriptor} />
          ) : (
            <GenericWork descriptor={descriptor} recomputed={recomputed} />
          )}

          {/* Verdict: the live recompute reproduces the certified badge. */}
          {reproduces && (
            <div
              className="mt-2.5 flex flex-col gap-1.5 border-t border-surface-border pt-2.5 sm:flex-row sm:items-center sm:gap-2.5"
              aria-live="polite"
            >
              <span
                className="inline-flex w-fit items-center rounded-md border-2 border-green-600/70 px-2 py-0.5 text-[12px] font-extrabold uppercase tracking-[0.18em] text-green-600"
                data-testid="recompute-reproduces"
              >
                {copy.reproduces}
              </span>
              <span className="text-ink-muted">
                {copy.reproducesBody(descriptor.valueLabel, descriptor.format(certified), tolLabel)}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

/** The CORRELATION device's full worked arithmetic: rows → means → covariance → std → r. */
const CorrelationWork: React.FC<{ descriptor: import('../lib/verification').LiveDescriptor }> = ({
  descriptor,
}) => {
  const copy = site.statsBadges.recomputeProof;
  const [xField, yField] = descriptor.proof.columns.map((c) => c.field);
  const work = React.useMemo(() => {
    const rows: { x: number; y: number }[] = [];
    for (const row of descriptor.dataset.rows) {
      const x = num(row[xField]);
      const y = num(row[yField]);
      if (x !== null && y !== null) rows.push({ x, y });
    }
    const xs = rows.map((r) => r.x);
    const ys = rows.map((r) => r.y);
    const n = xs.length;
    const mx = xs.reduce((a, b) => a + b, 0) / n;
    const my = ys.reduce((a, b) => a + b, 0) / n;
    const sx = Math.sqrt(xs.reduce((a, b) => a + (b - mx) ** 2, 0));
    const sy = Math.sqrt(ys.reduce((a, b) => a + (b - my) ** 2, 0));
    const cov = xs.reduce((a, _x, i) => a + (xs[i] - mx) * (ys[i] - my), 0);
    return { rows, n, mx, my, sx, sy, cov };
  }, [descriptor.dataset, xField, yField]);
  const r = descriptor.recompute() ?? 0;

  return (
    <>
      <div className="mt-2.5">
        <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
          {copy.rowsHeading(work.n)}
        </div>
        <ol className="mt-1.5 max-h-44 overflow-auto rounded border border-surface-border bg-surface-card/40">
          <li className="flex justify-between gap-3 border-b border-surface-border px-2 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-ink-light">
            <span>{xField}</span>
            <span>{yField}</span>
          </li>
          {work.rows.map((row, i) => (
            <li
              key={i}
              className="flex justify-between gap-3 px-2 py-0.5 tabular-nums odd:bg-surface-inset/40"
            >
              <span>{fmt2(row.x)}</span>
              <span>{fmt2(row.y)}</span>
            </li>
          ))}
        </ol>
      </div>

      <dl className="mt-2.5 space-y-1.5">
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepMeans}
          </dt>
          <dd className="tabular-nums">
            {copy.mean(xField)} = {fmt2(work.mx)} · {copy.mean(yField)} = {fmt2(work.my)}
          </dd>
        </div>
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepCov}
          </dt>
          <dd className="tabular-nums">{fmt2(work.cov)}</dd>
        </div>
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepStd}
          </dt>
          <dd className="tabular-nums">
            sₓ = {fmt2(work.sx)} · s_y = {fmt2(work.sy)}
          </dd>
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepResult}
          </dt>
          <dd className="font-serif text-[14px] font-semibold tabular-nums text-ink">
            <span data-testid="recompute-r">{fmtR(r)}</span>
          </dd>
        </div>
      </dl>
    </>
  );
};

/**
 * The generic "show your work" for non-correlation CHEAP devices: the shipped rows (the columns
 * the device reads), the device's formula, and the value reproduced live in the browser.
 */
const GenericWork: React.FC<{
  descriptor: import('../lib/verification').LiveDescriptor;
  recomputed: number;
}> = ({ descriptor, recomputed }) => {
  const copy = site.statsBadges.recomputeProof;
  const cols = descriptor.proof.columns;
  // List only the device's columns, dropping rows missing every one (the gate's drop-missing set).
  const rows = React.useMemo(
    () =>
      descriptor.dataset.rows.filter((row) =>
        cols.some((c) => row[c.field] !== undefined && row[c.field] !== null && row[c.field] !== ''),
      ),
    [descriptor.dataset, cols],
  );
  const cell = (v: unknown): string => {
    const n = num(v);
    if (n !== null) return fmt2(n);
    return v === undefined || v === null ? '—' : String(v);
  };

  return (
    <>
      <div className="mt-2.5">
        <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
          {copy.rowsHeading(rows.length)}
        </div>
        <ol className="mt-1.5 max-h-44 overflow-auto rounded border border-surface-border bg-surface-card/40">
          <li className="flex justify-between gap-3 border-b border-surface-border px-2 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-ink-light">
            {cols.map((c) => (
              <span key={c.field}>{c.field}</span>
            ))}
          </li>
          {rows.map((row, i) => (
            <li
              key={i}
              className="flex justify-between gap-3 px-2 py-0.5 tabular-nums odd:bg-surface-inset/40"
            >
              {cols.map((c) => (
                <span key={c.field}>{cell(row[c.field])}</span>
              ))}
            </li>
          ))}
        </ol>
      </div>

      <dl className="mt-2.5 space-y-1.5">
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepFormula}
          </dt>
          <dd className="font-mono text-[11.5px] tabular-nums">{descriptor.proof.formula}</dd>
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
            {copy.stepRecomputed}
          </dt>
          <dd className="font-serif text-[14px] font-semibold tabular-nums text-ink">
            <span data-testid="recompute-value">{descriptor.format(recomputed)}</span>
          </dd>
        </div>
      </dl>
    </>
  );
};

/** Rows to show before capping the read-only sample (heavy fits can be thousands of rows). */
const CERTIFIED_OFFLINE_ROW_CAP = 12;

/**
 * CERTIFIED-OFFLINE PROOF — the READ-ONLY counterpart of RecomputeProof for HEAVY devices
 * (regression / decomposition / categorical_decomposition). Their recompute cores are too large and
 * stateful to faithfully re-port to TS (core/integrity.py imports them rather than reimplementing),
 * so this view does NOT recompute live: it surfaces the gate's PRECOMPUTED certified figures, the
 * rows + columns the gate fit on (capped sample with a count), and an honest per-device description.
 *
 * Honest framing (load-bearing): the copy states plainly that the gate recomputed and certified
 * this at publish time and that the browser view is read-only — it must NEVER imply live in-browser
 * verification. When `verdicts.json` records a tampered rejection on this exact figure, a baked
 * "the gate caught this fabrication" replay is shown too (claimed vs recomputed + the real Finding,
 * labelled "recorded from the offline gate"). Renders nothing when the visual is not a heavy device.
 *
 * Gated to verification mode by its mount site (StatsBadge), exactly like RecomputeProof.
 */
export const CertifiedOfflineProof: React.FC<{
  stats?: VisualStats;
  datasets?: Dataset[];
  /** Story slug + visual id key the optional baked-rejection replay; absent → no replay. */
  slug?: string;
  visualId?: string;
}> = ({ stats, datasets, slug, visualId }) => {
  const [open, setOpen] = React.useState(false);
  const copy = site.statsBadges.certifiedOffline;

  const descriptor = React.useMemo(
    () => resolveVerification(stats, datasets ?? []),
    [stats, datasets],
  );
  const rejection = React.useMemo<BakedRejection | null>(
    () => (slug && visualId ? bakedRejectionFor(slug, visualId) : null),
    [slug, visualId],
  );

  if (!descriptor || descriptor.mode !== 'certified-offline') return null;
  const desc = descriptor as CertifiedOfflineDescriptor;

  return (
    <div className="mt-2.5 border-t border-surface-border pt-2.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:text-accent-strong"
      >
        <span aria-hidden className="inline-block w-2.5 text-center">
          {open ? '▾' : '▸'}
        </span>
        {open ? copy.collapse : copy.toggle}
      </button>

      {open && (
        <div
          className="mt-2 text-[12px] leading-relaxed text-ink-muted"
          data-testid="certified-offline-proof"
        >
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="inline-flex items-center rounded border border-emerald-700/60 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-700">
              {copy.readOnlyBadge}
            </span>
          </div>
          <p className="mt-1.5 italic">{copy.intro}</p>

          {/* Certified figures (read-only). */}
          <div className="mt-2.5">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
              {copy.figuresHeading}
            </div>
            <dl className="mt-1.5 space-y-1">
              {desc.figures.map((f, i) => (
                <div key={i} className="flex flex-wrap items-baseline gap-x-2">
                  <dt className="text-ink-light">{f.label}&nbsp;=</dt>
                  <dd className="font-serif text-[13px] font-semibold tabular-nums text-ink">
                    <span data-testid="certified-figure">{f.value}</span>
                  </dd>
                </div>
              ))}
              <div className="flex flex-wrap items-baseline gap-x-2">
                <dt className="text-ink-light">n&nbsp;=</dt>
                <dd className="tabular-nums text-ink" data-testid="certified-n">
                  {desc.n}
                </dd>
              </div>
            </dl>
          </div>

          {/* Columns used + a capped sample of the shipped rows. */}
          <CertifiedRows descriptor={desc} />

          <p className="mt-2.5 border-t border-surface-border pt-2 italic leading-relaxed">
            {desc.description}
          </p>
          <p className="mt-1.5 text-[11px] italic leading-relaxed text-ink-muted">
            {copy.readOnlyNote}
          </p>

          {rejection && <BakedRejectionReplay rejection={rejection} />}
        </div>
      )}
    </div>
  );
};

/** Columns the heavy device read + a capped read-only sample of the shipped rows. */
const CertifiedRows: React.FC<{ descriptor: CertifiedOfflineDescriptor }> = ({ descriptor }) => {
  const copy = site.statsBadges.certifiedOffline;
  const cols = descriptor.columns;
  const allRows = React.useMemo(
    () =>
      descriptor.dataset.rows.filter((row) =>
        cols.some((c) => row[c.field] !== undefined && row[c.field] !== null && row[c.field] !== ''),
      ),
    [descriptor.dataset, cols],
  );
  const shown = allRows.slice(0, CERTIFIED_OFFLINE_ROW_CAP);
  const cell = (v: unknown): string => {
    const n = num(v);
    if (n !== null) return fmt2(n);
    return v === undefined || v === null ? '—' : String(v);
  };

  return (
    <div className="mt-2.5">
      <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-ink-light">
        {copy.columnsHeading} · {copy.rowsHeading(descriptor.n)}
      </div>
      <ol className="mt-1.5 max-h-44 overflow-auto rounded border border-surface-border bg-surface-card/40">
        <li className="flex justify-between gap-3 border-b border-surface-border px-2 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-ink-light">
          {cols.map((c) => (
            <span key={c.field} title={c.role}>
              {c.field}
            </span>
          ))}
        </li>
        {shown.map((row, i) => (
          <li
            key={i}
            className="flex justify-between gap-3 px-2 py-0.5 tabular-nums odd:bg-surface-inset/40"
          >
            {cols.map((c) => (
              <span key={c.field}>{cell(row[c.field])}</span>
            ))}
          </li>
        ))}
      </ol>
      {allRows.length > shown.length && (
        <p className="mt-1 text-[11px] italic text-ink-muted">
          {copy.rowsSampleNote(shown.length, allRows.length)}
        </p>
      )}
    </div>
  );
};

/**
 * READ-ONLY baked-rejection replay: the gate's recorded "this fabrication was caught" verdict for
 * this exact figure — claimed vs recomputed + the real Finding message(s), labelled as recorded
 * from the offline gate. Only mounts when `bakedRejectionFor` found a numeric stat-verification
 * rejection targeting this visual.
 */
const BakedRejectionReplay: React.FC<{ rejection: BakedRejection }> = ({ rejection }) => {
  const copy = site.statsBadges.certifiedOffline.rejection;
  return (
    <div
      className="mt-2.5 rounded-md border border-red-600/40 bg-red-600/[0.05] px-3 py-2.5"
      data-testid="baked-rejection"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="inline-flex items-center rounded border-2 border-red-600 px-1.5 py-0.5 text-[10px] font-extrabold uppercase tracking-[0.18em] text-red-600">
          {copy.stamp}
        </span>
        <span className="text-[12px] font-semibold text-ink-light">{copy.heading}</span>
      </div>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[12px]">
        <span className="text-ink-light">
          {copy.claimedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-red-600">
            {rejection.claimed}
          </span>
        </span>
        <span className="text-ink-light">
          {copy.recomputedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-emerald-700">
            {rejection.recomputed}
          </span>
        </span>
      </div>
      {rejection.findings.map((f, i) => (
        <p key={i} className="mt-1.5 font-mono text-[11.5px] leading-relaxed text-ink-light">
          {f.message}
        </p>
      ))}
      <p className="mt-1.5 text-[11px] italic text-ink-muted">{copy.recordedNote}</p>
    </div>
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
