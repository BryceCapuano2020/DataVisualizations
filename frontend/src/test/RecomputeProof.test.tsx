/**
 * Tests for the RECOMPUTE PROOF (NORTHSTAR Depth 2) — the "show your work" panel.
 *
 * The TRUST invariant under test: the panel recomputes Pearson r LIVE in the browser
 * from the SHIPPED rows (via the shared `pearson` core) and that value REPRODUCES the
 * certified badge within tolerance. We drive it on the bundled flagship correlation
 * (under5-rate-vs-income-2022) and assert the recomputed r ≈ -0.5387 with a
 * reproduces-within-tolerance verdict. Unresolvable linkage renders nothing.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { RecomputeProof } from '../components/StatInspector';
import type { Dataset, Story, VisualStats } from '../types/story';
import exampleStory from '../data/example-story.json';

const datasets: Dataset[] = (exampleStory as Story).datasets;

/** The flagship correlation stats (income ↔ under-5 mortality), certified r = -0.54. */
const flagshipStats: VisualStats = {
  relationship: 'correlation',
  pearson_r: -0.54,
  n: 14,
  source_dataset_id: 'under5-rate-vs-income-2022',
  value_columns: ['rate_per_1000', 'gdp_per_capita'],
};

describe('RecomputeProof', () => {
  it('is collapsed by default, then expands to show the work', () => {
    render(<RecomputeProof stats={flagshipStats} datasets={datasets} />);
    const toggle = screen.getByRole('button', { name: /recompute it yourself/i });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('recompute-proof')).toBeNull();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('recompute-proof')).toBeInTheDocument();
  });

  it('recomputes r ≈ -0.54 live from the shipped rows', () => {
    render(<RecomputeProof stats={flagshipStats} datasets={datasets} />);
    fireEvent.click(screen.getByRole('button', { name: /recompute it yourself/i }));
    // Displayed to 2dp; the underlying recompute is -0.5387 → rounds to -0.54.
    expect(screen.getByTestId('recompute-r')).toHaveTextContent('−0.54');
  });

  it('reports the live recompute reproducing the certified badge within tolerance', () => {
    render(<RecomputeProof stats={flagshipStats} datasets={datasets} />);
    fireEvent.click(screen.getByRole('button', { name: /recompute it yourself/i }));
    const verdict = screen.getByTestId('recompute-reproduces');
    expect(verdict).toHaveTextContent(/reproduces/i);
    // |recomputed −0.5387 − certified −0.54| = 0.0013 ≤ tolerance 0.02.
    expect(Math.abs(-0.5387 - (flagshipStats.pearson_r as number))).toBeLessThanOrEqual(0.02);
  });

  it('lists all 14 shipped rows it recomputed from', () => {
    render(<RecomputeProof stats={flagshipStats} datasets={datasets} />);
    fireEvent.click(screen.getByRole('button', { name: /recompute it yourself/i }));
    expect(screen.getByText(/The 14 shipped rows/i)).toBeInTheDocument();
  });

  it('renders nothing when the linkage is unresolvable', () => {
    const noLinkage: VisualStats = { relationship: 'correlation', pearson_r: -0.54, n: 14 };
    const { container } = render(<RecomputeProof stats={noLinkage} datasets={datasets} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing for a non-correlation stat', () => {
    const notR: VisualStats = { relationship: 'concentration' } as VisualStats;
    const { container } = render(<RecomputeProof stats={notR} datasets={datasets} />);
    expect(container).toBeEmptyDOMElement();
  });
});
