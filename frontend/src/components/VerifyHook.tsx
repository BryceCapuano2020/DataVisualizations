import React from 'react';
import type { Story } from '../types/story';
import { site } from '../content/site';
import { pickTamperDataset } from './TamperStudio';

/**
 * VERIFY HOOK — the orienting frame for the <60s read (NORTHSTAR polish:
 * "headline interaction obvious on landing", mobile-first).
 *
 * A cold visitor — usually arriving on a phone via a link — lands on what reads
 * like an ordinary data-journalism article; the interactive "try to fool the
 * gate" hook sits ~40% down the page, past two full charts. This compact band,
 * mounted high in the body, states the premise in one line and points down to
 * the hook so the visitor knows to keep scrolling before they bounce.
 *
 * Gated, not decorative: it renders ONLY when the story actually carries a
 * tamperable visual, resolved through the SAME `pickTamperDataset` seam the
 * tamper studio mounts on — so the promise it makes ("try to fool it below") is
 * always real. Static, client-side only; all prose lives in `site.verifyHook`.
 */
export function storyHasTamperHook(story: Story): boolean {
  return story.visuals.some((v) => pickTamperDataset(v.stats, story.datasets) !== null);
}

export const VerifyHook: React.FC<{ story: Story }> = ({ story }) => {
  if (!storyHasTamperHook(story)) return null;
  const copy = site.verifyHook;
  return (
    <aside
      className="mt-8 flex flex-col gap-2 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5 sm:flex-row sm:items-center sm:gap-3.5"
      aria-label={copy.label}
      data-testid="verify-hook"
    >
      <span className="inline-flex w-fit shrink-0 items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
        {copy.label}
      </span>
      <p className="text-[13px] leading-relaxed text-ink-light">
        {copy.line}{' '}
        <span className="font-semibold text-accent">{copy.cta}</span>
      </p>
    </aside>
  );
};
