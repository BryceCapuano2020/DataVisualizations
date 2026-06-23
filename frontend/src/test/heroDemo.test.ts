/**
 * Unit tests for the VerificationHero pure helpers — the load-bearing arithmetic of the
 * landing demo: the verdict predicate (reuses the gate's PEARSON_TOLERANCE) and the
 * r→position mapping of the verdict number line. Framework/render is not tested here.
 */

import { describe, it, expect } from 'vitest';
import { PEARSON_TOLERANCE } from '../lib/verification';
import { pointPulseDelay, fmtIncomeTick, fmtMortalityTick } from '../components/VerificationHero';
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
  type NarrationCopy,
} from '../lib/heroDemo';

const ACTUAL = -0.5387; // the real recomputed r on the 14 rows

describe('claimReproduces (the verdict predicate)', () => {
  it('rejects the AI fabrication −0.93 against the real −0.54', () => {
    expect(claimReproduces(-0.93, ACTUAL)).toBe(false);
  });

  it('reproduces an exact match', () => {
    expect(claimReproduces(ACTUAL, ACTUAL)).toBe(true);
  });

  it('reproduces just inside the tolerance band on both sides', () => {
    expect(claimReproduces(ACTUAL + PEARSON_TOLERANCE - 1e-6, ACTUAL)).toBe(true);
    expect(claimReproduces(ACTUAL - PEARSON_TOLERANCE + 1e-6, ACTUAL)).toBe(true);
  });

  it('rejects just outside the band', () => {
    expect(claimReproduces(ACTUAL + PEARSON_TOLERANCE + 1e-6, ACTUAL)).toBe(false);
    expect(claimReproduces(ACTUAL - PEARSON_TOLERANCE - 1e-6, ACTUAL)).toBe(false);
  });
});

describe('markersCollide (collapse the two pins at the reproduced payoff)', () => {
  it('does NOT collide at the AI fabrication −0.93 (two distinct pins)', () => {
    expect(markersCollide(-0.93, ACTUAL)).toBe(false);
  });

  it('collides exactly when the claim reproduces (matched → single pin)', () => {
    expect(markersCollide(ACTUAL, ACTUAL)).toBe(true);
    expect(markersCollide(ACTUAL + PEARSON_TOLERANCE - 1e-6, ACTUAL)).toBe(true);
    expect(markersCollide(ACTUAL + PEARSON_TOLERANCE + 1e-6, ACTUAL)).toBe(false);
  });
});

describe('rToFraction (r → position on the [−1, 0] line)', () => {
  it('maps the endpoints to 0 and 1', () => {
    expect(rToFraction(LINE_MIN)).toBe(0);
    expect(rToFraction(LINE_MAX)).toBe(1);
  });

  it('maps the midpoint to 0.5', () => {
    expect(rToFraction(-0.5)).toBeCloseTo(0.5, 10);
  });

  it('clamps values outside the range to the edges', () => {
    expect(rToFraction(-1.5)).toBe(0);
    expect(rToFraction(0.5)).toBe(1);
  });
});

describe('toleranceBand (green band around the recomputed actual)', () => {
  it('is centered on actual with half-width = tolerance', () => {
    const { lo, hi } = toleranceBand(ACTUAL);
    expect(hi - lo).toBeCloseTo(2 * PEARSON_TOLERANCE, 10);
    expect((lo + hi) / 2).toBeCloseTo(ACTUAL, 10);
  });

  it('clamps the band to the [−1, 0] line edges', () => {
    expect(toleranceBand(-0.99).lo).toBe(LINE_MIN); // would underflow past −1
    expect(toleranceBand(-0.005).hi).toBe(LINE_MAX); // would overflow past 0
  });
});

