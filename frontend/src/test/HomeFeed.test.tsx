/**
 * Tests for HomeFeed's genre-aware card preview — verifies that:
 *  1. A market-research summary (genre_preview present) renders the as-of badge +
 *     headline instead of the plain dek.
 *  2. A journalist summary (no genre_preview) renders the dek exactly as before,
 *     with no preview strip.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { StorySummary } from '../types/story';
import { site } from '../content/site';

const listStories = vi.fn();
vi.mock('../api/client', () => ({
  listStories: (...args: unknown[]) => listStories(...args),
}));

import { HomeFeed } from '../pages/HomeFeed';

function renderFeed() {
  return render(
    <MemoryRouter>
      <HomeFeed />
    </MemoryRouter>,
  );
}

const MR: StorySummary = {
  slug: 'sp500-index-explainer',
  title: 'S&P 500 Explainer',
  dek: 'A market-research dek that should be hidden behind the preview.',
  topic_tags: ['markets'],
  published_at: '2026-06-12T21:00:00Z',
  genre_preview: { as_of: '2026-06-12T21:00:00Z', headline: 'S&P 500 — The level series over the window' },
};

const JOURNALIST: StorySummary = {
  slug: 'plain-journalist',
  title: 'A Journalist Story',
  dek: 'The journalist dek that must still render verbatim.',
  topic_tags: ['news'],
  published_at: '2026-06-10T00:00:00Z',
};

describe('HomeFeed genre preview', () => {
  beforeEach(() => {
    listStories.mockReset();
  });

  it('renders the as-of badge + headline for a market-research card', async () => {
    listStories.mockResolvedValue([MR]);
    renderFeed();
    await waitFor(() => expect(screen.getByTestId('genre-preview')).toBeInTheDocument());
    expect(screen.getByText('S&P 500 — The level series over the window')).toBeInTheDocument();
    expect(screen.getByText(/As of/i)).toBeInTheDocument();
    // The dek is suppressed in favor of the preview for the genre card.
    expect(
      screen.queryByText('A market-research dek that should be hidden behind the preview.'),
    ).not.toBeInTheDocument();
  });

  it('renders the dek and no preview strip for a journalist card', async () => {
    listStories.mockResolvedValue([JOURNALIST]);
    renderFeed();
    await waitFor(() =>
      expect(
        screen.getByText('The journalist dek that must still render verbatim.'),
      ).toBeInTheDocument(),
    );
    expect(screen.queryByTestId('genre-preview')).not.toBeInTheDocument();
  });
});

describe('HomeFeed landing band', () => {
  beforeEach(() => {
    listStories.mockReset();
    listStories.mockResolvedValue([]);
  });

  it('renders a calm hero band with one demo launcher and no inline acts', () => {
    renderFeed();
    // The hero band: thesis headline + the single launcher button.
    expect(screen.getByText(site.landingHero.headlineLine2)).toBeInTheDocument();
    expect(screen.getByTestId('demo-open')).toHaveTextContent(site.landingBand.open);

    // The demo is in a popup (a native <dialog>, mounted but closed until launched), not inline.
    expect(screen.getByRole('dialog', { hidden: true })).not.toHaveAttribute('open');
    // The old inline-act ids/CTAs are gone (the acts now live only inside the popup).
    expect(screen.queryByTestId('stakes-cta')).not.toBeInTheDocument();
    expect(document.getElementById('spot-the-lie')).toBeNull();
  });

  it('opens the paginated demo popup on panel 0 (the stakes) when the launcher is pressed', () => {
    renderFeed();
    fireEvent.click(screen.getByTestId('demo-open'));
    // Panel 0 — the stakes pull-quote — and the single footer pagination control.
    expect(screen.getByText(new RegExp(site.stakes.quote))).toBeInTheDocument();
    expect(screen.getByTestId('demo-next')).toBeInTheDocument();
  });
});
