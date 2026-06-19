/**
 * Central numeric formatting — the single place that decides how a number reads.
 *
 * Before this module, precision was hardcoded per call site (a scatter of
 * `toFixed(2)` in StatsBadge, `roundedLabel`/`signedPctLabel` in enhanceSpec) and
 * split across the Vega/React boundary (d3-format strings for axes vs JS for
 * badges), so the same value could print two different ways (the "45.2384" rule
 * label next to a "45.24" badge). Everything that shows a DATA value to the reader
 * routes through here so precision and units are decided once and stay consistent.
 *
 * Two design rules:
 *  1. Precision is MAGNITUDE-AWARE (significant figures), not a fixed decimal count,
 *     so 45.2384 → "45.2", 0.419 → "0.42", 21000 → "21,000", 0.0034 keeps its
 *     digits instead of collapsing to "0.00".
 *  2. Units are first-class: a parsed/inferred {kind,label} drives the affix ("%",
 *     "$", "×", "°C", a trailing label) AND the matching d3 axis-format string, so
 *     the React side and the Vega side render the same number identically.
 */

export type UnitKind =
  | 'percent' // value already in percent units (45.2 → "45.2%")
  | 'fraction' // 0–1 ratio shown as percent (0.452 → "45.2%")
  | 'currency' // "$1,234" (+ optional label suffix like "/gal")
  | 'multiple' // "3.2×"
  | 'temperature' // "1.4°C"
  | 'plain'; // adaptive number; append the raw unit label if any

export interface UnitSpec {
  kind: UnitKind;
  /** The unit label to show for a `plain`/`currency` kind, e.g. "$/gal" → "/gal", "M units". */
  label?: string;
}

const PLAIN: UnitSpec = { kind: 'plain' };

// ---------------------------------------------------------------------------
// Unit resolution: an explicit backend label wins; otherwise infer from the
// field name + the actual values (the same fraction-vs-percent guard the old
// isFractionalRatioField used: a "*_pct" field is a fraction only if its values
// really are in [-1, 1]).
// ---------------------------------------------------------------------------

const RATIO_NAME_RE = /(^|[_\s])(return|returns|pct|percent|share|rate|ratio|growth|change|chg)([_\s]|$)/i;
// Deliberately narrow: only names that are reliably a per-unit dollar amount.
// Aggregate-money fields (income, revenue, gdp) are usually in billions/millions,
// where a bare "$" prefix misleads — those need an explicit backend unit.
const CURRENCY_NAME_RE = /(price|cost|\busd\b|dollars?)/i;
// ...but a "price" that is really a relative/index/ratio measure (rel_price,
// price_index, price_level) is unitless, not dollars — never prefix "$".
const NON_CURRENCY_RE = /(rel|relative|index|ratio|level)/i;

/** Map a backend free-text unit string to a structured spec. */
export function parseUnit(raw: string | undefined): UnitSpec | undefined {
  if (raw === undefined || raw === null) return undefined;
  const u = String(raw).trim();
  if (!u) return undefined;
  const lower = u.toLowerCase();

  if (u === '%' || lower === 'percent' || lower === 'pct' || lower === 'percentage') {
    return { kind: 'percent' };
  }
  if (lower === 'fraction' || lower === 'ratio (0-1)' || lower === 'proportion') {
    return { kind: 'fraction' };
  }
  if (u.startsWith('$') || lower.startsWith('usd') || lower.includes('dollar')) {
    // Keep any qualifier after the currency token as a suffix label ("$/gal" → "/gal").
    const suffix = u.startsWith('$') ? u.slice(1).trim() : '';
    return { kind: 'currency', label: suffix || undefined };
  }
  if (u === '×' || u === 'x' || lower === 'multiple' || lower === 'times') {
    return { kind: 'multiple' };
  }
  if (/^°?[cf]\b/i.test(u) || lower.includes('celsius') || lower.includes('fahrenheit') || u.startsWith('°')) {
    return { kind: 'temperature', label: u.replace(/^°/, '') || 'C' };
  }
  // Unknown but explicit: a plain adaptive number with the label appended verbatim.
  return { kind: 'plain', label: u };
}

