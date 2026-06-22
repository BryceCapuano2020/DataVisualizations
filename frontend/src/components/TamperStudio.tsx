import React, { useMemo, useRef, useState } from 'react';
import type { Dataset, VisualStats } from '../types/story';
import { site } from '../content/site';
import { formatFixed } from '../lib/format';
import { judgeClaim, TAMPER_TOLERANCE } from '../lib/tamper';

/**
 * TAMPER STUDIO — the flagship <60s hook (NORTHSTAR Depth 1).
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  LOAD-BEARING CORRECTNESS PROPERTY
 *  The data points are FIXED ground truth. They NEVER move. The visitor tampers
 *  ONLY the *claimed* statistic; the claimed regression line swings to match the
 *  lie, but every point holds exactly where the shipped rows put it. The gate
 *  recomputes r from those UNCHANGED rows (`judgeClaim` → `pearson`), never from
 *  anything the visitor moved. If we recomputed from moved data, the recompute
 *  would CONFIRM the lie instead of rejecting it — the demo's entire premise.
 * ───────────────────────────────────────────────────────────────────────────
 *
 * Self-contained: it draws its own small SVG scatter + claimed-line overlay so
 * the fixed-points invariant is provably under this component's control (and so
 * the overlay never has to complicate Chart.tsx). Client-side only — no backend,
 * no model, no global/server state; the "lies caught" counter is session-local.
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

/** Signed r to 2dp, e.g. "+0.42" / "−0.54". */
const fmtR = (n: number): string => formatFixed(n, 2, true);

