/**
 * Pure helpers for the landing-page VerificationHero — kept out of the component so
 * the load-bearing arithmetic (the verdict predicate + the r→x mapping of the verdict
 * number line) is unit-testable in isolation. No React, no DOM.
 *
 * The hero's verdict logic reuses the gate's real `PEARSON_TOLERANCE`; nothing here
 * redefines a tolerance or recomputes a statistic — the actual r is recomputed by the
 * shared `pearson` core in the component and passed in.
 */

import { PEARSON_TOLERANCE } from './verification';

/** The verdict number line spans r ∈ [-1, 0] — both the claim and actual are negative here. */
export const LINE_MIN = -1;
export const LINE_MAX = 0;

/**
 * True iff the AI's claimed r reproduces the value recomputed from the data within the
 * gate's tolerance. Byte-identical to the gate predicate: |claimed − actual| ≤ tolerance.
 */
export function claimReproduces(claimed: number, actual: number): boolean {
  return Math.abs(claimed - actual) <= PEARSON_TOLERANCE;
}

/**
 * True iff the claim sits close enough to the recomputed value that their two number-line
 * pins would collide — i.e. the REPRODUCED "win" state. Reuses the verdict band exactly
 * (`claimReproduces`), so the two markers collapse to one precisely when the claim is
 * certified: the matched state reads as a single, intentional pin, never two stacked ones.
 */
export function markersCollide(claimed: number, actual: number): boolean {
  return claimReproduces(claimed, actual);
}

/**
 * Map a correlation value on [LINE_MIN, LINE_MAX] to a 0–1 fractional position on the
 * verdict number line (0 = left edge = −1, 1 = right edge = 0). Values outside the range
 * clamp to the edges so an off-scale claim still renders a marker at the boundary.
 */
export function rToFraction(r: number): number {
  const f = (r - LINE_MIN) / (LINE_MAX - LINE_MIN);
  return Math.max(0, Math.min(1, f));
}

/** The tolerance-band edges (in r units) around the recomputed actual, clamped to the line. */
export function toleranceBand(actual: number): { lo: number; hi: number } {
  return {
    lo: Math.max(LINE_MIN, actual - PEARSON_TOLERANCE),
    hi: Math.min(LINE_MAX, actual + PEARSON_TOLERANCE),
  };
}
