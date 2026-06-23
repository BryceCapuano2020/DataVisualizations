import React from 'react';
import { Chart } from './Chart';
import { StatCallout } from './StatCallout';
import { StatsBadge } from './StatsBadge';
import { TamperStudio } from './TamperStudio';
import { resolveVerification } from '../lib/verification';
import { ChainOfCustody } from './ChartSource';
import { ChartErrorBoundary } from './ChartErrorBoundary';
import { usesGeoshape } from './enhanceSpec';
import { resolveTitle } from './resolveTitle';
import { useVerificationMode } from '../context/VerificationMode';
import type { Visual, Dataset } from '../types/story';

interface VisualBlockProps {
  visual: Visual;
  dataset: Dataset;
  /** All story datasets — passed through so ChartSource can trace derived lineage. */
  datasets: Dataset[];
  /** Story slug — keys the heavy-device baked-rejection replay (verdicts.json). Optional. */
  slug?: string;
}

export const VisualBlock: React.FC<VisualBlockProps> = ({ visual, dataset, datasets, slug }) => {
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

  // Interactive-verification seam: mount the tamper studio ONLY for a visual whose stats
  // resolve to a CHEAP, client-recomputable (LIVE) device (correlation / concentration /
  // historical_percentile / period_return) with explicit dataset linkage, and ONLY in
  // verification mode. HEAVY devices (regression / decomposition / eta²) resolve to a
  // certified-offline descriptor instead — no tamper studio; their read-only proof mounts in
  // StatsBadge. `resolveVerification` gates the mount; `enabled` gates the whole layer so the
  // default reading view stays a clean article. Page-level furniture (real-incident,
  // find-the-limit, rigor panel) lives in StoryPage, mounted once per page.
  const { enabled } = useVerificationMode();
  const verification = resolveVerification(visual.stats, datasets);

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
    {visual.stats && (
      <StatsBadge stats={visual.stats} datasets={datasets} slug={slug} visualId={visual.id} />
    )}
    {enabled && visual.stats && verification && verification.mode === 'live' && (
      <TamperStudio stats={visual.stats} dataset={verification.dataset} />
    )}
    <ChainOfCustody visual={visual} dataset={dataset} datasets={datasets} />
  </figure>
  );
};