/** Heuristic unit when the backend stamped none — degrade gracefully, never lie. */
export function inferUnit(field: string | undefined, values?: ReadonlyArray<unknown>): UnitSpec {
  if (typeof field !== 'string') return PLAIN;
  const nums = collectNumbers(values, field);
  if (RATIO_NAME_RE.test(field)) {
    // A ratio-named field is a fraction only if EVERY value is within [-1, 1]
    // and at least one is a true fraction; otherwise it is already in percent
    // units (e.g. yoy_pct in -19..45) or real units (keep plain).
    if (nums.length) {
      const allUnit = nums.every(v => Math.abs(v) <= 1);
      const someSub = nums.some(v => Math.abs(v) < 1);
      if (allUnit && someSub) return { kind: 'fraction' };
      // "rate"/"pct"-named but > 1 → treat as already-percent only for the
      // clearly percent-ish names, not generic "rate" (could be $/unit).
      if (/(pct|percent|share|growth|change|chg|return)/i.test(field)) return { kind: 'percent' };
    }
    return PLAIN;
  }
  if (CURRENCY_NAME_RE.test(field) && !NON_CURRENCY_RE.test(field)) return { kind: 'currency' };
  return PLAIN;
}

/** Resolve a unit: explicit backend label wins, else infer from field + values. */
export function resolveUnit(
  rawUnit: string | undefined,
  field?: string,
  values?: ReadonlyArray<unknown>,
): UnitSpec {
  return parseUnit(rawUnit) ?? inferUnit(field, values);
}

// ---------------------------------------------------------------------------
// Magnitude-aware precision
// ---------------------------------------------------------------------------

/** Decimal places to render `abs` at ~`sig` significant figures, clamped. */
function decimalsFor(abs: number, sig = 3, maxDecimals = 6): number {
  if (!Number.isFinite(abs) || abs === 0) return 0;
  if (abs >= 1) {
    const intDigits = Math.floor(Math.log10(abs)) + 1;
    return Math.max(0, Math.min(maxDecimals, sig - intDigits));
  }
  // Sub-1: two decimals into the leading-significant region (0.419 → "0.42",
  // 0.00342 → "0.0034"), so small fractions keep meaningful digits without noise.
  const leadingZeros = -Math.floor(Math.log10(abs)) - 1;
  return Math.min(maxDecimals, leadingZeros + 2);
}

function withThousands(s: string): string {
  // Insert separators into the integer part only.
  const neg = s.startsWith('-') || s.startsWith('−');
  const body = neg ? s.slice(1) : s;
  const [intPart, frac] = body.split('.');
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return (neg ? '−' : '') + grouped + (frac ? '.' + frac : '');
}

function sign(v: number, signed: boolean): string {
  if (v < 0) return '−'; // U+2212 minus, matches the rest of the UI
  return signed ? '+' : '';
}

/** Adaptive magnitude string for a unit-less number (no separators decision yet). */
function magnitude(v: number, sig = 3): string {
  const abs = Math.abs(v);
  const d = decimalsFor(abs, sig);
  return abs.toFixed(d).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
}

export interface FormatOptions {
  /** Explicit backend unit label. */
  unit?: string;
  /** Field name (used for unit inference + as a tie-breaker). */
  field?: string;
  /** Sample values (used for fraction-vs-percent inference). */
  values?: ReadonlyArray<unknown>;
  /** A pre-resolved unit spec (skips parse/infer). */
  unitSpec?: UnitSpec;
  /** Prefix non-negative numbers with "+" (deltas/changes). */
  signed?: boolean;
  /** Significant figures for plain magnitudes (default 3). */
  sig?: number;
}

/**
 * Format a DATA value for display (badge, tooltip text, rule label). Magnitude-
 * aware precision + unit-aware affixes. NOT for statistical coefficients with a
 * fixed convention (use `formatFixed`).
 */
export function formatValue(value: number, opts: FormatOptions = {}): string {
  if (!Number.isFinite(value)) return '—';
  const spec = opts.unitSpec ?? resolveUnit(opts.unit, opts.field, opts.values);
  const signed = opts.signed ?? false;

  switch (spec.kind) {
    case 'fraction':
    case 'percent': {
      // Percent reads at the conventional one decimal (45.2%, −2.6%), not sig-figs.
      const pct = spec.kind === 'fraction' ? value * 100 : value;
      return `${sign(pct, signed)}${Math.abs(pct).toFixed(1)}%`;
    }
    case 'currency': {
      const abs = Math.abs(value);
      const d = abs >= 100 ? 0 : 2;
      const body = withThousands(abs.toFixed(d).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, ''));
      return `${sign(value, signed)}$${body}${spec.label ? spec.label : ''}`;
    }
    case 'multiple':
      return `${sign(value, signed)}${magnitude(Math.abs(value), 2)}×`;
    case 'temperature':
      return `${sign(value, signed)}${magnitude(Math.abs(value), 3)}°${spec.label ?? 'C'}`;
    case 'plain':
    default: {
      const abs = Math.abs(value);
      const d = decimalsFor(abs, opts.sig ?? 3);
      const body = withThousands(abs.toFixed(d).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, ''));
      const label = spec.label ? ` ${spec.label}` : '';
      return `${sign(value, signed)}${body}${label}`;
    }
  }
}

