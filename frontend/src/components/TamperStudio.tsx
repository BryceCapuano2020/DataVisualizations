import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { Dataset, VisualStats } from '../types/story';
import { site } from '../content/site';
import { resolveVerification, type LiveDescriptor } from '../lib/verification';
import { ExactValue } from './ExactValue';

// `pickTamperDataset` (the correlation seam) lives in lib/verification to avoid a
// component↔lib import cycle; re-exported here so its existing importers are unchanged.
export { pickTamperDataset } from '../lib/verification';

/**
 * TAMPER STUDIO — the flagship <60s hook (NORTHSTAR Depth 1), now DEVICE-GENERIC.
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  LOAD-BEARING CORRECTNESS PROPERTY
 *  The shipped rows are FIXED ground truth. They NEVER move. The visitor tampers
 *  ONLY the *claimed* statistic; the gate recomputes the device's headline value
 *  from those UNCHANGED rows (`descriptor.recompute()`), never from anything the
 *  visitor moved. If we recomputed from moved data, the recompute would CONFIRM
 *  the lie instead of rejecting it — the demo's entire premise.
 * ───────────────────────────────────────────────────────────────────────────
 *
 * The studio is driven by a `VerificationDescriptor` resolved from the visual's stats: the
 * slider range/format, the value labels, the per-device tolerance, and the recompute closure
 * all come from it. The CORRELATION device additionally draws a self-contained SVG scatter +
 * swinging claimed-line overlay (its fixed-points invariant is provably under this component's
 * control); the other CHEAP devices (concentration / historical_percentile / period_return) get
 * a compact claimed-vs-recomputed value bar. Client-side only — no backend, no model, no global
 * state; the "lies caught" counter is session-local.
 */

interface TamperStudioProps {
  stats: VisualStats;
  /** The dataset named by `stats.source_dataset_id` — its rows are the ground truth. */
  dataset: Dataset;
}

const PAD = 28; // inner SVG padding (px) around the plotted points
const VW = 320; // viewBox width  (responsive: scaled by container via width:100%)
const VH = 220; // viewBox height

/** Linear map from [d0,d1] data range to [p0,p1] pixel range (guards a zero range). */
const scale = (v: number, d0: number, d1: number, p0: number, p1: number): number =>
  d1 === d0 ? (p0 + p1) / 2 : p0 + ((v - d0) / (d1 - d0)) * (p1 - p0);

/** Read the two correlation columns into clean paired (x, y) points from FIXED rows. */
function correlationPoints(
  dataset: Dataset,
  xField: string,
  yField: string,
): { x: number; y: number }[] {
  const pts: { x: number; y: number }[] = [];
  for (const row of dataset.rows) {
    const x = row[xField];
    const y = row[yField];
    if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
      pts.push({ x, y });
    }
  }
  return pts;
}

export const TamperStudio: React.FC<TamperStudioProps> = ({ stats, dataset }) => {
  // Resolve the device-generic descriptor from the (single linked) dataset. Correlation
  // routes through the same `pickTamperDataset` seam internally, so its behaviour is unchanged.
  const descriptor = useMemo(() => resolveVerification(stats, [dataset]), [stats, dataset]);
  // Only LIVE (cheap, recomputable) devices get a tamper studio; heavy devices resolve to a
  // read-only certified-offline descriptor handled by the StatsBadge proof, not here.
  if (!descriptor || descriptor.mode !== 'live') return null;
  return <TamperStudioInner descriptor={descriptor} />;
};

