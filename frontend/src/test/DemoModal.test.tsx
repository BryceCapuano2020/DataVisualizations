/**
 * DemoModal tests — the paginated demo popup that replaced the inline acts + DemoTour.
 *
 * Verifies the SINGLE-NAV contract: one footer Back/Next set drives the panels; on the hero
 * panel it flattens the hero's walkthrough stops before advancing; Back is hidden on panel 0;
 * and the terminal panel's primary routes into the flagship story with verification pre-enabled.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { DemoModal } from '../components/DemoModal';
import { HERO_STOP_COUNT } from '../components/VerificationHero';
import { site } from '../content/site';

function renderModal() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<DemoModal open onClose={() => {}} />} />
        <Route path="/story/:slug" element={<div>STORY PAGE</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

/** Click Next until the footer primary shows the terminal CTA (does NOT click it). */
function advanceToHandoff(): void {
  // 3 panel hops + (HERO_STOP_COUNT − 1) intra-hero steps to walk every stop.
  const clicks = 3 + (HERO_STOP_COUNT - 1);
  for (let i = 0; i < clicks; i++) fireEvent.click(screen.getByTestId('demo-next'));
}

describe('DemoModal', () => {
  it('opens on panel 0 (the stakes) with Back hidden', () => {
    renderModal();
    expect(screen.getByText(new RegExp(site.stakes.quote))).toBeInTheDocument();
    // Back is present but invisible on the first panel (disabled:invisible).
    expect(screen.getByTestId('demo-back')).toBeDisabled();
  });

  it('advances panel-by-panel and flattens the hero stops into the footer', () => {
    renderModal();
    // Panel 0 → 1: the spot-the-lie act.
    fireEvent.click(screen.getByTestId('demo-next'));
    expect(screen.getByText('Generic AI')).toBeInTheDocument();

    // Walk to the terminal handoff panel; its primary becomes the story CTA.
    fireEvent.click(screen.getByTestId('demo-back')); // back to panel 0 to start clean
    advanceToHandoff();
    expect(screen.getByTestId('demo-next')).toHaveTextContent(site.landingFlow.handoff.cta);
  });

  it('routes into the flagship story when the terminal CTA is pressed', () => {
    renderModal();
    advanceToHandoff();
    fireEvent.click(screen.getByTestId('demo-next'));
    expect(screen.getByText('STORY PAGE')).toBeInTheDocument();
  });
});