/** A statistical coefficient at a FIXED convention precision (r, β, R², gini, η²). */
export function formatFixed(value: number, decimals: number, signed = false): string {
  if (!Number.isFinite(value)) return '—';
  const body = Math.abs(value).toFixed(decimals);
  return `${sign(value, signed)}${body}`;
}

/**
 * A confidence-level fraction (e.g. 0.95) as a clean percent label ("95%"), so a
 * badge can say "95% CI" without hardcoding the level. Drops trailing zeros
 * (0.9 → "90%", 0.975 → "97.5%").
 */
export function formatConfidenceLevel(level: number): string {
  if (!Number.isFinite(level)) return '';
  const pct = level * 100;
  return `${magnitude(pct, 6)}%`;
}

/**
 * A compact "[low–high]" interval, formatting each bound with the caller's own
 * value formatter (so a correlation CI reads like a correlation, a percent CI
 * like a percent). An en dash separates the bounds; the dash is spaced when a
 * bound carries a sign char ("−0.31 – 0.49") so a "−"/"-" never reads as part of
 * the separator.
 */
export function formatRange(low: number, high: number, fmt: (n: number) => string): string {
  const lo = fmt(low);
  const hi = fmt(high);
  // Space the dash when either bound shows a sign char, so a "−"/"-" never reads
  // as part of the separator ("−0.31 – 0.49", not "−0.31–0.49").
  const signy = /^[-−+]/;
  const sep = signy.test(lo) || signy.test(hi) ? ' – ' : '–';
  return `[${lo}${sep}${hi}]`;
}

// ---------------------------------------------------------------------------
// Vega axis d3-format string derived from the SAME unit spec, so an axis and a
// badge of the same quantity never disagree.
// ---------------------------------------------------------------------------

/**
 * A d3-format string for a Vega axis/tooltip on a quantitative channel of this
 * unit. `extent` (the data max magnitude) tunes the plain-number decimals.
 * Returns undefined to leave Vega's default in place (callers must not clobber an
 * author-set format).
 */
export function axisFormatString(spec: UnitSpec, extent?: number): string | undefined {
  switch (spec.kind) {
    case 'fraction':
      return '.1%'; // d3 "%" multiplies by 100: 0.452 → "45.2%"
    case 'percent':
      return undefined; // already percent units; the axis TITLE carries "(%)"
    case 'currency':
      return extent !== undefined && extent < 100 ? '$,.2f' : '$,.0f';
    case 'multiple':
      return undefined;
    case 'temperature':
      return undefined;
    case 'plain':
    default: {
      if (extent === undefined) return undefined;
      const abs = Math.abs(extent);
      if (abs >= 10000) return '~s'; // 21000 → "21k"
      if (abs >= 1000) return ',.0f'; // thousands separators
      if (abs >= 1) return undefined; // Vega's default is fine
      return undefined;
    }
  }
}

/** A short, human axis-title suffix for a unit, e.g. "(%)", "($/gal)", "(×)". */
export function unitTitleSuffix(spec: UnitSpec): string | undefined {
  switch (spec.kind) {
    case 'fraction':
    case 'percent':
      return '(%)';
    case 'currency':
      return spec.label ? `($${spec.label})` : '($)';
    case 'multiple':
      return '(×)';
    case 'temperature':
      return `(°${spec.label ?? 'C'})`;
    case 'plain':
      return spec.label ? `(${spec.label})` : undefined;
    default:
      return undefined;
  }
}

function collectNumbers(values: ReadonlyArray<unknown> | undefined, field: string): number[] {
  if (!values || !values.length) return [];
  const out: number[] = [];
  for (const row of values) {
    const v = row && typeof row === 'object' ? (row as Record<string, unknown>)[field] : row;
    if (typeof v === 'number' && Number.isFinite(v)) out.push(v);
  }
  return out;
}
