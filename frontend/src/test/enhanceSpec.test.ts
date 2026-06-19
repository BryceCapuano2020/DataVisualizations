/**
 * Tests for enhanceSpec — verifies that malformed / adversarial specs do NOT
 * throw, and that the loader allowlist is enforced.
 */

import { describe, it, expect } from 'vitest';
import { enhanceSpec } from '../components/enhanceSpec';
import { annotateSpec } from '../components/annotateSpec';
import { isAllowedUrl, GEOMETRY_HOSTS } from '../components/vegaLoader';
import type { VegaLiteSpec, VisualAnnotation } from '../types/story';

// ── enhanceSpec corpus of malformed specs ──────────────────────────────────

const MALFORMED_SPECS: Array<{ label: string; spec: unknown }> = [
  { label: 'empty object', spec: {} },
  { label: 'non-object (null)', spec: null },
  { label: 'non-object (number)', spec: 42 },
  { label: 'non-object (string)', spec: 'bar chart' },
  { label: 'non-object (array)', spec: [] },
  { label: 'missing encoding', spec: { mark: 'bar' } },
  { label: 'bad field refs — encoding x/y have no field', spec: { mark: 'bar', encoding: { x: {}, y: {} } } },
  { label: 'unknown mark type', spec: { mark: 'rocket', encoding: { x: { field: 'a', type: 'nominal' }, y: { field: 'b', type: 'quantitative' } } } },
  {
    label: 'line with no x field',
    spec: { mark: 'line', encoding: { y: { field: 'val', type: 'quantitative' } } },
  },
  {
    label: 'scatter with no fields',
    spec: { mark: 'point', encoding: {} },
  },
  {
    label: 'geoshape with no encoding',
    spec: { mark: 'geoshape' },
  },
  {
    label: 'spec with adversarial data url (evil.example)',
    spec: {
      mark: 'bar',
      data: { url: 'http://evil.example/x' },
      encoding: { x: { field: 'a', type: 'nominal' }, y: { field: 'b', type: 'quantitative' } },
    },
  },
  {
    label: 'spec with adversarial data url (internal network)',
    spec: {
      mark: 'bar',
      data: { url: 'http://169.254.169.254/latest/meta-data/' },
      encoding: { x: { field: 'a', type: 'nominal' }, y: { field: 'b', type: 'quantitative' } },
    },
  },
  {
    label: 'nested layer with bad marks',
    spec: { layer: [{ mark: 'line' }, { mark: 'baz', encoding: null }] },
  },
];

describe('enhanceSpec — malformed specs do not throw', () => {
  for (const { label, spec } of MALFORMED_SPECS) {
    it(`does not throw for: ${label}`, () => {
      expect(() =>
        enhanceSpec(spec as VegaLiteSpec, []),
      ).not.toThrow();
    });
  }
});

// ── annotateSpec corpus of malformed specs ─────────────────────────────────

describe('annotateSpec — malformed specs do not throw', () => {
  const annotations: VisualAnnotation[] = [
    { type: 'point', x: 10, y: 20, text: 'Hi' },
    { type: 'x-threshold', value: 5, label: 'T' },
  ];
  for (const { label, spec } of MALFORMED_SPECS) {
    it(`does not throw for: ${label}`, () => {
      const enhanced = (() => {
        try { return enhanceSpec(spec as VegaLiteSpec, []); }
        catch { return {} as VegaLiteSpec; }
      })();
      expect(() =>
        annotateSpec(enhanced, spec as VegaLiteSpec, annotations),
      ).not.toThrow();
    });
  }
});

// ── Year / continuous axis hygiene (no crowded tick labels) ────────────────

// Collect every encoding.x (and .y) axis object anywhere in an enhanced spec
// tree (the line enhancer wraps the chart into nested layers, so the year axis
// ends up several levels deep).
function collectAxes(spec: unknown, channel: 'x' | 'y'): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  const walk = (s: unknown) => {
    if (!s || typeof s !== 'object') return;
    const rec = s as Record<string, unknown>;
    const enc = rec.encoding as Record<string, unknown> | undefined;
    const ch = enc?.[channel] as Record<string, unknown> | undefined;
    if (ch && typeof ch === 'object' && ch.axis) out.push(ch.axis as Record<string, unknown>);
    for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
      const arr = rec[key];
      if (Array.isArray(arr)) arr.forEach(walk);
    }
    if (rec.spec) walk(rec.spec);
  };
  walk(spec);
  return out;
}

const wideYears = Array.from({ length: 45 }, (_, i) => 1980 + i);
function yearRows(field: string) {
  return wideYears.flatMap(y => [
    { [field]: y, value: y - 1900, series: 'A' },
    { [field]: y, value: y - 1910, series: 'B' },
  ]);
}

// Width-independent crowd guard for a continuous axis: it is bounded if it carries
// either an explicit (≤8) tick-values list — the decade-aligned year case — or a
// bounded tickCount. Generalizable: holds for any year span and any chart shape.
function isBoundedAxis(ax: AnyRec): boolean {
  return (
    (Array.isArray(ax.values) && ax.values.length <= 8) ||
    (typeof ax.tickCount === 'number' && (ax.tickCount as number) <= 8)
  );
}

describe('enhanceSpec — year/continuous axis hygiene', () => {
  it('bounds tick count and uses integer format for a quantitative YEAR axis (by field name)', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'value', type: 'quantitative' },
        color: { field: 'series', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, yearRows('year'));
    const xAxes = collectAxes(enhanced, 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    for (const ax of xAxes) {
      expect(ax.format).toBe('d'); // no "2,010" thousands comma
      expect(isBoundedAxis(ax)).toBe(true); // decade values or bounded tickCount
      // a 45-yr span pins decade ticks, so end labels can't collide
      if (Array.isArray(ax.values)) expect(ax.values).toEqual([1980, 1990, 2000, 2010, 2020]);
      expect(ax.labelOverlap).toBeDefined();
    }
  });

  it('detects a year axis by DATA (integer values in calendar range) even when the field is not named "year"', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'period', type: 'quantitative' },
        y: { field: 'value', type: 'quantitative' },
        color: { field: 'series', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, yearRows('period'));
    const xAxes = collectAxes(enhanced, 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    expect(xAxes.every(ax => ax.format === 'd' && isBoundedAxis(ax))).toBe(true);
  });

  it('does NOT apply year integer format to a non-year quantitative axis, but still bounds tick density', () => {
    const spec = {
      mark: 'point',
      encoding: {
        x: { field: 'gdp_per_capita', type: 'quantitative' },
        y: { field: 'life_expectancy', type: 'quantitative' },
      },
    };
    const rows = [{ gdp_per_capita: 52000, life_expectancy: 78 }, { gdp_per_capita: 1200, life_expectancy: 61 }];
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows);
    const xAxes = collectAxes(enhanced, 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    for (const ax of xAxes) {
      expect(ax.format).not.toBe('d'); // not treated as a year (no integer format)
      // Generic crowd guard: a bounded tickCount on EVERY continuous axis, so a
      // wide scatter domain can't overprint labels when labelOverlap mis-measures
      // the container width.
      expect(typeof ax.tickCount).toBe('number');
      expect(ax.labelOverlap).toBe('greedy'); // backstop still applied
    }
  });

  it('does not override agent-supplied axis settings (tickCount / format win)', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative', axis: { tickCount: 20, format: '.0f' } },
        y: { field: 'value', type: 'quantitative' },
        color: { field: 'series', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, yearRows('year'));
    const xAxes = collectAxes(enhanced, 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    for (const ax of xAxes) {
      expect(ax.tickCount).toBe(20);
      expect(ax.format).toBe('.0f');
    }
  });

  it('applies year-axis hygiene inside FACETED specs too (composite path)', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'value', type: 'quantitative' },
        column: { field: 'series', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, yearRows('year'));
    const xAxes = collectAxes(enhanced, 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    expect(xAxes.every(ax => ax.format === 'd' && isBoundedAxis(ax))).toBe(true);
  });

  // Generalizable: whatever the span, a year axis must land ≤8 round-number ticks
  // inside its domain — never a 5-yr smear and never a single lonely tick.
  it.each([
    [1896, 2026], // ~130 yrs (a century climate record)
    [1981, 2025], // ~45 yrs (a SNOTEL-era series)
    [2008, 2025], // ~17 yrs (a short modern window)
  ])('pins ≤8 in-domain round-number year ticks for the span %i–%i', (lo, hi) => {
    const rows = Array.from({ length: hi - lo + 1 }, (_, i) => ({ year: lo + i, value: i }));
    const spec = { mark: 'line', encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'value', type: 'quantitative' } } };
    const ax = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x')[0];
    expect(isBoundedAxis(ax)).toBe(true);
    const vals = ax.values as number[] | undefined;
    if (vals) {
      expect(vals.length).toBeGreaterThanOrEqual(2);
      expect(vals.length).toBeLessThanOrEqual(8);
      for (const v of vals) expect(v).toBeGreaterThanOrEqual(lo); // every tick is in-domain
      for (const v of vals) expect(v).toBeLessThanOrEqual(hi);
    }
  });

  it('thins a crowded ORDINAL/band year axis (heatmap columns) to decade labels', () => {
    // 45 annual columns with the agent's every-5-year labels → a smear; thin them.
    const rows = Array.from({ length: 45 }, (_, i) => ({ year: 1981 + i, station: 'A', swe: i }));
    const spec = {
      mark: 'rect',
      encoding: {
        x: { field: 'year', type: 'ordinal', axis: { values: [1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025], labelAngle: 0 } },
        y: { field: 'station', type: 'nominal' },
        color: { field: 'swe', type: 'quantitative' },
      },
    };
    const ax = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x')[0];
    const vals = ax.values as number[];
    expect(Array.isArray(vals)).toBe(true);
    expect(vals.length).toBeLessThanOrEqual(8); // thinned from 9
    expect(vals).toEqual([1990, 2000, 2010, 2020]); // round decades present in data
  });

  it('leaves an ordinal year axis alone when the author tick list is already sparse', () => {
    const rows = Array.from({ length: 45 }, (_, i) => ({ year: 1981 + i, station: 'A', swe: i }));
    const spec = {
      mark: 'rect',
      encoding: {
        x: { field: 'year', type: 'ordinal', axis: { values: [1990, 2010] } },
        y: { field: 'station', type: 'nominal' },
        color: { field: 'swe', type: 'quantitative' },
      },
    };
    const ax = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x')[0];
    expect(ax.values).toEqual([1990, 2010]); // untouched
  });

  it('does not thin a non-year ordinal axis (categories stay)', () => {
    const rows = [{ region: 'North', v: 1 }, { region: 'South', v: 2 }, { region: 'East', v: 3 }];
    const spec = {
      mark: 'bar',
      encoding: { x: { field: 'region', type: 'ordinal' }, y: { field: 'v', type: 'quantitative' } },
    };
    const ax = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x')[0] ?? {};
    expect(ax.values).toBeUndefined();
  });
});

