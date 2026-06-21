import React from 'react';
import { site } from '../content/site';

/**
 * A loud, persistent caution band shown ONLY when the UI is rendering the
 * bundled example story because the live API was unreachable. It deliberately
 * breaks from the brand palette (amber, not the accent orange) so demo data can
 * never be mistaken for real published content — the project's whole thesis is
 * "recomputed, not trusted," and silently showing demo data as if it were live
 * would be a credibility smell.
 *
 * Render it only when a fallback actually occurred; when the API serves real
 * data, render nothing.
 */
export const DemoDataBanner: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div
    role="alert"
    data-testid="demo-data-banner"
    className={`flex items-start gap-2.5 rounded-md border border-amber-500/60 bg-amber-500/10 px-4 py-3 text-sm font-semibold text-amber-200 ${className}`}
  >
    <span aria-hidden className="leading-none">⚠</span>
    <span>{site.demoBanner}</span>
  </div>
);
