import React, { useMemo, useState } from 'react';
import exampleStory from '../data/example-story.json';
import { site } from '../content/site';
import { pearson } from '../lib/recompute';
import { PEARSON_TOLERANCE } from '../lib/verification';
import {
  claimReproduces,
  clampStep,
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
 * The walkthrough does NOT autoplay: a first session visit lands on a static POSTER (points
 * visible + a START button), giving the reader a beat to orient, then advances only on click.
 * Once the viewer reaches the interactive hand-off, a sessionStorage flag skips the poster on
 * later visits (straight to the interactive end-state). `prefers-reduced-motion` starts at the
 * end-state too and renders the scan stop without the moving scan-line.
 *
 * The actual r is recomputed live from the shipped rows via the shared `pearson` core (never
 * hardcoded), and the verdict reuses the gate's `PEARSON_TOLERANCE`.
 */

const DATASET_ID = 'under5-rate-vs-income-2022';
const X_FIELD = 'gdp_per_capita'; // income
const Y_FIELD = 'rate_per_1000'; // child mortality
const AI_CLAIM = -0.93; // the real caught fabrication from this story's history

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
const HANDOFF_INDEX = STOPS.indexOf('handoff');

/** Once the walkthrough reaches the interactive hand-off, skip the poster for the session. */
const SEEN_KEY = 'throughline.hero.seen';

const hasSeenCinematic = (): boolean => {
  try {
    return typeof sessionStorage !== 'undefined' && sessionStorage.getItem(SEEN_KEY) === '1';
  } catch {
    return false; // private-mode / blocked storage → treat as a fresh visit
  }
};

const markCinematicSeen = (): void => {
  try {
    sessionStorage?.setItem(SEEN_KEY, '1');
  } catch {
    /* storage blocked — degrade to per-mount poster, no throw */
  }
};

interface Point {
  country: string;
  x: number;
  y: number;
}

/** SVG geometry constants for the inline scatter. */
const VW = 360;
const VH = 200;
const PAD_L = 30;
const PAD_R = 16;
const PAD_T = 16;
const PAD_B = 26;

const scale = (v: number, d0: number, d1: number, p0: number, p1: number): number =>
  d1 === d0 ? (p0 + p1) / 2 : p0 + ((v - d0) / (d1 - d0)) * (p1 - p0);

/** Single source of truth for the scan sweep: line `<animate dur>` AND per-point pulse timing. */
const SCAN_DUR_S = 2.1;
/** A point's pulse duration — short and restrained, well inside the sweep. */
const PULSE_DUR_S = 0.35;
/** The sweep's start/end x in pixels (mirrors the scan-line `from`/`to`). */
const SWEEP_X0 = PAD_L;
const SWEEP_X1 = VW - PAD_R;

/**
 * When the left→right sweep crosses a point at pixel-x `cx`, in seconds from sweep start.
 * Clamped to ≥0 so a point at/left of the start fires immediately.
 */
export const pointPulseDelay = (cx: number): number => {
  const frac = (cx - SWEEP_X0) / (SWEEP_X1 - SWEEP_X0);
  return Math.max(0, frac * SCAN_DUR_S);
};

/** Read the 14 fixed (income, mortality) points from the shipped dataset rows. */
function readPoints(): Point[] {
  const ds = (exampleStory as { datasets: Array<{ id: string; rows: Record<string, unknown>[] }> }).datasets.find(
    (d) => d.id === DATASET_ID,
  );
  if (!ds) return [];
  const out: Point[] = [];
  for (const row of ds.rows) {
    const x = row[X_FIELD];
    const y = row[Y_FIELD];
    if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
      out.push({ country: String(row['country'] ?? ''), x, y });
    }
  }
  return out;
}

const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Signed 2dp, proper unicode minus — "−0.54". */
const fmtR = (n: number): string => {
  const s = Math.abs(n).toFixed(2);
  return n < 0 ? `−${s}` : n > 0 ? `+${s}` : `0.00`;
};

