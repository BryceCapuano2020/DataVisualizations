/**
 * Tests for isStructureFirstStory — true when any dataset declares a `cluster`
 * column (typology) OR all of predicted/residual/residual_z (defiers); false
 * for an ordinary correlation/flip story.
 */

import { describe, it, expect } from 'vitest';
import { isStructureFirstStory } from '../pages/storyKind';
import type { Story, Column } from '../types/story';

function storyWithColumns(columns: Column[]): Story {
  return {
    slug: 's',
    title: 't',
    dek: 'd',
    topic_tags: [],
    status: 'published',
    published_at: null,
    datasets: [
      {
        id: 'd1',
        columns,
        rows: [],
        source_url: 'https://example.com',
        publisher: 'x',
        license: 'CC0',
        retrieved_at: '2026-01-01T00:00:00Z',
      },
    ],
    visuals: [],
    articles: [],
  };
}

const num = (name: string): Column => ({ name, type: 'number' });
const str = (name: string): Column => ({ name, type: 'string' });

describe('isStructureFirstStory', () => {
  it('true when a dataset has a cluster column (typology)', () => {
    expect(isStructureFirstStory(storyWithColumns([num('x'), str('cluster')]))).toBe(true);
  });

  it('true when a dataset has all residual columns (defiers)', () => {
    expect(
      isStructureFirstStory(
        storyWithColumns([num('predicted'), num('residual'), num('residual_z'), num('actual')]),
      ),
    ).toBe(true);
  });

  it('false for an ordinary story with only some residual columns', () => {
    expect(
      isStructureFirstStory(storyWithColumns([num('predicted'), num('residual')])),
    ).toBe(false);
  });

  it('false for a plain correlation story', () => {
    expect(isStructureFirstStory(storyWithColumns([num('gdp'), num('life_expectancy')]))).toBe(
      false,
    );
  });
});
