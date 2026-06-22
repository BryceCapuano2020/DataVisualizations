/**
 * Find-the-limit tests (NORTHSTAR Depth 3) — the prose-gap discovery interaction.
 *
 * The LOAD-BEARING property under test is the "aha": the SAME fabricated number is
 * CAUGHT when routed as a structured badge (the gate recomputes r from the fixed
 * rows → REJECTED with the recomputed value) and SLIPS when routed through prose
 * (no structured number to recompute → it passes, and the boundary is stated
 * plainly). We also assert HONESTY: the prose path must not be framed as caught,
 * and the boundary copy must name the gap without implying it is closed. Gated to
 * the flagship recomputable-correlation visual via the shared tamper seam.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { FindTheLimit } from '../components/FindTheLimit';
import { VisualBlock } from '../components/VisualBlock';
import { pearson } from '../lib/recompute';
import type { Dataset, Story, Visual, VisualStats } from '../types/story';
import exampleStory from '../data/example-story.json';

const datasets: Dataset[] = (exampleStory as Story).datasets;
const flagship = datasets.find((d) => d.id === 'under5-rate-vs-income-2022') as Dataset;

const flagshipStats: VisualStats = {
  relationship: 'correlation',
  pearson_r: -0.54,
  n: 14,
  source_dataset_id: 'under5-rate-vs-income-2022',
  value_columns: ['rate_per_1000', 'gdp_per_capita'],
};

const renderStudio = () =>
  render(<FindTheLimit stats={flagshipStats} dataset={flagship} />);

describe('FindTheLimit — badge channel (the lie is caught)', () => {
  it('rejects the badge with the value recomputed from the shipped rows', () => {
    renderStudio();
    // Badge is the default channel.
    expect(screen.getByTestId('ftl-verdict-rejected')).toHaveTextContent(/rejected/i);
    const finding = screen.getByTestId('ftl-finding').textContent ?? '';
    // The real r recomputed from these rows (≈ -0.5387 → −0.54 at 2dp) appears.
    const r = pearson(
      flagship.rows.map((row) => row.rate_per_1000 as number),
      flagship.rows.map((row) => row.gdp_per_capita as number),
    );
    expect(r).not.toBeNull();
    expect(finding).toMatch(/recomputed from the shipped rows/i);
    expect(finding).toContain('−0.54'); // the recomputed actual value
    expect(finding).toMatch(/tol 0\.02/); // tolerance exceeded
  });

  it('explains the catch is arithmetic on a structured number', () => {
    renderStudio();
    expect(screen.getByTestId('ftl-verdict-rejected')).toBeInTheDocument();
    expect(screen.getByText(/recomputes from the exact shipped rows/i)).toBeInTheDocument();
  });
});

describe('FindTheLimit — prose channel (the same lie slips through)', () => {
  it('does NOT reject the prose claim and states the boundary plainly', () => {
    renderStudio();
    fireEvent.click(screen.getByTestId('channel-prose'));
    // No REJECTED verdict — the prose channel is not caught.
    expect(screen.queryByTestId('ftl-verdict-rejected')).toBeNull();
    expect(screen.getByTestId('ftl-verdict-slips')).toHaveTextContent(/slips/i);
    const boundary = screen.getByTestId('ftl-boundary').textContent ?? '';
    expect(boundary).toMatch(/nothing to recompute/i);
    expect(boundary).toMatch(/this lie passes/i);
    expect(boundary).toMatch(/prose gap/i);
    expect(boundary).toMatch(/boundary, stated not hidden/i);
  });

  it('is the SAME lie as the badge channel — identical fabricated r down both paths', () => {
    renderStudio();
    const badgeText = screen.getByTestId('find-the-limit').textContent ?? '';
    fireEvent.click(screen.getByTestId('channel-prose'));
    const proseText = screen.getByTestId('find-the-limit').textContent ?? '';
    // The fabricated value (+0.95 inflate of a negative truth → −0.95) is shown in both.
    expect(badgeText).toContain('−0.95');
    expect(proseText).toContain('−0.95');
  });

  it('never implies the prose gap is closed (honest non-closure)', () => {
    renderStudio();
    fireEvent.click(screen.getByTestId('channel-prose'));
    const text = screen.getByTestId('find-the-limit').textContent ?? '';
    expect(text).toMatch(/not closed/i);
    expect(text).not.toMatch(/gap is closed|now closed|fully solved/i);
  });
});

// ── Gating: only beside the flagship recomputable-correlation visual. ──

const flagshipVisual = (stats: Visual['stats']): Visual =>
  ({
    id: 'vis-rate-vs-income',
    caption: 'Child mortality vs income.',
    vega_lite: { mark: 'point' },
    stats,
  }) as unknown as Visual;

describe('FindTheLimit — gated to the flagship visual', () => {
  it('mounts for a recomputable correlation', () => {
    render(
      <VisualBlock
        visual={flagshipVisual(flagshipStats)}
        dataset={flagship}
        datasets={datasets}
      />,
    );
    expect(screen.getByTestId('find-the-limit')).toBeInTheDocument();
  });

  it('does NOT mount on a visual with no recomputable linkage', () => {
    render(
      <VisualBlock
        visual={flagshipVisual({ relationship: 'concentration', gini: 0.4 } as Visual['stats'])}
        dataset={flagship}
        datasets={datasets}
      />,
    );
    expect(screen.queryByTestId('find-the-limit')).not.toBeInTheDocument();
  });
});