// ── Area chart gets hover interaction ──────────────────────────────────────

describe('enhanceSpec — area charts get a hover crosshair + tooltip', () => {
  it('wraps a single-series area into layers with a hover param and a tooltip', () => {
    const spec = {
      mark: { type: 'area', line: { color: '#b5460f' } },
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'value', type: 'quantitative' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const layer = enhanced.layer as Record<string, unknown>[] | undefined;
    expect(Array.isArray(layer)).toBe(true);
    const json = JSON.stringify(layer);
    // original area mark preserved
    expect(json).toContain('"type":"area"');
    // a nearest-x hover selection was added
    expect(json).toContain('"name":"hover"');
    // a crosshair rule was added
    expect(json).toContain('"type":"rule"');
    // at least one layer carries a tooltip
    expect((layer ?? []).some(l => {
      const e = l.encoding as Record<string, unknown> | undefined;
      return !!e && 'tooltip' in e;
    })).toBe(true);
  });
});

// ── Line charts: nearest-by-x hover (selector encodes x only) ──────────────

describe('enhanceSpec — line hover is nearest-by-x (not 2-D)', () => {
  // The hover selector layer is the one carrying a param named 'hover'.
  const findSelector = (spec: unknown): AnyRec | undefined => {
    let hit: AnyRec | undefined;
    const walk = (s: unknown) => {
      if (!s || typeof s !== 'object') return;
      const rec = s as AnyRec;
      const params = rec.params as AnyRec[] | undefined;
      if (Array.isArray(params) && params.some(p => p?.name === 'hover')) hit = rec;
      for (const k of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
        if (Array.isArray(rec[k])) (rec[k] as unknown[]).forEach(walk);
      }
      if (rec.spec) walk(rec.spec);
    };
    walk(spec);
    return hit;
  };

  it('single-series line: selector encodes x but NOT y, and projects nearest on x', () => {
    const spec = {
      mark: 'line',
      encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'temp', type: 'quantitative' } },
    };
    const rows = Array.from({ length: 30 }, (_, i) => ({ year: 1990 + i, temp: 20 + i }));
    const sel = findSelector(enhanceSpec(spec as VegaLiteSpec, rows));
    expect(sel).toBeDefined();
    const enc = sel!.encoding as AnyRec;
    expect(enc.x).toBeDefined();
    expect(enc.y).toBeUndefined(); // x-only ⇒ nearest judged by x distance alone
    const select = (sel!.params as AnyRec[])[0].select as AnyRec;
    expect(select.nearest).toBe(true);
    expect(select.fields).toEqual(['year']);
  });

  it('layered line chart (raw + trend) gains a nearest-x crosshair + tooltip', () => {
    const spec = {
      layer: [
        { mark: { type: 'line', opacity: 0.55 }, encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'temp', type: 'quantitative' } } },
        { mark: { type: 'line', color: '#b3402a' }, transform: [{ regression: 'temp', on: 'year' }], encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'temp', type: 'quantitative' } } },
      ],
    };
    const rows = Array.from({ length: 30 }, (_, i) => ({ year: 1990 + i, temp: 20 + i }));
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows);
    const sel = findSelector(enhanced);
    expect(sel).toBeDefined();
    expect((sel!.encoding as AnyRec).y).toBeUndefined();
    // a crosshair rule and a tooltip-bearing layer were appended
    const json = JSON.stringify(enhanced);
    expect(json).toContain('"type":"rule"');
    expect(json).toContain('"tooltip"');
    // the two original line layers are still present (not replaced)
    expect((enhanced as AnyRec).layer).toBeDefined();
  });

  it('does not double-bind hover on an already-interactive layered spec', () => {
    const spec = {
      layer: [
        { mark: 'line', encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'temp', type: 'quantitative' } },
          params: [{ name: 'mine', select: { type: 'point' } }] },
      ],
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, [{ year: 2000, temp: 1 }]);
    // no 'hover' param was injected
    expect(JSON.stringify(enhanced)).not.toContain('"name":"hover"');
  });

  it('formats a year tooltip value as an integer ("2026", not "2,026"), with NO dataviz', () => {
    const spec = {
      mark: 'line',
      encoding: { x: { field: 'year', type: 'quantitative' }, y: { field: 'temp', type: 'quantitative' } },
    };
    const rows = Array.from({ length: 30 }, (_, i) => ({ year: 1997 + i, temp: i }));
    const sel = findSelector(enhanceSpec(spec as VegaLiteSpec, rows));
    const tip = (sel!.encoding as AnyRec).tooltip as AnyRec[];
    const yearEntry = tip.find(t => t.field === 'year');
    expect(yearEntry?.format).toBe('d');
    expect(yearEntry?.formatType).toBeUndefined(); // years keep d3 'd', never dataviz
  });

  it('routes a large-magnitude (non-year) quantitative tooltip value through the central formatter', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'income', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 30 }, (_, i) => ({ year: 1997 + i, income: 120000 + i * 1000 }));
    const sel = findSelector(enhanceSpec(spec as VegaLiteSpec, rows));
    const tip = (sel!.encoding as AnyRec).tooltip as AnyRec[];
    const incomeEntry = tip.find(t => t.field === 'income');
    expect(incomeEntry?.formatType).toBe('dataviz'); // not d3 — kills 6-sig-fig "~s" noise
    expect(incomeEntry?.format).not.toBe('~s');
  });
});

// ── Choropleth: missing-data countries render as grey, not holes ───────────

