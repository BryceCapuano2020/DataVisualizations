/**
 * Real-incident anchor tests — the anti-"it's circular" element (NORTHSTAR).
 *
 * The LOAD-BEARING property under test is HONESTY OF FRAMING: the card must state
 * the real figures (−0.93 claimed vs −0.958 actual), name the commit, and credit
 * the catch to HUMAN REVIEW — never to the gate (overclaiming here is self-
 * defeating for a project branded on not overclaiming). We also assert the
 * element is GATED to the flagship correlation visual: it appears beside the
 * tamper studio when (and only when) the recompute seam resolves a dataset.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RealIncident } from '../components/RealIncident';
import { VisualBlock } from '../components/VisualBlock';
import type { Dataset, Visual } from '../types/story';

describe('RealIncident (honest framing)', () => {
  it('states the real claimed vs. actual figures and the commit', () => {
    render(<RealIncident />);
    const card = screen.getByTestId('real-incident');
    expect(card.textContent).toContain('−0.93'); // the agent's fabricated claim
    expect(card.textContent).toContain('−0.958'); // the real r on its rows
    expect(card.textContent).toContain('2ea7364'); // the removal commit
  });

  it('credits the catch to human review, NOT the gate', () => {
    render(<RealIncident />);
    const text = screen.getByTestId('real-incident').textContent ?? '';
    expect(text).toMatch(/human/i); // caught in human review
    expect(text).toMatch(/gate did not catch/i); // explicit: not a gate catch
    // It must explain the slip: prose, no badge to recompute.
    expect(text).toMatch(/prose/i);
    expect(text).toMatch(/badge/i);
  });

  it('names the prose gap as why every number must be a recomputed badge', () => {
    render(<RealIncident />);
    const text = screen.getByTestId('real-incident').textContent ?? '';
    expect(text).toMatch(/recomputed badge/i);
  });
});

// ── Gating: only beside the flagship recomputable-correlation visual. ──

const ROWS = [
  { country: 'Niger', rate_per_1000: 115, gdp_per_capita: 590 },
  { country: 'India', rate_per_1000: 31, gdp_per_capita: 2410 },
  { country: 'Norway', rate_per_1000: 2, gdp_per_capita: 106150 },
  { country: 'Japan', rate_per_1000: 2, gdp_per_capita: 33820 },
];

const DATASET: Dataset = {
  id: 'under5-rate-vs-income-2022',
  columns: [
    { name: 'country', type: 'string' },
    { name: 'rate_per_1000', type: 'number' },
    { name: 'gdp_per_capita', type: 'number' },
  ],
  rows: ROWS,
} as unknown as Dataset;

const flagshipVisual = (stats: Visual['stats']): Visual =>
  ({
    id: 'vis-rate-vs-income',
    caption: 'Child mortality vs income.',
    vega_lite: { mark: 'point' },
    stats,
  }) as unknown as Visual;

describe('RealIncident (gated to the flagship visual)', () => {
  it('mounts beside the tamper studio for a recomputable correlation', () => {
    render(
      <VisualBlock
        visual={flagshipVisual({
          relationship: 'correlation',
          pearson_r: -0.54,
          n: 4,
          source_dataset_id: 'under5-rate-vs-income-2022',
          value_columns: ['rate_per_1000', 'gdp_per_capita'],
        })}
        dataset={DATASET}
        datasets={[DATASET]}
      />,
    );
    expect(screen.getByTestId('real-incident')).toBeInTheDocument();
  });

  it('does NOT mount on a visual with no recomputable linkage', () => {
    render(
      <VisualBlock
        visual={flagshipVisual({ relationship: 'concentration', gini: 0.4 } as Visual['stats'])}
        dataset={DATASET}
        datasets={[DATASET]}
      />,
    );
    expect(screen.queryByTestId('real-incident')).not.toBeInTheDocument();
  });
});
