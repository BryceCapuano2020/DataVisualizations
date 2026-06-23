/**
 * Tests for HomeFeed's genre-aware card preview — verifies that:
 *  1. A market-research summary (genre_preview present) renders the as-of badge +
 *     headline instead of the plain dek.
 *  2. A journalist summary (no genre_preview) renders the dek exactly as before,
 *     with no preview strip.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { StorySummary } from '../types/story';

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

describe('HomeFeed landing IA', () => {
  beforeEach(() => {
    listStories.mockReset();
    listStories.mockResolvedValue([]);
  });

  it('renders the acts in order: stakes → spot-the-lie → reframed hero', () => {
    renderFeed();
    // Act 1 stakes quote, Act 2 spot-the-lie labels, and the reframed hero eyebrow.
    expect(screen.getByTestId('stakes-cta')).toBeInTheDocument();
    expect(screen.getByText(/Spot the lie/i)).toBeInTheDocument();
    expect(screen.getByText('How the check works')).toBeInTheDocument();

    // Source order: spot-the-lie precedes the reframed hero (mechanic moved below it).
    const spotTheLie = document.getElementById('spot-the-lie');
    const heroEyebrow = screen.getByText('How the check works');
    expect(spotTheLie).not.toBeNull();
    expect(
      spotTheLie!.compareDocumentPosition(heroEyebrow) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('hands off to the flagship broadband story with verification pre-enabled', () => {
    renderFeed();
    const cta = screen.getByTestId('story-handoff-cta');
    expect(cta).toHaveAttribute(
      'href',
      '/story/broadband-unemployment-by-county?verify=1',
    );
  });
});
