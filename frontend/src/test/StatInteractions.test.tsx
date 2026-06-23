/**
 * Tests for the interrogable stat controls (B6) — DropOutlierControl and ControlSwapControl.
 *
 * The TRUST invariant under test: the controls DISPLAY precomputed, gate-certified values and
 * swap among them on interaction — they never re-fit. So every assertion checks that toggling
 * moves the shown number to ANOTHER value that was already in the bundle (loo_values entries /
 * candidate adjusted_r), and that the absent-field path renders nothing (degrades to the static
 * stat). One integration test drives the controls through a real StatsBadge.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { DropOutlierControl, ControlSwapControl } from '../components/StatInspector';
import { StatsBadge } from '../components/StatsBadge';
import type { Robustness, ControlSwap, VisualStats } from '../types/story';

const fmt2 = (n: number): string => n.toFixed(2);

const robustness: Robustness = {
  point: 0.62,
  loo_min: 0.55,
  loo_max: 0.68,
  sign_stable: true,
  sign_meaningful: true,
  most_influential_index: 1,
  method: 'leave_one_out',
  loo_values: [0.55, 0.68, 0.6],
};

const swap: ControlSwap = {
  outcome: 'outcome',
  focal: { field: 'focal', transform: 'raw' },
  total_r: 0.8,
  n: 10,
  base_adjustors: ['adj1'],
  candidates: [
    { field: 'cand_a', adjusted_r: 0.5, share_accounted: 0.375, vif: 1.2 },
    { field: 'cand_b', adjusted_r: 0.7, share_accounted: 0.125, vif: 1.1 },
  ],
};

describe('DropOutlierControl', () => {
  it('renders nothing without a loo_values vector (degrades to the static stat)', () => {
    const { container } = render(
      <DropOutlierControl robustness={{ ...robustness, loo_values: undefined }} fmt={fmt2} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when robustness is absent entirely', () => {
    const { container } = render(<DropOutlierControl robustness={undefined} fmt={fmt2} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders the plain skeptic question heading and a glossed method term', () => {
    render(<DropOutlierControl robustness={robustness} fmt={fmt2} />);
    expect(screen.getByText('Is this just one weird data point?')).toBeInTheDocument();
    // "leave-one-out" jargon appears only via a <Term> gloss (aria-describedby trigger).
    const token = screen.getByText('leave-one-out');
    expect(token).toBeInTheDocument();
    expect(token.closest('button')).toHaveAttribute('aria-describedby');
  });

  it('starts at the full-sample point and swaps to the certified leave-one-out value', () => {
    render(<DropOutlierControl robustness={robustness} fmt={fmt2} />);
    const value = (): string => screen.getByTestId('drop-outlier-value').textContent ?? '';
    // Full sample = the point estimate.
    expect(value()).toBe('0.62');
    // Stepping forward drops unit #1 -> its PRECOMPUTED loo value (0.55), not a re-fit.
    fireEvent.click(screen.getByRole('button', { name: 'Next unit' }));
    expect(value()).toBe('0.55');
    // "Most influential" jumps to most_influential_index (1) -> loo_values[1] = 0.68.
    fireEvent.click(screen.getByRole('button', { name: 'Most influential' }));
    expect(value()).toBe('0.68');
    // Reset returns to the full sample.
    fireEvent.click(screen.getByRole('button', { name: 'Full sample' }));
    expect(value()).toBe('0.62');
  });

  it('de-emphasizes the dropped unit (aria-pressed) and swaps the value on a dot click', () => {
    render(<DropOutlierControl robustness={robustness} fmt={fmt2} />);
    const dot = screen.getByRole('button', { name: 'Unit 3 dropped' });
    expect(dot).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(dot);
    expect(dot).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('drop-outlier-value').textContent).toBe('0.60'); // loo_values[2]
  });
});

describe('ControlSwapControl', () => {
  it('renders nothing without a control_swap (degrades to the static headline)', () => {
    const { container } = render(<ControlSwapControl swap={undefined} fmt={fmt2} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when the candidate list is empty', () => {
    const { container } = render(
      <ControlSwapControl swap={{ ...swap, candidates: [] }} fmt={fmt2} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('renders the story-agnostic skeptic question heading and a glossed method term', () => {
    render(<ControlSwapControl swap={swap} fmt={fmt2} />);
    expect(screen.getByText(/Isn't it really just another factor\?/)).toBeInTheDocument();
    // "control for" jargon appears only via a <Term> gloss (aria-describedby trigger).
    const token = screen.getByText('control for');
    expect(token).toBeInTheDocument();
    expect(token.closest('button')).toHaveAttribute('aria-describedby');
  });

  it('starts unadjusted and swaps to each candidate’s certified adjusted_r', () => {
    render(<ControlSwapControl swap={swap} fmt={fmt2} />);
    const value = (): string => screen.getByTestId('control-swap-value').textContent ?? '';
    // Default = the unadjusted total_r.
    expect(value()).toBe('0.80');
    // Toggling a candidate shows its PRECOMPUTED adjusted_r + the certified attenuation share.
    fireEvent.click(screen.getByRole('button', { name: 'cand_a' }));
    expect(value()).toBe('0.50');
    expect(screen.getByText(/accounts for 38%/)).toBeInTheDocument();
    // A positive share renders the percent chip, never the suppression chip.
    expect(screen.queryByTestId('control-swap-suppression')).toBeNull();
    // Switching candidates swaps again; never a re-fit.
    fireEvent.click(screen.getByRole('button', { name: 'cand_b' }));
    expect(value()).toBe('0.70');
    // Back to unadjusted.
    fireEvent.click(screen.getByRole('button', { name: 'Unadjusted' }));
    expect(value()).toBe('0.80');
  });

  it('labels a NEGATIVE share as suppression — never the self-contradicting "0%"', () => {
    const suppressorSwap: ControlSwap = {
      ...swap,
      total_r: 0.52,
      candidates: [{ field: 'residual_z', adjusted_r: 0.94, share_accounted: -0.81, vif: 1.0 }],
    };
    render(<ControlSwapControl swap={suppressorSwap} fmt={fmt2} />);
    fireEvent.click(screen.getByRole('button', { name: 'residual_z' }));
    // Shows the certified adjusted_r (strengthened link), not a re-fit.
    expect(screen.getByTestId('control-swap-value').textContent).toBe('0.94');
    // Honest suppression label replaces the "accounts for X%" chip.
    const chip = screen.getByTestId('control-swap-suppression');
    expect(chip.textContent).toMatch(/strengthens/);
    expect(chip.textContent).toMatch(/suppression/);
    expect(screen.queryByTestId('control-swap-share')).toBeNull();
    // The mislabeled "0%" must never appear for a negative share.
    expect(screen.queryByText(/accounts for 0%/)).toBeNull();
    expect(screen.queryByText(/0%/)).toBeNull();
  });
});

describe('StatsBadge integration', () => {
  it('a decomposition badge surfaces both controls and toggling swaps the certified number', () => {
    const stats: VisualStats = {
      relationship: 'decomposition',
      source_dataset_id: 'dc',
      n: 10,
      decomposition: {
        outcome: 'outcome',
        focal: { name: 'focal', transform: 'raw' },
        adjustors: [{ name: 'adj1', transform: 'raw' }],
        total_r: 0.8,
        adjusted_r: 0.78,
        share_accounted: 0.025,
        n: 10,
      },
      robustness,
      control_swap: swap,
    } as unknown as VisualStats;

    render(<StatsBadge stats={stats} />);
    // Control-swap toggle is live in the badge.
    expect(screen.getByTestId('control-swap-value').textContent).toBe('+0.80');
    fireEvent.click(screen.getByRole('button', { name: 'cand_a' }));
    expect(screen.getByTestId('control-swap-value').textContent).toBe('+0.50');
    // Drop-outlier control is live in the same badge.
    const dropValue = (): string => screen.getByTestId('drop-outlier-value').textContent ?? '';
    expect(dropValue()).toBe('+0.62');
    fireEvent.click(screen.getByRole('button', { name: 'Most influential' }));
    expect(dropValue()).toBe('+0.68');
  });

  it('a decomposition badge without the fields renders no interactive controls', () => {
    const stats: VisualStats = {
      relationship: 'decomposition',
      source_dataset_id: 'dc',
      n: 10,
      decomposition: {
        outcome: 'outcome',
        focal: { name: 'focal', transform: 'raw' },
        adjustors: [{ name: 'adj1', transform: 'raw' }],
        total_r: 0.8,
        adjusted_r: 0.78,
        share_accounted: 0.025,
        n: 10,
      },
    } as unknown as VisualStats;

    const { container } = render(<StatsBadge stats={stats} />);
    expect(within(container).queryByTestId('control-swap-value')).toBeNull();
    expect(within(container).queryByTestId('drop-outlier-value')).toBeNull();
  });
});
