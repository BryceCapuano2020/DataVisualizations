/**
 * Unit tests for the VerificationHero pure helpers — the load-bearing arithmetic of the
 * landing demo: the verdict predicate (reuses the gate's PEARSON_TOLERANCE) and the
 * r→position mapping of the verdict number line. Framework/render is not tested here.
 */

import { describe, it, expect } from 'vitest';
import { PEARSON_TOLERANCE } from '../lib/verification';
import { claimReproduces, markersCollide, rToFraction, toleranceBand, LINE_MIN, LINE_MAX } from '../lib/heroDemo';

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
