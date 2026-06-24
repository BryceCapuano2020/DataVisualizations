import React, { useMemo, useState } from 'react';
import demoStory from '../data/demo-story.json';
import { site } from '../content/site';
import { pearson } from '../lib/recompute';
import { formatValue } from '../lib/format';
import { PEARSON_TOLERANCE } from '../lib/verification';
import { ExactValue } from './ExactValue';
import {
  claimReproduces,
  clampStep,
  correlationLineEndpoints,
  markersCollide,
  rToFraction,
  toleranceBand,
  resolveNarration,
  LINE_MIN,
  LINE_MAX,
} from '../lib/heroDemo';

/**
 * VERIFICATION HERO — the above-the-fold centerpiece that demonstrates the project's
 * thesis in under 60s: an AI fabricates a correlation, a DETERMINISTIC program recomputes
 * it from the shipped rows, and the fabrication is rejected. Three stacked parts:
 *   1. the pitch (static, reads first; all copy in site.landingHero),
 *   2. a CLICK-THROUGH walkthrough — scatter → claim → scan-line → recompute → verdict,
 *      the viewer advances each step with Next/Back at their own reading pace,
 *   3. interactive controls — drag the AI's CLAIMED r; the 14 points and the recomputed
 *      actual NEVER move, only the claim does ("the data doesn't move — only the lie does").
 *
 * The walkthrough does NOT autoplay: EVERY load lands on a static POSTER (points visible +
 * a START button), giving the reader a beat to orient, then advances only on click. The
 * walkthrough is the hero's entire point, so it is always reachable — no skip on return
 * visits, and `prefers-reduced-motion` still steps through every beat (the step-2 scan plays
 * a gentle in-place highlight instead of the traveling sweep — see ScatterPanel).
 *
 * The actual r is recomputed live from the shipped rows via the shared `pearson` core (never
 * hardcoded), and the verdict reuses the gate's `PEARSON_TOLERANCE`.
 */

const DATASET_ID = 'broadband-unemployment-counties-2024';
const X_FIELD = 'broadband_pct'; // home broadband access
const Y_FIELD = 'unemployment_pct'; // unemployment
const AI_CLAIM = -0.80; // the fabricated "tight link" foil — matches Spot-the-lie; real r on these rows is −0.24

/** Verdict colors — shared by the number-line claim pin and the slider thumb (green = reproduced). */
const VERDICT_GREEN = '#16a34a';
const VERDICT_RED = '#dc2626';

/**
 * The ordered walkthrough STOPS the viewer clicks through. `poster` is the static intro;
 * the four core beats carry step numbers in the narration; `handoff` is the interactive
 * end-state. The monotone `at()` gating reveals each panel as the index advances.
 */
type Phase = 'poster' | 'claim' | 'scan' | 'recomputed' | 'verdict' | 'handoff';
const STOPS: Phase[] = ['poster', 'claim', 'scan', 'recomputed', 'verdict', 'handoff'];

interface Point {
  id: string;
  x: number;
  y: number;
}

/** SVG geometry constants for the inline scatter. Padding leaves room for tick labels +
    axis titles so the chart reads as a published figure (cloud stays well inside the frame). */
const VW = 360;
const VH = 224;
const PAD_L = 56;
const PAD_R = 18;
const PAD_T = 14;
const PAD_B = 50;

const scale = (v: number, d0: number, d1: number, p0: number, p1: number): number =>
  d1 === d0 ? (p0 + p1) / 2 : p0 + ((v - d0) / (d1 - d0)) * (p1 - p0);

/** Single source of truth for the scan sweep: the CSS sweep duration AND per-point pulse delay.
    Paced ~30% slower than a snappy minimum so the beat breathes without dragging. */
const SCAN_DUR_S = 2.7;
/** The sweep's start/end x in pixels (the CSS translateX runs from SWEEP_X0 to SWEEP_X1). */
const SWEEP_X0 = PAD_L;
const SWEEP_X1 = VW - PAD_R;

/** The plot rect both correlation lines are clipped to (a steep line can't escape the axes). */
const PLOT_CLIP_ID = 'hero-plot-clip';

/** Line colors: the AI's unverified claim reads in alarm red; the recomputed truth in ink. */
const CLAIM_LINE_COLOR = VERDICT_RED;
const ACTUAL_LINE_COLOR = 'var(--color-ink)';

