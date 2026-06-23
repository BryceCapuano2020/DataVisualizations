/**
 * Tamper-studio tests — the deterministic gate, in the browser.
 *
 * The LOAD-BEARING property under test: the verdict is recomputed from the FIXED
 * shipped rows, never from a moved value. A claim within tolerance certifies; a
 * claim beyond tolerance is REJECTED and the rejection EXPOSES the value the gate
 * recomputed from those rows. We assert both the pure logic (`judgeClaim`) and the
 * rendered studio (slider + verdict + session-local "lies caught" counter).
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { judgeClaim, TAMPER_TOLERANCE } from '../lib/tamper';
import { TamperStudio, pickTamperDataset } from '../components/TamperStudio';
import type { Dataset, VisualStats } from '../types/story';

// The flagship's exact shipped rows — child mortality vs GDP per capita, 2022.
// Recomputed Pearson r over these rows is ≈ -0.5387 (the certified ground truth).
const ROWS = [
  { country: 'Niger', rate_per_1000: 115, gdp_per_capita: 590 },
  { country: 'Nigeria', rate_per_1000: 110, gdp_per_capita: 2160 },
  { country: 'Chad', rate_per_1000: 107, gdp_per_capita: 720 },
  { country: 'Somalia', rate_per_1000: 112, gdp_per_capita: 590 },
  { country: 'India', rate_per_1000: 31, gdp_per_capita: 2410 },
  { country: 'Indonesia', rate_per_1000: 22, gdp_per_capita: 4790 },
  { country: 'Brazil', rate_per_1000: 14, gdp_per_capita: 8920 },
  { country: 'China', rate_per_1000: 7, gdp_per_capita: 12720 },
  { country: 'Mexico', rate_per_1000: 13, gdp_per_capita: 11500 },
  { country: 'Poland', rate_per_1000: 4, gdp_per_capita: 18690 },
  { country: 'United States', rate_per_1000: 6, gdp_per_capita: 76330 },
  { country: 'Germany', rate_per_1000: 4, gdp_per_capita: 48430 },
  { country: 'Japan', rate_per_1000: 2, gdp_per_capita: 33820 },
  { country: 'Norway', rate_per_1000: 2, gdp_per_capita: 106150 },
];

const xs = ROWS.map((r) => r.rate_per_1000);
const ys = ROWS.map((r) => r.gdp_per_capita);

const DATASET: Dataset = {
  id: 'under5-rate-vs-income-2022',
  columns: [
    { name: 'country', type: 'string' },
    { name: 'rate_per_1000', type: 'number' },
    { name: 'gdp_per_capita', type: 'number' },
  ],
  rows: ROWS,
} as unknown as Dataset;

const STATS: VisualStats = {
  relationship: 'correlation',
  pearson_r: -0.54,
  n: 14,
  source_dataset_id: 'under5-rate-vs-income-2022',
  value_columns: ['rate_per_1000', 'gdp_per_capita'],
};

describe('judgeClaim (pure logic)', () => {
  it('recomputes r ≈ -0.5387 from the fixed rows', () => {
    const r = judgeClaim(xs, ys, 0).recomputed!;
    expect(r).toBeCloseTo(-0.5387, 4);
  });

  it('certifies a claim within tolerance', () => {
    const v = judgeClaim(xs, ys, -0.54);
    expect(v.certified).toBe(true);
    expect(v.delta!).toBeLessThanOrEqual(TAMPER_TOLERANCE);
  });

  it('rejects a claim beyond tolerance and exposes the recomputed value', () => {
    const v = judgeClaim(xs, ys, 0.9); // flipped + inflated lie
    expect(v.certified).toBe(false);
    expect(v.recomputed!).toBeCloseTo(-0.5387, 4); // recomputed from FIXED rows, not the claim
    expect(v.delta!).toBeGreaterThan(TAMPER_TOLERANCE);
  });

  it('judges right at the tolerance edge', () => {
    const r = judgeClaim(xs, ys, 0).recomputed!;
    expect(judgeClaim(xs, ys, r + TAMPER_TOLERANCE - 0.001).certified).toBe(true);
    expect(judgeClaim(xs, ys, r + TAMPER_TOLERANCE + 0.001).certified).toBe(false);
  });
});

describe('pickTamperDataset (mount seam)', () => {
  it('resolves the linked dataset for a recomputable correlation', () => {
    expect(pickTamperDataset(STATS, [DATASET])).toBe(DATASET);
  });

  it('refuses when linkage is missing', () => {
    expect(pickTamperDataset({ relationship: 'correlation', pearson_r: -0.5 }, [DATASET])).toBeNull();
    expect(pickTamperDataset(undefined, [DATASET])).toBeNull();
    expect(
      pickTamperDataset({ ...STATS, value_columns: ['rate_per_1000'] }, [DATASET]),
    ).toBeNull();
  });
});

describe('TamperStudio (rendered)', () => {
  it('starts CERTIFIED at the truth and shows the recomputed value', () => {
    render(<TamperStudio stats={STATS} dataset={DATASET} />);
    expect(screen.getByTestId('verdict-certified')).toBeInTheDocument();
    expect(screen.getByTestId('recomputed-value').textContent).toBe('−0.54');
    // 14 fixed ground-truth points are plotted.
    expect(screen.getAllByTestId('data-point')).toHaveLength(14);
  });

  it('REJECTS a tampered claim, exposes the recomputed r, and ticks the session counter', () => {
    render(<TamperStudio stats={STATS} dataset={DATASET} />);
    const slider = screen.getByLabelText('Claimed Pearson r');

    // Drag the claim to a fabricated value; release to settle the verdict.
    fireEvent.change(slider, { target: { value: '0.9' } });
    fireEvent.mouseUp(slider, { target: { value: '0.9' } });

    expect(screen.getByTestId('verdict-rejected')).toBeInTheDocument();
    // Commit-2 layout preserved: plain verdict on top, exact gate finding folded behind it.
    expect(screen.getByTestId('rejected-plain')).toBeInTheDocument();
    // The rejection message exposes the value recomputed from the FIXED rows.
    expect(screen.getByTestId('rejected-finding').textContent).toContain('actual r=−0.54');
    expect(screen.getByTestId('rejected-finding').textContent).toContain('tol 0.02');
    // Session-local counter incremented (no persistence, no global state).
    expect(screen.getByTestId('lies-caught').textContent).toContain('1 lie caught');
  });

  it('shows a REAL "caught in X ms" stopwatch on a rejected settle', () => {
    render(<TamperStudio stats={STATS} dataset={DATASET} />);
    const slider = screen.getByLabelText('Claimed Pearson r');
    fireEvent.change(slider, { target: { value: '0.9' } });
    fireEvent.mouseUp(slider, { target: { value: '0.9' } });

    // performance.now() is available in jsdom; elapsed may be 0 → still renders "<0.01 ms".
    const caught = screen.getByTestId('caught-in');
    expect(caught).toBeInTheDocument();
    expect(caught.textContent).toMatch(/ms/);
  });

  it('counts the same lie once but a DISTINCT lie value again', () => {
    render(<TamperStudio stats={STATS} dataset={DATASET} />);
    const slider = screen.getByLabelText('Claimed Pearson r');

    fireEvent.change(slider, { target: { value: '0.9' } });
    fireEvent.mouseUp(slider, { target: { value: '0.9' } });
    expect(screen.getByTestId('lies-caught').textContent).toContain('1 lie caught');

    // Re-settling the SAME lie does not double-count.
    fireEvent.mouseUp(slider, { target: { value: '0.9' } });
    expect(screen.getByTestId('lies-caught').textContent).toContain('1 lie caught');

    // A DISTINCT rejected value increments again.
    fireEvent.change(slider, { target: { value: '0.8' } });
    fireEvent.mouseUp(slider, { target: { value: '0.8' } });
    expect(screen.getByTestId('lies-caught').textContent).toContain('2 lies caught');
  });

  it('snapping back to truth re-certifies', () => {
    render(<TamperStudio stats={STATS} dataset={DATASET} />);
    const slider = screen.getByLabelText('Claimed Pearson r');
    fireEvent.change(slider, { target: { value: '0.9' } });
    fireEvent.mouseUp(slider, { target: { value: '0.9' } });
    expect(screen.getByTestId('verdict-rejected')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Reset to truth' }));
    expect(screen.getByTestId('verdict-certified')).toBeInTheDocument();
  });
});

// ── CONCENTRATION device: the studio is now generic over the CHEAP devices. ──
// Gini of [10, 20, 30, 40] ≈ 0.25 (the certified ground truth recomputed from these rows).
const CONC_ROWS = [{ acres: 10 }, { acres: 20 }, { acres: 30 }, { acres: 40 }];
const CONC_DATASET: Dataset = {
  id: 'burns',
  columns: [{ name: 'acres', type: 'number' }],
  rows: CONC_ROWS,
} as unknown as Dataset;
const CONC_STATS: VisualStats = {
  relationship: 'concentration',
  source_dataset_id: 'burns',
  concentration: { value_column: 'acres', gini: 0.25, n: 4 },
};

describe('TamperStudio (concentration device)', () => {
  it('starts CERTIFIED at the recomputed Gini and shows a value bar (no scatter)', () => {
    render(<TamperStudio stats={CONC_STATS} dataset={CONC_DATASET} />);
    expect(screen.getByTestId('verdict-certified')).toBeInTheDocument();
    expect(screen.getByTestId('recomputed-value').textContent).toBe('0.25');
    // The non-correlation devices render a value bar, not the scatter points.
    expect(screen.getByTestId('value-bar')).toBeInTheDocument();
    expect(screen.queryAllByTestId('data-point')).toHaveLength(0);
  });

  it('REJECTS a tampered Gini claim and exposes the recomputed value in the gate voice', () => {
    render(<TamperStudio stats={CONC_STATS} dataset={CONC_DATASET} />);
    const slider = screen.getByLabelText('Claimed Gini');
    fireEvent.change(slider, { target: { value: '0.7' } });
    fireEvent.mouseUp(slider, { target: { value: '0.7' } });
    expect(screen.getByTestId('verdict-rejected')).toBeInTheDocument();
    expect(screen.getByTestId('rejected-finding').textContent).toContain('stats.concentration.gini');
    expect(screen.getByTestId('rejected-finding').textContent).toContain('actual gini=0.25');
    expect(screen.getByTestId('lies-caught').textContent).toContain('1 lie caught');
  });
});

// ── PERIOD_RETURN device: total return over the window, relative tolerance. ──
// 100 → 121 over three periods = +21% (total_return 0.21).
const PR_ROWS = [
  { year: '2019', px: 100 },
  { year: '2020', px: 110 },
  { year: '2021', px: 121 },
];
const PR_DATASET: Dataset = {
  id: 'prices',
  columns: [
    { name: 'year', type: 'string' },
    { name: 'px', type: 'number' },
  ],
  rows: PR_ROWS,
} as unknown as Dataset;
const PR_STATS: VisualStats = {
  relationship: 'period_return',
  source_dataset_id: 'prices',
  period_return: {
    price_field: 'px',
    period_field: 'year',
    total_return: 0.21,
    n: 3,
    returns: [
      { year: '2020', pct_change: 0.1 },
      { year: '2021', pct_change: 0.1 },
    ],
  },
};

describe('TamperStudio (period_return device)', () => {
  it('starts CERTIFIED at the recomputed total return (+21%)', () => {
    render(<TamperStudio stats={PR_STATS} dataset={PR_DATASET} />);
    expect(screen.getByTestId('verdict-certified')).toBeInTheDocument();
    expect(screen.getByTestId('recomputed-value').textContent).toBe('+21%');
  });

  it('REJECTS a tampered return claim in the gate voice', () => {
    render(<TamperStudio stats={PR_STATS} dataset={PR_DATASET} />);
    const slider = screen.getByLabelText('Claimed total return');
    fireEvent.change(slider, { target: { value: '2' } }); // +200%, far beyond the +21% truth
    fireEvent.mouseUp(slider, { target: { value: '2' } });
    expect(screen.getByTestId('verdict-rejected')).toBeInTheDocument();
    expect(screen.getByTestId('rejected-finding').textContent).toContain(
      'stats.period_return.total_return',
    );
  });
});
