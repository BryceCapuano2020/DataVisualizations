import React from 'react';
import { Link } from 'react-router-dom';
import { site } from '../content/site';

/**
 * Brand primitives for "Throughline".
 *
 * The name's identity is a single hairline rule — the "through-line" — that
 * threads across the layout. These components are the only place that motif and
 * the wordmark lockup are defined, so the masthead, article header, and footer
 * stay consistent. Styling hooks (`.wordmark`, `.through-line`,
 * `.through-divider`, `.kicker`) live in index.css.
 */

type WordmarkSize = 'sm' | 'md' | 'lg';

const SIZE: Record<WordmarkSize, string> = {
  sm: 'text-lg',
  md: 'text-2xl',
  lg: 'text-5xl sm:text-6xl',
};

/**
 * The Throughline wordmark. By default it links home; pass `as="span"` for a
 * non-interactive lockup (e.g. on the home masthead itself). The accent
 * through-line sits just beneath the word as the brand's underscore.
 */
export const Wordmark: React.FC<{
  size?: WordmarkSize;
  as?: 'link' | 'span';
  className?: string;
}> = ({ size = 'md', as = 'link', className = '' }) => {
  const inner = (
    <span className="relative inline-flex flex-col">
      <span className={`wordmark ${SIZE[size]}`}>{site.brand.name}</span>
      {/* The wordmark's own through-line: a hairline drawn under the word, lit
          on the left where the thread "enters". */}
      <span
        aria-hidden
        className="mt-1 h-px w-full"
        style={{
          background:
            'linear-gradient(90deg, var(--throughline) 0%, var(--throughline) 38%, var(--color-surface-border) 38%, var(--color-surface-border) 100%)',
        }}
      />
    </span>
  );

  if (as === 'span') {
    return <span className={className}>{inner}</span>;
  }
  return (
    <Link
      to="/"
      aria-label={site.brand.homeAriaLabel}
      className={`group inline-block focus:outline-none focus-visible:ring-1 focus-visible:ring-accent ${className}`}
    >
      {inner}
    </Link>
  );
};

/**
 * A full-width through-line rule — the masthead/footer divider. The accent
 * segment enters from the left and fades into a hairline across the page.
 */
export const ThroughRule: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div aria-hidden className={`through-line ${className}`} />
);

/**
 * A centered through-line divider with a small accent node — used between
 * article sections to carry the motif through the reading experience.
 */
export const ThroughDivider: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div aria-hidden className={`through-divider ${className}`} />
);
