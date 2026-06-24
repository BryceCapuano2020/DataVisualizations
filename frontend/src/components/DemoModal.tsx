import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Modal } from './Modal';
import { site } from '../content/site';
import { StakesPullQuote } from './StakesPullQuote';
import { SpotTheLie } from './SpotTheLie';
import { VerificationHero, HERO_STOP_COUNT } from './VerificationHero';
import { StoryHandoff } from './StoryHandoff';

/**
 * DEMO MODAL — the paginated guided demo, hosted in the native-<dialog> Modal over a dimmed
 * backdrop, ONE act per view. Replaces the old inline scroll + floating DemoTour: the popup IS
 * the guided tour now.
 *
 * SINGLE-NAV RULE (load-bearing): the footer's Back/Next is the ONLY pagination control. The
 * Hero panel's own NavControls are suppressed (embedded mode); instead this modal CONTROLS the
 * hero's walkthrough by flattening its STOPS into the footer — Next on the hero panel steps the
 * hero stop until its last, then advances to the next panel; Back mirrors it. This avoids a
 * double Back/Next on the hero panel.
 */

/** The flagship story, opened with verification mode pre-enabled (?verify=1). */
const FLAGSHIP_STORY = '/story/broadband-unemployment-by-county?verify=1';

/** The hero sits at panel index 2; its last walkthrough stop is HERO_STOP_COUNT − 1. */
const HERO_PANEL = 2;
const HERO_LAST_STOP = HERO_STOP_COUNT - 1;
const PANEL_COUNT = 4;

export const DemoModal: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  const copy = site.demoModal;
  const navigate = useNavigate();

  const [panel, setPanel] = useState(0);
  const [heroStop, setHeroStop] = useState(0); // 0..HERO_LAST_STOP, only meaningful on the hero panel

  // On panel change, move focus into the new panel so keyboard/SR users follow the flow
  // (without fighting the native <dialog> focus). Skip the initial open (panel 0 keeps the
  // dialog's default focus). Scoped to whole-panel changes, not hero sub-steps.
  const panelRef = useRef<HTMLDivElement>(null);
  const firstPanel = useRef(true);
  useEffect(() => {
    if (!open) {
      firstPanel.current = true; // reset so the next open doesn't steal focus on panel 0
      return;
    }
    if (firstPanel.current) {
      firstPanel.current = false;
      return;
    }
    panelRef.current?.focus();
  }, [panel, open]);

  const onHero = panel === HERO_PANEL;
  const isLast = panel === PANEL_COUNT - 1;

  const goNext = (): void => {
    if (isLast) {
      // Terminal CTA: leave the popup and open the real story in verification mode.
      onClose();
      navigate(FLAGSHIP_STORY);
      return;
    }
    if (onHero && heroStop < HERO_LAST_STOP) {
      setHeroStop(heroStop + 1);
      return;
    }
    // Entering the hero panel from the left → start at its first stop.
    if (panel + 1 === HERO_PANEL) setHeroStop(0);
    setPanel(panel + 1);
  };

  const goBack = (): void => {
    if (onHero && heroStop > 0) {
      setHeroStop(heroStop - 1);
      return;
    }
    // Entering the hero panel from the right → land on its last stop.
    if (panel - 1 === HERO_PANEL) setHeroStop(HERO_LAST_STOP);
    setPanel(panel - 1);
  };

  const panels = [
    <StakesPullQuote key="stakes" embedded />,
    <SpotTheLie key="spot" embedded />,
    <VerificationHero key="hero" embedded stopIndex={heroStop} onStopChange={setHeroStop} />,
    <StoryHandoff key="handoff" embedded />,
  ];

  const backDisabled = panel === 0; // Panel 0 (Stakes) has no Back.

  return (
    <Modal open={open} onClose={onClose} ariaLabel={copy.ariaLabel}>
      {/* Progress rail — 4 dots (current filled) + a tiny act label. */}
      <div className="flex items-center gap-3 px-5 pt-5 sm:px-8" aria-live="polite">
        <div className="flex items-center gap-1.5" aria-hidden>
          {Array.from({ length: PANEL_COUNT }).map((_, i) => (
            <span
              key={i}
              className={`h-1.5 w-1.5 rounded-full ${i === panel ? 'bg-accent' : 'bg-surface-border-strong'}`}
            />
          ))}
        </div>
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
          {copy.actOf(panel + 1, PANEL_COUNT)} · {copy.acts[panel]}
        </span>
      </div>

      {/* The single active panel. `min-h` holds the box steady so short acts (Stakes, Handoff)
          don't shrink it below the tall ones (Spot the lie, Hero) — they still scroll within the
          Modal's max-h-[88vh]. Keyed per panel so the cross-fade replays on each step (and focus
          lands here on change); the key excludes heroStop so the scatter never re-animates. */}
      <div
        key={panel}
        ref={panelRef}
        tabIndex={-1}
        className="demo-step-in min-h-[60vh] px-5 py-6 focus:outline-none sm:px-8 sm:py-8"
      >
        {panels[panel]}
      </div>

      {/* Footer — the ONLY pagination control set. */}
      <div className="sticky bottom-0 flex items-center justify-between gap-3 border-t border-surface-border bg-surface-card px-5 py-4 sm:px-8">
        <button
          type="button"
          onClick={goBack}
          disabled={backDisabled}
          data-testid="demo-back"
          className="inline-flex min-h-[44px] items-center justify-center rounded-md border border-surface-border bg-surface-card px-4 py-2 text-[13px] font-bold uppercase tracking-[0.14em] text-ink-light transition-colors hover:border-surface-border-strong hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 disabled:invisible"
        >
          {copy.back}
        </button>
        <button
          type="button"
          onClick={goNext}
          data-testid="demo-next"
          className="inline-flex min-h-[44px] items-center justify-center rounded-md bg-accent px-5 py-2 text-[13px] font-bold uppercase tracking-[0.14em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
        >
          {isLast ? site.landingFlow.handoff.cta : copy.next}
        </button>
      </div>
    </Modal>
  );
};