/**
 * When the left→right sweep crosses a point at pixel-x `cx`, in seconds from sweep start.
 * Clamped to ≥0 so a point at/left of the start fires immediately.
 */
export const pointPulseDelay = (cx: number): number => {
  const frac = (cx - SWEEP_X0) / (SWEEP_X1 - SWEEP_X0);
  return Math.max(0, frac * SCAN_DUR_S);
};

/** Read the 3,142 fixed (broadband %, unemployment %) county points from the shipped dataset rows. */
function readPoints(): Point[] {
  const ds = (demoStory as { datasets: Array<{ id: string; rows: Record<string, unknown>[] }> }).datasets.find(
    (d) => d.id === DATASET_ID,
  );
  if (!ds) return [];
  const out: Point[] = [];
  for (const row of ds.rows) {
    const x = row[X_FIELD];
    const y = row[Y_FIELD];
    if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
      out.push({ id: String(row['fips'] ?? ''), x, y });
    }
  }
  return out;
}

const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/**
 * Axis tick label for a percent axis ("36%", "7.6%", "0.57%"), via the central formatter.
 * Both hero axes (home-broadband %, unemployment %) are percentages.
 */
export const fmtPctTick = (v: number): string =>
  formatValue(v, { unitSpec: { kind: 'percent' }, sig: 2 });

/** Signed 2dp, proper unicode minus — "−0.54". */
const fmtR = (n: number): string => {
  const s = Math.abs(n).toFixed(2);
  return n < 0 ? `−${s}` : n > 0 ? `+${s}` : `0.00`;
};

/** The number of walkthrough stops — exported so the demo modal can flatten them into its footer. */
export const HERO_STOP_COUNT = STOPS.length;

/**
 * `embedded` + `stopIndex`/`onStopChange` put the hero in CONTROLLED mode for the demo modal:
 * the modal's footer Back/Next drives the stops (so NavControls is suppressed and the big page
 * pitch is dropped), while the scatter, narration, and verdict instrument stay intact. The
 * uncontrolled standalone path (no props) is unchanged — internal state, NavControls, full pitch.
 */
