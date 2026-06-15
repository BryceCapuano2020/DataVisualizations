// Chart theming — single source of truth for how Vega charts read the site
// palette. The palette itself lives as CSS variables in index.css; we read them
// at runtime so charts always track the active scheme.

const FONT_UI = '"Libre Franklin", system-ui, sans-serif';
const FONT_DISPLAY = '"Playfair Display", Georgia, serif';

// Pull a CSS variable off :root. Falls back to a literal for non-browser/SSR.
export function cssVar(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

// Convert a hex color (#rgb / #rrggbb) to an rgba() string at a given alpha.
// Used to build soft gradient fills from a solid series color.
export function hexToRgba(hex: string, alpha: number): string {
  let h = hex.trim().replace('#', '');
  if (h.length === 3) h = h.split('').map(c => c + c).join('');
  const n = parseInt(h, 16);
  if (Number.isNaN(n) || h.length !== 6) return hex; // non-hex (e.g. named) — pass through
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export interface Palette {
  ink: string;
  inkMuted: string;
  border: string;
  accent: string;
  category: string[];
}

export function palette(): Palette {
  const accent = cssVar('--color-accent', '#7ba8ff');
  return {
    ink: cssVar('--color-ink', '#f4f1ea'),
    inkMuted: cssVar('--color-ink-muted', '#888e9c'),
    border: cssVar('--color-surface-border', '#262b36'),
    accent,
    category: [accent, '#5ad1a8', '#e8b75a', '#e8836a', '#b88be0', '#5ac8e8'],
  };
}

// Build the editorial Vega config from the live palette. Recomputed per render
// (cheap) so it always tracks the current scheme.
export function buildTheme() {
  const p = palette();
  return {
    background: 'transparent',
    font: FONT_UI,
    title: {
      font: FONT_DISPLAY,
      fontSize: 17,
      fontWeight: 600,
      color: p.ink,
      anchor: 'start' as const,
      offset: 12,
      subtitleColor: p.inkMuted,
      subtitleFontSize: 12,
    },
    axis: {
      labelFont: FONT_UI,
      labelFontSize: 11,
      labelColor: p.inkMuted,
      labelPadding: 6,
      // Never let tick labels collide. Vega only enables overlap-dropping for
      // some scale types by default; force it everywhere and reserve a minimum
      // gap between kept labels so dense axes (esp. log) stay legible.
      labelOverlap: true,
      labelSeparation: 4,
      titleFont: FONT_UI,
      titleFontSize: 11,
      titleFontWeight: 600 as const,
      titleColor: p.inkMuted,
      titlePadding: 10,
      gridColor: p.border,
      gridOpacity: 0.4,
      gridDash: [2, 4],
      domainColor: p.border,
      tickColor: p.border,
      tickSize: 5,
    },
    legend: {
      labelFont: FONT_UI,
      labelFontSize: 11,
      labelColor: p.inkMuted,
      titleFont: FONT_UI,
      titleFontSize: 11,
      titleColor: p.inkMuted,
      symbolType: 'circle',
    },
    // Facet/small-multiple headers. Without this, Vega falls back to BLACK label
    // and title text, which is invisible on the dark surface (a column-faceted bar
    // rendered its "Low income / Middle income / High income" panel labels and the
    // "Income tier" group title in pure black). Faceted specs skip the per-mark
    // enhancers, so this global config is the only place the colors get set.
    header: {
      labelFont: FONT_UI,
      labelFontSize: 12,
      labelFontWeight: 600 as const,
      labelColor: p.ink,
      titleFont: FONT_UI,
      titleFontSize: 11,
      titleFontWeight: 600 as const,
      titleColor: p.inkMuted,
    },
    range: { category: p.category },
    view: { stroke: 'transparent' },
  };
}
