import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { site } from '../content/site';

/**
 * THE GUIDED TOUR — a thin, self-contained controller that sequences a first-time
 * visitor through the landing's demo acts (stakes → spot-the-lie → mechanic → handoff)
 * with brief narration, scrolling each target into view, then lets them free-explore.
 * The last step points into the full story (Acts 4–6 live on the story page).
 *
 * MOTION CONTRACT (mirrors the hero): when motion is allowed, the tour AUTO-ADVANCES on
 * a timer (~6s/step, ~24s total, well under 90s); under prefers-reduced-motion it never
 * autoplays — the visitor steps manually via "Next". Timers are cleared on unmount, manual
 * Next, exit, and at the end, so nothing leaks. All copy lives in site.tour.
 */

/** Per-step auto-advance interval (ms) — 4 steps × 6s ≈ 24s, comfortably under 90s. */
const STEP_INTERVAL_MS = 6000;

const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export const DemoTour: React.FC = () => {
  const copy = site.tour;
  const steps = copy.steps;
  const total = steps.length;
  const reduced = useMemo(prefersReducedMotion, []);

  const [active, setActive] = useState(false);
  const [step, setStep] = useState(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  // Scroll the active step's target into view whenever it changes (guarded for jsdom).
  useEffect(() => {
    if (!active) return;
    document
      .getElementById(steps[step].targetId)
      ?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }, [active, step, steps]);

  // Auto-advance (motion only). Stops at the last step — never loops.
  useEffect(() => {
    clearTimer();
    if (!active || reduced || step >= total - 1) return;
    timerRef.current = setTimeout(() => setStep((s) => Math.min(s + 1, total - 1)), STEP_INTERVAL_MS);
    return clearTimer;
  }, [active, reduced, step, total, clearTimer]);

  // Always clear on unmount.
  useEffect(() => clearTimer, [clearTimer]);

  const start = useCallback(() => {
    setStep(0);
    setActive(true);
  }, []);

  const exit = useCallback(() => {
    clearTimer();
    setActive(false);
  }, [clearTimer]);

  const onLast = step >= total - 1;
  const advance = useCallback(() => {
    clearTimer();
    if (onLast) exit();
    else setStep((s) => Math.min(s + 1, total - 1));
  }, [clearTimer, exit, onLast, total]);

  if (!active) {
    return (
      <button
        type="button"
        onClick={start}
        data-testid="tour-launch"
        className="fixed bottom-5 right-5 z-50 inline-flex min-h-[44px] items-center justify-center rounded-full bg-accent px-5 py-2.5 text-[12px] font-bold uppercase tracking-[0.12em] text-white shadow-lg transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
      >
        {copy.launch}
      </button>
    );
  }

  return (
    <div
      role="region"
      aria-live="polite"
      aria-label={copy.launch}
      data-testid="tour-caption"
      className="fixed inset-x-0 bottom-0 z-50 border-t border-surface-border bg-surface-raised/95 backdrop-blur shadow-[0_-8px_24px_rgba(0,0,0,0.18)]"
    >
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:gap-5 sm:px-8">
        <div className="flex-1">
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-accent">
            {copy.stepOf(step + 1, total)}
          </p>
          <p className="mt-1.5 font-serif text-[15px] leading-snug text-ink-light">
            {steps[step].text}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={exit}
            data-testid="tour-exit"
            className="inline-flex min-h-[40px] items-center justify-center rounded-md px-3 py-2 text-[12px] font-semibold uppercase tracking-[0.1em] text-ink-muted transition-colors hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {copy.exit}
          </button>
          <button
            type="button"
            onClick={advance}
            data-testid="tour-next"
            className="inline-flex min-h-[40px] items-center justify-center rounded-md bg-accent px-4 py-2 text-[12px] font-bold uppercase tracking-[0.12em] text-white shadow-sm transition-colors hover:bg-accent/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
          >
            {onLast ? copy.done : copy.next}
          </button>
        </div>
      </div>
    </div>
  );
};
