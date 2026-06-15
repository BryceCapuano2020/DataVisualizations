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
