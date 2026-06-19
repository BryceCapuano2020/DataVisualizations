// geometries — the typed SINGLE SOURCE OF TRUTH for the TopoJSON geometries an
// agent may author a `geoshape` choropleth against. The canonical data lives in
// the sibling `geometries.json` (plain JSON so non-TS consumers — e.g.
// catalog/mapcheck.py — can read it by path); this module just types it and
// exposes the lookups the frontend needs. To add a map, edit geometries.json.

import registry from './geometries.json';

export interface Geometry {
  /** TopoJSON URL the spec's top-level `data.url` points at. */
  url: string;
  /** TopoJSON object name the spec joins on (spec.data.format.feature). */
  feature: string;
  /** The join-key family for this geometry's feature ids. */
  idKey: string;
  /** Human-readable description of the id format (for prompts/catalog). */
  idLabel: string;
  /** Default Vega projection when the agent set none. */
  projection: string;
  /** Default chart height (px) for this geometry. */
  defaultHeight: number;
  /** Whether single-region (single-state county) zoom logic applies. */
  singleStateZoom: boolean;
}

/** Map of geometry id (e.g. "world") → its definition. */
export const GEOMETRIES: Record<string, Geometry> = registry.geometries;

/** Candidate dataset join-key column names, in lookup-priority order. */
export const KEY_CANDIDATES: readonly string[] = registry.keyCandidates;

/** Chart height (px) for a zoomed single-state choropleth. */
export const SINGLE_STATE_HEIGHT: number = registry.singleStateHeight;

/** Distinct hostnames referenced by registry geometry urls. */
export function geometryHosts(): Set<string> {
  const hosts = new Set<string>();
  for (const g of Object.values(GEOMETRIES)) {
    try {
      hosts.add(new URL(g.url).hostname);
    } catch {
      // A malformed url in the registry shouldn't crash callers — skip it.
    }
  }
  return hosts;
}

// Resolve a geoshape spec to its registry entry: prefer an exact url match
// (authoritative), else fall back to the topojson feature name. Returns
// undefined for an unknown/unmatched geometry so callers keep legacy behavior.
export function matchGeometry(spec: unknown): Geometry | undefined {
  if (!spec || typeof spec !== 'object') return undefined;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const data = (spec as any).data;
  const url: unknown = data?.url;
  const feature: unknown = data?.format?.feature;
  const entries = Object.values(GEOMETRIES);
  if (typeof url === 'string') {
    const byUrl = entries.find(g => g.url === url);
    if (byUrl) return byUrl;
  }
  if (typeof feature === 'string') {
    return entries.find(g => g.feature === feature);
  }
  return undefined;
}
