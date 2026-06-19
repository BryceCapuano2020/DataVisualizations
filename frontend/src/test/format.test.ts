/**
 * Tests for the central formatter — the "intelligent rounding system". Covers:
 *  1. Magnitude-aware precision (sig-figs, thousands separators, sub-1 retention).
 *  2. Unit resolution: explicit backend label wins; inference degrades gracefully.
 *  3. Unit-aware affixes (%, $, ×, °C) and the fraction-vs-percent disambiguation.
 *  4. The d3 axis-format string derived from the same unit spec.
 */

import { describe, it, expect } from 'vitest';
import {
  formatValue,
  formatFixed,
  parseUnit,
  inferUnit,
  resolveUnit,
  axisFormatString,
  unitTitleSuffix,
} from '../lib/format';

describe('formatValue — magnitude-aware precision (plain)', () => {
  it('rounds a mid-magnitude float to ~3 sig figs', () => {
    expect(formatValue(45.2384)).toBe('45.2');
  });
  it('keeps two decimals for a sub-1 magnitude', () => {
    expect(formatValue(0.419)).toBe('0.42');
  });
  it('does not collapse a small fraction to zero', () => {
    expect(formatValue(0.00342)).toBe('0.0034');
  });
  it('adds thousands separators to large magnitudes and drops noise decimals', () => {
    expect(formatValue(21000.4)).toBe('21,000');
    expect(formatValue(7311)).toBe('7,311');
  });
  it('renders a unicode minus for negatives', () => {
    expect(formatValue(-12.7)).toBe('−12.7');
  });
  it('prefixes a + when signed', () => {
    expect(formatValue(3.2, { signed: true })).toBe('+3.2');
    expect(formatValue(-3.2, { signed: true })).toBe('−3.2');
  });
  it('appends an unknown explicit unit label verbatim', () => {
    expect(formatValue(12.5, { unit: 'M units' })).toBe('12.5 M units');
  });
});

describe('formatValue — percent vs fraction disambiguation', () => {
  it('treats an explicit "%" unit as already-percent (one decimal)', () => {
    expect(formatValue(45.2384, { unit: '%' })).toBe('45.2%');
  });
  it('treats an explicit fraction unit as ×100', () => {
    expect(formatValue(0.452, { unit: 'fraction' })).toBe('45.2%');
  });
  it('infers fraction for a *_pct field whose values are all in [-1,1]', () => {
    const rows = [{ daily_pct: -0.0264 }, { daily_pct: 0.1 }, { daily_pct: -0.12 }];
    expect(formatValue(-0.0264, { field: 'daily_pct', values: rows })).toBe('−2.6%');
  });
  it('infers already-percent for a *_pct field whose values exceed 1', () => {
    const rows = [{ yoy_pct: -19.08 }, { yoy_pct: 45.24 }, { yoy_pct: 2 }];
    expect(formatValue(45.2384, { field: 'yoy_pct', values: rows })).toBe('45.2%');
  });
  it('does not coerce a non-ratio field to percent (degrades to plain)', () => {
    // fed_funds is really a rate, but the name carries no ratio token — degrade
    // honestly to a plain number rather than guess a "%".
    expect(formatValue(5.33, { field: 'fed_funds' })).toBe('5.33');
  });
});

describe('formatValue — currency / multiple / temperature', () => {
  it('formats currency with a $ prefix, separators and no cents over 100', () => {
    expect(formatValue(21000, { unit: '$' })).toBe('$21,000');
    expect(formatValue(3.4, { unit: '$' })).toBe('$3.4');
  });
  it('keeps a currency qualifier label as a suffix', () => {
    expect(formatValue(3.4, { unit: '$/gal' })).toBe('$3.4/gal');
  });
  it('infers currency from a price-like field name', () => {
    expect(formatValue(18500, { field: 'median_price' })).toBe('$18,500');
  });
  it('does NOT treat a relative-price index as currency', () => {
    // rel_price / price_index are unitless indices, not dollars — no "$".
    expect(formatValue(100, { field: 'rel_price' })).toBe('100');
    expect(formatValue(112.4, { field: 'price_index' })).toBe('112');
  });
  it('formats a multiple with a × suffix', () => {
    expect(formatValue(3.21, { unit: '×' })).toBe('3.2×');
  });
  it('formats a temperature with a degree suffix', () => {
    expect(formatValue(1.42, { unit: '°C' })).toBe('1.42°C');
  });
});

describe('formatFixed — statistical conventions', () => {
  it('renders a correlation at two decimals', () => {
    expect(formatFixed(0.44, 2)).toBe('0.44');
    expect(formatFixed(-0.225, 2)).toBe('−0.23');
  });
  it('renders a signed standardized beta', () => {
    expect(formatFixed(0.42, 2, true)).toBe('+0.42');
    expect(formatFixed(-0.18, 2, true)).toBe('−0.18');
  });
});

describe('parse / infer / resolve unit', () => {
  it('parses canonical unit tokens', () => {
    expect(parseUnit('%')?.kind).toBe('percent');
    expect(parseUnit('fraction')?.kind).toBe('fraction');
    expect(parseUnit('$/gal')).toEqual({ kind: 'currency', label: '/gal' });
    expect(parseUnit('×')?.kind).toBe('multiple');
    expect(parseUnit('  ')).toBeUndefined();
    expect(parseUnit(undefined)).toBeUndefined();
  });
  it('infers plain when nothing matches', () => {
    expect(inferUnit('some_index')).toEqual({ kind: 'plain' });
  });
  it('lets an explicit unit win over inference', () => {
    // field would infer fraction, but the backend said it is already percent.
    const rows = [{ share: 0.4 }, { share: 0.2 }];
    expect(resolveUnit('%', 'share', rows).kind).toBe('percent');
  });
});

describe('axisFormatString — derived from the same unit spec', () => {
  it('uses d3 percent format for a fraction axis', () => {
    expect(axisFormatString({ kind: 'fraction' })).toBe('.1%');
  });
  it('leaves a percent-unit axis to its title (no format coercion)', () => {
    expect(axisFormatString({ kind: 'percent' })).toBeUndefined();
  });
  it('uses currency formats sensitive to magnitude', () => {
    expect(axisFormatString({ kind: 'currency' }, 21000)).toBe('$,.0f');
    expect(axisFormatString({ kind: 'currency' }, 5)).toBe('$,.2f');
  });
  it('compacts very large plain axes and separates thousands', () => {
    expect(axisFormatString({ kind: 'plain' }, 21000)).toBe('~s');
    expect(axisFormatString({ kind: 'plain' }, 5000)).toBe(',.0f');
    expect(axisFormatString({ kind: 'plain' }, 50)).toBeUndefined();
  });
});

describe('unitTitleSuffix', () => {
  it('produces compact axis-title suffixes', () => {
    expect(unitTitleSuffix({ kind: 'percent' })).toBe('(%)');
    expect(unitTitleSuffix({ kind: 'currency', label: '/gal' })).toBe('($/gal)');
    expect(unitTitleSuffix({ kind: 'multiple' })).toBe('(×)');
    expect(unitTitleSuffix({ kind: 'plain', label: 'M units' })).toBe('(M units)');
    expect(unitTitleSuffix({ kind: 'plain' })).toBeUndefined();
  });
});
