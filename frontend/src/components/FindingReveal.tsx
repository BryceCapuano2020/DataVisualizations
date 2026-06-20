import React from 'react';

interface FindingRevealProps {
  finding?: string;
  expectation?: string;
  /**
   * 'flip' (default) = the classic expectation→reveal negation: the prior is
   * struck through and the finding lands as the emphasized payoff. 'structure' =
   * a structure-first story whose prior is a flat/complementary view, not a wrong
   * belief — present it as muted context, NOT struck, with the finding adding
   * texture rather than overturning it.
   */
  variant?: 'flip' | 'structure';
}

/**
 * Expectation → reveal treatment, shown near the top of a story (after the dek).
 * The reveal is carried by typography alone — no verbal labels: in 'flip' mode
 * the naive `expectation` is muted/struck and the `finding` lands emphasized; in
 * 'structure' mode the expectation is the muted "flat view" the finding adds
 * structure to (no strike). If only `finding` is present, it stands alone as a
 * lede callout.
 */
export const FindingReveal: React.FC<FindingRevealProps> = ({
  finding,
  expectation,
  variant = 'flip',
}) => {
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

  const isStructure = variant === 'structure';

  return (
    <aside className="mb-12 rounded-xl border border-surface-border bg-surface-raised px-6 py-7 sm:px-8 sm:py-8">
      {expectation && (
        <div className="mb-5">
          <p
            className={
              isStructure
                ? 'font-serif text-lg leading-relaxed text-ink-muted'
                : 'font-serif text-lg leading-relaxed text-ink-muted line-through decoration-ink-muted/40 decoration-1'
            }
          >
            {expectation}
          </p>
        </div>
      )}
      {finding && (
        <div className="border-t border-surface-border pt-5">
          <p className="font-display text-2xl font-semibold leading-snug tracking-[-0.01em] text-ink sm:text-[1.8rem]">
            {finding}
          </p>
        </div>
      )}
    </aside>
  );
};
