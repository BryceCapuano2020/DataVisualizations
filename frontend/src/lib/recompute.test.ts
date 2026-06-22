/**
 * Tests for the client-side recompute cores — proving the TS ports match the Python
 * source-of-truth math and share its null ("nothing to certify") contract. Covers:
 *  1. pearson on known-r pairs (perfect +1/−1, a hand-computed mid value).
 *  2. pearson null cases (n < 3, a constant column on either side).
 *  3. gini on perfectly-equal (→0) and maximally-unequal (→ near 1) distributions,
 *     a hand-computed case, plus its null guards (negatives, n < 2, Σ <= 0).
 *  4. topKShare on a hand-computed case, k >= n (→1.0), and its null guards.
 */

import { describe, it, expect } from 'vitest';
import { pearson, gini, topKShare } from '../lib/recompute';

describe('pearson', () => {
  it('returns +1 for a perfectly positive line', () => {
    expect(pearson([1, 2, 3, 4], [2, 4, 6, 8])).toBeCloseTo(1, 12);
  });
  it('returns -1 for a perfectly negative line', () => {
    expect(pearson([1, 2, 3, 4], [8, 6, 4, 2])).toBeCloseTo(-1, 12);
  });
  it('matches a hand-computed mid value', () => {
    // r for these three points = 0.5 exactly.
    expect(pearson([1, 2, 3], [1, 3, 2])).toBeCloseTo(0.5, 12);
  });
  it('returns null when n < 3', () => {
    expect(pearson([1, 2], [3, 4])).toBeNull();
  });
  it('returns null when the x column is constant (zero variance)', () => {
    expect(pearson([5, 5, 5, 5], [1, 2, 3, 4])).toBeNull();
  });
  it('returns null when the y column is constant (zero variance)', () => {
    expect(pearson([1, 2, 3, 4], [7, 7, 7, 7])).toBeNull();
  });
});

describe('gini', () => {
  it('returns 0 for a perfectly equal distribution', () => {
    expect(gini([5, 5, 5, 5])).toBeCloseTo(0, 12);
  });
  it('approaches 1 for a maximally unequal distribution', () => {
    // One holder of everything among n; G = (n-1)/n → near 1 as n grows.
    const vals = [...Array(99).fill(0), 100];
    expect(gini(vals)).toBeCloseTo(0.99, 12); // (100-1)/100
  });
  it('matches a hand-computed case', () => {
    // values [1,2,3,4]: sorted weighted Σ i·x = 1+4+9+16 = 30, total = 10, n = 4
    // G = (2*30)/(4*10) - 5/4 = 1.5 - 1.25 = 0.25
    expect(gini([4, 1, 3, 2])).toBeCloseTo(0.25, 12);
  });
  it('returns null when any value is negative', () => {
    expect(gini([1, -2, 3])).toBeNull();
  });
  it('returns null when n < 2', () => {
    expect(gini([5])).toBeNull();
  });
  it('returns null when the total is 0', () => {
    expect(gini([0, 0, 0])).toBeNull();
  });
});

describe('topKShare', () => {
  it('matches a hand-computed case', () => {
    // [10,40,30,20] total 100; top 2 = 40+30 = 70 → 0.7
    expect(topKShare([10, 40, 30, 20], 2)).toBeCloseTo(0.7, 12);
  });
  it('returns exactly 1.0 when k >= n', () => {
    expect(topKShare([1, 2, 3], 3)).toBe(1.0);
    expect(topKShare([1, 2, 3], 9)).toBe(1.0);
  });
  it('returns null when k < 1', () => {
    expect(topKShare([1, 2, 3], 0)).toBeNull();
  });
  it('returns null when any value is negative', () => {
    expect(topKShare([1, -2, 3], 1)).toBeNull();
  });
  it('returns null when empty', () => {
    expect(topKShare([], 1)).toBeNull();
  });
  it('returns null when the total is 0', () => {
    expect(topKShare([0, 0], 1)).toBeNull();
  });
});
