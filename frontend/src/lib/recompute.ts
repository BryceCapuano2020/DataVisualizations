/**
 * Client-side deterministic recompute cores — the browser's copy of the gate math.
 *
 * These are byte-for-byte ports of the Python source-of-truth recompute cores so an
 * in-browser "tamper studio" can recompute a badge's statistic with ZERO backend and
 * ZERO LLM cost, yet never silently diverge from what the integrity gate certifies:
 *   - `pearson`             mirrors catalog/join.py `_pearson`
 *   - `gini`                mirrors catalog/derive.py `gini_from_rows`
 *   - `topKShare`           mirrors catalog/derive.py `topk_share_from_rows`
 *   - `historicalPercentile` mirrors catalog/derive.py `historical_percentile_from_rows`
 *   - `periodReturn`        mirrors catalog/derive.py `period_return_from_rows`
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

/** A single shipped row: a column→value map (values may be non-numeric / missing). */
export type Row = Record<string, unknown>;

/**
 * Coerce `v` to a finite number iff it is cleanly numeric (number or numeric string),
 * else null. Byte-identical to `catalog.derive._coerce_number` (and the gate's): rejects
 * booleans and blank strings, accepts a numeric string after a strip. The drop-missing row
 * set the row-based cores below fit on is EXACTLY the set the gate recomputes on.
 */
function coerceNumber(v: unknown): number | null {
  if (typeof v === 'boolean') return null;
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v === 'string') {
    const s = v.trim();
    if (!s) return null;
    const f = Number(s);
    // Number('') is 0 and Number('  ') is 0 — already excluded by the blank guard above.
    // Number() of a non-numeric string is NaN; reject it. Mirrors Python float() raising.
    return Number.isFinite(f) ? f : null;
  }
  return null;
}

/** The historical-percentile result shape, mirroring `historical_percentile_from_rows`. */
export interface HistoricalPercentileResult {
  move_field: string;
  observed: number;
  n: number;
  percentile_rank: number;
  min: number;
  max: number;
}

/**
 * Where a single observed value sits within the historical distribution of one numeric
 * column `moveField` across `rows`. Mirrors `historical_percentile_from_rows`.
 *
 * The distribution is the clean (drop-missing) numeric column. `observed` defaults to the
 * LAST row carrying a numeric `moveField` (most-recent-last input order — "today's reading")
 * when null/undefined; an explicit value is ranked as-is. Midrank (Hazen) rank, splitting ties:
 *   percentile_rank = (#{v < observed} + 0.5·#{v == observed}) / N   ∈ [0, 1]
 *
 * Returns null when N < 2 (a percentile needs a distribution), or when no observed is given
 * and no row carries a numeric move_field (nothing to rank).
 */
export function historicalPercentile(
  rows: Row[],
  moveField: string,
  observed?: number | null,
): HistoricalPercentileResult | null {
  const vals: number[] = [];
  let lastNumeric: number | null = null;
  for (const r of rows) {
    const c = coerceNumber(r[moveField]);
    if (c === null) continue; // missing / non-numeric -> drop
    vals.push(c);
    lastNumeric = c; // track the last clean value for the observed default
  }

  const n = vals.length;
  if (n < 2) return null; // a percentile needs a distribution

  let obs: number;
  if (observed === undefined || observed === null) {
    if (lastNumeric === null) return null; // nothing to rank
    obs = lastNumeric;
  } else {
    obs = observed;
  }

  let below = 0;
  let equal = 0;
  for (const v of vals) {
    if (v < obs) below += 1;
    else if (v === obs) equal += 1;
  }
  const percentileRank = (below + 0.5 * equal) / n;

  return {
    move_field: moveField,
    observed: obs,
    n,
    percentile_rank: percentileRank,
    min: Math.min(...vals),
    max: Math.max(...vals),
  };
}

/** One per-step entry: the period key plus its fractional change. */
export interface PeriodReturnStep {
  period: string | number;
  pct_change: number;
}

/** The period-return result shape, mirroring `period_return_from_rows`. */
export interface PeriodReturnResult {
  price_field: string;
  period_field: string;
  n: number;
  first_period: string | number;
  last_period: string | number;
  first_price: number;
  last_price: number;
  total_return: number;
  returns: PeriodReturnStep[];
}

/**
 * The ordered %-change series of a price/level column `priceField` over the ordering column
 * `periodField`, plus the total period return. Mirrors `period_return_from_rows`.
 *
 * Keep rows with a numeric price AND a non-empty period; collapse duplicate periods keeping
 * the LAST occurrence (last-wins); sort surviving (period, price) pairs ascending by period.
 * Each step is p_t / p_{t-1} − 1; total return is p_last / p_first − 1.
 *
 * Returns null when fewer than 2 distinct periods survive, or on a zero prior price (the
 * %-change is undefined). The ascending sort mirrors Python's `sorted` on heterogeneous keys
 * by routing all-numeric keys through a numeric comparison and otherwise a string compare —
 * matching Python's chronological string-date / natural-numeric ordering.
 */
export function periodReturn(
  rows: Row[],
  priceField: string,
  periodField: string,
): PeriodReturnResult | null {
  // Collapse duplicate periods keeping the LAST price; a Map preserves first-seen order and
  // reassigning a key keeps its slot — but we sort by period below, so order here is moot.
  const byPeriod = new Map<string | number, number>();
  for (const r of rows) {
    const period = r[periodField] as unknown;
    if (period === null || period === undefined) continue;
    if (typeof period === 'string' && !period.trim()) continue;
    if (typeof period !== 'string' && typeof period !== 'number') continue;
    const price = coerceNumber(r[priceField]);
    if (price === null) continue;
    byPeriod.set(period, price); // last occurrence wins
  }

  if (byPeriod.size < 2) return null;

  const entries = [...byPeriod.entries()];
  // Ascending by period, matching Python's `sorted(key=period)`: all-numeric keys compare
  // numerically; otherwise compare as strings (ISO dates sort chronologically).
  const allNumeric = entries.every(([p]) => typeof p === 'number');
  entries.sort((a, b) => {
    if (allNumeric) return (a[0] as number) - (b[0] as number);
    const sa = String(a[0]);
    const sb = String(b[0]);
    return sa < sb ? -1 : sa > sb ? 1 : 0;
  });

  const periods = entries.map(([p]) => p);
  const prices = entries.map(([, v]) => v);

  const returns: PeriodReturnStep[] = [];
  for (let i = 1; i < prices.length; i++) {
    const prev = prices[i - 1];
    if (prev === 0) return null; // zero prior price -> %-change undefined
    returns.push({ period: periods[i], pct_change: prices[i] / prev - 1.0 });
  }

  if (prices[0] === 0) return null; // total return undefined against a zero first price
  const totalReturn = prices[prices.length - 1] / prices[0] - 1.0;

  return {
    price_field: priceField,
    period_field: periodField,
    n: prices.length,
    first_period: periods[0],
    last_period: periods[periods.length - 1],
    first_price: prices[0],
    last_price: prices[prices.length - 1],
    total_return: totalReturn,
    returns,
  };
}
