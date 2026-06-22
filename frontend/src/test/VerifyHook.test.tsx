/**
 * VerifyHook tests — the orient frame for the <60s read.
 *
 * The load-bearing property: the banner is GATED, never decorative. It promises
 * "try to fool it below", so it must render ONLY when the story actually carries
 * a tamperable visual (resolved through the same `pickTamperDataset` seam the
 * tamper studio mounts on). We assert both the gate predicate and the render.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { VerifyHook, storyHasTamperHook } from '../components/VerifyHook';
import { site } from '../content/site';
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

const TAMPERABLE_VISUAL = {
  id: 'v1',
  dataset_id: 'd1',
  stats: {
    relationship: 'correlation',
    pearson_r: -0.5,
    source_dataset_id: 'd1',
    value_columns: ['a', 'b'],
  },
};

const PLAIN_VISUAL = { id: 'v2', dataset_id: 'd1', stats: { relationship: 'correlation', pearson_r: -0.5 } };

const storyWith = (visuals: unknown[]): Story =>
  ({ datasets: [DATASET], visuals } as unknown as Story);

describe('storyHasTamperHook (gate)', () => {
  it('is true when any visual carries a recomputable, linked correlation', () => {
    expect(storyHasTamperHook(storyWith([PLAIN_VISUAL, TAMPERABLE_VISUAL]))).toBe(true);
  });

  it('is false when no visual is tamperable', () => {
    expect(storyHasTamperHook(storyWith([PLAIN_VISUAL]))).toBe(false);
    expect(storyHasTamperHook(storyWith([]))).toBe(false);
  });
});

describe('VerifyHook (rendered)', () => {
  it('renders the premise + invitation when the hook exists', () => {
    render(<VerifyHook story={storyWith([TAMPERABLE_VISUAL])} />);
    expect(screen.getByTestId('verify-hook')).toBeInTheDocument();
    expect(screen.getByText(site.verifyHook.cta)).toBeInTheDocument();
  });

  it('renders nothing when no tamperable visual is present', () => {
    const { container } = render(<VerifyHook story={storyWith([PLAIN_VISUAL])} />);
    expect(container).toBeEmptyDOMElement();
  });
});
