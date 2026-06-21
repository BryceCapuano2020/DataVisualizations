/**
 * Tests for the canonical geometry registry (geometries.json + geometries.ts)
 * and its two frontend consumers' use of it. The registry is the single source
 * of truth for map geometries, so these guard its shape and the host allowlist.
 */

import { describe, it, expect } from 'vitest';
import {
  GEOMETRIES,
  geometryHosts,
  matchGeometry,
  KEY_CANDIDATES,
  SINGLE_STATE_HEIGHT,
} from '../lib/geometries';
import { isAllowedUrl } from '../components/vegaLoader';

describe('geometry registry', () => {
  it('registers the wired geometries', () => {
    expect(Object.keys(GEOMETRIES).sort()).toEqual(['sf-neighborhoods', 'us-counties', 'us-states', 'world', 'world-hi']);
  });

  it('only us-counties opts into single-state zoom', () => {
    expect(GEOMETRIES['us-counties'].singleStateZoom).toBe(true);
    expect(GEOMETRIES['world'].singleStateZoom).toBe(false);
    expect(GEOMETRIES['us-states'].singleStateZoom).toBe(false);
  });

  it('exposes the key candidates and single-state height', () => {
    expect(KEY_CANDIDATES).toContain('m49');
    expect(KEY_CANDIDATES).toContain('fips');
    expect(SINGLE_STATE_HEIGHT).toBe(520);
  });

  it('geometryHosts includes the jsdelivr CDN', () => {
    expect(geometryHosts().has('cdn.jsdelivr.net')).toBe(true);
  });
});

describe('matchGeometry', () => {
  it('resolves the world entry by its url', () => {
    const spec = { data: { url: GEOMETRIES['world'].url, format: { feature: 'countries' } } };
    expect(matchGeometry(spec)).toBe(GEOMETRIES['world']);
  });

  it('resolves the us-counties entry by its url', () => {
    const spec = { data: { url: GEOMETRIES['us-counties'].url, format: { feature: 'counties' } } };
    expect(matchGeometry(spec)).toBe(GEOMETRIES['us-counties']);
  });

  it('falls back to a feature-name match when the url is unknown', () => {
    const spec = { data: { url: 'https://cdn.jsdelivr.net/npm/other.json', format: { feature: 'counties' } } };
    expect(matchGeometry(spec)).toBe(GEOMETRIES['us-counties']);
  });

  it('returns undefined for an unrecognized geometry', () => {
    expect(matchGeometry({ data: { url: 'https://example.com/x.json' } })).toBeUndefined();
    expect(matchGeometry(null)).toBeUndefined();
  });
});

describe('vegaLoader allowlist derives from the registry', () => {
  it('allows a jsdelivr geometry url', () => {
    expect(isAllowedUrl(GEOMETRIES['world'].url)).toBe(true);
  });

  it('still allows vega.github.io (non-geometry host)', () => {
    expect(isAllowedUrl('https://vega.github.io/vega-datasets/data/cars.json')).toBe(true);
  });

  it('blocks a random host', () => {
    expect(isAllowedUrl('https://evil.example/data.json')).toBe(false);
  });
});
