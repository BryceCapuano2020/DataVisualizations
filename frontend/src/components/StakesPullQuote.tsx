import React from 'react';
import { site } from '../content/site';

/**
 * THE STAKES (Act 1) — the landing's emotional hook. Opens on a FABRICATED, causal,
 * consequential pull-quote ("…saw a 23% drop in unemployment") styled as a real published
 * line, then frames it unmistakably as the sourceless claim a generic AI would let you publish.
 * One primary CTA flows into Act 2 (Spot the lie), where the visitor learns to check it.
 *
 * TRUST CONTRACT (load-bearing): the quote is a clearly-labelled DEMO foil — NOT gate output,
 * and nothing here is certified. Its causal overreach is deliberate (Act 5 names it later); the
 * copy never implies the gate certified causation. Pure copy — no data, works fully offline.
 */
/** `embedded` strips the full-bleed section chrome + the scroll-to CTA so the act
    renders as plain panel content inside the demo modal (the modal's Next replaces the CTA). */
export const StakesPullQuote: React.FC<{ embedded?: boolean }> = ({ embedded = false }) => {
  const copy = site.stakes;

  // Smooth-scroll nicety; the real <a href> still works without JS / smooth-scroll libs.
  const onCta = (e: React.MouseEvent<HTMLAnchorElement>): void => {
    const target = document.getElementById('spot-the-lie');
    if (target) {
      e.preventDefault();
      target.scrollIntoView({ behavior: 'smooth' });
    }
  };

  const body = (
    <>
      {/* Eyebrow — suppressed in the modal, where the progress rail already names the act. */}
      {!embedded && (
        <p
          id="stakes-heading"
          className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent"
        >
          {copy.label}
        </p>
      )}

      {/* The pull-quote — the hero of the section. */}
      <blockquote className={`max-w-4xl ${embedded ? '' : 'mt-6'}`}>
        <p className="font-display text-[1.9rem] font-bold leading-[1.12] tracking-[-0.015em] text-ink sm:text-[3rem]">
          <span aria-hidden className="text-accent/50">“</span>
          {copy.quote}
          <span aria-hidden className="text-accent/50">”</span>
        </p>
        <footer className="mt-5 font-serif text-[14px] italic leading-relaxed text-ink-muted sm:text-[15px]">
          {copy.attribution}
        </footer>
      </blockquote>

      {/* The frame line — the invitation to check it. */}
      <p className="mt-8 max-w-2xl font-serif text-[1.05rem] leading-relaxed text-ink-light sm:text-[1.15rem]">
        {copy.frame}
      </p>

      {/* The scroll-to CTA exists only on the standalone page; in the modal Next replaces it. */}
      {!embedded && (
        <a
          href="#spot-the-lie"
          onClick={onCta}
          data-testid="stakes-cta"
          className="mt-7 inline-flex min-h-[44px] w-fit items-center justify-center rounded-md bg-accent px-5 py-2.5 text-[13px] font-bold uppercase tracking-[0.14em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
        >
          {copy.cta}
        </a>
      )}

      <p className={`max-w-2xl text-[11px] italic leading-relaxed text-ink-muted ${embedded ? 'mt-8' : 'mt-6'}`}>
        {copy.note}
      </p>
    </>
  );

  if (embedded) return <div>{body}</div>;

  return (
    <section id="the-stakes" className="border-b border-surface-border" aria-labelledby="stakes-heading">
      <div className="mx-auto w-full max-w-6xl px-5 py-16 sm:px-8 sm:py-24">{body}</div>
    </section>
  );
};
