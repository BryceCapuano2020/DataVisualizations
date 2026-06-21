/**
 * Proof that the demo-data fallback is now UNMISTAKABLE, not silent.
 *
 * The thesis of the project is "recomputed, not trusted" — so when the live API
 * is unreachable and the UI falls back to the bundled example story, a loud
 * caution banner MUST appear. When the API is reachable and serves real data,
 * the banner must be absent. These tests drive both pages through both paths.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import type { Story, StorySummary } from '../types/story';
import exampleStory from '../data/example-story.json';

const listStories = vi.fn();
const getStory = vi.fn();
vi.mock('../api/client', () => ({
  listStories: (...args: unknown[]) => listStories(...args),
  getStory: (...args: unknown[]) => getStory(...args),
}));

import { HomeFeed } from '../pages/HomeFeed';
import { StoryPage } from '../pages/StoryPage';

const BANNER = 'demo-data-banner';

function renderHome() {
  return render(
    <MemoryRouter>
      <HomeFeed />
    </MemoryRouter>,
  );
}

function renderStory(slug: string) {
  return render(
    <MemoryRouter initialEntries={[`/story/${slug}`]}>
      <Routes>
        <Route path="/story/:slug" element={<StoryPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const LIVE_SUMMARY: StorySummary = {
  slug: 'a-real-published-story',
  title: 'A Real Published Story',
  dek: 'Served by a reachable API.',
  topic_tags: ['news'],
  published_at: '2026-06-18T00:00:00Z',
};

describe('DemoDataBanner fallback signalling', () => {
  beforeEach(() => {
    listStories.mockReset();
    getStory.mockReset();
  });

  it('HomeFeed shows the demo banner when the API is unreachable', async () => {
    listStories.mockRejectedValue(new Error('network down'));
    renderHome();
    await waitFor(() => expect(screen.getByTestId(BANNER)).toBeInTheDocument());
    expect(screen.getByText(/Demo data/i)).toBeInTheDocument();
  });

  it('HomeFeed shows NO demo banner when the API serves real data', async () => {
    listStories.mockResolvedValue([LIVE_SUMMARY]);
    renderHome();
    await waitFor(() =>
      expect(screen.getByText('A Real Published Story')).toBeInTheDocument(),
    );
    expect(screen.queryByTestId(BANNER)).not.toBeInTheDocument();
  });

  it('HomeFeed shows NO demo banner for a reachable-but-empty API', async () => {
    listStories.mockResolvedValue([]);
    renderHome();
    await waitFor(() => expect(screen.getByText(/No stories yet/i)).toBeInTheDocument());
    expect(screen.queryByTestId(BANNER)).not.toBeInTheDocument();
  });

  it('StoryPage shows the demo banner when the API is unreachable (example slug)', async () => {
    getStory.mockRejectedValue(new Error('network down'));
    renderStory((exampleStory as Story).slug);
    await waitFor(() => expect(screen.getByTestId(BANNER)).toBeInTheDocument());
    expect(screen.getByText(/Demo data/i)).toBeInTheDocument();
  });

  it('StoryPage shows NO demo banner when the API serves the real story', async () => {
    getStory.mockResolvedValue(exampleStory as Story);
    renderStory((exampleStory as Story).slug);
    await waitFor(() =>
      // The story itself rendered (title present), so we know we hit the live path.
      expect(screen.getAllByText((exampleStory as Story).title).length).toBeGreaterThan(0),
    );
    expect(screen.queryByTestId(BANNER)).not.toBeInTheDocument();
  });
});