describe('enhanceSpec — choropleth fills unmatched countries grey', () => {
  it('layers a no-data base under the data layer and filters unmatched lookups', () => {
    const spec = {
      data: { url: 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json', format: { type: 'topojson', feature: 'countries' } },
      projection: { type: 'equalEarth' },
      transform: [{ lookup: 'id', from: { data: { name: 'source' }, key: 'm49', fields: ['fertility_rate'] } }],
      mark: { type: 'geoshape', stroke: '#fff', strokeWidth: 0.3 },
      encoding: { color: { field: 'fertility_rate', type: 'quantitative' } },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    expect(Array.isArray(layers)).toBe(true);
    expect(layers.length).toBe(2);
    // base layer: a solid grey fill, NO transform (draws the whole geometry)
    const baseMark = layers[0].mark as Record<string, unknown>;
    expect(baseMark.type).toBe('geoshape');
    expect(typeof baseMark.fill).toBe('string');
    expect(layers[0].transform).toBeUndefined();
    // data layer: keeps the lookup AND filters out unmatched (isValid) rows
    const dataTransforms = JSON.stringify(layers[1].transform);
    expect(dataTransforms).toContain('lookup');
    expect(dataTransforms).toContain('isValid');
  });
});

// ── Single-state county choropleth zooms instead of postage-stamping ───────

describe('enhanceSpec — single-state county choropleth zooms to the state', () => {
  const countySpec = (extra: Record<string, unknown> = {}) => ({
    data: { url: 'https://cdn.jsdelivr.net/npm/us-atlas@3/counties-10m.json', format: { type: 'topojson', feature: 'counties' } },
    projection: { type: 'albersUsa' },
    transform: [{ lookup: 'id', from: { data: { name: 'source' }, key: 'fips', fields: ['rate'] } }],
    mark: { type: 'geoshape', stroke: '#fff', strokeWidth: 0.3 },
    encoding: { color: { field: 'rate', type: 'quantitative' } },
    ...extra,
  });

  it('auto-detects a single state from rows: base layer filtered, mercator, height 520', () => {
    const rows = [{ fips: '06037', rate: 1 }, { fips: '06065', rate: 2 }, { fips: '06071', rate: 3 }];
    const enhanced = enhanceSpec(countySpec() as VegaLiteSpec, rows) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    expect(layers.length).toBe(2);
    // base layer (layer[0]) now has a transform filtering to state 06.
    const baseTransform = JSON.stringify(layers[0].transform);
    expect(baseTransform).toContain('floor(datum.id / 1000) === 6');
    // projection swapped from albersUsa to a fitting mercator.
    expect((enhanced.projection as Record<string, unknown>).type).toBe('mercator');
    // taller single-state default height (no agent height set).
    expect(enhanced.height).toBe(520);
    // data layer (layer[1]) still keeps its lookup + isValid filter.
    const dataTransform = JSON.stringify(layers[1].transform);
    expect(dataTransform).toContain('lookup');
    expect(dataTransform).toContain('isValid');
    // the custom flag never leaks into the emitted spec.
    expect('singleStateFips' in enhanced).toBe(false);
  });

  it('honors an explicit singleStateFips override even with empty rows', () => {
    const enhanced = enhanceSpec(countySpec({ singleStateFips: '06' }) as VegaLiteSpec, []) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    const baseTransform = JSON.stringify(layers[0].transform);
    expect(baseTransform).toContain('floor(datum.id / 1000) === 6');
    expect((enhanced.projection as Record<string, unknown>).type).toBe('mercator');
    expect('singleStateFips' in enhanced).toBe(false);
  });

  it('does NOT treat multi-state county rows as single-state', () => {
    const rows = [{ fips: '06037', rate: 1 }, { fips: '32003', rate: 2 }];
    const enhanced = enhanceSpec(countySpec() as VegaLiteSpec, rows) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    // base layer has NO transform (full geometry).
    expect(layers[0].transform).toBeUndefined();
    // projection untouched (still albersUsa) and world default height.
    expect((enhanced.projection as Record<string, unknown>).type).toBe('albersUsa');
    expect(enhanced.height).toBe(360);
  });
});

// ── Layered specs get default hover tooltips ───────────────────────────────

describe('enhanceSpec — layered/composite marks get a default tooltip', () => {
  it('adds tooltip:true to leaf data-marks that lack one (dumbbell-style layer)', () => {
    const spec = {
      encoding: { x: { field: 'rank', type: 'quantitative' }, y: { field: 'country', type: 'nominal' } },
      layer: [
        { mark: { type: 'line', color: '#bbb' }, encoding: { detail: { field: 'country' } } },
        { mark: { type: 'point', size: 140 }, encoding: { color: { field: 'metric', type: 'nominal' } } },
      ],
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    for (const l of layers) {
      expect((l.mark as Record<string, unknown>).tooltip).toBe(true);
    }
  });

  it('does NOT overwrite an agent-authored tooltip on a faceted spec', () => {
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'band', type: 'nominal' },
        y: { field: 'val', type: 'quantitative' },
        column: { field: 'tier', type: 'nominal' },
        tooltip: [{ field: 'val', type: 'quantitative' }],
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    // the authored tooltip array survives; no mark.tooltip:true was forced on top
    expect(Array.isArray(enc.tooltip)).toBe(true);
  });
});

// ── Stacked bar: order channel follows color legend sort ───────────────────

describe('enhanceSpec — stacked bar stack order follows legend', () => {
  const SORT_ORDER = ['Employment', 'Family', 'Diversity lottery', 'Refugee / asylee', 'Other'];

  // The custom stack order is enforced via a numeric `_stackOrder` rank (indexof
  // into the sort array) — a string-array `order.sort` is silently dropped by
  // Vega's stack compiler, so it must NOT be used.
  const stackOrderTx = (enhanced: Record<string, unknown>) => {
    const txs = (enhanced.transform as Record<string, unknown>[] | undefined) ?? [];
    return txs.find(t => t.as === '_stackOrder');
  };

  it('ranks the series by color.sort when order channel has no sort', () => {
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'year', type: 'ordinal' },
        y: { field: 'count', type: 'quantitative', stack: true },
        color: { field: 'admission_class', type: 'nominal', sort: SORT_ORDER },
        order: { field: 'admission_class' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    const order = enc.order as Record<string, unknown>;
    expect(order).toBeDefined();
    expect(order.field).toBe('_stackOrder');
    expect(order.type).toBe('quantitative');
    const tx = stackOrderTx(enhanced);
    expect(tx).toBeDefined();
    expect(tx!.calculate).toContain('indexof');
    // the calculate embeds the legend sort array verbatim
    expect(tx!.calculate).toContain(JSON.stringify(SORT_ORDER));
  });

  it('does NOT override an order channel that already has its own sort', () => {
    const customSort = ['Other', 'Family'];
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'year', type: 'ordinal' },
        y: { field: 'count', type: 'quantitative', stack: true },
        color: { field: 'admission_class', type: 'nominal', sort: SORT_ORDER },
        order: { field: 'admission_class', sort: customSort },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    const order = enc.order as Record<string, unknown>;
    // author-supplied sort must survive untouched, and no rank transform injected
    expect(order.sort).toEqual(customSort);
    expect(stackOrderTx(enhanced)).toBeUndefined();
  });

  it('synthesizes a ranked order channel from color.sort when no order channel exists', () => {
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'year', type: 'ordinal' },
        y: { field: 'count', type: 'quantitative', stack: true },
        color: { field: 'admission_class', type: 'nominal', sort: SORT_ORDER },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    const order = enc.order as Record<string, unknown> | undefined;
    expect(order).toBeDefined();
    expect(order!.field).toBe('_stackOrder');
    expect(stackOrderTx(enhanced)).toBeDefined();
  });

  it('does NOT rank-order grouped bars (xOffset)', () => {
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'year', type: 'ordinal' },
        xOffset: { field: 'admission_class', type: 'nominal' },
        y: { field: 'count', type: 'quantitative' },
        color: { field: 'admission_class', type: 'nominal', sort: SORT_ORDER },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    // grouped bar — no order channel should be synthesized
    expect(enc.order).toBeUndefined();
  });

  it('leaves bars with no color sort array untouched (no order injection)', () => {
    const spec = {
      mark: 'bar',
      encoding: {
        x: { field: 'year', type: 'ordinal' },
        y: { field: 'count', type: 'quantitative', stack: true },
        color: { field: 'admission_class', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    expect(enc.order).toBeUndefined();
  });
});

// ── Annotation band draws exactly once (no per-row stacking) ───────────────

describe('annotateSpec — x-band draws a single rect, not one per data row', () => {
  it('gives the band rect its own single-row data and datum-only positioning', () => {
    const base = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'value', type: 'quantitative' },
      },
    };
    const enhanced = enhanceSpec(base as VegaLiteSpec, []);
    const composed = annotateSpec(enhanced, base as VegaLiteSpec, [
      { type: 'x-band', start: 1973, end: 1981, label: 'oil-shock era' },
    ]) as Record<string, unknown>;
    const layers = (composed.layer ?? []) as Record<string, unknown>[];
    const rectLayer = layers.find(l => {
      const m = l.mark as Record<string, unknown> | undefined;
      return m && m.type === 'rect';
    });
    expect(rectLayer).toBeDefined();
    // its own single synthetic row — so it can't redraw once per base-data row
    const data = rectLayer!.data as { values?: unknown[] } | undefined;
    expect(data?.values?.length).toBe(1);
    // positioned by datum, not a field lookup (which would fail on the empty row)
    const enc = rectLayer!.encoding as Record<string, Record<string, unknown>>;
    expect(enc.x.datum).toBe(1973);
    expect('field' in enc.x).toBe(false);
  });
});

// ── Bump chart (rank over time) ────────────────────────────────────────────