/** The device-generic studio body, mounted only once a descriptor resolved. */
const TamperStudioInner: React.FC<{ descriptor: LiveDescriptor }> = ({ descriptor }) => {
  const copy = site.tamperStudio;
  const deviceCopy = copy.byDevice[descriptor.device];
  const fmt = descriptor.format;
  const { min, max, step } = descriptor.sliderRange;

  // The certified value recomputed ONCE from the fixed rows — never from anything the visitor
  // touches. Also the "snap-back" target. (recompute() re-reads the immutable dataset rows.)
  const certified = useMemo(() => descriptor.recompute(), [descriptor]);

  // ── The ONLY mutable state: the visitor's claimed value + session-local counter. ──
  const [claimed, setClaimed] = useState<number>(certified ?? descriptor.claimed);
  const liesCaughtRef = useRef(0);
  const [liesCaught, setLiesCaught] = useState(0);
  const lastRejectedKey = useRef<string | null>(null);
  // The REAL wall-clock time the deterministic recompute took on the last caught lie.
  const [caughtMs, setCaughtMs] = useState<number | null>(null);
  // Transient "pop" flag: true for ~300ms after the counter increments so it visibly ticks.
  const [bumped, setBumped] = useState(false);
  useEffect(() => {
    if (liesCaught === 0) return;
    setBumped(true);
    const t = setTimeout(() => setBumped(false), 300);
    return () => clearTimeout(t);
  }, [liesCaught]);

  if (certified === null) return null;

  // The descriptor's (possibly relative) tolerance band, evaluated against the CLAIM.
  const band = descriptor.relativeTolerance
    ? descriptor.tolerance * Math.max(1, Math.abs(claimed))
    : descriptor.tolerance;
  const delta = Math.abs(claimed - certified);
  const certifiedNow = delta <= band;

  const setClamped = (v: number): void => setClaimed(Math.max(min, Math.min(max, v)));

  // On release / preset, if the claim is rejected, count it (once per distinct lie). Session-local.
  const settle = (v: number): void => {
    const b = descriptor.relativeTolerance
      ? descriptor.tolerance * Math.max(1, Math.abs(v))
      : descriptor.tolerance;
    if (Math.abs(v - certified) > b) {
      const key = v.toFixed(3);
      if (lastRejectedKey.current !== key) {
        // Time a REAL recompute of the FIXED rows — performance.now() around descriptor.recompute().
        const t0 = performance.now();
        descriptor.recompute();
        const elapsedMs = performance.now() - t0;
        liesCaughtRef.current += 1;
        setLiesCaught(liesCaughtRef.current);
        setCaughtMs(elapsedMs);
        lastRejectedKey.current = key;
      }
    }
  };

  const snapToTruth = (): void => {
    setClaimed(certified);
    lastRejectedKey.current = null;
    setCaughtMs(null);
  };

  // Honest ms formatter for the live recompute time — sub-ms is the point (instant determinism).
  const fmtCaught = (ms: number): string =>
    ms >= 1 ? `${ms.toFixed(1)} ms` : ms >= 0.01 ? `${ms.toFixed(2)} ms` : '<0.01 ms';

  // Presets: "inflate" pushes toward the slider's far edge in the certified value's direction;
  // "flip" mirrors about zero (clamped). Both meaningful across devices.
  const inflateTo = certified >= 0 ? max - step : min + step;
  const fmtTol = descriptor.relativeTolerance
    ? `${descriptor.tolerance.toFixed(2)}·max(1,|claim|)`
    : descriptor.tolerance.toFixed(2);
  const fmtTolShort = descriptor.tolerance.toFixed(2);

  return (
    <section
      className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-4"
      aria-label={copy.label}
    >
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {copy.label}
        </span>
        {liesCaught > 0 && (
          <span
            className={`inline-flex items-center rounded-full border border-red-600/40 bg-red-600/10 px-2.5 py-0.5 text-[12px] font-bold tabular-nums text-red-600 transition-transform duration-200 ease-out ${
              bumped ? 'scale-110 text-red-500' : 'scale-100'
            }`}
            data-testid="lies-caught"
            aria-live="polite"
          >
            {copy.liesCaught(liesCaught)}
          </span>
        )}
      </div>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{deviceCopy.intro}</p>

      {/* The device's visual: correlation gets a fixed scatter + swinging line; the other
          CHEAP devices get a claimed-vs-recomputed value bar. */}
      {descriptor.device === 'correlation' ? (
        <CorrelationScatter descriptor={descriptor} claimed={claimed} certifiedNow={certifiedNow} />
      ) : (
        <ValueBar
          descriptor={descriptor}
          claimed={claimed}
          certified={certified}
          certifiedNow={certifiedNow}
        />
      )}

      {/* The tamper control: slider + presets. */}
      <div className="mt-3.5 flex flex-col gap-2.5">
        <label className="flex flex-col gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-light">
            {deviceCopy.sliderLabel}:{' '}
            <span className="font-serif tabular-nums text-ink" data-testid="claimed-value">
              {fmt(claimed)}
            </span>
          </span>
          <input
            type="range"
            min={min}
            max={max}
            step={step}
            value={claimed}
            aria-label={deviceCopy.sliderLabel}
            onChange={(e) => setClamped(Number(e.target.value))}
            onMouseUp={(e) => settle(Number((e.target as HTMLInputElement).value))}
            onTouchEnd={(e) => settle(Number((e.target as HTMLInputElement).value))}
            onKeyUp={(e) => settle(Number((e.target as HTMLInputElement).value))}
            className="h-2 w-full cursor-pointer touch-none appearance-none rounded-full bg-surface-border accent-accent"
          />
        </label>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              setClamped(inflateTo);
              settle(inflateTo);
            }}
            className="rounded-full border border-surface-border px-2.5 py-1 text-[11px] text-ink-light hover:bg-surface-card"
          >
            {copy.inflate}
          </button>
          <button
            type="button"
            onClick={() => {
              const v = Math.max(min, Math.min(max, -claimed));
              setClamped(v);
              settle(v);
            }}
            className="rounded-full border border-surface-border px-2.5 py-1 text-[11px] text-ink-light hover:bg-surface-card"
          >
            {copy.flipSign}
          </button>
          <button
            type="button"
            onClick={snapToTruth}
            className="rounded-full border border-surface-border px-2.5 py-1 text-[11px] text-ink-light hover:bg-surface-card"
          >
            {copy.reset}
          </button>
        </div>
      </div>

      {/* Claimed vs. recomputed delta. */}
      <div className="mt-3.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-surface-border pt-3 text-[13px]">
        <span className="text-ink-light">
          {deviceCopy.claimedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-ink">{fmt(claimed)}</span>
        </span>
        <span className="text-ink-light">
          {deviceCopy.certifiedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-ink" data-testid="recomputed-value">
            {fmt(certified)}
          </span>
        </span>
        <span className="text-ink-muted">
          {copy.deltaLabel}&nbsp;=&nbsp;
          <span className="tabular-nums">{delta.toFixed(2)}</span>
        </span>
      </div>

      {/* Verdict. */}
      <div className="mt-3" aria-live="polite">
        {certifiedNow ? (
          <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-3">
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-green-600/70 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.18em] text-green-600"
              data-testid="verdict-certified"
            >
              {copy.certified}
            </span>
            <span className="text-[12.5px] leading-relaxed text-ink-muted">
              {copy.certifiedBody(fmtTol)}
            </span>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <span
                className="inline-flex w-fit items-center rounded-md border-2 border-red-600 bg-red-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-red-600"
                data-testid="verdict-rejected"
              >
                {copy.rejected}
              </span>
              {caughtMs !== null && (
                <span
                  className="inline-flex items-center gap-1 rounded-full bg-red-600/10 px-2 py-0.5 text-[11.5px] font-bold tabular-nums text-red-600"
                  data-testid="caught-in"
                  title={copy.caughtInNote}
                >
                  {copy.caughtIn(fmtCaught(caughtMs))}
                </span>
              )}
            </div>
            <p
              className="text-[12.5px] leading-relaxed text-ink-light"
              data-testid="rejected-plain"
            >
              {copy.rejectedPlain(fmt(claimed), fmt(certified), delta.toFixed(2))}
            </p>
            {caughtMs !== null && (
              <p className="text-[11px] italic leading-relaxed text-ink-muted">
                {copy.caughtInNote}.
              </p>
            )}
            <ExactValue summary={copy.exactMathLabel}>
              <p data-testid="rejected-finding">
                {deviceCopy.rejectedFinding(fmt(claimed), fmt(certified), delta.toFixed(2), fmtTolShort)}
              </p>
            </ExactValue>
            <button
              type="button"
              onClick={snapToTruth}
              className="w-fit text-[12px] font-semibold text-accent hover:text-accent-strong"
            >
              {copy.reset} ↩
            </button>
          </div>
        )}
      </div>

      <p className="mt-3 border-t border-surface-border pt-2.5 text-[11px] italic leading-relaxed text-ink-muted">
        {descriptor.device === 'correlation' ? copy.subsetNote : copy.subsetNoteGeneric}
      </p>
    </section>
  );
};

