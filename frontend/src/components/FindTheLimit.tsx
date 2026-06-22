import React, { useMemo, useState } from 'react';
import { site } from '../content/site';
import type { LiveDescriptor, VerificationDevice } from '../lib/verification';

/**
 * FIND-THE-LIMIT — the prose-gap discovery interaction (NORTHSTAR Depth 3).
 *
 * ───────────────────────────────────────────────────────────────────────────
 *  HONESTY CONTRACT (load-bearing — the whole point is to NOT overclaim)
 *  This is the interactive counterpart of the real-incident anchor: it lets a
 *  visitor route the SAME false number through two channels and watch the
 *  outcomes diverge.
 *    • BADGE channel  → a structured number the gate recomputes from the fixed
 *      rows → REJECTED, in the gate's Finding voice.
 *    • PROSE channel  → the identical lie, living only in a sentence. There is
 *      no structured number to recompute, so the gate is SILENT and the lie
 *      PASSES. We say this plainly: it is the boundary, stated not hidden.
 *  Never imply the prose gap is small, solved, or closed — shipping "here is
 *  exactly where I stop working" is the credibility feature.
 * ───────────────────────────────────────────────────────────────────────────
 *
 * STORY-LOCAL: page-level furniture mounted once per story, but the badge-path
 * data is the CURRENT story's first LIVE (client-recomputable) visual — its
 * device, rows, format, and tolerance all flow through a `LiveDescriptor`
 * (`resolveVerification`), never a hardcoded flagship example. When the story
 * has only heavy certified-offline visuals (no live device), the badge path
 * degrades to a generic illustrative example (stated plainly), and the prose-gap
 * teaching point is unchanged.
 *
 * Client-side only — no backend, no model, no global state.
 */

interface FindTheLimitProps {
  /**
   * The current story's first LIVE verification descriptor, or null when the
   * story carries no client-recomputable device (heavy-only) — in which case a
   * generic illustrative example is used.
   */
  descriptor: LiveDescriptor | null;
}

type Channel = 'badge' | 'prose';

/** A generic illustrative correlation example for heavy-only stories (no live device). */
const GENERIC_CERTIFIED = 0.31;
const GENERIC_LABEL = 'r';
const GENERIC_TOLERANCE = 0.02;
const fmtGeneric = (n: number): string =>
  `${n >= 0 ? '+' : '−'}${Math.abs(n).toFixed(2)}`;

/** The badge-path facts FindTheLimit needs, derived from a descriptor or the fallback. */
interface BadgePath {
  device: VerificationDevice | 'generic';
  /** The truth recomputed from the FIXED rows (or the fixed illustrative truth). */
  certified: number;
  /** The single fabricated value routed down both channels — far from truth, clamped. */
  lie: number;
  valueLabel: string;
  format: (n: number) => string;
  tolerance: number;
  /** True when this is the generic fallback (no story-local live device). */
  illustrative: boolean;
}

/** Pick a fabricated value far from the truth, within the device's plausible band. */
function fabricate(certified: number, desc: LiveDescriptor | null): number {
  if (!desc) return certified >= 0 ? -0.95 : 0.95;
  const { min, max } = desc.sliderRange;
  // Push to the opposite far edge of the slider so the badge channel unambiguously rejects.
  const target = certified >= (min + max) / 2 ? min : max;
  return Math.max(min, Math.min(max, target));
}

