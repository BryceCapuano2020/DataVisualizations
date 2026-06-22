/**
 * Tests for the VerificationMode context — the reading↔verification toggle state.
 *
 * Covers the init precedence (URL ?verify=1 → localStorage → default false), the
 * persist-on-change contract, and the unavailable default outside a provider.
 */

import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import {
  VerificationModeProvider,
  useVerificationMode,
} from '../context/VerificationMode';

const STORAGE_KEY = 'throughline:verify-mode';

/** A tiny probe that surfaces the context value + a flip button. */
const Probe: React.FC = () => {
  const { available, enabled, setEnabled } = useVerificationMode();
  return (
    <div>
      <span data-testid="available">{String(available)}</span>
      <span data-testid="enabled">{String(enabled)}</span>
      <button data-testid="flip" onClick={() => setEnabled(!enabled)}>
        flip
      </button>
    </div>
  );
};

function renderAt(entry: string, available = true) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <VerificationModeProvider available={available}>
        <Probe />
      </VerificationModeProvider>
    </MemoryRouter>,
  );
}

describe('VerificationMode context', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('defaults to disabled with no URL param and no stored preference', () => {
    renderAt('/story/x');
    expect(screen.getByTestId('enabled')).toHaveTextContent('false');
  });

  it('initialises enabled from ?verify=1 (deep-link)', () => {
    renderAt('/story/x?verify=1');
    expect(screen.getByTestId('enabled')).toHaveTextContent('true');
  });

  it('initialises enabled from localStorage when no URL param', () => {
    localStorage.setItem(STORAGE_KEY, '1');
    renderAt('/story/x');
    expect(screen.getByTestId('enabled')).toHaveTextContent('true');
  });

  it('persists to localStorage when flipped on, and back off', () => {
    renderAt('/story/x');
    expect(screen.getByTestId('enabled')).toHaveTextContent('false');
    fireEvent.click(screen.getByTestId('flip'));
    expect(screen.getByTestId('enabled')).toHaveTextContent('true');
    expect(localStorage.getItem(STORAGE_KEY)).toBe('1');
    fireEvent.click(screen.getByTestId('flip'));
    expect(screen.getByTestId('enabled')).toHaveTextContent('false');
    expect(localStorage.getItem(STORAGE_KEY)).toBe('0');
  });

  it('a ?verify=1 deep-link persists, so a later reload stays in verification mode', () => {
    renderAt('/story/x?verify=1');
    expect(localStorage.getItem(STORAGE_KEY)).toBe('1');
  });

  it('passes `available` straight through from props', () => {
    renderAt('/story/x', false);
    expect(screen.getByTestId('available')).toHaveTextContent('false');
  });

  it('outside a provider it returns the safe default (unavailable, disabled)', () => {
    render(<Probe />);
    expect(screen.getByTestId('available')).toHaveTextContent('false');
    expect(screen.getByTestId('enabled')).toHaveTextContent('false');
  });
});