/**
 * The CORRELATION device's fixed scatter + swinging claimed-line overlay. The points are
 * rendered from the immutable rows; only the line path depends on `claimed`. Self-contained
 * so the fixed-points invariant is provably under this component's control.
 */
const CorrelationScatter: React.FC<{
  descriptor: LiveDescriptor;
  claimed: number;
  certifiedNow: boolean;
}> = ({ descriptor, claimed, certifiedNow }) => {
  const copy = site.tamperStudio;
  const [xField, yField] = descriptor.proof.columns.map((c) => c.field);
  const points = useMemo(
    () => correlationPoints(descriptor.dataset, xField, yField),
    [descriptor.dataset, xField, yField],
  );
  const xs = useMemo(() => points.map((p) => p.x), [points]);
  const ys = useMemo(() => points.map((p) => p.y), [points]);

  const geom = useMemo(() => {
    if (points.length === 0) return null;
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    const xMean = xs.reduce((a, b) => a + b, 0) / xs.length;
    const yMean = ys.reduce((a, b) => a + b, 0) / ys.length;
    const sx = Math.sqrt(xs.reduce((a, b) => a + (b - xMean) ** 2, 0));
    const sy = Math.sqrt(ys.reduce((a, b) => a + (b - yMean) ** 2, 0));
    const px = (x: number): number => scale(x, xMin, xMax, PAD, VW - PAD);
    const py = (y: number): number => scale(y, yMin, yMax, VH - PAD, PAD);
    return { xMin, xMax, yMin, yMax, xMean, yMean, sx, sy, px, py };
  }, [points, xs, ys]);

  if (geom === null) return null;

  // The CLAIMED regression line: slope = claimed_r · (sy/sx) through the data mean — a line
  // drawn to match the *claim*, not a fit of the data; it swings while the points never move.
  const claimedSlope = claimed * (geom.sy === 0 || geom.sx === 0 ? 0 : geom.sy / geom.sx);
  const lineY = (x: number): number => geom.yMean + claimedSlope * (x - geom.xMean);
  const x0 = geom.xMin;
  const x1 = geom.xMax;

  return (
    <>
      <div className="mt-3 overflow-hidden rounded-md border border-surface-border bg-surface-inset">
        <svg
          viewBox={`0 0 ${VW} ${VH}`}
          role="img"
          aria-label="Fixed data points with the claimed regression line overlaid"
          className="block h-auto w-full"
          preserveAspectRatio="xMidYMid meet"
        >
          <line
            data-testid="claimed-line"
            x1={geom.px(x0)}
            y1={geom.py(lineY(x0))}
            x2={geom.px(x1)}
            y2={geom.py(lineY(x1))}
            stroke={certifiedNow ? '#16a34a' : '#dc2626'}
            strokeWidth={2}
            strokeDasharray="5 4"
            className="transition-[stroke] duration-150"
          />
          {points.map((p, i) => (
            <circle
              key={i}
              data-testid="data-point"
              cx={geom.px(p.x)}
              cy={geom.py(p.y)}
              r={4}
              fill="#dc2626"
              fillOpacity={0.85}
            />
          ))}
        </svg>
      </div>
      <p className="mt-1.5 text-[11px] italic leading-relaxed text-ink-muted">
        <span className="not-italic text-ink-light">{copy.claimedLineLabel}.</span> {copy.fixedNote}
      </p>
    </>
  );
};

