/**
 * Client-side deterministic recompute cores — the browser's copy of the gate math.
 *
 * These are byte-for-byte ports of the Python source-of-truth recompute cores so an
 * in-browser "tamper studio" can recompute a badge's statistic with ZERO backend and
 * ZERO LLM cost, yet never silently diverge from what the integrity gate certifies:
 *   - `pearson`  mirrors catalog/join.py `_pearson`
 *   - `gini`     mirrors catalog/derive.py `gini_from_rows`
 *   - `topKShare` mirrors catalog/derive.py `topk_share_from_rows`
 *
 * Each returns `null` for the same degenerate inputs the Python returns None for —
 * "nothing to certify" — so the two ports stay in lockstep. Callers pass already-clean
 * numeric arrays; the Python row-level drop-missing coercion lives upstream of these.
 */

/** Sum a list in left-to-right order (matches Python `sum`'s accumulation). */
const sum = (xs: number[]): number => xs.reduce((a, b) => a + b, 0);

/**
 * Pearson correlation r of paired samples. Mirrors `_pearson`.
 *
 * Returns null when n < 3 or either side has zero variance (a constant column),
 * matching the Python guards exactly. `xs`/`ys` must be equal-length; like the Python
 * `zip`, the covariance walks only up to the shorter length.
 */
export function pearson(xs: number[], ys: number[]): number | null {
  const n = xs.length;
  if (n < 3) return null;
  const mx = sum(xs) / n;
  const my = sum(ys) / n;
  const sx = Math.sqrt(sum(xs.map((x) => (x - mx) ** 2)));
  const sy = Math.sqrt(sum(ys.map((y) => (y - my) ** 2)));
  if (sx === 0 || sy === 0) return null;
  let cov = 0;
  const m = Math.min(xs.length, ys.length);
  for (let i = 0; i < m; i++) cov += (xs[i] - mx) * (ys[i] - my);
  return cov / (sx * sy);
}

/**
 * Gini coefficient of a non-negative column. Mirrors `gini_from_rows`.
 *
 * Sort ascending as x_(1..n) and apply the exact sorted-rank formula:
 *   G = (2 · Σ i·x_(i)) / (n · Σx) − (n+1)/n      (i is the 1-based rank)
 * G lies in [0, 1): 0 = perfectly even, higher = more concentrated.
 *
 * Returns null when any value is negative (Gini undefined), n < 2, or Σx <= 0.
 */
export function gini(values: number[]): number | null {
  if (values.some((v) => v < 0)) return null; // a negative value — Gini undefined
  const n = values.length;
  if (n < 2) return null;
  const total = sum(values);
  if (total <= 0) return null;
  const sorted = [...values].sort((a, b) => a - b); // ascending: x_(1) .. x_(n)
  const weighted = sorted.reduce((acc, x, i) => acc + (i + 1) * x, 0); // Σ i·x_(i), 1-based
  return (2.0 * weighted) / (n * total) - (n + 1.0) / n;
}

/**
 * Share of a non-negative column's total held by its top `k` values.
 * Mirrors `topk_share_from_rows`: sort descending, return sum(top k) / Σ.
 *
 * Returns null when k < 1, any value is negative, n < 1, or Σ <= 0; exactly 1.0 when k >= n.
 */
export function topKShare(values: number[], k: number): number | null {
  if (k < 1) return null;
  if (values.some((v) => v < 0)) return null; // a negative value — share undefined
  const n = values.length;
  if (n < 1) return null;
  const total = sum(values);
  if (total <= 0) return null;
  if (k >= n) return 1.0;
  const sorted = [...values].sort((a, b) => b - a); // descending: top first
  return sum(sorted.slice(0, k)) / total;
}
