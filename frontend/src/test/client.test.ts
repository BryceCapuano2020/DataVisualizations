/**
 * Tests for the api/client boundary validation. fetch().json() is untrusted
 * `any`; a malformed response (missing top-level fields, or `datasets`/`visuals`
 * not arrays of the minimal shape) must FAIL LOUD with a thrown Error so the
 * page's existing loadError UI surfaces — never silently render an empty story.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { getStory, getDraft, listStories, listDrafts } from '../api/client';
import type { Story } from '../types/story';

function mockFetch(body: unknown, ok = true, status = 200) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok,
      status,
      json: async () => body,
    })),
  );
}

const validStory: Story = {
  slug: 's',
  title: 't',
  dek: 'd',
  topic_tags: [],
  status: 'published',
  published_at: null,
  datasets: [
    {
      id: 'd1',
      columns: [{ name: 'x', type: 'number' }],
      rows: [],
      source_url: 'https://example.com',
      publisher: 'p',
      license: 'CC0',
      retrieved_at: '2026-01-01T00:00:00Z',
    },
  ],
  visuals: [
    { id: 'v1', dataset_id: 'd1', caption: 'c', vega_lite: { mark: 'bar' } },
  ],
  articles: [],
};

beforeEach(() => {
  vi.restoreAllMocks();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe('getStory validation', () => {
  it('returns a well-formed story unchanged', async () => {
    mockFetch(validStory);
    await expect(getStory('s')).resolves.toMatchObject({ slug: 's', title: 't' });
  });

  it('throws on a null/non-object body instead of returning empty', async () => {
    mockFetch(null);
    await expect(getStory('s')).rejects.toThrow(/malformed response/);
  });

  it('throws when datasets is missing (would have silently rendered empty)', async () => {
    const { datasets: _omit, ...noDatasets } = validStory;
    mockFetch(noDatasets);
    await expect(getStory('s')).rejects.toThrow(/`datasets` is not an array/);
  });

  it('throws when visuals is not an array', async () => {
    mockFetch({ ...validStory, visuals: 'nope' });
    await expect(getStory('s')).rejects.toThrow(/`visuals` is not an array/);
  });

  it('throws when a dataset entry is malformed (missing rows)', async () => {
    mockFetch({
      ...validStory,
      datasets: [{ id: 'd1', columns: [] }],
    });
    await expect(getStory('s')).rejects.toThrow(/`datasets` contains a malformed entry/);
  });

  it('throws when a visual entry is malformed (missing vega_lite)', async () => {
    mockFetch({
      ...validStory,
      visuals: [{ id: 'v1', dataset_id: 'd1', caption: 'c' }],
    });
    await expect(getStory('s')).rejects.toThrow(/`visuals` contains a malformed entry/);
  });

  it('throws when top-level title is missing', async () => {
    const { title: _omit, ...noTitle } = validStory;
    mockFetch(noTitle);
    await expect(getStory('s')).rejects.toThrow(/missing string `title`/);
  });
});

describe('getDraft validation', () => {
  it('validates drafts the same way', async () => {
    mockFetch({ ...validStory, datasets: 5 });
    await expect(getDraft('id', 'tok')).rejects.toThrow(/`datasets` is not an array/);
  });

  it('returns a well-formed draft', async () => {
    mockFetch(validStory);
    await expect(getDraft('id', 'tok')).resolves.toMatchObject({ slug: 's' });
  });
});

describe('list endpoint validation', () => {
  it('listStories throws when body is not an array', async () => {
    mockFetch({ not: 'an array' });
    await expect(listStories()).rejects.toThrow(/expected an array of summaries/);
  });

  it('listStories throws when a summary lacks a string slug', async () => {
    mockFetch([{ title: 't' }]);
    await expect(listStories()).rejects.toThrow(/missing string `slug`/);
  });

  it('listStories accepts a valid summary array', async () => {
    mockFetch([{ slug: 's', title: 't', dek: 'd', topic_tags: [], published_at: null }]);
    await expect(listStories()).resolves.toHaveLength(1);
  });

  it('listDrafts throws when a draft lacks a string id', async () => {
    mockFetch([{ slug: 's' }]);
    await expect(listDrafts('tok')).rejects.toThrow(/missing string `id`/);
  });
});
