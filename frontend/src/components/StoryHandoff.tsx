import React from 'react';
import { Link } from 'react-router-dom';
import { site } from '../content/site';

/** The flagship story, opened with verification mode pre-enabled (?verify=1). */
const FLAGSHIP_STORY = '/story/broadband-unemployment-by-county?verify=1';

/** Shared page measure — mirrors the landing's editorial container. */
const CONTAINER = 'mx-auto w-full max-w-6xl px-5 sm:px-8';

/**
 * THE HANDOFF — the bridge from the landing's demo mechanic into the real, certified
 * broadband story. After the visitor has seen the gate catch a fabrication on a clean
 * teaching example, this invites them into the genuine published correlation (3,142 U.S.
 * counties) with verification mode already on (Acts 3 tamper / 5 honest-limits / 6
 * chain-of-custody live there). Pure copy + a router Link — works fully offline.
 */
/** `embedded` drops the full-bleed section chrome AND the internal Link CTA — in the demo
    modal the footer's primary owns the terminal "Read the broadband story →" action. */
export const StoryHandoff: React.FC<{ embedded?: boolean }> = ({ embedded = false }) => {
  const copy = site.landingFlow.handoff;

  const body = (
    <div className="max-w-2xl">
      <h2
        id="handoff-heading"
        className="font-display text-[1.9rem] font-bold leading-[1.12] tracking-[-0.015em] text-ink sm:text-[2.4rem]"
      >
        {copy.title}
      </h2>
      <p className="mt-5 font-serif text-[1.05rem] leading-relaxed text-ink-light sm:text-[1.15rem]">
        {copy.body}
      </p>
      {/* The terminal CTA lives only on the standalone page; the modal footer owns it embedded. */}
      {!embedded && (
        <Link
          to={FLAGSHIP_STORY}
          data-testid="story-handoff-cta"
          className="mt-8 inline-flex min-h-[44px] w-fit items-center justify-center rounded-md bg-accent px-5 py-2.5 text-[13px] font-bold uppercase tracking-[0.14em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
        >
          {copy.cta}
        </Link>
      )}
    </div>
  );

  if (embedded) return <div aria-labelledby="handoff-heading">{body}</div>;

  return (
    <section id="story-handoff" className="border-t border-surface-border" aria-labelledby="handoff-heading">
      <div className={`${CONTAINER} py-16 sm:py-20`}>{body}</div>
    </section>
  );
};