export const FindTheLimit: React.FC<FindTheLimitProps> = ({ descriptor }) => {
  const copy = site.findTheLimit;
  const [channel, setChannel] = useState<Channel>('badge');

  // Derive the badge path from the live descriptor (story-local) or the generic
  // illustrative fallback (heavy-only stories). Recompute reads the FIXED rows.
  const path = useMemo<BadgePath | null>(() => {
    if (!descriptor) {
      return {
        device: 'generic',
        certified: GENERIC_CERTIFIED,
        lie: fabricate(GENERIC_CERTIFIED, null),
        valueLabel: GENERIC_LABEL,
        format: fmtGeneric,
        tolerance: GENERIC_TOLERANCE,
        illustrative: true,
      };
    }
    const certified = descriptor.recompute();
    if (certified === null) return null; // degenerate — nothing to certify
    return {
      device: descriptor.device,
      certified,
      lie: fabricate(certified, descriptor),
      valueLabel: descriptor.valueLabel,
      format: descriptor.format,
      tolerance: descriptor.tolerance,
      illustrative: false,
    };
  }, [descriptor]);

  if (path === null) return null;

  const fmt = path.format;
  const { certified, lie } = path;
  const delta = Math.abs(lie - certified);
  const tol = path.tolerance.toFixed(2);
  const chip = copy.badgeChipLabels[path.device] ?? copy.badgeChipLabels.generic;

  const isBadge = channel === 'badge';

  return (
    <section
      className="mt-5 rounded-lg border border-surface-border bg-surface-inset px-4 py-4"
      aria-label={copy.label}
      data-testid="find-the-limit"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-surface-border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-ink-light">
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-ink-muted" />
        {copy.label}
      </span>

      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-light">{copy.intro}</p>

      {path.illustrative && (
        <p
          className="mt-2 rounded-md border border-amber-500/40 bg-amber-500/[0.06] px-2.5 py-2 text-[11.5px] leading-relaxed text-ink-muted"
          data-testid="ftl-illustrative-note"
        >
          {copy.illustrativeNote}
        </p>
      )}

      {/* The fixed lie being routed both ways. */}
      <div className="mt-3 flex flex-wrap items-center gap-x-2 text-[12px] text-ink-muted">
        {copy.theLie}&nbsp;
        <span className="font-serif text-[14px] font-semibold tabular-nums text-red-600 line-through decoration-red-600/40">
          {path.valueLabel} = {fmt(lie)}
        </span>
        <span className="text-ink-muted">
          {copy.truthAside}&nbsp;
          <span className="font-serif tabular-nums text-ink-light">
            {path.valueLabel} = {fmt(certified)}
          </span>
        </span>
      </div>

      {/* Two-path channel toggle. */}
      <div
        className="mt-3.5 inline-flex rounded-md border border-surface-border p-0.5"
        role="tablist"
        aria-label={copy.channelGroupLabel}
      >
        {(['badge', 'prose'] as Channel[]).map((c) => {
          const active = channel === c;
          return (
            <button
              key={c}
              type="button"
              role="tab"
              aria-selected={active}
              data-testid={`channel-${c}`}
              onClick={() => setChannel(c)}
              className={`rounded px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.1em] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                active ? 'bg-surface-card text-ink' : 'text-ink-muted hover:text-ink-light'
              }`}
            >
              {c === 'badge' ? copy.asBadge : copy.asProse}
            </button>
          );
        })}
      </div>

      {/* The routed claim, rendered as it would actually ship in each channel. */}
      <div className="mt-3 rounded-md border border-surface-border bg-surface-card px-3.5 py-3">
        {isBadge ? (
          <span className="inline-flex items-center gap-2 rounded-md border border-surface-border px-2.5 py-1 text-[12px]">
            <span className="text-[9px] font-bold uppercase tracking-[0.14em] text-ink-muted">
              {chip}
            </span>
            <span className="font-serif font-semibold tabular-nums text-ink">
              {path.valueLabel} = {fmt(lie)}
            </span>
          </span>
        ) : (
          <p className="font-serif text-[13px] italic leading-relaxed text-ink-light">
            {copy.proseSentence(path.valueLabel, fmt(lie))}
          </p>
        )}
      </div>

      {/* The gate's outcome — opposite by channel. */}
      <div className="mt-3.5" aria-live="polite">
        {isBadge ? (
          <div className="flex flex-col gap-2">
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-red-600 bg-red-600/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-red-600"
              data-testid="ftl-verdict-rejected"
            >
              {copy.rejected}
            </span>
            <p className="font-mono text-[12px] leading-relaxed text-ink-light" data-testid="ftl-finding">
              {copy.rejectedFinding(fmt(lie), fmt(certified), delta.toFixed(2), tol)}
            </p>
            <p className="text-[12px] leading-relaxed text-ink-muted">{copy.badgeExplain}</p>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <span
              className="inline-flex w-fit items-center rounded-md border-2 border-amber-500/70 bg-amber-500/10 px-2.5 py-0.5 text-[13px] font-extrabold uppercase tracking-[0.2em] text-amber-600"
              data-testid="ftl-verdict-slips"
            >
              {copy.slips}
            </span>
            <p className="text-[12px] leading-relaxed text-ink-light" data-testid="ftl-boundary">
              {copy.boundary}
            </p>
          </div>
        )}
      </div>

      <p className="mt-3 border-t border-surface-border pt-2.5 text-[11px] italic leading-relaxed text-ink-muted">
        {copy.footnote}
      </p>
    </section>
  );
};
