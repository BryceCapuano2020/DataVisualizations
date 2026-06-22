/**
 * Tests for the VerificationToggle — the reader-facing reading↔verification switch.
 *
 * Load-bearing properties: it is a real ARIA switch reflecting `enabled`, it flips
 * the mode, and it is self-gated — shown ONLY when the story has verifiable content
 * (`available`).
 */

import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { VerificationToggle } from '../components/VerificationToggle';
import { VerificationModeProvider } from '../context/VerificationMode';
import { site } from '../content/site';

function renderToggle(available: boolean, entry = '/story/x') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <VerificationModeProvider available={available}>
        <VerificationToggle />
      </VerificationModeProvider>
    </MemoryRouter>,
  );
}

describe('VerificationToggle', () => {
  beforeEach(() => localStorage.clear());

  it('renders nothing when the story has no verifiable content', () => {
    const { container } = renderToggle(false);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders an ARIA switch reflecting the disabled state by default', () => {
    renderToggle(true);
    const sw = screen.getByRole('switch', { name: site.verificationToggle.switchLabel });
    expect(sw).toHaveAttribute('aria-checked', 'false');
    // Reading-mode CTA copy is present.
    expect(screen.getByText(site.verificationToggle.readingTitle + '.')).toBeInTheDocument();
    expect(screen.getByText(site.verificationToggle.enable)).toBeInTheDocument();
  });

  it('flips into verification mode on click (aria-checked + back-to-reading copy)', () => {
    renderToggle(true);
    const sw = screen.getByRole('switch');
    fireEvent.click(sw);
    expect(sw).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByText(site.verificationToggle.disable)).toBeInTheDocument();
  });

  it('opens already checked when deep-linked via ?verify=1', () => {
    renderToggle(true, '/story/x?verify=1');
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true');
  });

  it('shows the share affordance only in verification mode', () => {
    renderToggle(true);
    // Reading mode: no share button.
    expect(screen.queryByTestId('verification-share')).toBeNull();
    fireEvent.click(screen.getByRole('switch'));
    // Verification mode: share button appears.
    expect(screen.getByTestId('verification-share')).toBeInTheDocument();
  });

  it('copies the current URL with ?verify=1 forced on', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    renderToggle(true, '/story/x?verify=1');
    fireEvent.click(screen.getByTestId('verification-share'));

    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    const copied = writeText.mock.calls[0][0] as string;
    expect(copied).toMatch(/[?&]verify=1\b/);
    // Confirmation copy swaps in.
    expect(await screen.findByText(site.verificationToggle.shareCopied)).toBeInTheDocument();
  });
});
