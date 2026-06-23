import React, { useEffect, useMemo, useRef, useState } from 'react';
import exampleStory from '../data/example-story.json';
import { site } from '../content/site';
import { pearson } from '../lib/recompute';
import { PEARSON_TOLERANCE } from '../lib/verification';
import { claimReproduces, markersCollide, rToFraction, toleranceBand, LINE_MIN, LINE_MAX } from '../lib/heroDemo';

/**
 * VERIFICATION HERO — the above-the-fold centerpiece that demonstrates the project's
 * thesis in under 60s: an AI fabricates a correlation, a DETERMINISTIC program recomputes
 * it from the shipped rows, and the fabrication is rejected. Three stacked parts:
 *   1. the pitch (static, reads first; all copy in site.landingHero),
 *   2. a play-gated cinematic (~6s) — scatter → claim types in → scan-line → verdict,
 *   3. interactive controls — drag the AI's CLAIMED r; the 14 points and the recomputed
 *      actual NEVER move, only the claim does ("the data doesn't move — only the lie does").
 *
 * The cinematic does NOT autoplay: a first session visit lands on a static POSTER (points
 * visible + a prominent Play button) and animates only on click, giving the reader a beat to
 * orient. After it plays through, a sessionStorage flag skips the poster on later visits
 * (straight to the interactive end-state). `prefers-reduced-motion` skips both poster and
 * cinematic, mounting the resolved end-state and honoring the preference.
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

/** The cinematic timeline (ms offsets from mount). Total ~6s, then hands off to interactive. */
const T = {
  points: 250, // scatter points fade in
  claim: 1100, // AI claim types in
  scan: 2600, // scan-line sweeps + recompute readout
  recomputed: 4100, // actual r resolves
  verdict: 4900, // verdict badge resolves
  handoff: 6000, // interactive controls revealed
} as const;

// 'poster' = pre-play static state (points shown, awaiting the click); 'idle' = cinematic t0.
type Phase = keyof typeof T | 'idle' | 'poster';

/** Once the cinematic has played through, skip the poster for the rest of the session. */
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

  // Initial phase: reduced-motion OR a return visit this session → straight to the end-state;
  // otherwise the static poster, awaiting a Play click. No cinematic on mount.
  const [phase, setPhase] = useState<Phase>(() =>
    reduced || hasSeenCinematic() ? 'handoff' : 'poster',
  );

  // Bumped by Play/Replay to (re)start the cinematic; 0 means "not yet started".
  const [playNonce, setPlayNonce] = useState(0);
  const timers = useRef<number[]>([]);

  const startCinematic = (): void => setPlayNonce((n) => n + 1);

  useEffect(() => {
    if (playNonce === 0) return; // poster/end-state — nothing to schedule until Play
    timers.current.forEach(clearTimeout);
    timers.current = [];
    setPhase('idle');
    setClaimed(AI_CLAIM);
    (Object.keys(T) as Array<keyof typeof T>).forEach((k) => {
      timers.current.push(window.setTimeout(() => setPhase(k), T[k]));
    });
    // Persist the "seen" flag once the cinematic completes (skips the poster next visit).
    timers.current.push(window.setTimeout(markCinematicSeen, T.handoff));
    return () => timers.current.forEach(clearTimeout);
  }, [playNonce]);

  if (points.length === 0 || actual === null) return null; // defensive: nothing to demo

  // Phase gating (monotone reveal). 'poster' precedes the cinematic but already shows points
  // (chart never blank). After handoff the interactive controls drive `claimed`.
  const order: Phase[] = ['poster', 'idle', 'points', 'claim', 'scan', 'recomputed', 'verdict', 'handoff'];
  const at = (p: Phase): boolean => order.indexOf(phase) >= order.indexOf(p);
  const interactive = phase === 'handoff';
  const isPoster = phase === 'poster';

  // During the cinematic the claim is fixed at the AI fabrication; once interactive it tracks state.
  const shownClaim = interactive ? claimed : AI_CLAIM;
  const reproduces = claimReproduces(shownClaim, actual);
  const showVerdict = at('verdict');

  const claimText = copy.demo.aiClaimTemplate.replace('{value}', fmtR(AI_CLAIM));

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

        {/* ── Parts 2 & 3: the instrument ────────────────────────────────────────── */}
        <div className="mt-8 grid gap-5 lg:grid-cols-[1.1fr_1fr] lg:items-start">
          {/* The scatter (left): 14 fixed points + the scan-line sweep. */}
          <ScatterPanel
            points={points}
            actual={actual}
            scanning={phase === 'scan'}
            pointsVisible={isPoster || at('points')}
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

              {/* Poster: the prominent Play button (cinematic does NOT autoplay). Once clicked
                  the readout/verdict above resolve through the timeline. */}
              {isPoster ? (
                <button
                  type="button"
                  onClick={startCinematic}
                  className="mt-3 inline-flex w-fit items-center gap-2 rounded-md bg-accent px-4 py-2 text-[13px] font-bold uppercase tracking-[0.14em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
                  data-testid="hero-play"
                >
                  {copy.play}
                </button>
              ) : (
                /* Verdict badge — clean monospace, thin rule, decisive color. */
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

            {/* Subtle replay affordance (cinematic plays once per mount). */}
            {!reduced && interactive && (
              <button
                type="button"
                onClick={startCinematic}
                className="w-fit text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted hover:text-accent"
                data-testid="hero-replay"
              >
                ↺ {copy.replay}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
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
  pointsVisible: boolean;
  caption: string;
}> = ({ points, scanning, pointsVisible, caption }) => {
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

        {/* The sweeping scan-line (forensic register, restrained). */}
        {scanning && (
          <line
            data-testid="hero-scanline"
            x1={PAD_L}
            y1={PAD_T}
            x2={PAD_L}
            y2={VH - PAD_B}
            stroke="var(--color-accent)"
            strokeWidth={1.5}
          >
            <animate attributeName="x1" from={PAD_L} to={VW - PAD_R} dur="1.4s" fill="freeze" />
            <animate attributeName="x2" from={PAD_L} to={VW - PAD_R} dur="1.4s" fill="freeze" />
          </line>
        )}

        {/* The 14 fixed points. */}
        {points.map((p, i) => (
          <circle
            key={p.country || i}
            data-testid="hero-point"
            cx={geom.px(p.x)}
            cy={geom.py(p.y)}
            r={4}
            fill="var(--color-accent)"
            fillOpacity={0.85}
            className="transition-opacity duration-500"
            style={{ opacity: pointsVisible ? 1 : 0, transitionDelay: `${i * 35}ms` }}
          />
        ))}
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
