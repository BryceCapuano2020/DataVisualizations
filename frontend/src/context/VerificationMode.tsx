import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';

/**
 * VERIFICATION MODE — reader-facing reading↔verification toggle (genre-agnostic).
 *
 * A story renders in clean READING mode by default; flipping the toggle reveals
 * the interactive verification layer (per-visual tamper studios + page furniture:
 * real-incident, find-the-limit, rigor panel). The toggle itself is shown only
 * when the story carries verifiable content (`available`, supplied by the
 * provider's props — see lib/verification.ts).
 *
 * Initial `enabled` resolves in order: URL `?verify=1` (deep-link) →
 * localStorage → false. Changes persist to localStorage. Client-side only.
 */

const STORAGE_KEY = 'throughline:verify-mode';

export interface VerificationModeValue {
  /** The story has at least one supported interactive treatment. */
  available: boolean;
  /** Whether verification mode is currently on. */
  enabled: boolean;
  /** Flip verification mode on/off (persisted to localStorage). */
  setEnabled: (on: boolean) => void;
}

const VerificationModeContext = createContext<VerificationModeValue>({
  available: false,
  enabled: false,
  setEnabled: () => {},
});

/** Read the persisted preference; tolerant of a missing/blocked localStorage. */
function readStored(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export const VerificationModeProvider: React.FC<{
  /** Computed from the story (storyVerifiableVisuals(story).length > 0). */
  available: boolean;
  children: React.ReactNode;
}> = ({ available, children }) => {
  const [searchParams] = useSearchParams();
  // `?verify=1` deep-links straight into verification mode; else the persisted
  // preference; else off. Computed once at mount — the URL param is a deep-link,
  // not a live binding the toggle has to fight.
  const [enabled, setEnabledState] = useState<boolean>(
    () => searchParams.get('verify') === '1' || readStored(),
  );

  const setEnabled = (on: boolean): void => {
    setEnabledState(on);
    try {
      localStorage.setItem(STORAGE_KEY, on ? '1' : '0');
    } catch {
      /* localStorage unavailable — in-memory toggle still works for the session. */
    }
  };

  // A deep-linked verification mode persists, so a later reload (no `?verify=1`)
  // stays in verification mode — matching the explicit-flip persistence contract.
  useEffect(() => {
    if (enabled && !readStored()) {
      try {
        localStorage.setItem(STORAGE_KEY, '1');
      } catch {
        /* ignore */
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const value = useMemo<VerificationModeValue>(
    () => ({ available, enabled, setEnabled }),
    [available, enabled],
  );

  return (
    <VerificationModeContext.Provider value={value}>
      {children}
    </VerificationModeContext.Provider>
  );
};

/**
 * Read the verification-mode state. Outside a provider it returns a safe default
 * (unavailable, disabled) so a component can gate itself without forcing every
 * test harness to wrap a provider.
 */
export function useVerificationMode(): VerificationModeValue {
  return useContext(VerificationModeContext);
}