export const VerificationHero: React.FC<{
  embedded?: boolean;
  stopIndex?: number;
  onStopChange?: (i: number) => void;
}> = ({ embedded = false, stopIndex: controlledStop, onStopChange }) => {
  const copy = site.landingHero;
  const reduced = useMemo(prefersReducedMotion, []);
  const points = useMemo(readPoints, []);

  // The ACTUAL r — recomputed live from the FIXED rows via the shared gate core. Never moves.
  const actual = useMemo(() => pearson(points.map((p) => p.x), points.map((p) => p.y)), [points]);

  // The visitor's claimed r — the ONLY mutable value. Starts at the AI's fabrication.
  const [claimed, setClaimed] = useState<number>(AI_CLAIM);

  // The walkthrough position. ALWAYS starts at the static poster — the walkthrough is the
  // hero's whole point, so every visitor (including reduced-motion and return visits) gets it.
  // Controlled when `controlledStop` is supplied (the modal owns the index); uncontrolled otherwise.
  const [internalStop, setInternalStop] = useState<number>(0);
  const controlled = controlledStop !== undefined;
  const stopIndex = controlled ? controlledStop : internalStop;
  const setStopIndex = (i: number): void =>
    controlled ? onStopChange?.(i) : setInternalStop(i);
  const phase = STOPS[stopIndex];

  // Advance/retreat by one stop, clamped to the ends.
  const next = (): void => setStopIndex(clampStep(stopIndex, 1, STOPS.length));
  const back = (): void => setStopIndex(clampStep(stopIndex, -1, STOPS.length));
  const restart = (): void => setStopIndex(STOPS.indexOf('claim')); // replay from step 1

  if (points.length === 0 || actual === null) return null; // defensive: nothing to demo

  // Phase gating (monotone reveal). 'poster' already shows points (chart never blank). After
  // handoff the interactive controls drive `claimed`.
  const at = (p: Phase): boolean => STOPS.indexOf(phase) >= STOPS.indexOf(p);
  const interactive = phase === 'handoff';
  const isPoster = phase === 'poster';

  // During the cinematic the claim is fixed at the AI fabrication; once interactive it tracks state.
  const shownClaim = interactive ? claimed : AI_CLAIM;
  const reproduces = claimReproduces(shownClaim, actual);
  const showVerdict = at('verdict');

  const claimText = copy.demo.aiClaimTemplate.replace('{value}', fmtR(AI_CLAIM));

  // The plain-English voice-over for the current beat (intro → step1…4 → interactive).
  const narration = resolveNarration(phase, copy.narration);

  const inner = (
      <>
        {/* ── Part 1: the pitch. Standalone shows the full page headline; embedded drops it
            (the modal panel frames the act) and shows only a compact heading. ─────────── */}
        {embedded ? (
          <div className="max-w-3xl">
            {/* Act-appropriate heading — the standalone page headline reads oddly under the
                modal's "How it works" act, so use a crisp act-local line. */}
            <h2 className="font-display text-[1.4rem] font-bold leading-[1.15] tracking-[-0.01em] text-ink sm:text-[1.7rem]">
              {copy.demo.modalHeading}
            </h2>
          </div>
        ) : (
          <div className="max-w-3xl">
            <h1 className="font-display text-[2rem] font-bold leading-[1.1] tracking-[-0.015em] text-ink sm:text-[2.9rem]">
              {copy.headlineLine1}
              <br />
              <span className="text-accent">{copy.headlineLine2}</span>
            </h1>
            <p className="mt-5 max-w-2xl font-serif text-[1.0rem] leading-relaxed text-ink-light sm:text-[1.075rem]">
              {copy.valueProp}
            </p>
            <p className="mt-5 text-[11px] font-semibold uppercase tracking-[0.18em] text-ink-muted">
              {copy.watchCue}
            </p>
          </div>
        )}

        {/* ── Narration track: plain-English voice-over for the current beat ───────── */}
        {/* Fixed min-height (≈3 lines mobile) so the changing sentence never reflows the
            instrument below; aria-live announces each beat as it advances. */}
        <div className="mt-6 min-h-[5.5rem] max-w-3xl sm:min-h-[4.25rem]" aria-live="polite">
          {narration.step !== undefined && (
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
              {copy.stepOf(narration.step)}
            </p>
          )}
          <p className="mt-1.5 font-serif text-[15px] leading-relaxed text-ink-light sm:text-base">
            {narration.text}
          </p>
        </div>

        {/* ── Parts 2 & 3: the instrument ────────────────────────────────────────── */}
        <div className="mt-8 grid gap-5 lg:grid-cols-[1.1fr_1fr] lg:items-start">
          {/* The scatter (left): 14 fixed points + the scan-line sweep. Points show from the
              poster on (chart never blank); the sweep animates only on the scan stop. */}
          <ScatterPanel
            points={points}
            phase={phase}
            claimed={shownClaim}
            actual={actual}
            scanning={phase === 'scan'}
            reduced={reduced}
            pointsVisible
            title={copy.demo.chartTitle}
            xAxisLabel={copy.demo.xAxisLabel}
            yAxisLabel={copy.demo.yAxisLabel}
            caption={copy.demo.chartCaption}
          />

          {/* The verdict instrument (right): claim, recompute readout, verdict, number line. */}
          <div className="flex flex-col gap-4">
            {/* Poster framing: on first load there is no claim/verdict content yet, so instead of
                empty bordered cards we show an inviting eyebrow + lede above the START button — the
                whole right column reads as one purposeful "press play" unit. */}
            {isPoster && (
              <div className="flex flex-col gap-3">
                <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
                  {copy.demo.posterEyebrow}
                </p>
                <p className="font-serif text-[15px] leading-relaxed text-ink-light sm:text-base">
                  {copy.demo.posterLede}
                </p>
              </div>
            )}

            {/* The AI's claim — bordered card renders only once the claim phase has content. */}
            {at('claim') && (
              <div className="rounded-lg border border-surface-border bg-surface-card p-4">
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center rounded-full bg-surface-inset px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-ink-muted">
                    {copy.demo.aiLabel}
                  </span>
                  <span className="text-[11px] uppercase tracking-[0.14em] text-ink-muted">
                    {interactive ? copy.demo.claimLabel : ''}
                  </span>
                </div>
                <p className="mt-2 font-serif text-[15px] leading-snug text-ink-light">
                  {interactive ? (
                    <>
                      {copy.demo.claimLabel}{' '}
                      <span className="font-semibold tabular-nums text-ink" data-testid="hero-claim-value">
                        {fmtR(claimed)}
                      </span>
                    </>
                  ) : (
                    claimText
                  )}
                </p>
              </div>
            )}

            {/* The recompute readout + verdict — bordered card renders only once the scan begins. */}
            {at('scan') && (
              <div className="rounded-lg border border-surface-border bg-surface-card p-4">
                {/* Scan / recompute line. */}
                <div className="flex items-center gap-2 text-[12px] text-ink-muted" aria-live="polite">
                  {phase === 'scan' ? (
                    <>
                      <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
                      <span className="font-mono">{copy.demo.recomputing}</span>
                    </>
                  ) : at('recomputed') ? (
                    <span className="font-mono">
                      {copy.demo.actualLabel}{' '}
                      <span className="font-semibold tabular-nums text-ink" data-testid="hero-actual-value">
                        {fmtR(actual)}
                      </span>
                    </span>
                  ) : (
                    <span className="opacity-0">{copy.demo.recomputing}</span>
                  )}
                </div>

                {/* Verdict badge — the climax. Mounted only once the walkthrough reaches the
                    verdict stop so the entrance animation plays ON reveal (not every re-render). */}
                <div className="mt-3" aria-live="polite" data-testid="hero-verdict">
                  {showVerdict && (
                    <VerdictBadge
                      reproduces={reproduces}
                      reduced={reduced}
                      copy={copy}
                      actual={actual}
                      claimed={AI_CLAIM}
                    />
                  )}
                </div>
              </div>
            )}

            {/* Interactive: the verdict number line. Revealed at hand-off. */}
            <div
              className={`transition-opacity duration-700 ${interactive ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
            >
              <p className="text-[12px] font-semibold text-ink-light">{copy.demo.yourTurn}</p>
              <VerdictLine
                actual={actual}
                claimed={claimed}
                reproduces={reproduces}
                onClaim={setClaimed}
                copy={copy}
                interactive={interactive}
              />
              <p className="mt-3 text-[11px] italic leading-relaxed text-ink-muted">
                {copy.demo.invariantTagline}
              </p>
            </div>

            {/* Walkthrough navigation — the viewer drives each step at their own pace. In the
                demo modal the footer drives the stops, so NavControls is suppressed. */}
            {!embedded && (
              <NavControls
                phase={phase}
                copy={copy}
                onStart={next}
                onNext={next}
                onBack={back}
                onRestart={restart}
              />
            )}
          </div>
        </div>
      </>
  );

  // Embedded: the modal panel owns width/padding and the dialog already carries an accessible
  // name, so render bare. Standalone: the full section chrome + page measure.
  if (embedded) return inner;

  return (
    <section
      className="border-b border-surface-border"
      aria-label={`${copy.headlineLine1} ${copy.headlineLine2}`}
    >
      <div className="mx-auto w-full max-w-6xl px-5 py-12 sm:px-8 sm:py-16">{inner}</div>
    </section>
  );
};

/** Shared base styling for walkthrough buttons — ≥40px touch targets, focus-visible ring. */
const BTN_BASE =
  'inline-flex min-h-[44px] items-center justify-center rounded-md px-4 py-2 text-[13px] font-bold uppercase tracking-[0.14em] transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2';
const BTN_PRIMARY = `${BTN_BASE} bg-accent text-white shadow-sm hover:bg-accent/90`;
const BTN_SECONDARY = `${BTN_BASE} border border-surface-border bg-surface-card text-ink-light hover:border-surface-border-strong hover:text-ink`;

/**
 * The click-through navigation — START on the poster, Back/Next through the four core beats,
 * a primary "Try it yourself" into the interactive hand-off, then a subtle Restart. All labels
 * come from site copy; the buttons are touch-sized and sit beneath the instrument.
 */
const NavControls: React.FC<{
  phase: Phase;
  copy: typeof site.landingHero;
  onStart: () => void;
  onNext: () => void;
  onBack: () => void;
  onRestart: () => void;
}> = ({ phase, copy, onStart, onNext, onBack, onRestart }) => {
  if (phase === 'poster') {
    return (
      <button type="button" onClick={onStart} className={`w-fit ${BTN_PRIMARY}`} data-testid="hero-start">
        {copy.play}
      </button>
    );
  }

  if (phase === 'handoff') {
    return (
      <button
        type="button"
        onClick={onRestart}
        className="w-fit text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted hover:text-accent"
        data-testid="hero-restart"
      >
        {copy.nav.restart}
      </button>
    );
  }

  // The four core beats: Back + (Next, or the primary "Try it yourself" on the verdict).
  const isVerdict = phase === 'verdict';
  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <button type="button" onClick={onBack} className={`w-fit ${BTN_SECONDARY}`} data-testid="hero-back">
        {copy.nav.back}
      </button>
      <button
        type="button"
        onClick={onNext}
        className={`w-fit ${isVerdict ? BTN_PRIMARY : BTN_SECONDARY}`}
        data-testid="hero-next"
      >
        {isVerdict ? copy.nav.tryIt : copy.nav.next}
      </button>
    </div>
  );
};

/**
 * The verdict — the visual payoff of the walkthrough. A tinted band with a clear border and a
 * large bold-mono call (REJECTED in red, REPRODUCED in green), the reason beside/below it. The
 * one-shot entrance plays on MOUNT (the parent mounts this only on reveal): REJECTED gets a quick
 * pop + 2-frame shake, REPRODUCED a gentle pop. Reduced-motion just appears (no animation class).
 */
const VerdictBadge: React.FC<{
  reproduces: boolean;
  reduced: boolean;
  copy: typeof site.landingHero;
  actual: number;
  claimed: number;
}> = ({ reproduces, reduced, copy, actual, claimed }) => {
  const tone = reproduces
    ? 'border-green-600/70 bg-green-600/10'
    : 'border-red-600/70 bg-red-600/10';
  const callColor = reproduces ? 'text-green-600' : 'text-red-600';
  const anim = reduced ? '' : reproduces ? 'hero-verdict-in' : 'hero-verdict-in-shake';
  return (
    <div
      className={`flex flex-col gap-2 rounded-md border px-4 py-3 sm:flex-row sm:items-center sm:gap-4 ${tone} ${anim}`}
    >
      <span
        className={`font-mono text-[20px] font-bold uppercase tracking-[0.22em] ${callColor} sm:text-[22px]`}
        data-testid={reproduces ? 'hero-verdict-reproduced' : 'hero-verdict-rejected'}
      >
        {reproduces ? copy.demo.verdictReproduced : copy.demo.verdictRejected}
      </span>
      {reproduces ? (
        <span className="text-[12px] leading-relaxed text-ink-light">
          {copy.demo.verdictReproducedNote}
        </span>
      ) : (
        /* Plain reason on top; the precise recomputed/Δ/tolerance line folds behind it. */
        <div className="flex flex-col gap-1.5">
          <span className="text-[12px] leading-relaxed text-ink-light">{copy.demo.verdictReason}</span>
          <ExactValue summary={site.tamperStudio.exactMathLabel}>
            {copy.demo.verdictReasonExact(
              fmtR(actual),
              fmtR(Math.abs(claimed - actual)).replace(/^[+−]/, ''),
              PEARSON_TOLERANCE.toFixed(2),
            )}
          </ExactValue>
        </div>
      )}
    </div>
  );
};

/**
 * The fixed 14-point scatter. Points never move. Two correlation lines render where the data
 * lives — the AI's CLAIMED r (dashed, red) and the recomputed ACTUAL r (solid, ink) — and the
 * GAP between them over the cloud IS the visual of the fabrication. On the scan stop a CSS
 * sweep travels left→right and each point lights up as it's crossed.
 *
 * All scan motion is CSS keyframes (index.css), NOT SVG SMIL: SMIL begin offsets are relative
 * to the SVG document timeline (page-old), so they'd be in the past by the time the viewer
 * reaches the scan step and paint a frozen end-state. CSS animations start on mount/keychange.
 */
const ScatterPanel: React.FC<{
  points: Point[];
  phase: Phase;
  claimed: number;
  actual: number;
  scanning: boolean;
  reduced: boolean;
  pointsVisible: boolean;
  title: string;
  xAxisLabel: string;
  yAxisLabel: string;
  caption: string;
}> = ({ points, phase, claimed, actual, scanning, reduced, title, xAxisLabel, yAxisLabel, caption }) => {
  const geom = useMemo(() => {
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    const px = (x: number): number => scale(x, xMin, xMax, PAD_L, VW - PAD_R);
    const py = (y: number): number => scale(y, yMin, yMax, VH - PAD_B, PAD_T);
    return { px, py, xMin, xMax, yMin, yMax };
  }, [points]);

  // Static dense cloud — the points never move or change, so build the circles once. Small radius
  // + low fill-opacity so 3,142 dots read as a real distribution, not a solid blob.
  const pointCircles = useMemo(
    () =>
      points.map((p, i) => (
        <circle
          key={p.id || i}
          data-testid="hero-point"
          cx={geom.px(p.x)}
          cy={geom.py(p.y)}
          r={1.6}
          fill="var(--color-accent)"
          fillOpacity={0.4}
          strokeWidth={0}
        />
      )),
    [points, geom],
  );

  // The two lines in pixel space (through the centroid, slope = r·σy/σx). Recomputed only when
  // the geometry or the relevant r changes; both clipped to the plot rect on render.
  const claimLine = useMemo(
    () => correlationLineEndpoints(points, claimed, geom.xMin, geom.xMax),
    [points, claimed, geom.xMin, geom.xMax],
  );
  const actualLine = useMemo(
    () => correlationLineEndpoints(points, actual, geom.xMin, geom.xMax),
    [points, actual, geom.xMin, geom.xMax],
  );

  // Monotone reveal mirroring the parent's at(): claim line from `claim` on, actual from `recomputed` on.
  const stop = STOPS.indexOf(phase);
  const showClaimLine = stop >= STOPS.indexOf('claim');
  const showActualLine = stop >= STOPS.indexOf('recomputed');

  // Tick positions: min / mid / max of each data range, formatted via the central formatter.
  const xTicks = [geom.xMin, (geom.xMin + geom.xMax) / 2, geom.xMax];
  const yTicks = [geom.yMin, (geom.yMin + geom.yMax) / 2, geom.yMax];

  return (
    <figure className="m-0 overflow-hidden rounded-lg border border-surface-border bg-surface-inset">
      {/* Published-chart title inside the figure, above the plot. */}
      <figcaption className="border-b border-surface-border px-3 py-2 text-[12px] font-bold leading-snug text-ink">
        {title}
      </figcaption>
      <svg
        viewBox={`0 0 ${VW} ${VH}`}
        role="img"
        aria-label="Home broadband versus unemployment across 3,142 U.S. counties — the fixed data points the claim is checked against"
        className="block h-auto w-full"
        preserveAspectRatio="xMidYMid meet"
      >
        {/* Clip both correlation lines to the plot rect so a steep line can't escape the axes. */}
        <defs>
          <clipPath id={PLOT_CLIP_ID}>
            <rect x={PAD_L} y={PAD_T} width={VW - PAD_R - PAD_L} height={VH - PAD_B - PAD_T} />
          </clipPath>
        </defs>

        {/* Axes. */}
        <line x1={PAD_L} y1={PAD_T} x2={PAD_L} y2={VH - PAD_B} stroke="var(--color-surface-border-strong)" strokeWidth={1} />
        <line x1={PAD_L} y1={VH - PAD_B} x2={VW - PAD_R} y2={VH - PAD_B} stroke="var(--color-surface-border-strong)" strokeWidth={1} />

        {/* X ticks (min/mid/max) — small marks + muted mono labels under the axis. */}
        {xTicks.map((v, i) => {
          const cx = geom.px(v);
          return (
            <g key={`xt-${i}`}>
              <line x1={cx} y1={VH - PAD_B} x2={cx} y2={VH - PAD_B + 4} stroke="var(--color-surface-border-strong)" strokeWidth={1} />
              <text
                x={cx}
                y={VH - PAD_B + 15}
                fontSize={8.5}
                fill="var(--color-ink-muted)"
                textAnchor={i === 0 ? 'start' : i === xTicks.length - 1 ? 'end' : 'middle'}
                className="font-mono"
              >
                {fmtPctTick(v)}
              </text>
            </g>
          );
        })}

        {/* Y ticks (min/mid/max) — small marks + muted mono labels left of the axis. */}
        {yTicks.map((v, i) => {
          const cy = geom.py(v);
          return (
            <g key={`yt-${i}`}>
              <line x1={PAD_L - 4} y1={cy} x2={PAD_L} y2={cy} stroke="var(--color-surface-border-strong)" strokeWidth={1} />
              <text x={PAD_L - 7} y={cy + 3} fontSize={8.5} fill="var(--color-ink-muted)" textAnchor="end" className="font-mono">
                {fmtPctTick(v)}
              </text>
            </g>
          );
        })}

        {/* Axis titles (with units) — readable, replacing the old tiny arrows. */}
        <text
          x={PAD_L + (VW - PAD_R - PAD_L) / 2}
          y={VH - 6}
          fontSize={10}
          fontWeight={600}
          fill="var(--color-ink-light)"
          textAnchor="middle"
        >
          {xAxisLabel}
        </text>
        <text
          x={13}
          y={PAD_T + (VH - PAD_B - PAD_T) / 2}
          fontSize={10}
          fontWeight={600}
          fill="var(--color-ink-light)"
          textAnchor="middle"
          transform={`rotate(-90 13 ${PAD_T + (VH - PAD_B - PAD_T) / 2})`}
        >
          {yAxisLabel}
        </text>

        {/* The two correlation lines — the lie (dashed red) vs the recomputed truth (solid ink).
            Both clipped to the plot. The actual line draws on when it appears. */}
        <g clipPath={`url(#${PLOT_CLIP_ID})`}>
          {showClaimLine && (
            <line
              data-testid="hero-claim-line"
              x1={geom.px(claimLine.x1)}
              y1={geom.py(claimLine.y1)}
              x2={geom.px(claimLine.x2)}
              y2={geom.py(claimLine.y2)}
              stroke={CLAIM_LINE_COLOR}
              strokeWidth={2}
              strokeDasharray="5 4"
              strokeLinecap="round"
              opacity={0.95}
            />
          )}
          {showActualLine && (
            <line
              key={`hero-actual-line-${phase}`}
              data-testid="hero-actual-line"
              className={reduced ? undefined : 'hero-actual-line'}
              pathLength={1}
              x1={geom.px(actualLine.x1)}
              y1={geom.py(actualLine.y1)}
              x2={geom.px(actualLine.x2)}
              y2={geom.py(actualLine.y2)}
              stroke={ACTUAL_LINE_COLOR}
              strokeWidth={2.5}
              strokeLinecap="round"
            />
          )}
        </g>

        {/* The traveling scan-line. CSS translateX sweep (--hero-sweep-dx) keyed per scan entry so
            it replays on re-entry. HIGH-MOTION → live only; reduced-motion hides it (CSS) and
            relies on the in-place point brighten below. A faint trailing glow sells the "scan". */}
        {scanning && !reduced && (
          <g
            key={`hero-sweep-${phase}`}
            className="hero-sweep-line"
            style={
              {
                ['--hero-sweep-dx' as string]: `${SWEEP_X1 - SWEEP_X0}px`,
                ['--hero-sweep-dur' as string]: `${SCAN_DUR_S}s`,
              } as React.CSSProperties
            }
          >
            <defs>
              <linearGradient id="hero-sweep-glow" x1="0" x2="1" y1="0" y2="0">
                <stop offset="0%" stopColor="var(--color-accent)" stopOpacity={0} />
                <stop offset="100%" stopColor="var(--color-accent)" stopOpacity={0.28} />
              </linearGradient>
            </defs>
            <rect
              x={SWEEP_X0 - 14}
              y={PAD_T}
              width={14}
              height={VH - PAD_B - PAD_T}
              fill="url(#hero-sweep-glow)"
            />
            <line
              data-testid="hero-scanline"
              x1={SWEEP_X0}
              y1={PAD_T}
              x2={SWEEP_X0}
              y2={VH - PAD_B}
              stroke="var(--color-accent)"
              strokeWidth={2}
            />
          </g>
        )}

        {/* The 3,142 fixed county points — a STATIC dense cloud. They never move or change, so
            render once (memoized, keyed plainly so phase clicks don't reconcile 3k nodes). The
            traveling sweep line above crossing this cloud IS the "scan hits every point" visual;
            a per-point flash is invisible at this density and would jank, so there is none. */}
        <g key="hero-points" data-testid="hero-scan-pulse">{pointCircles}</g>
      </svg>
      <figcaption className="border-t border-surface-border px-3 py-2 text-[11px] leading-snug text-ink-muted">
        {caption}
      </figcaption>
    </figure>
  );
};

/**
 * The honest verdict number line from −1 to 0: a fixed "recomputed" marker, a green
 * tolerance band at actual ± PEARSON_TOLERANCE, and a draggable "AI claim" marker. A
 * range input underlays it for accessible/keyboard dragging. r is NOT a slope here, so
 * no fake regression line is drawn — this is a coefficient gauge, not a fit.
 */
const VerdictLine: React.FC<{
  actual: number;
  claimed: number;
  reproduces: boolean;
  onClaim: (v: number) => void;
  copy: typeof site.landingHero;
  interactive: boolean;
}> = ({ actual, claimed, reproduces, onClaim, copy, interactive }) => {
  const band = toleranceBand(actual);
  const pct = (r: number): number => rToFraction(r) * 100;
  const claimColor = reproduces ? VERDICT_GREEN : VERDICT_RED;
  // At the REPRODUCED payoff the two pins coincide — collapse to ONE matched pin so the
  // labels never stack illegibly exactly where the demo pays off.
  const matched = markersCollide(claimed, actual);

  return (
    <div className="mt-3">
      <div className="relative h-12 select-none">
        {/* The rail. */}
        <div className="absolute inset-x-0 top-7 h-px bg-surface-border-strong" />
        {/* Tolerance band. */}
        <div
          className="absolute top-[26px] h-1 rounded-full bg-green-600/30"
          style={{ left: `${pct(band.lo)}%`, width: `${pct(band.hi) - pct(band.lo)}%` }}
          aria-hidden
          data-testid="hero-tolerance-band"
        />
        {matched ? (
          /* Matched: a single, clearly-intentional "reproduced" pin (no stacked twins). */
          <Marker pos={pct(actual)} color={VERDICT_GREEN} label={copy.demo.verdictReproduced} />
        ) : (
          <>
            {/* Fixed recomputed marker (label below the rail). */}
            <Marker pos={pct(actual)} color="var(--color-ink)" label={copy.demo.recomputedMarkerLabel} below />
            {/* Draggable AI-claim marker (label above; color tracks the verdict). */}
            <Marker pos={pct(claimed)} color={claimColor} label={copy.demo.claimMarkerLabel} />
          </>
        )}
        {/* End labels. */}
        <span className="absolute left-0 top-9 font-mono text-[9px] text-ink-muted">{fmtR(LINE_MIN)}</span>
        <span className="absolute right-0 top-9 font-mono text-[9px] text-ink-muted">{LINE_MAX.toFixed(2)}</span>
      </div>

      {/* The real control: a range input over r ∈ [−1, 0]. A tall (h-11 ≈ 44px HIG)
          transparent hit area makes it comfortably draggable on touch even though the
          visible rail above stays slim; the native thumb's color tracks the verdict. */}
      <input
        type="range"
        min={LINE_MIN}
        max={LINE_MAX}
        step={0.01}
        value={claimed}
        disabled={!interactive}
        aria-label={copy.demo.sliderLabel}
        aria-valuetext={fmtR(claimed)}
        onChange={(e) => onClaim(Number(e.target.value))}
        className="-mt-1 h-11 w-full cursor-pointer touch-none disabled:cursor-not-allowed"
        style={{ accentColor: claimColor }}
        data-testid="hero-claim-slider"
      />
      <div className="mt-1.5 flex items-center justify-between text-[11px] text-ink-muted">
        <span>
          {copy.demo.claimLabel}{' '}
          <span className="font-semibold tabular-nums text-ink">{fmtR(claimed)}</span>
        </span>
        <span>
          {copy.demo.actualLabel}{' '}
          <span className="font-semibold tabular-nums text-ink">{fmtR(actual)}</span>
          <span className="ml-1 opacity-70">(±{PEARSON_TOLERANCE.toFixed(2)})</span>
        </span>
      </div>
    </div>
  );
};

/**
 * A single readout marker on the number line — a flat dot, NOT a grab handle. The slider
 * below is the real (accessible, draggable) control; these pins only report a position, so
 * they read as quiet readout dots and don't invite a drag that does nothing.
 */
const Marker: React.FC<{ pos: number; color: string; label: string; below?: boolean }> = ({
  pos,
  color,
  label,
  below = false,
}) => (
  <div className="absolute top-0 -translate-x-1/2" style={{ left: `${pos}%` }}>
    <span
      className={`absolute whitespace-nowrap text-[9px] font-semibold ${below ? 'top-9' : 'top-0'}`}
      style={{ color, transform: 'translateX(-50%)', left: '50%' }}
    >
      {label}
    </span>
    <span
      className="absolute top-[23px] h-2 w-2 -translate-x-1/2 rounded-full ring-2 ring-surface-card"
      style={{ backgroundColor: color }}
    />
  </div>
);