describe('correlationLineEndpoints (the line a correlation implies)', () => {
  // A symmetric cloud with x̄=2, ȳ=2 and equal σ on both axes.
  const cloud = [
    { x: 1, y: 1 },
    { x: 2, y: 2 },
    { x: 3, y: 3 },
    { x: 2, y: 1 },
    { x: 2, y: 3 },
  ];

  it('r=0 → a horizontal line at ȳ', () => {
    const { y1, y2 } = correlationLineEndpoints(cloud, 0, 0, 4);
    expect(y1).toBeCloseTo(2, 10); // ȳ
    expect(y2).toBeCloseTo(2, 10);
  });

  it('passes through the centroid (x̄, ȳ)', () => {
    const { x1, y1, x2, y2 } = correlationLineEndpoints(cloud, -0.8, 0, 4);
    const slope = (y2 - y1) / (x2 - x1);
    const yAtXbar = y1 + slope * (2 - x1); // x̄ = 2
    expect(yAtXbar).toBeCloseTo(2, 10); // ȳ = 2
  });

  it('steeper |r| ⇒ steeper slope (same sign)', () => {
    const shallow = correlationLineEndpoints(cloud, -0.4, 0, 4);
    const steep = correlationLineEndpoints(cloud, -0.9, 0, 4);
    const slopeOf = (e: { x1: number; y1: number; x2: number; y2: number }) =>
      (e.y2 - e.y1) / (e.x2 - e.x1);
    expect(slopeOf(steep)).toBeLessThan(slopeOf(shallow)); // both negative; steeper = more negative
    expect(Math.abs(slopeOf(steep))).toBeGreaterThan(Math.abs(slopeOf(shallow)));
  });

  it('guards σx===0 (all x equal) with a flat line at ȳ, no NaN', () => {
    const vertical = [
      { x: 5, y: 1 },
      { x: 5, y: 3 },
    ];
    const { y1, y2 } = correlationLineEndpoints(vertical, -0.93, 0, 10);
    expect(y1).toBe(2); // ȳ
    expect(y2).toBe(2);
    expect(Number.isNaN(y1)).toBe(false);
  });
});

describe('clampStep (click-through Next/Back index clamp)', () => {
  const LEN = 6; // poster, claim, scan, recomputed, verdict, handoff

  it('advances and retreats within range', () => {
    expect(clampStep(0, 1, LEN)).toBe(1);
    expect(clampStep(3, -1, LEN)).toBe(2);
  });

  it('clamps at the lower end (no Back past poster)', () => {
    expect(clampStep(0, -1, LEN)).toBe(0);
  });

  it('clamps at the upper end (no Next past handoff)', () => {
    expect(clampStep(LEN - 1, 1, LEN)).toBe(LEN - 1);
  });
});

describe('pointPulseDelay (scan-line crossing time per point)', () => {
  // Sweep spans pixel-x 56 → 342 over SCAN_DUR_S = 2.7s.
  it('fires immediately at/left of the sweep start', () => {
    expect(pointPulseDelay(56)).toBe(0);
    expect(pointPulseDelay(0)).toBe(0); // clamped, never negative
  });

  it('fires at the full scan duration at the sweep end', () => {
    expect(pointPulseDelay(342)).toBeCloseTo(2.7, 10);
  });

  it('fires at the half duration at the sweep midpoint', () => {
    expect(pointPulseDelay(199)).toBeCloseTo(1.35, 10);
  });
});

describe('axis tick formatters (published-figure labels)', () => {
  it('income: compact thousands with a $ prefix', () => {
    expect(fmtIncomeTick(1500)).toBe('$1.5k');
    expect(fmtIncomeTick(64000)).toBe('$64k');
  });
  it('income: sub-1k stays a plain dollar amount', () => {
    expect(fmtIncomeTick(800)).toBe('$800');
  });
  it('mortality: plain magnitude, no unit affix', () => {
    expect(fmtMortalityTick(3)).toBe('3');
    expect(fmtMortalityTick(79)).toBe('79');
  });
});

describe('resolveNarration (phase → narration beat)', () => {
  const copy: NarrationCopy = {
    intro: 'intro',
    step1: 'one',
    step2: 'two',
    step3: 'three',
    step4: 'four',
    interactive: 'go',
  };

  it('shows the intro (no step) for every phase before the claim', () => {
    for (const p of ['poster', 'idle', 'points'] as const) {
      expect(resolveNarration(p, copy)).toEqual({ text: 'intro' });
    }
  });

  it('numbers the four core beats 1–4 with their lines', () => {
    expect(resolveNarration('claim', copy)).toEqual({ step: 1, text: 'one' });
    expect(resolveNarration('scan', copy)).toEqual({ step: 2, text: 'two' });
    expect(resolveNarration('recomputed', copy)).toEqual({ step: 3, text: 'three' });
    expect(resolveNarration('verdict', copy)).toEqual({ step: 4, text: 'four' });
  });

  it('shows the interactive line with no step at hand-off', () => {
    expect(resolveNarration('handoff', copy)).toEqual({ text: 'go' });
  });
});
