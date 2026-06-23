/**
 * Unit tests for the VerificationHero pure helpers — the load-bearing arithmetic of the
 * landing demo: the verdict predicate (reuses the gate's PEARSON_TOLERANCE) and the
 * r→position mapping of the verdict number line. Framework/render is not tested here.
 */

import { describe, it, expect } from 'vitest';
import { PEARSON_TOLERANCE } from '../lib/verification';
import { pointPulseDelay } from '../components/VerificationHero';
import {
  claimReproduces,
  clampStep,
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
  // Sweep spans pixel-x 30 → 344 over SCAN_DUR_S = 2.1s.
  it('fires immediately at/left of the sweep start', () => {
    expect(pointPulseDelay(30)).toBe(0);
    expect(pointPulseDelay(0)).toBe(0); // clamped, never negative
  });

  it('fires at the full scan duration at the sweep end', () => {
    expect(pointPulseDelay(344)).toBeCloseTo(2.1, 10);
  });

  it('fires at the half duration at the sweep midpoint', () => {
    expect(pointPulseDelay(187)).toBeCloseTo(1.05, 10);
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
