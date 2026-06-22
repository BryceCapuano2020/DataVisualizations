/**
 * Tamper-studio verdict logic — the deterministic gate, in the browser.
 *
 * LOAD-BEARING CORRECTNESS PROPERTY: the verdict is derived by recomputing the
 * statistic from the UNCHANGED shipped rows (`pearson(xs, ys)`), never from any
 * value the visitor moved. The visitor tampers ONLY the *claimed* number; the
 * recompute always re-reads the fixed ground-truth columns. If we ever recomputed
 * from moved data, recompute would *confirm* the lie — the whole demo collapses.
 *
 * Kept pure and dependency-free so it is unit-testable in isolation and shared by
 * the component and its tests with no React in the way.
 */
import { pearson } from './recompute';

/** Tolerance (matches the gate's recompute tolerance for a claimed correlation). */
export const TAMPER_TOLERANCE = 0.02;

export interface TamperVerdict {
  /** r recomputed from the FIXED rows (null if degenerate — n<3 / constant column). */
  recomputed: number | null;
  /** The visitor's claimed r. */
  claimed: number;
  /** |claimed − recomputed| (null when recompute is degenerate). */
  delta: number | null;
  /** True iff the claim reproduces within tolerance. Degenerate recompute → false. */
  certified: boolean;
}

/**
 * Recompute r from the fixed (xs, ys) and judge the visitor's `claimed` value.
 * `xs`/`ys` are the shipped, immutable column values — passed unchanged every call.
 */
export function judgeClaim(xs: number[], ys: number[], claimed: number): TamperVerdict {
  const recomputed = pearson(xs, ys);
  if (recomputed === null) {
    return { recomputed: null, claimed, delta: null, certified: false };
  }
  const delta = Math.abs(claimed - recomputed);
  return { recomputed, claimed, delta, certified: delta <= TAMPER_TOLERANCE };
}