export const TamperStudio: React.FC<TamperStudioProps> = ({ stats, dataset }) => {
  const copy = site.tamperStudio;

  // ── Read the FIXED ground-truth columns once. value_columns is [x, y]. ──
  const [xField, yField] = stats.value_columns as [string, string];
  const points = useMemo(() => {
    const pts: { x: number; y: number }[] = [];
    for (const row of dataset.rows) {
      const x = row[xField];
      const y = row[yField];
      if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
        pts.push({ x, y });
      }
    }
    return pts;
  }, [dataset.rows, xField, yField]);

  const xs = useMemo(() => points.map((p) => p.x), [points]);
  const ys = useMemo(() => points.map((p) => p.y), [points]);

  // The certified value recomputed from the fixed rows — computed ONCE, never
  // from anything the visitor touches. Also the "snap-back" target.
  const certified = useMemo(() => judgeClaim(xs, ys, 0).recomputed, [xs, ys]);

  // ── The ONLY mutable state: the visitor's claimed r + session-local counter. ──
  const [claimed, setClaimed] = useState<number>(certified ?? 0);
  const liesCaughtRef = useRef(0);
  const [liesCaught, setLiesCaught] = useState(0);
  const lastRejectedKey = useRef<string | null>(null);

  // Plot geometry from the FIXED points (data domain → pixels).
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
    // SVG y grows downward → invert so larger data values sit higher.
    const py = (y: number): number => scale(y, yMin, yMax, VH - PAD, PAD);
    return { xMin, xMax, yMin, yMax, xMean, yMean, sx, sy, px, py };
  }, [points, xs, ys]);

  if (points.length < 3 || certified === null || geom === null) return null;

  const verdict = judgeClaim(xs, ys, claimed);
  const delta = verdict.delta;

  // The CLAIMED regression line: slope = claimed_r · (sy/sx) through the data mean.
  // This is a line drawn to match the *claim*, NOT a fit of the data — it swings
  // with the slider while the points underneath never move.
  const claimedSlope = claimed * (geom.sy === 0 ? 0 : geom.sx === 0 ? 0 : geom.sy / geom.sx);
  const lineY = (x: number): number => geom.yMean + claimedSlope * (x - geom.xMean);
  const x0 = geom.xMin;
  const x1 = geom.xMax;

  const setClamped = (v: number): void => {
    setClaimed(Math.max(-1, Math.min(1, v)));
  };

  // On release / preset, if the claim is rejected, count it (once per distinct lie)
  // and snap the claimed line back to the truth. Session-local only.
  const settle = (v: number): void => {
    const j = judgeClaim(xs, ys, v);
    if (!j.certified) {
      const key = v.toFixed(2);
      if (lastRejectedKey.current !== key) {
        liesCaughtRef.current += 1;
        setLiesCaught(liesCaughtRef.current);
        lastRejectedKey.current = key;
      }
    }
  };

  const snapToTruth = (): void => {
    setClaimed(certified);
    lastRejectedKey.current = null;
  };

  const fmtTol = TAMPER_TOLERANCE.toFixed(2);
  const certifiedNow = verdict.certified;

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
            className="text-[11px] font-semibold tabular-nums text-red-500"
            data-testid="lies-caught"
            aria-live="polite"
          >
            {copy.liesCaught(liesCaught)}
          </span>
        )}
      </div>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>

      {/* Fixed scatter + swinging claimed line. The points are rendered from the
          immutable `points` array; only the line path depends on `claimed`. */}
      <div className="mt-3 overflow-hidden rounded-md border border-surface-border bg-surface-inset">
        <svg
          viewBox={`0 0 ${VW} ${VH}`}
          role="img"
          aria-label="Fixed data points with the claimed regression line overlaid"
          className="block h-auto w-full"
          preserveAspectRatio="xMidYMid meet"
        >
          {/* The CLAIMED line — labeled as the claim, not the data. */}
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
          {/* FIXED ground-truth points — never depend on `claimed`. */}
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

      {/* The tamper control: slider + presets. */}
      <div className="mt-3.5 flex flex-col gap-2.5">
        <label className="flex flex-col gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-light">
            {copy.sliderLabel}:{' '}
            <span className="font-serif tabular-nums text-ink" data-testid="claimed-value">
              {fmtR(claimed)}
            </span>
          </span>
          <input
            type="range"
            min={-1}
            max={1}
            step={0.01}
            value={claimed}
            aria-label={copy.sliderLabel}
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
              const v = certified >= 0 ? 0.95 : -0.95;
              setClamped(v);
              settle(v);
            }}
            className="rounded-full border border-surface-border px-2.5 py-1 text-[11px] text-ink-light hover:bg-surface-card"
          >
            {copy.inflate}
          </button>
          <button
            type="button"
            onClick={() => {
              const v = -claimed;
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
          {copy.claimedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-ink">{fmtR(claimed)}</span>
        </span>
        <span className="text-ink-light">
          {copy.certifiedLabel}&nbsp;=&nbsp;
          <span className="font-serif font-semibold tabular-nums text-ink" data-testid="recomputed-value">
            {fmtR(certified)}
          </span>
        </span>
        {delta !== null && (
          <span className="text-ink-muted">
            {copy.deltaLabel}&nbsp;=&nbsp;
            <span className="tabular-nums">{delta.toFixed(2)}</span>
          </span>
        )}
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
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-red-600 bg-red-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-red-600"
              data-testid="verdict-rejected"
            >
              {copy.rejected}
            </span>
            <p
              className="font-mono text-[12px] leading-relaxed text-ink-light"
              data-testid="rejected-finding"
            >
              {copy.rejectedFinding(
                fmtR(claimed),
                fmtR(certified),
                (delta ?? 0).toFixed(2),
                fmtTol,
              )}
            </p>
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
        {copy.subsetNote}
      </p>
    </section>
  );
};

/**
 * Decide whether a visual carries a client-RECOMPUTABLE Pearson r with explicit
 * dataset linkage — the only case the studio should mount. Generalizes (any future
 * correlation visual with the same linkage qualifies) but appears only where real.
 *
 * The shared SEAM helper: VisualBlock calls this to resolve the source dataset and
 * gate the mount, so later commits (real-incident, rigor panel, Depth 2/3) can add
 * their own `pick*`-style resolvers beside it without re-editing VisualBlock's body.
 */
export function pickTamperDataset(
  stats: VisualStats | undefined,
  datasets: Dataset[],
): Dataset | null {
  if (!stats) return null;
  if (typeof stats.pearson_r !== 'number') return null;
  if (!stats.source_dataset_id) return null;
  if (!Array.isArray(stats.value_columns) || stats.value_columns.length !== 2) return null;
  const ds = datasets.find((d) => d.id === stats.source_dataset_id);
  if (!ds || !Array.isArray(ds.rows) || ds.rows.length < 3) return null;
  const cols = new Set(ds.columns.map((c) => c.name));
  if (!stats.value_columns.every((c) => cols.has(c))) return null;
  return ds;
}
