import React from 'react';
import { Chart } from './Chart';
import { StatCallout } from './StatCallout';
import { StatsBadge } from './StatsBadge';
import { TamperStudio, pickTamperDataset } from './TamperStudio';
import { RealIncident } from './RealIncident';
import { FindTheLimit } from './FindTheLimit';
import { ChartSource } from './ChartSource';
import { ChartErrorBoundary } from './ChartErrorBoundary';
import { usesGeoshape } from './enhanceSpec';
import { resolveTitle } from './resolveTitle';
import type { Visual, Dataset } from '../types/story';

interface VisualBlockProps {
  visual: Visual;
  dataset: Dataset;
  /** All story datasets — passed through so ChartSource can trace derived lineage. */
  datasets: Dataset[];
}

export const VisualBlock: React.FC<VisualBlockProps> = ({ visual, dataset, datasets }) => {
  const title = resolveTitle(visual);
  // Render the title as a real React heading above the chart; strip it from the
  // spec so Vega doesn't draw a second, in-canvas copy.
  const { title: _specTitle, ...specNoTitle } = visual.vega_lite as Record<string, unknown>;
  const chart = (
    <Chart dataset={dataset} spec={specNoTitle} annotations={visual.annotations} />
  );
  // A map needs the full column width to read — a world map squeezed into the
  // ~420px left beside the callout renders tiny and near-square. So for maps the
  // callout stacks ABOVE a full-width chart; every other chart keeps the callout
  // beside it (where the narrower aspect is fine).
  const isMap = usesGeoshape(visual.vega_lite as Record<string, unknown>);

  // Interactive-verification seam: mount the tamper studio ONLY for a visual whose
  // stats carry a client-recomputable statistic with explicit dataset linkage.
  // `pickTamperDataset` resolves the source dataset (from ALL story datasets) and
  // gates the mount, so it generalizes yet appears only where the recompute is real.
  // Later depths (real-incident, rigor panel, Depth 2/3) plug in here the same way.
  const tamperDataset = pickTamperDataset(visual.stats, datasets);

  return (
  <figure className="my-12 rounded-xl border border-surface-border bg-surface-card px-6 py-7 shadow-[0_1px_0_0_rgba(255,255,255,0.02),0_12px_32px_-16px_rgba(0,0,0,0.7)]">
    {title && (
      <h3 className="mb-4 font-display text-lg font-bold leading-snug text-ink">
        {title}
      </h3>
    )}
    <ChartErrorBoundary visualId={visual.id}>
      {visual.callout ? (
        isMap ? (
          <div className="flex flex-col gap-5">
            <StatCallout callout={visual.callout} />
            {chart}
          </div>
        ) : (
          <div className="flex flex-col gap-6 sm:flex-row sm:items-stretch">
            <div className="sm:order-2 sm:flex-1">{chart}</div>
            <div className="sm:order-1 sm:flex-none">
              <StatCallout callout={visual.callout} />
            </div>
          </div>
        )
      ) : (
        chart
      )}
    </ChartErrorBoundary>
    <figcaption className="mt-5 border-t border-surface-border pt-4 font-serif text-sm italic leading-relaxed text-ink-muted">
      {visual.caption}
    </figcaption>
    {visual.stats && <StatsBadge stats={visual.stats} />}
    {visual.stats && tamperDataset && (
      <TamperStudio stats={visual.stats} dataset={tamperDataset} />
    )}
    {/* The anti-"it's circular" anchor: a real fabrication a real agent shipped,
        sited beside the synthetic slider. Gated to the SAME flagship visual the
        tamper studio mounts on (reusing `tamperDataset` as the resolved gate),
        so the real receipt always appears next to the synthetic demo. */}
    {visual.stats && tamperDataset && <RealIncident />}
    {/* Depth 3 — find-the-limit: the interactive counterpart of the real
        incident. Route the same lie as a badge (recomputed → REJECTED) or as
        prose (nothing to recompute → slips through), surfacing the named prose
        gap. Gated to the SAME flagship visual via the shared `tamperDataset`
        seam, sited after the real-incident anchor it dramatizes. */}
    {visual.stats && tamperDataset && (
      <FindTheLimit stats={visual.stats} dataset={tamperDataset} />
    )}
    <ChartSource visual={visual} dataset={dataset} datasets={datasets} />
  </figure>
  );
};
