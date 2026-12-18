/**
 * Tests for the `dataviz` Vega custom format type — proves Vega will call
 * `formatValue` for value readouts, killing d3 `s`'s 6-sig-fig noise (127601 →
 * "127,601", not "127.601k") and keeping tooltips/labels on the badge engine.
 */

import { describe, it, expect } from 'vitest';
import { expressionFunction } from 'vega';
// Importing the module registers the format type as a side effect.
import { datavizFormat, DATAVIZ_FORMAT_TYPE } from '../lib/vegaFormat';

describe('vegaFormat — registered `dataviz` format function', () => {
  // The one-arg form of expressionFunction is the GETTER for a registered fn.
  const fn = expressionFunction(DATAVIZ_FORMAT_TYPE) as (
    datum: unknown,
    params?: unknown,
  ) => string;

  it('is registered', () => {
    expect(typeof fn).toBe('function');
  });

  it('plain magnitude reads honestly, with no false precision', () => {
    expect(fn(127601, { unitSpec: { kind: 'plain' } })).toBe('127,601');
  });

  it('currency gets a "$" prefix', () => {
    expect(fn(127601, { unitSpec: { kind: 'currency' } })).toBe('$127,601');
  });

  it('a fraction renders as a percent', () => {
    expect(fn(0.452, { unitSpec: { kind: 'fraction' } })).toBe('45.2%');
  });

  it('a non-finite input renders the em-dash placeholder', () => {
    expect(fn(NaN, { unitSpec: { kind: 'plain' } })).toBe('-');
    expect(fn(undefined)).toBe('-');
  });
});

describe('vegaFormat — datavizFormat spec fragment', () => {
  it('returns the format + formatType pair keeping the magic string in one place', () => {
    expect(datavizFormat({ kind: 'plain' })).toEqual({
      format: { unitSpec: { kind: 'plain' } },
      formatType: 'dataviz',
    });
  });

  it('threads through signed', () => {
    expect(datavizFormat({ kind: 'plain' }, { signed: true })).toEqual({
      format: { unitSpec: { kind: 'plain' }, signed: true },
      formatType: 'dataviz',
    });
  });
});
