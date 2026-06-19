import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { VegaEmbed } from 'react-vega';
import type { Result, VisualizationSpec } from 'vega-embed';
import { formatValue } from 'vega-tooltip';
import type { Dataset, VegaLiteSpec, VisualAnnotation } from '../types/story';
import { buildTheme } from './chartTheme';
import { enhanceSpec, usesGeoshape } from './enhanceSpec';
import { annotateSpec } from './annotateSpec';
import { restrictedLoader } from './vegaLoader';
import '../lib/vegaFormat'; // registers the `dataviz` custom format type before any embed compiles

interface ChartProps {
  dataset: Dataset;
  spec: VegaLiteSpec;
  annotations?: VisualAnnotation[];
}

// A multi-series tooltip lists one row per line; matching a row to its line by
// name alone is hard. We prepend each row with a color swatch sampled from the
// LIVE chart's `color` scale, so the swatch is always exactly the line's color.
const swatchHtml = (color: string) =>
  `<span style="display:inline-block;width:9px;height:9px;border-radius:2px;` +
  `margin-right:7px;background:${color};vertical-align:middle"></span>`;

export const Chart: React.FC<ChartProps> = ({ dataset, spec, annotations }) => {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  // series value -> rendered color, sampled from the chart's ordinal `color`
  // scale after embed. Mutable ref so the (stable-identity) tooltip formatter
  // reads the latest mapping at hover time without forcing a re-embed.
  const colorMapRef = useRef<Map<string, string>>(new Map());

  const handleEmbed = useCallback((result: Result) => {
    const map = new Map<string, string>();
    try {
      // Only categorical (ordinal) color scales map a series NAME to a color;
      // a continuous/choropleth color scale has no per-series swatch to show.
      const scale = result.view.scale('color') as
        | (((v: unknown) => unknown) & { type?: string; domain?: () => unknown[] })
        | undefined;
      if (scale && scale.type === 'ordinal' && typeof scale.domain === 'function') {
        for (const d of scale.domain()) {
          const c = scale(d);
          if (typeof c === 'string') map.set(String(d), c);
        }
      }
    } catch {
      /* chart has no color scale — leave the map empty (no swatches) */
    }
    colorMapRef.current = map;
  }, []);

  // Custom tooltip renderer: same table vega-tooltip builds, but each row whose
  // key is a known series gets a leading color swatch. Falls back to the stock
  // formatter for non-object values or charts with no ordinal color scale.
  const formatTooltip = useCallback(
    (value: unknown, valueToHtml: (v: unknown) => string, maxDepth: number, baseURL: string) => {
      const colorMap = colorMapRef.current;
      if (colorMap.size === 0 || value === null || typeof value !== 'object' || Array.isArray(value)) {
        return formatValue(value, valueToHtml, maxDepth, baseURL);
      }
      const { title, ...rest } = value as Record<string, unknown>;
      let content = '';
      if (title) content += `<h2>${valueToHtml(title)}</h2>`;
      const keys = Object.keys(rest);
      if (keys.length === 0) return content || '{}';
      content += '<table>';
      for (const key of keys) {
        let val = rest[key];
        if (val === undefined) continue;
        if (val !== null && typeof val === 'object') val = JSON.stringify(val);
        const color = colorMap.get(key);
        content +=
          `<tr><td class="key">${color ? swatchHtml(color) : ''}${valueToHtml(key)}</td>` +
          `<td class="value">${valueToHtml(val)}</td></tr>`;
      }
      content += '</table>';
      return content;
    },
    [],
  );

  const embedOptions = useMemo(
    () => ({
      actions: false,
      renderer: 'svg' as const,
      tooltip: { theme: 'custom', offsetX: 8, offsetY: 8, formatTooltip },
      loader: restrictedLoader,
    }),
    [formatTooltip],
  );

  // Normalize every line path to a unit length so the CSS draw-on (dasharray:1)
  // spans the whole stroke no matter its real pixel length — without this a long,
  // jagged series exceeds the fixed dash and its tail stays hidden ("blocked off").
  // Re-stamp on every Vega re-render (resize rebuilds the SVG paths) via a
  // MutationObserver; it watches childList only, so our attribute writes don't recurse.
  useEffect(() => {
    const host = wrapRef.current;
    if (!host) return;
    const stamp = () => {
      host.querySelectorAll<SVGPathElement>('.mark-line path').forEach(p => {
        if (p.getAttribute('pathLength') !== '1') p.setAttribute('pathLength', '1');
      });
    };
    stamp();
    const obs = new MutationObserver(stamp);
    obs.observe(host, { childList: true, subtree: true });
    return () => obs.disconnect();
  }, []);

  // Reveal + run the SVG entrance animations once the chart scrolls into view.
  // A timeout safety net guarantees the chart is never left hidden if it sits
  // below the fold and is never scrolled to (or IntersectionObserver is absent).
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const reveal = () => setVisible(true);

    const fallback = window.setTimeout(reveal, 1800);

    if (typeof IntersectionObserver === 'undefined') {
      return () => window.clearTimeout(fallback);
    }
    const obs = new IntersectionObserver(
      entries => {
        for (const e of entries) {
          if (e.isIntersecting) {
            reveal();
            obs.disconnect();
            break;
          }
        }
      },
      { threshold: 0.2, rootMargin: '0px 0px -8% 0px' },
    );
    obs.observe(el);
    return () => {
      window.clearTimeout(fallback);
      obs.disconnect();
    };
  }, []);

  // Build the fully-hydrated Vega spec. This runs enhanceSpec (which reads every
  // sourced row, potentially thousands per chart) plus annotateSpec + theme merge,
  // so it MUST be memoized — otherwise every parent re-render re-does the whole
  // row-reading transform. `spec` arrives with a fresh object identity each render
  // (VisualBlock derives it via `{ title, ...rest }` spread), so we can't key the
  // memo on `spec` reference. We key on its serialized form instead; `dataset.rows`,
  // `dataset.columns`, and `annotations` come straight from the stable story object,
  // so their reference identity is a sound (and cheap) memo key.
  const specKey = useMemo(() => JSON.stringify(spec), [spec]);
  const hydratedSpec = useMemo<VisualizationSpec>(() => {
    const theme = buildTheme();
    // Pass the sourced rows so enhancers that need to enumerate categories (e.g. the
    // multi-series line's all-values shared tooltip) can read the actual series, and
    // the columns so unit hygiene can read each field's backend-stamped unit.
    const enhanced = enhanceSpec(spec, dataset.rows as Record<string, unknown>[], dataset.columns);
    // Compose literal annotation layers AFTER enhanceSpec, reusing the ORIGINAL
    // spec's x/y field+scale so annotations land on the base chart's axes.
    // Maps (geoshape) have no planar x/y axes, so annotations are skipped there.
    const isMap = usesGeoshape(enhanced as Record<string, unknown>);
    const composed = isMap ? enhanced : annotateSpec(enhanced, spec, annotations);

    // The sourced rows are always exposed to the spec as a named dataset called
    // `source`, so any spec can reference them via { "data": { "name": "source" } }.
    // For ordinary charts we ALSO wire them straight to the top-level view, and
    // override any agent-supplied inline data, so charts only ever render rows from
    // the sourced dataset. For MAPS (geoshape) the top-level `data` is the geometry
    // (a topojson URL), so we leave it intact — the rows reach the map through a
    // lookup transform against the `source` dataset instead.
    return {
      ...composed,
      ...(isMap ? {} : { data: { values: dataset.rows } }),
      datasets: { ...(composed as { datasets?: Record<string, unknown> }).datasets, source: dataset.rows },
      config: {
        ...theme,
        ...(composed.config ?? {}),
        // Vega-Lite only emits a custom `formatType` (our `dataviz`) when this is on.
        customFormatTypes: composed.config?.customFormatTypes ?? true,
        axis: { ...theme.axis, ...(composed.config?.axis ?? {}) },
        title: { ...theme.title, ...(composed.config?.title ?? {}) },
        legend: { ...theme.legend, ...(composed.config?.legend ?? {}) },
      },
    } as VisualizationSpec;
    // `specKey` (the serialized spec) stands in for `spec`'s unstable identity;
    // rows/columns/annotations are referentially stable from the story object.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey, dataset.rows, dataset.columns, annotations]);

  return (
    <div
      ref={wrapRef}
      className={`chart-embed w-full${visible ? ' chart-in' : ''}`}
    >
      <VegaEmbed
        spec={hydratedSpec}
        options={embedOptions}
        onEmbed={handleEmbed}
        style={{ display: 'block', width: '100%' }}
      />
    </div>
  );
};
