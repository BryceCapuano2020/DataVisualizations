import React from 'react';

interface FindingRevealProps {
  finding?: string;
  expectation?: string;
}

/**
 * Expectation → reveal treatment, shown near the top of a story (after the dek).
 * The naive `expectation` is framed muted/struck; the `finding` is the
 * emphasized "Actually: …" payoff in the display serif. If only `finding` is
 * present, it stands alone as a lede callout.
 */
export const FindingReveal: React.FC<FindingRevealProps> = ({ finding, expectation }) => {
  if (!finding && !expectation) return null;

  // Finding-only: a clean lede callout, no expectation framing.
  if (finding && !expectation) {
    return (
      <aside className="mb-12 border-l-2 border-accent pl-6">
        <p className="font-display text-2xl font-semibold leading-snug tracking-[-0.01em] text-ink sm:text-[1.7rem]">
          {finding}
        </p>
      </aside>
    );
  }

  return (
    <aside className="mb-12 rounded-xl border border-surface-border bg-surface-raised px-6 py-7 sm:px-8 sm:py-8">
      {expectation && (
        <div className="mb-5">
          <span className="mb-2 block text-[11px] font-semibold uppercase tracking-[0.18em] text-ink-muted">
            What most people assume
          </span>
          <p className="font-serif text-lg leading-relaxed text-ink-muted line-through decoration-ink-muted/40 decoration-1">
            {expectation}
          </p>
        </div>
      )}
      {finding && (
        <div className="border-t border-surface-border pt-5">
          <span className="mb-2 block text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
            Actually
          </span>
          <p className="font-display text-2xl font-semibold leading-snug tracking-[-0.01em] text-ink sm:text-[1.8rem]">
            {finding}
          </p>
        </div>
      )}
    </aside>
  );
};
