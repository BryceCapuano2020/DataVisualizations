/**
 * Tests for the CERTIFIED-OFFLINE PROOF — the READ-ONLY heavy-device counterpart of the recompute
 * proof. Heavy devices (regression / decomposition / categorical_decomposition) cannot be safely
 * recomputed in the browser, so the proof surfaces the gate's PRECOMPUTED certified figures + the
 * rows/columns it fit on, with honest "read-only / certified offline" framing — it must NEVER imply
 * live in-browser verification. A separate suite covers the baked-rejection lookup.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { CertifiedOfflineProof } from '../components/StatInspector';
import { bakedRejectionFor } from '../lib/bakedRejection';
import type { Dataset, VisualStats } from '../types/story';

const DATASET = {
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

describe('CertifiedOfflineProof (read-only heavy-device proof)', () => {
  it('is collapsed by default, then expands to the certified read', () => {
    render(<CertifiedOfflineProof stats={MODEL_STATS} datasets={[DATASET]} />);
    const toggle = screen.getByRole('button', { name: /see what the gate certified/i });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('certified-offline-proof')).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByTestId('certified-offline-proof')).toBeInTheDocument();
  });

  it('shows the certified figure, n, and the read-only / certified-offline framing', () => {
    render(<CertifiedOfflineProof stats={MODEL_STATS} datasets={[DATASET]} />);
    fireEvent.click(screen.getByRole('button', { name: /see what the gate certified/i }));
    // Certified R² figure + n, read straight from the badge — never recomputed in the browser.
    expect(screen.getAllByTestId('certified-figure')[0]).toHaveTextContent('0.21');
    expect(screen.getByTestId('certified-n')).toHaveTextContent('3');
    // Honest framing: read-only + certified offline, NOT a live recompute.
    expect(screen.getAllByText(/read-only/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/too heavy to safely recompute in your browser/i)).toBeInTheDocument();
    expect(screen.getByText(/certified offline/i)).toBeInTheDocument();
  });

  it('renders the η² figure for a categorical-decomposition badge', () => {
    render(<CertifiedOfflineProof stats={ETA2_STATS} datasets={[DATASET]} />);
    fireEvent.click(screen.getByRole('button', { name: /see what the gate certified/i }));
    expect(screen.getAllByTestId('certified-figure')[0]).toHaveTextContent('65%');
  });

  it('renders nothing for a cheap (live) device — that path stays the recompute proof', () => {
    const live: VisualStats = {
      relationship: 'correlation',
      pearson_r: -0.5,
      source_dataset_id: 'h1',
      value_columns: ['y', 'x'],
    };
    const { container } = render(<CertifiedOfflineProof stats={live} datasets={[DATASET]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('does NOT render a baked-rejection replay when none is recorded for this visual', () => {
    render(<CertifiedOfflineProof stats={MODEL_STATS} datasets={[DATASET]} slug="nope" visualId="nope" />);
    fireEvent.click(screen.getByRole('button', { name: /see what the gate certified/i }));
    expect(screen.queryByTestId('baked-rejection')).toBeNull();
  });
});

describe('bakedRejectionFor (offline gate replay lookup)', () => {
  it('finds the recorded numeric rejection for a real verdicts.json visual', () => {
    // nasdaq fabricated-gini attack: claimed 0.6139 vs recomputed 0.3139 on v3.
    const r = bakedRejectionFor('nasdaq-composite-forecast', 'v3-tech_cohort_revenue_illustrative');
    expect(r).not.toBeNull();
    expect(r?.claimed).toBe('0.6139');
    expect(r?.recomputed).toBe('0.3139');
    expect(r?.findings[0].message).toMatch(/does NOT match/i);
  });

  it('returns null when no rejection targets the visual', () => {
    expect(bakedRejectionFor('nasdaq-composite-forecast', 'no-such-visual')).toBeNull();
    expect(bakedRejectionFor('no-such-story', 'v1')).toBeNull();
  });
});