/**
 * The compact claimed-vs-recomputed value bar for non-correlation devices. Two stacked tracks
 * on a shared axis: the FIXED recomputed value (green) and the swinging CLAIM (green/red). The
 * recomputed track never moves — it is the ground truth the claim is judged against.
 */
const ValueBar: React.FC<{
  descriptor: LiveDescriptor;
  claimed: number;
  certified: number;
  certifiedNow: boolean;
}> = ({ descriptor, claimed, certified, certifiedNow }) => {
  const { min, max } = descriptor.sliderRange;
  const span = max - min || 1;
  const pct = (v: number): number => Math.max(0, Math.min(100, ((v - min) / span) * 100));
  return (
    <div className="mt-3 rounded-md border border-surface-border bg-surface-inset px-3 py-3">
      <div className="flex flex-col gap-2.5" data-testid="value-bar">
        <Track
          label={`recomputed (${descriptor.dataset.rows.length} fixed rows)`}
          value={certified}
          pct={pct(certified)}
          color="#16a34a"
          fmt={descriptor.format}
          testid="value-bar-recomputed"
        />
        <Track
          label="your claim"
          value={claimed}
          pct={pct(claimed)}
          color={certifiedNow ? '#16a34a' : '#dc2626'}
          fmt={descriptor.format}
          testid="value-bar-claimed"
        />
      </div>
      <p className="mt-2 text-[11px] italic leading-relaxed text-ink-muted">
        {site.tamperStudio.fixedNoteGeneric}
      </p>
    </div>
  );
};

/** One value-bar track: a label, a filled rail to the value's position, and the formatted value. */
const Track: React.FC<{
  label: string;
  value: number;
  pct: number;
  color: string;
  fmt: (n: number) => string;
  testid: string;
}> = ({ label, value, pct, color, fmt, testid }) => (
  <div className="flex items-center gap-2.5 text-[11px]">
    <span className="w-36 shrink-0 text-ink-muted">{label}</span>
    <div className="relative h-2.5 flex-1 overflow-hidden rounded-full bg-surface-border">
      <div
        className="absolute inset-y-0 left-0 rounded-full transition-[width] duration-150"
        style={{ width: `${pct}%`, backgroundColor: color }}
      />
    </div>
    <span
      className="w-16 shrink-0 text-right font-serif font-semibold tabular-nums text-ink"
      data-testid={testid}
    >
      {fmt(value)}
    </span>
  </div>
);