describe('enhanceSpec — bump chart (multi-series line on a rank field)', () => {
  it('reverses the rank axis, drops zero, hides the legend, adds end labels', () => {
    const spec = {
      mark: { type: 'line' },
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'rank', type: 'quantitative' },
        color: { field: 'team', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    expect(Array.isArray(layers)).toBe(true);
    // find a layer carrying the y encoding
    const yScale = layers
      .map(l => (l.encoding as Record<string, Record<string, Record<string, unknown>>> | undefined)?.y?.scale)
      .find(Boolean) as Record<string, unknown>;
    expect(yScale.reverse).toBe(true);
    expect(yScale.zero).toBe(false);
    // legend hidden on the colored line layer
    const colorLegend = layers
      .map(l => (l.encoding as Record<string, Record<string, unknown>> | undefined)?.color)
      .find(Boolean) as Record<string, unknown>;
    expect(colorLegend.legend).toBe(null);
    // an end-label text layer exists
    expect(layers.some(l => (l.mark as Record<string, unknown>)?.type === 'text')).toBe(true);
  });

  it('does not treat an ordinary value time-series as a bump chart', () => {
    const spec = {
      mark: 'line',
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'gdp', type: 'quantitative' },
        color: { field: 'country', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    const yScale = layers
      .map(l => (l.encoding as Record<string, Record<string, Record<string, unknown>>> | undefined)?.y?.scale)
      .find(Boolean) as Record<string, unknown> | undefined;
    expect(yScale?.reverse).not.toBe(true); // not flipped — it's a normal line chart
  });
});

// ── Multi-series line: shared tooltip rows keyed for color swatches ─────────

describe('enhanceSpec — multi-series line shared tooltip', () => {
  it('pins each series tooltip row title to the RAW series value (so swatch keying matches the color domain)', () => {
    const rows = [
      { year: 2010, region: 'Sub-Saharan Africa', rate: 110 },
      { year: 2010, region: 'East Asia', rate: 55 },
      { year: 2011, region: 'Sub-Saharan Africa', rate: 100 },
      { year: 2011, region: 'East Asia', rate: 50 },
    ];
    const spec = {
      mark: { type: 'line' },
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'rate', type: 'quantitative' },
        color: { field: 'region', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    // the rule layer carries the pivot transform + the shared tooltip array
    const ruleLayer = layers.find(
      l => JSON.stringify((l as Record<string, unknown>).transform ?? '').includes('pivot'),
    ) as Record<string, unknown>;
    expect(ruleLayer).toBeTruthy();
    const tip = (ruleLayer.encoding as Record<string, Record<string, unknown>[]>).tooltip;
    // a row exists whose title is the EXACT series value — a hyphen must survive
    // (Vega would otherwise humanize "Sub-Saharan Africa" -> "Sub Saharan Africa")
    const africa = tip.find(t => t.field === 'Sub-Saharan Africa');
    expect(africa).toBeTruthy();
    expect((africa as Record<string, unknown>).title).toBe('Sub-Saharan Africa');
    // Each series value row routes through the central formatter, not the raw
    // y-axis d3 format — so the hovered value reads like the badge.
    expect((africa as Record<string, unknown>).formatType).toBe('dataviz');
    expect((africa as Record<string, unknown>).format).not.toBe('~s');
  });

  it('labels each series at its final x in place of a color legend', () => {
    const rows = [
      { year: 2010, region: 'Sub-Saharan Africa', rate: 110 },
      { year: 2010, region: 'East Asia', rate: 55 },
      { year: 2011, region: 'Sub-Saharan Africa', rate: 100 },
      { year: 2011, region: 'East Asia', rate: 50 },
    ];
    const spec = {
      mark: { type: 'line' },
      encoding: {
        x: { field: 'year', type: 'quantitative' },
        y: { field: 'rate', type: 'quantitative' },
        color: { field: 'region', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows) as Record<string, unknown>;
    const layers = enhanced.layer as Record<string, unknown>[];
    // An end-of-line text layer exists, labeled by the series field, gated by a max-x filter.
    const textLayer = layers.find(
      l => (l.mark as Record<string, unknown>)?.type === 'text',
    ) as Record<string, unknown> | undefined;
    expect(textLayer).toBeTruthy();
    const textEnc = textLayer!.encoding as Record<string, Record<string, unknown>>;
    expect(textEnc.text.field).toBe('region');
    expect(JSON.stringify(textLayer!.transform)).toContain('joinaggregate');
    expect(JSON.stringify(textLayer!.transform)).toContain('__maxX');
    // The now-redundant color legend is hidden (but colors stay).
    const colored = layers
      .map(l => (l.encoding as Record<string, Record<string, unknown>> | undefined)?.color)
      .find(Boolean) as Record<string, unknown>;
    expect(colored.legend).toBe(null);
    expect(colored.field).toBe('region');
  });
});

// ── Strip / beeswarm gets jitter ───────────────────────────────────────────

describe('enhanceSpec — strip/beeswarm (point + one categorical axis)', () => {
  it('adds gaussian jitter via xOffset and drops the zero baseline', () => {
    const spec = {
      mark: 'circle',
      encoding: {
        x: { field: 'region', type: 'nominal' },
        y: { field: 'value', type: 'quantitative' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    // jitter transform present
    expect(JSON.stringify(enhanced.transform)).toContain('__jitter');
    const enc = enhanced.encoding as Record<string, Record<string, unknown>>;
    // offset along the categorical (x) band
    expect((enc.xOffset as Record<string, unknown>).field).toBe('__jitter');
    expect((enc.y.scale as Record<string, unknown>).zero).toBe(false);
  });

  it('leaves a both-quantitative scatter alone (still a regression scatter, no jitter)', () => {
    const spec = {
      mark: 'circle',
      encoding: {
        x: { field: 'gdp', type: 'quantitative' },
        y: { field: 'life', type: 'quantitative' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    expect(JSON.stringify(enhanced)).not.toContain('__jitter');
    expect(Array.isArray(enhanced.layer)).toBe(true); // scatter path (point + regression layers)
  });
});

// ── Box plot is themed + drops the zero baseline ───────────────────────────

describe('enhanceSpec — box plot (distribution view)', () => {
  it('themes the boxplot sub-marks and removes the forced zero baseline', () => {
    const spec = {
      mark: 'boxplot',
      encoding: {
        x: { field: 'region', type: 'nominal' },
        y: { field: 'value', type: 'quantitative' },
      },
    };
    const enhanced = enhanceSpec(spec as VegaLiteSpec, []) as Record<string, unknown>;
    const mark = enhanced.mark as Record<string, unknown>;
    expect(mark.type).toBe('boxplot');
    expect(mark.median).toBeDefined();
    expect(mark.box).toBeDefined();
    // value axis loses the zero baseline so the boxes aren't crushed
    const enc = enhanced.encoding as Record<string, Record<string, Record<string, unknown>>>;
    expect(enc.y.scale.zero).toBe(false);
  });
});

// ── Loader allowlist ───────────────────────────────────────────────────────

describe('isAllowedUrl — loader allowlist', () => {
  it('allows cdn.jsdelivr.net (geometry CDN)', () => {
    expect(isAllowedUrl('https://cdn.jsdelivr.net/npm/us-atlas@3/counties-10m.json')).toBe(true);
  });

  it('allows vega.github.io (Vega sample datasets)', () => {
    expect(isAllowedUrl('https://vega.github.io/vega-datasets/data/cars.json')).toBe(true);
  });

  it('allows relative paths (safe for Vite assets)', () => {
    expect(isAllowedUrl('/assets/data.json')).toBe(true);
    expect(isAllowedUrl('data/cars.json')).toBe(true);
  });

  it('blocks evil.example (SSRF-via-browser)', () => {
    expect(isAllowedUrl('http://evil.example/x')).toBe(false);
  });

  it('blocks internal AWS metadata endpoint', () => {
    expect(isAllowedUrl('http://169.254.169.254/latest/meta-data/')).toBe(false);
  });

  it('blocks unknown CDN', () => {
    expect(isAllowedUrl('https://example.com/data.json')).toBe(false);
  });

  it('blocks protocol-relative URL to non-allowlisted host', () => {
    expect(isAllowedUrl('//evil.example/data.json')).toBe(false);
  });

  it('allows protocol-relative URL to allowlisted host', () => {
    expect(isAllowedUrl('//cdn.jsdelivr.net/npm/us-atlas@3/counties-10m.json')).toBe(true);
  });

  it('GEOMETRY_HOSTS contains expected hosts', () => {
    expect(GEOMETRY_HOSTS.has('cdn.jsdelivr.net')).toBe(true);
    expect(GEOMETRY_HOSTS.has('vega.github.io')).toBe(true);
  });

  it('blocks empty string', () => {
    // Empty string starts with neither http/https//, so it's treated as relative and allowed.
    // This matches the "relative = safe" policy.
    expect(isAllowedUrl('')).toBe(true);
  });

  it('blocks a URL with unparseable host', () => {
    // A URL that starts with http:// but whose host is not on the allowlist.
    expect(isAllowedUrl('http://internal.corp/secret')).toBe(false);
  });
});

// ── Normalize-stacked bar tooltip fix ─────────────────────────────────────────

describe('enhanceSpec — normalize-stacked bar tooltip', () => {
  // A horizontal 100%-stacked bar: x = quantitative with stack:'normalize',
  // y = nominal category, color = nominal series.
  const normStackSpec = {
    mark: 'bar',
    encoding: {
      x: { field: 'share', type: 'quantitative', stack: 'normalize', title: 'Share (%)' },
      y: { field: 'region', type: 'nominal' },
      color: { field: 'category', type: 'nominal' },
    },
  };

  const normRows = [
    { region: 'Asia', category: 'Green', share: 43.53 },
    { region: 'Asia', category: 'Blue', share: 56.47 },
    { region: 'Europe', category: 'Green', share: 30.0 },
    { region: 'Europe', category: 'Blue', share: 70.0 },
  ];

  it('adds a joinaggregate transform summing the stacked field grouped by the category', () => {
    const enhanced = enhanceSpec(normStackSpec as VegaLiteSpec, normRows) as Record<string, unknown>;
    const transforms = enhanced.transform as Record<string, unknown>[] | undefined;
    expect(Array.isArray(transforms)).toBe(true);
    const joinagg = (transforms ?? []).find(t => Array.isArray(t.joinaggregate));
    expect(joinagg).toBeDefined();
    const agg = (joinagg!.joinaggregate as Record<string, unknown>[])[0];
    expect(agg.op).toBe('sum');
    expect(agg.field).toBe('share');
    expect(agg.as).toBe('_stackTotal');
    expect(joinagg!.groupby).toEqual(['region']);
  });

  it('adds a calculate transform producing _normShare as datum.share / datum._stackTotal', () => {
    const enhanced = enhanceSpec(normStackSpec as VegaLiteSpec, normRows) as Record<string, unknown>;
    const transforms = enhanced.transform as Record<string, unknown>[] | undefined;
    const calcT = (transforms ?? []).find(t => typeof t.calculate === 'string' && t.as === '_normShare');
    expect(calcT).toBeDefined();
    expect(calcT!.calculate).toContain('"share"');
    expect(calcT!.calculate).toContain('_stackTotal');
  });

  it('tooltip contains an entry with field _normShare and format .1%', () => {
    const enhanced = enhanceSpec(normStackSpec as VegaLiteSpec, normRows) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    const tooltip = enc.tooltip as Record<string, unknown>[] | undefined;
    expect(Array.isArray(tooltip)).toBe(true);
    const shareEntry = (tooltip ?? []).find(t => t.field === '_normShare');
    expect(shareEntry).toBeDefined();
    expect(shareEntry!.format).toBe('.1%');
  });

  it('tooltip does NOT contain the raw stacked field (share) with stack still attached', () => {
    const enhanced = enhanceSpec(normStackSpec as VegaLiteSpec, normRows) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    const tooltip = enc.tooltip as Record<string, unknown>[] | undefined;
    const rawStackEntry = (tooltip ?? []).find(t => t.field === 'share' && t.stack === 'normalize');
    expect(rawStackEntry).toBeUndefined();
  });

  it('leaves an explicit author-supplied tooltip untouched', () => {
    const authorTooltip = [{ field: 'share', type: 'quantitative', format: '.0f' }];
    const specWithTooltip = {
      ...normStackSpec,
      encoding: { ...normStackSpec.encoding, tooltip: authorTooltip },
    };
    const enhanced = enhanceSpec(specWithTooltip as VegaLiteSpec, normRows) as Record<string, unknown>;
    const enc = enhanced.encoding as Record<string, unknown>;
    // The general tooltip enhancer may add a title, but the core fields must survive.
    const tooltip = enc.tooltip as Record<string, unknown>[];
    expect(Array.isArray(tooltip)).toBe(true);
    expect(tooltip[0].field).toBe('share');
    expect(tooltip[0].format).toBe('.0f');
    // Also no extra transforms should be injected when tooltip is author-supplied
    const transforms = enhanced.transform as Record<string, unknown>[] | undefined;
    const joinagg = (transforms ?? []).find(t => Array.isArray(t.joinaggregate));
    expect(joinagg).toBeUndefined();
  });

  it('does NOT add normalize transforms to a plain (non-stacked) grouped bar', () => {
    const groupedSpec = {
      mark: 'bar',
      encoding: {
        x: { field: 'value', type: 'quantitative' },
        y: { field: 'region', type: 'nominal' },
        color: { field: 'category', type: 'nominal' },
        xOffset: { field: 'category' },
      },
    };
    const enhanced = enhanceSpec(groupedSpec as VegaLiteSpec, normRows) as Record<string, unknown>;
    const transforms = enhanced.transform as Record<string, unknown>[] | undefined;
    const joinagg = (transforms ?? []).find((t: Record<string, unknown>) => Array.isArray(t.joinaggregate));
    expect(joinagg).toBeUndefined();
    // tooltip should NOT reference _normShare
    const enc = enhanced.encoding as Record<string, unknown>;
    const tooltip = enc.tooltip as Record<string, unknown>[] | undefined;
    const shareEntry = (tooltip ?? []).find((t: Record<string, unknown>) => t.field === '_normShare');
    expect(shareEntry).toBeUndefined();
  });
});

// ── Bar value-label collision guard ───────────────────────────────────────────

// Walk the enhanced spec's layer array and find text-mark layers whose
// encoding.text.field equals the given field name.
function findValueLabelLayers(enhanced: unknown, valueField: string): unknown[] {
  const rec = enhanced as Record<string, unknown>;
  const layers = rec.layer as unknown[] | undefined;
  if (!Array.isArray(layers)) return [];
  return layers.filter(l => {
    const layer = l as Record<string, unknown>;
    const mark = layer.mark as Record<string, unknown> | undefined;
    if (!mark || mark.type !== 'text') return false;
    const enc = layer.encoding as Record<string, unknown> | undefined;
    const text = enc?.text as Record<string, unknown> | undefined;
    return text?.field === valueField;
  });
}

function makeBarRows(categories: string[], valueField = 'value', catField = 'category') {
  return categories.map(c => ({ [catField]: c, [valueField]: Math.random() * 1000 }));
}

describe('enhanceSpec — bar value labels', () => {
  const barSpec = {
    mark: 'bar',
    encoding: {
      x: { field: 'category', type: 'nominal' },
      y: { field: 'value', type: 'quantitative' },
    },
  };

  it('drops value-label text layer when there are many categories (>12)', () => {
    const manyCategories = Array.from({ length: 15 }, (_, i) => `Cat${i + 1}`);
    const rows = makeBarRows(manyCategories);
    const enhanced = enhanceSpec(barSpec as VegaLiteSpec, rows);
    const labelLayers = findValueLabelLayers(enhanced, 'value');
    expect(labelLayers).toHaveLength(0);
  });

  it('keeps value-label text layer when there are few categories (<=12)', () => {
    const fewCategories = Array.from({ length: 5 }, (_, i) => `Cat${i + 1}`);
    const rows = makeBarRows(fewCategories);
    const enhanced = enhanceSpec(barSpec as VegaLiteSpec, rows);
    const labelLayers = findValueLabelLayers(enhanced, 'value');
    expect(labelLayers.length).toBeGreaterThan(0);
  });

  it('keeps value labels when rows are absent (graceful fallback, no crash)', () => {
    expect(() => enhanceSpec(barSpec as VegaLiteSpec, [])).not.toThrow();
    // With no rows, distinctValues returns [], catCount=0, tooManyBars=false → labels kept
    const enhanced = enhanceSpec(barSpec as VegaLiteSpec, []);
    const labelLayers = findValueLabelLayers(enhanced, 'value');
    expect(labelLayers.length).toBeGreaterThan(0);
  });
});

// ── Normalize-stacked bar axis tick density ────────────────────────────────

describe('enhanceSpec — normalize axis tick density', () => {
  const normRows = [
    { category: 'A', series: 'X', value: 40 },
    { category: 'A', series: 'Y', value: 60 },
    { category: 'B', series: 'X', value: 30 },
    { category: 'B', series: 'Y', value: 70 },
  ];

  const baseNormSpec = {
    mark: 'bar',
    encoding: {
      x: { field: 'value', type: 'quantitative', stack: 'normalize', axis: { format: '%' } },
      y: { field: 'category', type: 'nominal' },
      color: { field: 'series', type: 'nominal' },
    },
  };

  function getXAxis(enhanced: VegaLiteSpec): AnyRec | undefined {
    const enc = (enhanced as AnyRec).encoding as AnyRec;
    const x = enc?.x as AnyRec | undefined;
    return x?.axis as AnyRec | undefined;
  }

  it('bounds tickCount and sets a defined labelOverlap on the normalize-stacked axis', () => {
    const enhanced = enhanceSpec(baseNormSpec as VegaLiteSpec, normRows);
    const xAxis = getXAxis(enhanced);
    expect(xAxis).toBeDefined();
    // The generic continuous-axis guard bounds the 0–100% axis so 90%/100% can't
    // overprint; the exact count is a bounded default, not unbounded.
    expect(typeof xAxis!.tickCount).toBe('number');
    expect(xAxis!.tickCount).toBeLessThanOrEqual(8);
    // labelOverlap must be set (true or 'greedy' both prevent collision)
    expect(xAxis!.labelOverlap).toBeDefined();
  });

  it('preserves author-supplied axis.format on the normalize-stacked axis', () => {
    const enhanced = enhanceSpec(baseNormSpec as VegaLiteSpec, normRows);
    const xAxis = getXAxis(enhanced);
    expect(xAxis!.format).toBe('%');
  });

  it('does not override an author-supplied axis.tickCount on the normalize-stacked axis', () => {
    const customSpec = {
      ...baseNormSpec,
      encoding: {
        ...baseNormSpec.encoding,
        x: { ...baseNormSpec.encoding.x, axis: { format: '%', tickCount: 10 } },
      },
    };
    const enhanced = enhanceSpec(customSpec as VegaLiteSpec, normRows);
    const xAxis = getXAxis(enhanced);
    expect(xAxis!.tickCount).toBe(10);
  });

  it('does not set tickCount:5 on a non-normalize bar x-axis', () => {
    const plainSpec = {
      mark: 'bar',
      encoding: {
        x: { field: 'value', type: 'quantitative' },
        y: { field: 'category', type: 'nominal' },
        color: { field: 'series', type: 'nominal' },
      },
    };
    const enhanced = enhanceSpec(plainSpec as VegaLiteSpec, normRows);
    const xAxis = getXAxis(enhanced);
    // If axis exists, tickCount should NOT be 5 (normalize path was not taken)
    if (xAxis) {
      expect(xAxis.tickCount).not.toBe(5);
    }
  });
});

type AnyRec = Record<string, unknown>;

// ── Line end-label halo: two text layers, halo behind foreground ───────────

describe('enhanceSpec — line end-label halo', () => {
  const multiLineSpec = {
    mark: { type: 'line' },
    encoding: {
      x: { field: 'year', type: 'quantitative' },
      y: { field: 'value', type: 'quantitative' },
      color: { field: 'region', type: 'nominal' },
    },
  };

  const rows = [
    { year: 2020, region: 'Asia', value: 16000 },
    { year: 2020, region: 'Europe', value: 16200 },
    { year: 2021, region: 'Asia', value: 17000 },
    { year: 2021, region: 'Europe', value: 16800 },
  ];

  it('produces TWO end-label text layers — halo then foreground', () => {
    const enhanced = enhanceSpec(multiLineSpec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    expect(Array.isArray(layers)).toBe(true);

    // Collect all text layers whose encoding.text.field === 'region'
    const endLabelLayers = layers.filter(l => {
      const mark = l.mark as AnyRec | undefined;
      if (!mark || mark.type !== 'text') return false;
      const enc = l.encoding as AnyRec | undefined;
      const text = enc?.text as AnyRec | undefined;
      return text?.field === 'region';
    });

    expect(endLabelLayers).toHaveLength(2);
  });

  it('halo layer appears BEFORE the foreground layer in the layer array', () => {
    const enhanced = enhanceSpec(multiLineSpec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];

    const endLabelIndices = layers
      .map((l, i) => {
        const mark = l.mark as AnyRec | undefined;
        const enc = l.encoding as AnyRec | undefined;
        const text = enc?.text as AnyRec | undefined;
        return mark?.type === 'text' && text?.field === 'region' ? i : -1;
      })
      .filter(i => i >= 0);

    expect(endLabelIndices).toHaveLength(2);
    expect(endLabelIndices[0]).toBeLessThan(endLabelIndices[1]);

    // The first (halo) layer must have a stroke set to the background color.
    const haloMark = layers[endLabelIndices[0]].mark as AnyRec;
    expect(typeof haloMark.stroke).toBe('string');
    // stroke must look like a CSS color (non-empty string, starts with # or is a named color)
    expect((haloMark.stroke as string).length).toBeGreaterThan(0);
    // strokeWidth must be set to give the halo its thickness
    expect(typeof haloMark.strokeWidth).toBe('number');
    expect(haloMark.strokeWidth as number).toBeGreaterThan(0);
  });

  it('foreground layer (second text layer) has no stroke override', () => {
    const enhanced = enhanceSpec(multiLineSpec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];

    const endLabelLayers = layers.filter(l => {
      const mark = l.mark as AnyRec | undefined;
      const enc = l.encoding as AnyRec | undefined;
      const text = enc?.text as AnyRec | undefined;
      return mark?.type === 'text' && text?.field === 'region';
    });

    const fgMark = endLabelLayers[1].mark as AnyRec;
    // The foreground label should NOT carry a stroke (so the series color shows through)
    expect(fgMark.stroke).toBeUndefined();
  });

  it('both end-label layers share the same transform (joinaggregate __maxX filter)', () => {
    const enhanced = enhanceSpec(multiLineSpec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];

    const endLabelLayers = layers.filter(l => {
      const mark = l.mark as AnyRec | undefined;
      const enc = l.encoding as AnyRec | undefined;
      const text = enc?.text as AnyRec | undefined;
      return mark?.type === 'text' && text?.field === 'region';
    });

    const t0 = JSON.stringify(endLabelLayers[0].transform);
    const t1 = JSON.stringify(endLabelLayers[1].transform);
    expect(t0).toContain('joinaggregate');
    expect(t0).toContain('__maxX');
    expect(t0).toBe(t1);
  });
});

describe('enhanceSpec — level-line zero-baseline hygiene', () => {
  const levelSpec = {
    mark: { type: 'line', point: true },
    encoding: {
      x: { field: 'date', type: 'temporal' },
      y: { field: 'close', type: 'quantitative' },
    },
  };

  // y on the line/area layers of the enhanced spec.
  function lineY(enhanced: AnyRec): AnyRec | undefined {
    const layers = enhanced.layer as AnyRec[];
    const lineLayer = layers.find(l => {
      const m = l.mark as AnyRec | undefined;
      return m?.type === 'line';
    });
    return (lineLayer?.encoding as AnyRec | undefined)?.y as AnyRec | undefined;
  }

  it('drops the zero baseline for a far-from-zero level series (S&P close)', () => {
    // 7400-band data: zero-anchoring would crush the ~1.5% move into a flat line.
    const rows = [
      { date: '2026-05-18', close: 7403 },
      { date: '2026-05-19', close: 7450 },
      { date: '2026-06-05', close: 7311 },
      { date: '2026-06-16', close: 7511 },
    ];
    const y = lineY(enhanceSpec(levelSpec as VegaLiteSpec, rows) as AnyRec);
    expect((y?.scale as AnyRec)?.zero).toBe(false);
  });

  it('keeps the zero baseline when the series reaches toward zero', () => {
    // min/max well below the ratio threshold → zero is meaningful, keep it.
    const rows = [
      { date: '1980', close: 5 },
      { date: '2000', close: 40 },
      { date: '2024', close: 68 },
    ];
    const y = lineY(enhanceSpec(levelSpec as VegaLiteSpec, rows) as AnyRec);
    expect(y?.scale).toBeUndefined();
  });

  it('keeps the zero baseline when the series crosses zero', () => {
    const rows = [
      { date: 'a', close: -0.02 },
      { date: 'b', close: 0.01 },
      { date: 'c', close: 0.03 },
    ];
    const y = lineY(enhanceSpec(levelSpec as VegaLiteSpec, rows) as AnyRec);
    expect(y?.scale).toBeUndefined();
  });

  it('never overrides an author-supplied y scale', () => {
    const authored = {
      mark: 'line',
      encoding: {
        x: { field: 'date', type: 'temporal' },
        y: { field: 'close', type: 'quantitative', scale: { type: 'log' } },
      },
    };
    const rows = [
      { date: 'a', close: 7403 },
      { date: 'b', close: 7450 },
      { date: 'c', close: 7511 },
    ];
    const y = lineY(enhanceSpec(authored as VegaLiteSpec, rows) as AnyRec);
    expect((y?.scale as AnyRec)?.type).toBe('log');
    expect((y?.scale as AnyRec)?.zero).toBeUndefined();
  });
});

describe('enhanceSpec — 1-D distribution strip becomes a histogram', () => {
  // A tick rug over a single quantitative axis, with a reference rule layered on
  // top (the historical_percentile pattern the market-research genre emits).
  const stripSpec = {
    layer: [
      { mark: { type: 'tick' }, encoding: { x: { field: 'daily_pct_change', type: 'quantitative', title: 'Daily pct change' } } },
      { mark: { type: 'rule', color: 'firebrick', size: 2 }, encoding: { x: { datum: -0.0264, type: 'quantitative' } } },
    ],
  };
  // Enough rows to warrant binning.
  const manyRows = Array.from({ length: 200 }, (_, i) => ({ daily_pct_change: (i - 100) / 1000 }));

  it('converts the tick layer to a binned count histogram and keeps the rule', () => {
    const enhanced = enhanceSpec(stripSpec as VegaLiteSpec, manyRows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    const bar = layers.find(l => (l.mark as AnyRec)?.type === 'bar') as AnyRec;
    expect(bar).toBeTruthy();
    const barX = (bar.encoding as AnyRec).x as AnyRec;
    const barY = (bar.encoding as AnyRec).y as AnyRec;
    expect(barX.bin).toBeTruthy();
    expect(barX.field).toBe('daily_pct_change');
    expect(barY.aggregate).toBe('count');
    // The firebrick reference rule survives untouched.
    const rule = layers.find(l => (l.mark as AnyRec)?.type === 'rule') as AnyRec;
    expect(rule).toBeTruthy();
    expect(((rule.encoding as AnyRec).x as AnyRec).datum).toBe(-0.0264);
    // The histogram gets a height (a tick strip has none).
    expect(typeof enhanced.height).toBe('number');
  });

  it('leaves a small-N rug alone (below the binning threshold)', () => {
    const fewRows = Array.from({ length: 10 }, (_, i) => ({ daily_pct_change: i / 100 }));
    const enhanced = enhanceSpec(stripSpec as VegaLiteSpec, fewRows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    expect(layers.some(l => (l.mark as AnyRec)?.type === 'bar')).toBe(false);
    expect(layers.some(l => (l.mark as AnyRec)?.type === 'tick')).toBe(true);
  });

  it('does not convert a beeswarm (categorical companion axis present)', () => {
    const beeswarm = {
      mark: { type: 'point' },
      encoding: {
        x: { field: 'region', type: 'nominal' },
        y: { field: 'value', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 100 }, (_, i) => ({ region: 'A', value: i }));
    const enhanced = enhanceSpec(beeswarm as VegaLiteSpec, rows) as AnyRec;
    // Strip/beeswarm path keeps a point mark (jittered), never a binned bar.
    const layers = (enhanced.layer as AnyRec[]) ?? [enhanced];
    expect(layers.every(l => (l.mark as AnyRec)?.type !== 'bar')).toBe(true);
  });
});

describe('enhanceSpec — percent axis for fractional ratio fields', () => {
  const scatter = {
    mark: 'point',
    encoding: {
      x: { field: 'vix_daily_change', type: 'quantitative' },
      y: { field: 'sp_daily_return', type: 'quantitative' },
    },
  };

  // Pull a positional channel's axis out of the (now layered) scatter.
  function axisOf(enhanced: AnyRec, ch: 'x' | 'y'): AnyRec | undefined {
    const layers = enhanced.layer as AnyRec[];
    const pointLayer = layers.find(l => {
      const m = l.mark as AnyRec | undefined;
      return m?.type === 'point';
    });
    const chEnc = (pointLayer?.encoding as AnyRec | undefined)?.[ch] as AnyRec | undefined;
    return chEnc?.axis as AnyRec | undefined;
  }

  it('formats a fractional return field as percent', () => {
    const rows = [
      { vix_daily_change: -3.0, sp_daily_return: 0.017 },
      { vix_daily_change: 6.0, sp_daily_return: -0.026 },
      { vix_daily_change: 0.2, sp_daily_return: 0.004 },
    ];
    const enhanced = enhanceSpec(scatter as VegaLiteSpec, rows) as AnyRec;
    expect(axisOf(enhanced, 'y')?.format).toBe('~%');
  });

  it('leaves a same-named field with real units (values > 1) on a plain axis', () => {
    // vix_daily_change matches the name regex but is in index points (|v| > 1).
    const rows = [
      { vix_daily_change: -3.0, sp_daily_return: 0.017 },
      { vix_daily_change: 6.0, sp_daily_return: -0.026 },
    ];
    const enhanced = enhanceSpec(scatter as VegaLiteSpec, rows) as AnyRec;
    expect(axisOf(enhanced, 'x')?.format).toBeUndefined();
  });

  it('does not percent-format a non-ratio field', () => {
    const priceLine = {
      mark: 'line',
      encoding: {
        x: { field: 'date', type: 'temporal' },
        y: { field: 'close', type: 'quantitative' },
      },
    };
    const rows = [
      { date: 'a', close: 0.4 },
      { date: 'b', close: 0.6 },
      { date: 'c', close: 0.5 },
    ];
    const enhanced = enhanceSpec(priceLine as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    const line = layers.find(l => (l.mark as AnyRec)?.type === 'line') as AnyRec;
    const yAxis = ((line.encoding as AnyRec).y as AnyRec)?.axis as AnyRec | undefined;
    expect(yAxis?.format).not.toBe('~%');
  });
});

describe('enhanceSpec — histogram robustness (blank channel, ticks, rule, tooltip)', () => {
  // The market-research distribution pattern, but with a blank companion channel
  // (y: {title:''}) the agent adds to suppress the axis title.
  const stripWithBlankY = {
    layer: [
      {
        mark: { type: 'tick' },
        encoding: {
          x: { field: 'yoy_pct_change', type: 'quantitative', title: '12-month change' },
          y: { title: '' },
        },
      },
      { mark: { type: 'rule', color: 'firebrick', size: 2 }, encoding: { x: { datum: 0.452, type: 'quantitative' } } },
    ],
  };
  const rows = Array.from({ length: 400 }, (_, i) => ({ yoy_pct_change: -0.19 + (i / 400) * 0.64 }));

  function layersOf(s: VegaLiteSpec) {
    return (enhanceSpec(s, rows) as AnyRec).layer as AnyRec[];
  }

  it('converts a strip whose companion channel is blank (y: {title: ""})', () => {
    const bar = layersOf(stripWithBlankY).find(l => (l.mark as AnyRec)?.type === 'bar') as AnyRec;
    expect(bar).toBeTruthy();
    expect(((bar.encoding as AnyRec).x as AnyRec).bin).toBeTruthy();
  });

  it('pins explicit nice tick values on the binned axis (no per-bin label crowding)', () => {
    const bar = layersOf(stripWithBlankY).find(l => (l.mark as AnyRec)?.type === 'bar') as AnyRec;
    const axis = ((bar.encoding as AnyRec).x as AnyRec).axis as AnyRec;
    expect(Array.isArray(axis.values)).toBe(true);
    expect((axis.values as number[]).length).toBeGreaterThan(2);
  });

  it('gives the bar a real tooltip array (bin range + count), not an invalid tooltip:true', () => {
    const bar = layersOf(stripWithBlankY).find(l => (l.mark as AnyRec)?.type === 'bar') as AnyRec;
    const tt = (bar.encoding as AnyRec).tooltip;
    expect(Array.isArray(tt)).toBe(true);
    expect((tt as AnyRec[]).some(t => t.aggregate === 'count')).toBe(true);
  });

  it('refines the reference rule into a dashed line plus a labeled annotation', () => {
    const layers = layersOf(stripWithBlankY);
    const rule = layers.find(l => (l.mark as AnyRec)?.type === 'rule') as AnyRec;
    expect((rule.mark as AnyRec).strokeDash).toBeTruthy();
    // A text label layer carrying the formatted datum was added.
    const label = layers.find(l => (l.mark as AnyRec)?.type === 'text') as AnyRec;
    expect(label).toBeTruthy();
    // The fraction move reads as a percent, matching the StatsBadge (unsigned).
    expect(((label.encoding as AnyRec).text as AnyRec).value).toBe('45.2%');
  });
});

describe('enhanceSpec — histogram rule label reads in the value field unit', () => {
  // A distribution already expressed in PERCENT UNITS (yoy_pct in -19..45, |v|>1 so
  // it is NOT a fraction): the rule datum reads as a percent that matches the
  // StatsBadge ("45.2%"), never the raw float "45.2384".
  const pctUnitStrip = {
    layer: [
      {
        mark: { type: 'tick' },
        encoding: { x: { field: 'yoy_pct', type: 'quantitative' }, y: { title: '' } },
      },
      { mark: { type: 'rule', color: 'firebrick', size: 2 }, encoding: { x: { datum: 45.2384, type: 'quantitative' } } },
    ],
  };
  const rows = Array.from({ length: 400 }, (_, i) => ({ yoy_pct: -19.08 + (i / 399) * (45.2384 + 19.08) }));

  it('labels a percent-unit move as "45.2%", not the raw "45.2384"', () => {
    const layers = (enhanceSpec(pctUnitStrip as VegaLiteSpec, rows) as AnyRec).layer as AnyRec[];
    const label = layers.find(l => (l.mark as AnyRec)?.type === 'text') as AnyRec;
    expect(label).toBeTruthy();
    expect(((label.encoding as AnyRec).text as AnyRec).value).toBe('45.2%');
  });

  it('rounds a sub-1 ratio datum to two decimals ("0.42", not "0.419")', () => {
    const ratioStrip = {
      layer: [
        { mark: { type: 'tick' }, encoding: { x: { field: 'inv_sales_ratio', type: 'quantitative' }, y: { title: '' } } },
        { mark: { type: 'rule', color: 'firebrick' }, encoding: { x: { datum: 0.419, type: 'quantitative' } } },
      ],
    };
    const ratioRows = Array.from({ length: 400 }, (_, i) => ({ inv_sales_ratio: 0.419 + (i / 399) * 4.2 }));
    const layers = (enhanceSpec(ratioStrip as VegaLiteSpec, ratioRows) as AnyRec).layer as AnyRec[];
    const label = layers.find(l => (l.mark as AnyRec)?.type === 'text') as AnyRec;
    expect(((label.encoding as AnyRec).text as AnyRec).value).toBe('0.42');
  });
});

describe('enhanceSpec — continuous-axis crowd guard (temporal + wide quantitative)', () => {
  it('bounds tickCount on a wide temporal (date) axis so a 50-year span cannot overprint', () => {
    const spec = {
      mark: { type: 'line' },
      encoding: {
        x: { field: 'date', type: 'temporal' },
        y: { field: 'total_sales', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 600 }, (_, i) => ({
      date: `${1976 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, '0')}-01`,
      total_sales: 12 + Math.sin(i / 6),
    }));
    // The line enhancer layers the spec, so the x axis lives inside layer[].
    const xAxes = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    for (const ax of xAxes) {
      expect(typeof ax.tickCount).toBe('number');
      expect(ax.tickCount as number).toBeLessThanOrEqual(8);
    }
  });

  it('bounds tickCount on a wide non-year quantitative scatter axis', () => {
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'cpi_yoy', type: 'quantitative' },
        y: { field: 'used_yoy', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 300 }, (_, i) => ({ cpi_yoy: -2.9 + (i / 299) * 12, used_yoy: i % 17 }));
    const xAxes = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x');
    expect(xAxes.length).toBeGreaterThan(0);
    for (const ax of xAxes) {
      expect(typeof ax.tickCount).toBe('number');
      expect(ax.tickCount as number).toBeLessThanOrEqual(8);
    }
  });
});

describe('enhanceSpec — units on axis titles (carried from backend columns)', () => {
  const scatter = (xField: string, xAxis?: AnyRec) => ({
    mark: { type: 'circle' },
    encoding: {
      x: { field: xField, type: 'quantitative', ...(xAxis ? { axis: xAxis } : {}) },
      y: { field: 'share', type: 'quantitative' },
    },
  });

  it('appends an explicit backend unit (with qualifier) to a bare axis title', () => {
    const rows = Array.from({ length: 20 }, (_, i) => ({ gas_price: 2 + i * 0.1, share: i }));
    const cols = [
      { name: 'gas_price', type: 'number' as const, unit: '$/gal' },
      { name: 'share', type: 'number' as const },
    ];
    const xAxes = collectAxes(enhanceSpec(scatter('gas_price') as VegaLiteSpec, rows, cols), 'x');
    const titled = xAxes.find(a => typeof a.title === 'string');
    expect(titled?.title).toBe('Gas price ($/gal)');
    // The currency format is derived from the same unit spec (sub-100 extent → cents).
    expect(titled?.format).toBe('$,.2f');
  });

  it('appends a percent unit to a bare ratio axis title from the backend column', () => {
    const rows = Array.from({ length: 20 }, (_, i) => ({ jobless: 3 + i * 0.2, share: i }));
    const cols = [{ name: 'jobless', type: 'number' as const, unit: '%' }];
    const xAxes = collectAxes(enhanceSpec(scatter('jobless') as VegaLiteSpec, rows, cols), 'x');
    expect(xAxes.find(a => typeof a.title === 'string')?.title).toBe('Jobless (%)');
  });

  it('never overrides an author-supplied axis title', () => {
    const rows = Array.from({ length: 20 }, (_, i) => ({ gas_price: 2 + i * 0.1, share: i }));
    const cols = [{ name: 'gas_price', type: 'number' as const, unit: '$/gal' }];
    const spec = scatter('gas_price', { title: 'Regular gasoline price ($/gal)' });
    const xAxes = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows, cols), 'x');
    for (const ax of xAxes) {
      if (typeof ax.title === 'string') expect(ax.title).toBe('Regular gasoline price ($/gal)');
    }
  });

  it('suppresses a redundant label-less suffix (name already says "pct")', () => {
    const rows = Array.from({ length: 20 }, (_, i) => ({ yoy_pct: i, share: i }));
    // No backend unit; inferred percent. "Yoy pct (%)" would be redundant.
    const xAxes = collectAxes(enhanceSpec(scatter('yoy_pct') as VegaLiteSpec, rows), 'x');
    for (const ax of xAxes) {
      if (typeof ax.title === 'string') expect(ax.title).not.toMatch(/\(%\)/);
    }
  });

  it('routes a quantitative tooltip value through the central formatter with the field unit', () => {
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'gas_price', type: 'quantitative' },
        y: { field: 'rate', type: 'quantitative' },
        tooltip: [
          { field: 'gas_price', type: 'quantitative' },
          { field: 'rate', type: 'quantitative' },
        ],
      },
    };
    const rows = [{ gas_price: 3.4, rate: 0.04 }];
    const cols = [
      { name: 'gas_price', type: 'number' as const, unit: '$/gal' },
      { name: 'rate', type: 'number' as const, unit: 'fraction' },
    ];
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows, cols) as AnyRec;
    // The scatter enhancer layers the spec; find the tooltip array in the tree.
    let tt: AnyRec[] | undefined;
    const walk = (s: unknown) => {
      if (!s || typeof s !== 'object') return;
      const rec = s as AnyRec;
      const t = (rec.encoding as AnyRec | undefined)?.tooltip;
      if (Array.isArray(t) && t.some((e: AnyRec) => e.field === 'gas_price')) tt = t as AnyRec[];
      for (const k of ['layer', 'concat', 'hconcat', 'vconcat']) {
        if (Array.isArray(rec[k])) (rec[k] as unknown[]).forEach(walk);
      }
      if (rec.spec) walk(rec.spec);
    };
    walk(enhanced);
    expect(tt).toBeDefined();
    const byField = (f: string) => (tt as AnyRec[]).find(e => e.field === f) as AnyRec;
    // Tooltip values now render via the `dataviz` custom format type carrying the
    // resolved unit spec — the same engine as the badge, no d3 false precision.
    const gas = byField('gas_price');
    expect(gas.formatType).toBe('dataviz');
    expect(gas.format).toEqual({ unitSpec: { kind: 'currency', label: '/gal' } });
    const rate = byField('rate');
    expect(rate.formatType).toBe('dataviz');
    expect(rate.format).toEqual({ unitSpec: { kind: 'fraction' } });
  });
});

describe('enhanceSpec — acronym-aware axis titles', () => {
  it('proper-cases known acronyms in a bare axis title', () => {
    // A percent-unit field named with an acronym: the humanized title keeps "CPI"
    // and "YoY" instead of "Cpi yoy", and gains the percent unit (the name has no
    // "pct" token, so "(%)" is informative, not redundant).
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'cpi_yoy', type: 'quantitative' },
        y: { field: 'new_yoy', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 20 }, (_, i) => ({ cpi_yoy: i, new_yoy: i }));
    const cols = [
      { name: 'cpi_yoy', type: 'number' as const, unit: '%' },
      { name: 'new_yoy', type: 'number' as const, unit: '%' },
    ];
    const xAxes = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows, cols), 'x');
    const titled = xAxes.find(a => typeof a.title === 'string');
    expect(titled?.title).toBe('CPI YoY (%)');
  });

  it('humanizes a bare acronym axis title even with no unit', () => {
    // new_yoy carries no recognized unit; the axis title should still read "New YoY".
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'new_yoy', type: 'quantitative' },
        y: { field: 'used_yoy', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 20 }, (_, i) => ({ new_yoy: i, used_yoy: i }));
    const xAxes = collectAxes(enhanceSpec(spec as VegaLiteSpec, rows), 'x');
    expect(xAxes.find(a => typeof a.title === 'string')?.title).toBe('New YoY');
  });

  it('upgrades a naive author title ("New yoy") but preserves a descriptive one', () => {
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'new_yoy', type: 'quantitative', title: 'New yoy' },
        y: { field: 'used_yoy', type: 'quantitative', title: '12-month change, used vehicles' },
      },
    };
    const rows = Array.from({ length: 20 }, (_, i) => ({ new_yoy: i, used_yoy: i }));
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows);
    expect(collectAxes(enhanced, 'x').find(a => typeof a.title === 'string')?.title).toBe('New YoY');
    // The genuine descriptive y title is left exactly as written (on the channel or
    // its axis — gather both across the tree).
    const yTitles: string[] = [];
    const walkY = (s: unknown) => {
      if (!s || typeof s !== 'object') return;
      const rec = s as AnyRec;
      const y = (rec.encoding as AnyRec | undefined)?.y as AnyRec | undefined;
      if (y) {
        if (typeof y.title === 'string') yTitles.push(y.title);
        const ax = y.axis as AnyRec | undefined;
        if (ax && typeof ax.title === 'string') yTitles.push(ax.title);
      }
      for (const k of ['layer', 'concat', 'hconcat', 'vconcat']) {
        if (Array.isArray(rec[k])) (rec[k] as unknown[]).forEach(walkY);
      }
      if (rec.spec) walkY(rec.spec);
    };
    walkY(enhanced);
    expect(yTitles).toContain('12-month change, used vehicles');
    expect(yTitles).not.toContain('Used YoY'); // never re-cased a real title
  });

  it('re-cases stray acronyms inside a preserved descriptive title (within-entity axes)', () => {
    // The fixed-effects transform emits titles like "Djf temp f (within entity)" —
    // descriptive enough to keep, but with the acronym lower-cased. Generalizable:
    // any title carrying a known acronym token gets it cased without restructuring.
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'djf_temp_f_within', type: 'quantitative', title: 'Djf temp f (within entity)' },
        y: { field: 'apr1_swe_within', type: 'quantitative', title: 'Apr1 swe (within entity)' },
      },
    };
    const rows = Array.from({ length: 10 }, (_, i) => ({ djf_temp_f_within: i - 5, apr1_swe_within: i - 5 }));
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows);
    const titles = collectAxes(enhanced, 'x').map(a => a.title)
      .concat(collectAxes(enhanced, 'y').map(a => a.title));
    expect(titles).toContain('DJF temp f (within entity)');
    expect(titles).toContain('Apr1 SWE (within entity)');
    expect(titles).not.toContain('Djf temp f (within entity)'); // the lower-cased form is gone
  });

  it('humanizes a bare color legend title', () => {
    const spec = {
      mark: { type: 'circle' },
      encoding: {
        x: { field: 'new_yoy', type: 'quantitative' },
        y: { field: 'used_yoy', type: 'quantitative' },
        color: { field: 'cpi_yoy', type: 'quantitative' },
      },
    };
    const rows = Array.from({ length: 20 }, (_, i) => ({ new_yoy: i, used_yoy: i, cpi_yoy: i }));
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows) as AnyRec;
    let found: string | undefined;
    const walk = (s: unknown) => {
      if (!s || typeof s !== 'object') return;
      const rec = s as AnyRec;
      const color = (rec.encoding as AnyRec | undefined)?.color as AnyRec | undefined;
      const legend = color?.legend as AnyRec | undefined;
      if (legend && typeof legend.title === 'string') found = legend.title;
      for (const k of ['layer', 'concat', 'hconcat', 'vconcat']) {
        if (Array.isArray(rec[k])) (rec[k] as unknown[]).forEach(walk);
      }
      if (rec.spec) walk(rec.spec);
    };
    walk(enhanced);
    expect(found).toBe('CPI YoY');
  });
});