export const VerificationHero: React.FC = () => {
  const copy = site.landingHero;
  const reduced = useMemo(prefersReducedMotion, []);
  const points = useMemo(readPoints, []);

  // The ACTUAL r — recomputed live from the FIXED rows via the shared gate core. Never moves.
  const actual = useMemo(() => pearson(points.map((p) => p.x), points.map((p) => p.y)), [points]);

  // The visitor's claimed r — the ONLY mutable value. Starts at the AI's fabrication.
  const [claimed, setClaimed] = useState<number>(AI_CLAIM);

  // The walkthrough position. Reduced-motion OR a return visit this session → start at the
  // interactive end-state; otherwise the static poster, awaiting a START click.
  const [stopIndex, setStopIndex] = useState<number>(() =>
    reduced || hasSeenCinematic() ? HANDOFF_INDEX : 0,
  );
  const phase = STOPS[stopIndex];

  // Advance/retreat by one stop, clamped to the ends. Reaching the hand-off marks the
  // walkthrough seen (skips the poster on the next visit this session).
  const goTo = (next: number): void => {
    setStopIndex(next);
    if (STOPS[next] === 'handoff') markCinematicSeen();
  };
  const next = (): void => goTo(clampStep(stopIndex, 1, STOPS.length));
  const back = (): void => goTo(clampStep(stopIndex, -1, STOPS.length));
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

  return (
    <section
      className="border-b border-surface-border"
      aria-label={`${copy.headlineLine1} ${copy.headlineLine2}`}
    >
      <div className="mx-auto w-full max-w-6xl px-5 py-12 sm:px-8 sm:py-16">
        {/* ── Part 1: the pitch (static, reads before anything animates) ─────────── */}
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
            actual={actual}
            scanning={phase === 'scan'}
            reduced={reduced}
            pointsVisible
            caption={copy.demo.chartCaption}
          />

          {/* The verdict instrument (right): claim, recompute readout, verdict, number line. */}
          <div className="flex flex-col gap-4">
            {/* The AI's claim. */}
            <div
              className={`rounded-lg border border-surface-border bg-surface-card p-4 transition-opacity duration-500 ${
                at('claim') ? 'opacity-100' : 'opacity-0'
              }`}
            >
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

            {/* The recompute readout + verdict. */}
            <div className="rounded-lg border border-surface-border bg-surface-card p-4">
              {/* Scan / recompute line. */}
              <div className="flex items-center gap-2 text-[12px] text-ink-muted" aria-live="polite">
                {phase === 'scan' && !reduced ? (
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

              {/* Verdict badge — clean monospace, thin rule, decisive color. Revealed once the
                  walkthrough reaches the verdict stop; hidden (but mounted) on the poster. */}
              {!isPoster && (
                <div
                  className={`mt-3 transition-opacity duration-500 ${showVerdict ? 'opacity-100' : 'opacity-0'}`}
                  aria-live="polite"
                  data-testid="hero-verdict"
                >
                  <VerdictBadge reproduces={reproduces} copy={copy} />
                </div>
              )}
            </div>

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

            {/* Walkthrough navigation — the viewer drives each step at their own pace. */}
            <NavControls
              phase={phase}
              copy={copy}
              onStart={next}
              onNext={next}
              onBack={back}
              onRestart={restart}
            />
          </div>
        </div>
      </div>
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

/** The clean, confident verdict badge — monospace, thin rule, one decisive color. */
const VerdictBadge: React.FC<{ reproduces: boolean; copy: typeof site.landingHero }> = ({
  reproduces,
  copy,
}) => (
  <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-3">
    <span
      className={`inline-flex w-fit items-center border-l-2 px-3 py-1 font-mono text-[13px] font-bold uppercase tracking-[0.22em] ${
        reproduces ? 'border-green-600 text-green-600' : 'border-red-600 text-red-600'
      }`}
      data-testid={reproduces ? 'hero-verdict-reproduced' : 'hero-verdict-rejected'}
    >
      {reproduces ? copy.demo.verdictReproduced : copy.demo.verdictRejected}
    </span>
    <span className="text-[12px] leading-relaxed text-ink-muted">
      {reproduces ? copy.demo.verdictReproducedNote : copy.demo.verdictReason}
    </span>
  </div>
);

/** The fixed 14-point scatter with a sweeping scan-line. Points never move. */
const ScatterPanel: React.FC<{
  points: Point[];
  actual: number;
  scanning: boolean;
  reduced: boolean;
  pointsVisible: boolean;
  caption: string;
}> = ({ points, scanning, reduced, pointsVisible, caption }) => {
  const geom = useMemo(() => {
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    const px = (x: number): number => scale(x, xMin, xMax, PAD_L, VW - PAD_R);
    const py = (y: number): number => scale(y, yMin, yMax, VH - PAD_B, PAD_T);
    return { px, py };
  }, [points]);

  return (
    <figure className="m-0 overflow-hidden rounded-lg border border-surface-border bg-surface-inset">
      <svg
        viewBox={`0 0 ${VW} ${VH}`}
        role="img"
        aria-label="Income versus child mortality for 14 countries — the fixed data points the claim is checked against"
        className="block h-auto w-full"
        preserveAspectRatio="xMidYMid meet"
      >
        {/* Faint axes. */}
        <line x1={PAD_L} y1={PAD_T} x2={PAD_L} y2={VH - PAD_B} stroke="var(--color-surface-border-strong)" strokeWidth={1} />
        <line x1={PAD_L} y1={VH - PAD_B} x2={VW - PAD_R} y2={VH - PAD_B} stroke="var(--color-surface-border-strong)" strokeWidth={1} />
        <text x={PAD_L} y={VH - 8} fontSize={9} fill="var(--color-ink-muted)" className="font-mono">
          income →
        </text>
        <text x={6} y={PAD_T + 4} fontSize={9} fill="var(--color-ink-muted)" className="font-mono" transform={`rotate(-90 6 ${VH / 2})`}>
          child mortality →
        </text>

        {/* The scan-line (forensic register, restrained). Sweeps once on the scan stop;
            under prefers-reduced-motion it renders static (centered), never animating. */}
        {scanning && (
          <line
            data-testid="hero-scanline"
            x1={reduced ? (PAD_L + VW - PAD_R) / 2 : PAD_L}
            y1={PAD_T}
            x2={reduced ? (PAD_L + VW - PAD_R) / 2 : PAD_L}
            y2={VH - PAD_B}
            stroke="var(--color-accent)"
            strokeWidth={1.5}
          >
            {!reduced && (
              <>
                <animate attributeName="x1" from={SWEEP_X0} to={SWEEP_X1} dur={`${SCAN_DUR_S}s`} fill="freeze" />
                <animate attributeName="x2" from={SWEEP_X0} to={SWEEP_X1} dur={`${SCAN_DUR_S}s`} fill="freeze" />
              </>
            )}
          </line>
        )}

        {/* Per-point sweep pulse: as the scan-line crosses each point, it briefly lights up
            (faint expanding ring + a small radius bump) in left→right order, reinforcing that
            EVERY one of the 14 real points is re-checked. Gated on the live (non-reduced) scan;
            keyed so `begin` offsets restart cleanly on every (re-)entry of the scan stop. */}
        {scanning && !reduced && (
          <g key="hero-scan-pulse" data-testid="hero-scan-pulse">
            {points.map((p, i) => {
              const cx = geom.px(p.x);
              const cy = geom.py(p.y);
              const begin = `${pointPulseDelay(cx).toFixed(3)}s`;
              return (
                <circle key={p.country || i} cx={cx} cy={cy} r={4} fill="none" stroke="var(--color-accent)" strokeWidth={1.5} opacity={0}>
                  {/* Expanding faint ring that fades back to nothing. */}
                  <animate attributeName="r" from={4} to={9} dur={`${PULSE_DUR_S}s`} begin={begin} fill="remove" />
                  <animate attributeName="opacity" values="0.7;0" dur={`${PULSE_DUR_S}s`} begin={begin} fill="remove" />
                </circle>
              );
            })}
          </g>
        )}

        {/* The 14 fixed points. During the live sweep each gets a brief radius bump as the
            scan-line crosses it, then returns to its resting r=4 (fill="remove"). */}
        {points.map((p, i) => {
          const cx = geom.px(p.x);
          return (
            <circle
              key={p.country || i}
              data-testid="hero-point"
              cx={cx}
              cy={geom.py(p.y)}
              r={4}
              fill="var(--color-accent)"
              fillOpacity={0.85}
              className="transition-opacity duration-500"
              style={{ opacity: pointsVisible ? 1 : 0, transitionDelay: `${i * 35}ms` }}
            >
              {scanning && !reduced && (
                <animate
                  key="bump"
                  attributeName="r"
                  values="4;7;4"
                  dur={`${PULSE_DUR_S}s`}
                  begin={`${pointPulseDelay(cx).toFixed(3)}s`}
                  fill="remove"
                />
              )}
            </circle>
          );
        })}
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
