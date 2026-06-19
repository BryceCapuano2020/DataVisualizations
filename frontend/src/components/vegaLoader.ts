/**
 * vegaLoader — a Vega loader that restricts remote data fetches to an
 * allowlist of known geometry CDNs. Untrusted Vega-Lite specs authored by
 * the agent can contain arbitrary `data.url` values; without this guard,
 * Vega's default loader would fetch them from the reviewer's authenticated
 * browser, enabling SSRF-via-browser.
 *
 * Allowlisted hosts (exact match):
 *   - cdn.jsdelivr.net  — us-atlas and world-atlas topojson bundles
 *   - vega.github.io    — Vega sample datasets referenced in docs/examples
 *
 * Any other remote URL is blocked: the loader rejects with an error so Vega
 * renders an empty map rather than leaking a network request.
 */

import { loader as vegaLoaderFactory } from 'vega';
import type { Loader } from 'vega';
import { geometryHosts } from '../lib/geometries';

/**
 * Hosts that may be fetched by Vega for geometry (topojson) data.
 * Geometry CDN hosts are derived from the canonical registry (geometries.json),
 * so adding a map there allowlists its host automatically. The extra set holds
 * non-geometry hosts (Vega sample datasets in docs/examples) — keep it in sync
 * by hand. To allowlist a new map CDN, add the geometry to the registry.
 */
export const GEOMETRY_HOSTS = new Set<string>([
  ...geometryHosts(),
  'vega.github.io',
]);

/**
 * Return true when the URL is either:
 *  - a relative path (no hostname — will be resolved against the page origin,
 *    which is safe for inlined Vite assets)
 *  - a data: URI (inline, no network)
 *  - on an allowlisted hostname
 */
export function isAllowedUrl(url: string): boolean {
  // Relative paths and data URIs are always fine.
  if (!url.startsWith('http://') && !url.startsWith('https://') && !url.startsWith('//')) {
    return true;
  }
  try {
    // Normalise protocol-relative URLs for URL parsing.
    const normalized = url.startsWith('//') ? 'https:' + url : url;
    const { hostname } = new URL(normalized);
    return GEOMETRY_HOSTS.has(hostname);
  } catch {
    // Unparseable URL — block it.
    return false;
  }
}

/**
 * Build a Vega Loader instance that blocks remote fetches from non-allowlisted
 * hosts. Pass this to `VegaEmbed`'s `options.loader`.
 */
export function buildRestrictedLoader(): Loader {
  const base = vegaLoaderFactory();

  const restrictedLoader: Loader = {
    file: base.file.bind(base),
    http: base.http.bind(base),

    // Override `sanitize` — called before every fetch — to block non-allowlisted
    // remote URLs early. The base `load` calls `this.sanitize` internally, so
    // patching sanitize is sufficient; we also patch `load` for belt-and-suspenders.
    async sanitize(uri, options) {
      if (!isAllowedUrl(uri)) {
        const err = new Error(
          `[vegaLoader] Blocked fetch of non-allowlisted URL: ${uri}`,
        );
        console.error(err.message);
        throw err;
      }
      return base.sanitize(uri, options);
    },

    async load(uri, options) {
      if (!isAllowedUrl(uri)) {
        const err = new Error(
          `[vegaLoader] Blocked fetch of non-allowlisted URL: ${uri}`,
        );
        console.error(err.message);
        throw err;
      }
      return base.load(uri, options);
    },
  };

  return restrictedLoader;
}

/** Singleton restricted loader — created once per page load. */
export const restrictedLoader: Loader = buildRestrictedLoader();