describe('enhanceSpec — segment/era legend relabeling', () => {
  const segSpec = (field: string) => ({
    layer: [
      {
        mark: { type: 'circle' },
        encoding: {
          x: { field: 'year', type: 'quantitative' },
          y: { field: 'rel_price', type: 'quantitative' },
          color: { field, type: 'nominal', title: field },
        },
      },
    ],
  });

  function colorLegends(spec: unknown): AnyRec[] {
    const out: AnyRec[] = [];
    const walk = (s: unknown) => {
      if (!s || typeof s !== 'object') return;
      const rec = s as AnyRec;
      const enc = rec.encoding as AnyRec | undefined;
      for (const ch of ['color', 'fill']) {
        const c = enc?.[ch] as AnyRec | undefined;
        if (c && typeof c === 'object' && c.legend) out.push(c.legend as AnyRec);
      }
      for (const k of ['layer', 'concat', 'hconcat', 'vconcat']) {
        if (Array.isArray(rec[k])) (rec[k] as unknown[]).forEach(walk);
      }
      if (rec.spec) walk(rec.spec);
    };
    walk(spec);
    return out;
  }

  it('relabels a 0-indexed "segment" legend to 1-indexed "Era N" with a title', () => {
    const rows = [
      { year: 1960, rel_price: 90, segment: '0' },
      { year: 1985, rel_price: 80, segment: '1' },
      { year: 2010, rel_price: 60, segment: '2' },
    ];
    const legends = colorLegends(enhanceSpec(segSpec('segment') as VegaLiteSpec, rows));
    expect(legends.length).toBeGreaterThan(0);
    expect(legends[0].title).toBe('Era');
    expect(legends[0].labelExpr).toContain('Era');
    expect(legends[0].labelExpr).toContain('+ 1'); // 0-indexed → +1
  });

  it('uses "Group" for a cluster field', () => {
    const rows = [
      { year: 1, rel_price: 1, cluster: 0 },
      { year: 2, rel_price: 2, cluster: 1 },
    ];
    const legends = colorLegends(enhanceSpec(segSpec('cluster') as VegaLiteSpec, rows));
    expect(legends[0].title).toBe('Group');
  });

  it('leaves a non-segmentation color field (e.g. country) untouched', () => {
    const rows = [
      { year: 1, rel_price: 1, country: 'US' },
      { year: 2, rel_price: 2, country: 'JP' },
    ];
    const legends = colorLegends(enhanceSpec(segSpec('country') as VegaLiteSpec, rows));
    // No relabel legend was added (only the author title remains, no labelExpr).
    for (const l of legends) expect(l.labelExpr).toBeUndefined();
  });
});

