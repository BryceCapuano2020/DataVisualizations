// vegaFormat — route Vega's own value readouts through the central formatter.
//
// Axes use d3-format STRINGS, and so did everything Vega renders itself (tooltip
// field values, in-chart data labels). d3's `s` type defaults to 6 significant
// figures, so a median income of 127601 printed as the false-precision
// "127.601k" — while the React badge for the same number, via `formatValue`,
// honestly read "127,601". Two engines, two answers for one value.
//
// Registering a Vega CUSTOM FORMAT TYPE named `dataviz` makes Vega call
// `formatValue` for value readouts, collapsing tooltips + data labels onto the
// SAME magnitude/unit-aware engine as the badges. They can no longer diverge.
// (Axis ticks and year integers keep their d3 strings — they land on round
// values and want compaction / "2026", respectively.)

import { expressionFunction } from 'vega';
import { formatValue, type FormatOptions, type UnitSpec } from './format';

export const DATAVIZ_FORMAT_TYPE = 'dataviz';

let registered = false;

/**
 * Register the `dataviz` custom format type with Vega (idempotent). Vega invokes
 * it as `(datum, params) => string`, where `params` is the spec's `format`
 * property — here a `FormatOptions` (typically `{ unitSpec }`).
 */
export function registerVegaFormat(): void {
  if (registered) return;
  registered = true;
  expressionFunction(DATAVIZ_FORMAT_TYPE, (datum: unknown, params?: FormatOptions) => {
    const n = Number(datum);
    if (!Number.isFinite(n)) return '-';
    return formatValue(n, params ?? {});
  });
}

/**
 * The Vega-Lite spec fragment that routes a value channel through `dataviz`.
 * Keeps the magic string in ONE place — call sites use this, never a literal.
 */
export function datavizFormat(unitSpec: UnitSpec, opts: { signed?: boolean } = {}) {
  return { format: { unitSpec, ...opts }, formatType: DATAVIZ_FORMAT_TYPE };
}

// Importing this module registers the format type — Chart + enhanceSpec rely on
// the side effect so it's live before any embed compiles.
registerVegaFormat();
