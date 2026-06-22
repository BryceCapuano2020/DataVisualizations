import React, { useState } from 'react';
import { site } from '../content/site';
import { useVerificationMode } from '../context/VerificationMode';

/** The current story URL with `?verify=1` forced on — the shareable deep-link. */
function verificationUrl(): string {
  const url = new URL(window.location.href);
  url.searchParams.set('verify', '1');
  return url.toString();
}

/** Copy text to the clipboard, tolerant of a missing/blocked Clipboard API. */
async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * VERIFICATION TOGGLE — the reader-facing reading↔verification switch
 * (genre-agnostic, mobile-first). Reading mode shows a prominent CTA inviting the
 * visitor to "try to fool the gate" (absorbing VerifyHook's old copy/role);
 * verification mode shows a quieter header offering "back to reading".
 *
 * Self-gating: renders nothing unless the story has verifiable content
 * (`available`, from the provider). The control is a real ARIA switch.
 */
export const VerificationToggle: React.FC = () => {
  const { available, enabled, setEnabled } = useVerificationMode();
  const [copied, setCopied] = useState(false);
  if (!available) return null;

  const copy = site.verificationToggle;
  const title = enabled ? copy.verifyingTitle : copy.readingTitle;
  const line = enabled ? copy.verifyingLine : copy.readingLine;
  const action = enabled ? copy.disable : copy.enable;

  const onShare = async (): Promise<void> => {
    if (await copyToClipboard(verificationUrl())) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <aside
      className="mt-8 flex flex-col gap-3 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
      aria-label={copy.label}
      data-testid="verification-toggle"
    >
      <div className="flex flex-col gap-1">
        <span className="inline-flex w-fit items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {copy.label}
        </span>
        <p className="text-[13px] leading-relaxed text-ink-light">
          <span className="font-semibold text-ink">{title}.</span> {line}
        </p>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2 self-start sm:self-auto">
        <button
          type="button"
          role="switch"
          aria-checked={enabled}
          aria-label={copy.switchLabel}
          data-testid="verification-switch"
          onClick={() => setEnabled(!enabled)}
          className="inline-flex items-center gap-2.5 rounded-full border border-accent/40 bg-surface-card px-3 py-1.5 text-[12px] font-semibold text-accent transition-colors hover:bg-accent/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          <span
            aria-hidden
            className={`relative inline-block h-4 w-7 rounded-full transition-colors ${
              enabled ? 'bg-accent' : 'bg-surface-border-strong/70'
            }`}
          >
            <span
              className={`absolute top-0.5 h-3 w-3 rounded-full bg-white transition-all ${
                enabled ? 'left-3.5' : 'left-0.5'
              }`}
            />
          </span>
          {action}
        </button>
        {/* Share affordance — only meaningful once in verification mode; copies a
            deep-link that opens THIS story straight into verification mode. */}
        {enabled && (
          <button
            type="button"
            onClick={onShare}
            aria-label={copy.shareLabel}
            data-testid="verification-share"
            className="inline-flex items-center gap-1.5 rounded-full border border-accent/40 bg-surface-card px-3 py-1.5 text-[12px] font-semibold text-accent transition-colors hover:bg-accent/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
          >
            <span aria-live="polite">{copied ? copy.shareCopied : copy.share}</span>
          </button>
        )}
      </div>
    </aside>
  );
};
