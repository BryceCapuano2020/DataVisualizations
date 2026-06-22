import React from 'react';
import { site } from '../content/site';
import { useVerificationMode } from '../context/VerificationMode';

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
  if (!available) return null;

  const copy = site.verificationToggle;
  const title = enabled ? copy.verifyingTitle : copy.readingTitle;
  const line = enabled ? copy.verifyingLine : copy.readingLine;
  const action = enabled ? copy.disable : copy.enable;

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
      <button
        type="button"
        role="switch"
        aria-checked={enabled}
        aria-label={copy.switchLabel}
        data-testid="verification-switch"
        onClick={() => setEnabled(!enabled)}
        className="inline-flex shrink-0 items-center gap-2.5 self-start rounded-full border border-accent/40 bg-surface-card px-3 py-1.5 text-[12px] font-semibold text-accent transition-colors hover:bg-accent/10 sm:self-auto"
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
    </aside>
  );
};
