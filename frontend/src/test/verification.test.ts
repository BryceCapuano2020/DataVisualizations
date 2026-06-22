/**
 * Tests for storyVerifiableVisuals — the single extension point deciding which
 * visuals carry a SUPPORTED interactive treatment (today: a recomputable, linked
 * correlation). `available` for the toggle derives from this length > 0.
 */

import { describe, it, expect } from 'vitest';
import { storyVerifiableVisuals } from '../lib/verification';
import type { Story } from '../types/story';

const DATASET = {
  id: 'd1',
  columns: [
    { name: 'a', type: 'number' },
    { name: 'b', type: 'number' },
  ],
  rows: [
    { a: 1, b: 2 },
    { a: 2, b: 1 },
    { a: 3, b: 5 },
  ],
};

const VERIFIABLE = {
  id: 'v1',
  dataset_id: 'd1',
  stats: {
    relationship: 'correlation',
    pearson_r: -0.5,
    source_dataset_id: 'd1',
    value_columns: ['a', 'b'],
  },
};

const PLAIN = { id: 'v2', dataset_id: 'd1', stats: { relationship: 'correlation', pearson_r: -0.5 } };

const storyWith = (visuals: unknown[]): Story =>
  ({ datasets: [DATASET], visuals } as unknown as Story);

describe('storyVerifiableVisuals', () => {
  it('returns only visuals with a recomputable, linked correlation', () => {
    const out = storyVerifiableVisuals(storyWith([PLAIN, VERIFIABLE]));
    expect(out).toHaveLength(1);
    expect(out[0].id).toBe('v1');
  });

  it('returns an empty array when nothing is verifiable (self-gates the toggle)', () => {
    expect(storyVerifiableVisuals(storyWith([PLAIN]))).toHaveLength(0);
    expect(storyVerifiableVisuals(storyWith([]))).toHaveLength(0);
  });
});