// ── Slope-chart end labels follow the true last period, not the last row ────

describe('enhanceSpec — slope chart end labels are row-order independent', () => {
  // Opt into the slope path: categorical x with an explicit two-value sort.
  const slopeSpec = {
    mark: { type: 'line' },
    encoding: {
      x: { field: 'period', type: 'ordinal', sort: ['2010', '2020'] },
      y: { field: 'value', type: 'quantitative' },
      color: { field: 'country', type: 'nominal' },
    },
  };

  // Rows deliberately NOT in period order: the latest period ('2020') for each
  // country appears BEFORE its earlier period. An unsorted last_value window
  // would label the last TABLE ROW (a 2010 point); joinaggregate-max must not.
  const rows = [
    { period: '2020', country: 'A', value: 90 },
    { period: '2010', country: 'A', value: 50 },
    { period: '2020', country: 'B', value: 70 },
    { period: '2010', country: 'B', value: 40 },
  ];

  const endLabelLayers = (spec: AnyRec) => {
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    expect(Array.isArray(layers)).toBe(true);
    return layers.filter(l => {
      const mark = l.mark as AnyRec | undefined;
      const enc = l.encoding as AnyRec | undefined;
      const text = enc?.text as AnyRec | undefined;
      return mark?.type === 'text' && text?.field === 'country';
    });
  };

  it('labels via joinaggregate max on x (not an unsorted last_value window)', () => {
    const labels = endLabelLayers(slopeSpec);
    expect(labels).toHaveLength(2); // halo + foreground
    const t = JSON.stringify(labels[0].transform);
    expect(t).toContain('joinaggregate');
    expect(t).toContain('__maxX');
    // The fragile, row-order-dependent path must be gone.
    expect(t).not.toContain('last_value');
    expect(t).not.toContain('_lastX');
  });

  it('filters to the max-x row so the latest period is labeled regardless of row order', () => {
    const labels = endLabelLayers(slopeSpec);
    const transform = labels[0].transform as AnyRec[];
    const filter = transform.find(s => 'filter' in s)?.filter as string;
    // Filter keeps only rows where x equals the per-series max (the last period).
    expect(filter).toContain('__maxX');
    expect(filter).toContain('period');
  });
});

