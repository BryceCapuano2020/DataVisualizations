import React from 'react';
import { site, type GlossaryKey } from '../content/site';

interface TermProps {
  /** Glossary key — selects the gloss (and the default token when no children). */
  name: GlossaryKey;
  /** The visible token; defaults to the glossary entry's canonical `term`. */
  children?: React.ReactNode;
}

/**
 * Inline jargon token with a dotted underline and an accessible gloss popover.
 * Hover or keyboard-focus reveals the gloss; a click toggles it (touch-friendly).
 * The gloss is always mounted and tied to the trigger via `aria-describedby`, so
 * screen readers and tests can reach it regardless of visual state. Purely
 * additive — changes no numbers, only annotates the token it wraps.
 */
export const Term: React.FC<TermProps> = ({ name, children }) => {
  const entry = site.glossary[name];
  const [open, setOpen] = React.useState(false);
  const id = React.useId();

  return (
    <span className="relative inline-block">
      <button
        type="button"
        aria-describedby={id}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        className="cursor-help border-b border-dotted border-current bg-transparent p-0 align-baseline leading-none text-inherit"
      >
        {children ?? entry.term}
      </button>
      <span
        id={id}
        role="tooltip"
        className={[
          'absolute bottom-full left-1/2 z-10 mb-1.5 w-56 -translate-x-1/2 rounded',
          'border border-surface-border bg-surface-card px-2.5 py-1.5 text-[12px]',
          'font-normal not-italic normal-case leading-relaxed tracking-normal text-ink-muted shadow-md transition-opacity',
          open ? 'opacity-100' : 'pointer-events-none invisible opacity-0',
        ].join(' ')}
      >
        {entry.gloss}
      </span>
    </span>
  );
};
