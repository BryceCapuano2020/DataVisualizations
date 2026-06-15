import React from 'react';
import type { VisualCallout } from '../types/story';

interface StatCalloutProps {
  callout: VisualCallout;
}

/**
 * A "big number" card shown beside a chart. The value is rendered VERBATIM —
 * the agent pre-formats it (e.g. "-62%", "57×", "+1.4°C"), so we never reformat.
 */
export const StatCallout: React.FC<StatCalloutProps> = ({ callout }) => (
  <div className="flex flex-col justify-center rounded-xl border border-surface-border bg-surface-inset px-5 py-6 sm:min-w-[10rem] sm:max-w-[14rem]">
    <span className="font-display text-5xl font-bold leading-none tracking-[-0.02em] text-accent sm:text-[3.4rem]">
      {callout.value}
    </span>
    <span className="mt-3 text-sm font-medium leading-snug text-ink-light">
      {callout.label}
    </span>
    {callout.sublabel && (
      <span className="mt-1.5 text-[12px] leading-snug text-ink-muted">
        {callout.sublabel}
      </span>
    )}
  </div>
);
