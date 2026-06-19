/**
 * Registry coverage: a newly-added geometry must propagate to every frontend
 * consumer from its single JSON entry alone (matchGeometry, the host allowlist,
 * and the geoshape enhancer), and adversarial inputs must degrade safely.
 */
import { describe, it, expect } from 'vitest';
import { GEOMETRIES, geometryHosts, matchGeometry, SINGLE_STATE_HEIGHT } from '../lib/geometries';
import { isAllowedUrl, GEOMETRY_HOSTS } from '../components/vegaLoader';
import { enhanceSpec } from '../components/enhanceSpec';
import type { VegaLiteSpec } from '../types/story';

const WORLD_50M = 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-50m.json';
const WORLD_110M = 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json';

const geoSpec = (url: string, feature = 'countries') => ({
  mark: 'geoshape',
  data: { url, format: { type: 'topojson', feature } },
  transform: [{ lookup: 'id', from: { data: { name: 'source' }, key: 'm49', fields: ['v'] } }],
  encoding: { color: { field: 'v', type: 'quantitative' } },
});

describe('geometry registry — a new entry reaches every consumer', () => {
  it('exposes the hi-res world geometry from its JSON entry', () => {
    expect(GEOMETRIES['world-hi']).toBeDefined();
    expect(GEOMETRIES['world-hi'].url).toContain('countries-50m');
    expect(GEOMETRIES['world-hi'].projection).toBe('equalEarth');
    expect(GEOMETRIES['world-hi'].idKey).toBe('m49');
  });

  it('matchGeometry resolves both world geometries by url', () => {
    expect(matchGeometry(geoSpec(WORLD_50M))?.defaultHeight).toBe(360);
    expect(matchGeometry(geoSpec(WORLD_110M))?.idKey).toBe('m49');
  });

  it('the new geometry is allowlisted (same host) without touching vegaLoader', () => {
    expect(geometryHosts().has('cdn.jsdelivr.net')).toBe(true);
    expect(isAllowedUrl(WORLD_50M)).toBe(true);
    // a non-geometry host kept explicitly in the loader survives the registry-derive
    expect(GEOMETRY_HOSTS.has('vega.github.io')).toBe(true);
  });

  it('enhances a hi-res geoshape into a layered map with a projection', () => {
    const out = enhanceSpec(geoSpec(WORLD_50M) as unknown as VegaLiteSpec, [
      { m49: '840', v: 1 },
      { m49: '076', v: 2 },
    ]) as Record<string, unknown>;
    expect(Array.isArray(out.layer)).toBe(true); // grey no-data base + data layer
    expect(out.projection).toBeDefined();
  });

  it('SINGLE_STATE_HEIGHT is sourced from the registry', () => {
    expect(SINGLE_STATE_HEIGHT).toBe(520);
  });
});

describe('geometry registry — adversarial inputs degrade safely', () => {
  it('blocks a geometry fetch from a non-allowlisted host', () => {
    expect(isAllowedUrl('https://evil.example.com/geo.json')).toBe(false);
    expect(isAllowedUrl('https://raw.githubusercontent.com/x/y/z.json')).toBe(false);
  });

  it('an unknown geometry (url not in the registry) still enhances without throwing', () => {
    const out = enhanceSpec(geoSpec('https://cdn.jsdelivr.net/npm/future-atlas@1/regions.json', 'regions') as unknown as VegaLiteSpec, [
      { m49: '840', v: 1 },
    ]) as Record<string, unknown>;
    expect(out).toBeTruthy();
    expect(out.mark ?? out.layer).toBeTruthy(); // a renderable spec, not a crash
  });
});