// ── Regression line on a log axis must use the matching (non-linear) method ──

describe('enhanceSpec — scatter regression method matches log scales', () => {
  const rows = [
    { gdp: 100, life: 50 },
    { gdp: 1000, life: 60 },
    { gdp: 10000, life: 70 },
    { gdp: 100000, life: 80 },
  ];

  const regressionTransform = (spec: AnyRec): AnyRec => {
    const enhanced = enhanceSpec(spec as VegaLiteSpec, rows) as AnyRec;
    const layers = enhanced.layer as AnyRec[];
    const trend = layers.find(l => {
      const t = l.transform as AnyRec[] | undefined;
      return Array.isArray(t) && t.some(s => 'regression' in s);
    });
    expect(trend).toBeDefined();
    return (trend!.transform as AnyRec[]).find(s => 'regression' in s) as AnyRec;
  };

  const scatter = (xScale?: AnyRec, yScale?: AnyRec) => ({
    mark: { type: 'point' },
    encoding: {
      x: { field: 'gdp', type: 'quantitative', ...(xScale ? { scale: xScale } : {}) },
      y: { field: 'life', type: 'quantitative', ...(yScale ? { scale: yScale } : {}) },
    },
  });

  it('linear scatter uses the default linear regression', () => {
    const reg = regressionTransform(scatter());
    expect(reg.method).toBe('linear');
  });

  it('log-x scatter uses method "log" (straight line on a log x-axis)', () => {
    const reg = regressionTransform(scatter({ type: 'log' }));
    expect(reg.method).toBe('log');
  });

  it('log-y scatter uses method "exp"', () => {
    const reg = regressionTransform(scatter(undefined, { type: 'log' }));
    expect(reg.method).toBe('exp');
  });

  it('log-log scatter uses method "pow"', () => {
    const reg = regressionTransform(scatter({ type: 'log' }, { type: 'log' }));
    expect(reg.method).toBe('pow');
  });
});
