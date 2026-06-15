import React, { useEffect, useRef, useState } from 'react';
import { VegaEmbed } from 'react-vega';
import type { VisualizationSpec } from 'vega-embed';
import type { Dataset, VegaLiteSpec, VisualAnnotation } from '../types/story';
import { buildTheme } from './chartTheme';
import { enhanceSpec, usesGeoshape } from './enhanceSpec';
import { annotateSpec } from './annotateSpec';
import { restrictedLoader } from './vegaLoader';

interface ChartProps {
  dataset: Dataset;
  spec: VegaLiteSpec;
  annotations?: VisualAnnotation[];
}

export const Chart: React.FC<ChartProps> = ({ dataset, spec, annotations }) => {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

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

  const theme = buildTheme();
  // Pass the sourced rows so enhancers that need to enumerate categories (e.g. the
  // multi-series line's all-values shared tooltip) can read the actual series.
  const enhanced = enhanceSpec(spec, dataset.rows as Record<string, unknown>[]);
  // Compose literal annotation layers AFTER enhanceSpec, reusing the ORIGINAL
  // spec's x/y field+scale so annotations land on the base chart's axes.
  // Maps (geoshape) have no planar x/y axes, so annotations are skipped there.
  const isMapEarly = usesGeoshape(enhanced as Record<string, unknown>);
  const composed = isMapEarly ? enhanced : annotateSpec(enhanced, spec, annotations);

  // The sourced rows are always exposed to the spec as a named dataset called
  // `source`, so any spec can reference them via { "data": { "name": "source" } }.
  // For ordinary charts we ALSO wire them straight to the top-level view, and
  // override any agent-supplied inline data, so charts only ever render rows from
  // the sourced dataset. For MAPS (geoshape) the top-level `data` is the geometry
  // (a topojson URL), so we leave it intact — the rows reach the map through a
  // lookup transform against the `source` dataset instead.
  const isMap = isMapEarly;
  const hydratedSpec: VisualizationSpec = {
    ...composed,
    ...(isMap ? {} : { data: { values: dataset.rows } }),
    datasets: { ...(composed as { datasets?: Record<string, unknown> }).datasets, source: dataset.rows },
    config: {
      ...theme,
      ...(composed.config ?? {}),
      axis: { ...theme.axis, ...(composed.config?.axis ?? {}) },
      title: { ...theme.title, ...(composed.config?.title ?? {}) },
      legend: { ...theme.legend, ...(composed.config?.legend ?? {}) },
    },
  } as VisualizationSpec;

  return (
    <div
      ref={wrapRef}
      className={`chart-embed w-full${visible ? ' chart-in' : ''}`}
    >
      <VegaEmbed
        spec={hydratedSpec}
        options={{
          actions: false,
          renderer: 'svg',
          tooltip: { theme: 'custom', offsetX: 8, offsetY: 8 },
          loader: restrictedLoader,
        }}
        style={{ display: 'block', width: '100%' }}
      />
    </div>
  );
};
