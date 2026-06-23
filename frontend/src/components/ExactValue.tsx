import React from 'react';

/**
 * EXACT-VALUE FOLD — a small, accessible "show the exact math" disclosure.
 *
 * The headline reads as plain words ("off by 0.39"); the raw compiler-style line
 * (`stats.pearson_r=… does NOT match … |Δ|=0.30 > tol 0.02`) lives behind this fold
 * so the precise figures stay one click away without crowding the verdict. Built on
 * the native `<details>`/`<summary>` element: keyboard-friendly for free, and the
 * children stay mounted in the DOM even when collapsed (so tests can read them).
 *
 * The summary matches the codebase's other expand affordances (accent, 12px); the
 * default disclosure triangle is hidden in favour of a caret span that rotates open.
 */
export const ExactValue: React.FC<{ summary?: string; children: React.ReactNode }> = ({
  summary = 'Show the exact math',
  children,
}) => (
  <details className="group">
    <summary className="inline-flex w-fit cursor-pointer list-none items-center gap-1 text-[12px] font-semibold text-accent hover:text-accent-strong [&::-webkit-details-marker]:hidden">
      <span aria-hidden className="inline-block w-2.5 text-center transition-transform group-open:rotate-90">
        ▸
      </span>
      {summary}
    </summary>
    <div className="mt-1.5 font-mono text-[12px] leading-relaxed text-ink-light">{children}</div>
  </details>
);
