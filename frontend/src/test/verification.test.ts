/**
 * Tests for storyVerifiableVisuals — the single extension point deciding which
 * visuals carry a SUPPORTED interactive treatment (today: a recomputable, linked
 * correlation). `available` for the toggle derives from this length > 0.
 */

import { describe, it, expect } from 'vitest';
import { resolveVerification, storyVerifiableVisuals } from '../lib/verification';
import type { Dataset, Story, VisualStats } from '../types/story';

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

  it('counts HEAVY-device visuals as verifiable (the toggle appears on those stories)', () => {
    const story = {
      datasets: [HEAVY_DATASET],
      visuals: [
        { id: 'r1', dataset_id: 'h1', stats: MODEL_STATS },
        { id: 'e1', dataset_id: 'h1', stats: ETA2_STATS },
        { id: 'd1', dataset_id: 'h1', stats: DECOMP_STATS },
      ],
    } as unknown as Story;
    expect(storyVerifiableVisuals(story).map((v) => v.id)).toEqual(['r1', 'e1', 'd1']);
  });
});

// ── certified-offline heavy-device descriptors ───────────────────────────────────────────────
const HEAVY_DATASET = {
  id: 'h1',
  columns: [
    { name: 'y', type: 'number' },
    { name: 'x', type: 'number' },
    { name: 'g', type: 'string' },
  ],
  rows: [
    { y: 1, x: 2, g: 'a' },
    { y: 2, x: 1, g: 'b' },
    { y: 3, x: 5, g: 'a' },
  ],
} as unknown as Dataset;

const MODEL_STATS: VisualStats = {
  relationship: 'regression',
  source_dataset_id: 'h1',
  model: {
    outcome: 'y',
    predictors: [{ name: 'x', beta_std: -0.46, transform: 'raw' }],
    r2: 0.21,
    n: 3,
  },
};

const ETA2_STATS: VisualStats = {
  relationship: 'categorical_decomposition',
  source_dataset_id: 'h1',
  categorical_decomposition: { outcome: 'y', group: 'g', eta_squared: 0.65, k: 2, n: 3 },
};

const DECOMP_STATS: VisualStats = {
  relationship: 'decomposition',
  source_dataset_id: 'h1',
  decomposition: {
    outcome: 'y',
    focal: { name: 'x', transform: 'raw' },
    adjustors: [],
    total_r: 0.66,
    adjusted_r: 0.55,
    share_accounted: 0.17,
    n: 3,
  },
};

describe('resolveVerification (certified-offline heavy devices)', () => {
  it('resolves a regression model to a certified-offline descriptor (no recompute closure)', () => {
    const d = resolveVerification(MODEL_STATS, [HEAVY_DATASET]);
    expect(d?.mode).toBe('certified-offline');
    if (d?.mode !== 'certified-offline') throw new Error('expected certified-offline');
    expect(d.device).toBe('regression');
    expect(d.n).toBe(3);
    expect('recompute' in d).toBe(false);
    expect(d.figures.map((f) => f.label)).toContain('R²');
    expect(d.columns.map((c) => c.field)).toEqual(['y', 'x']);
  });

  it('resolves an eta² badge to a certified-offline descriptor with the η² figure', () => {
    const d = resolveVerification(ETA2_STATS, [HEAVY_DATASET]);
    expect(d?.mode).toBe('certified-offline');
    if (d?.mode !== 'certified-offline') throw new Error('expected certified-offline');
    expect(d.device).toBe('categorical_decomposition');
    expect(d.figures.find((f) => f.label === 'η²')?.value).toBe('65%');
    expect(d.columns.map((c) => c.field)).toEqual(['y', 'g']);
  });

  it('resolves a decomposition badge to a certified-offline descriptor (total/adjusted/share)', () => {
    const d = resolveVerification(DECOMP_STATS, [HEAVY_DATASET]);
    expect(d?.mode).toBe('certified-offline');
    if (d?.mode !== 'certified-offline') throw new Error('expected certified-offline');
    expect(d.device).toBe('decomposition');
    expect(d.figures.map((f) => f.label)).toEqual([
      'unadjusted r',
      'adjusted r',
      'share accounted',
    ]);
  });

  it('returns null for a heavy device that does not resolve to a story dataset', () => {
    expect(resolveVerification(MODEL_STATS, [])).toBeNull();
  });
});
