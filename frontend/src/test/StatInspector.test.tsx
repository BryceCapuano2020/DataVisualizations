/**
 * Tests for StatInspector — the presentational shell (no recompute yet):
 *  1. Renders the certified value + label, the row count, and the gate affordance.
 *  2. Renders a truncated source-byte fingerprint digest when one is passed (none when absent).
 *  3. Renders `children`.
 *  4. The moved CiLine / RobustnessLine still render their ranges.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StatInspector, CiLine, RobustnessLine } from '../components/StatInspector';
import type { SourceFingerprint } from '../types/story';

const fingerprint: SourceFingerprint = {
  algorithm: 'sha256',
  digest: 'abcdef0123456789deadbeefcafef00d',
  bytes: 4096,
};

describe('StatInspector', () => {
  it('renders the certified value, label, row count and gate affordance', () => {
    render(<StatInspector valueLabel="r" certifiedValue="0.62" n={40} />);
    expect(screen.getByText('0.62')).toBeInTheDocument();
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('r'))).toBeInTheDocument();
    expect(screen.getByText('40')).toBeInTheDocument();
    expect(screen.getByText('Recomputed by the gate')).toBeInTheDocument();
  });

  it('renders a truncated fingerprint digest when a fingerprint is passed', () => {
    render(<StatInspector valueLabel="r" certifiedValue="0.62" fingerprint={fingerprint} />);
    // First 12 hex chars + an ellipsis; never the full digest.
    expect(screen.getByText('abcdef012345…')).toBeInTheDocument();
    expect(screen.queryByText(fingerprint.digest)).not.toBeInTheDocument();
  });

  it('renders no fingerprint digest when none is passed', () => {
    const { container } = render(<StatInspector valueLabel="r" certifiedValue="0.62" />);
    expect(container.querySelector('.font-mono')).toBeNull();
  });

  it('renders children', () => {
    render(
      <StatInspector valueLabel="r" certifiedValue="0.62">
        <button type="button">drop outlier</button>
      </StatInspector>,
    );
    expect(screen.getByRole('button', { name: 'drop outlier' })).toBeInTheDocument();
  });
});

describe('moved certified-value presenters', () => {
  it('CiLine still renders its range', () => {
    render(
      <CiLine
        ci={{ point: 0.62, low: 0.41, high: 0.78, level: 0.95, method: 'percentile_bootstrap' }}
        fmt={(n) => n.toFixed(2)}
      />,
    );
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('95% CI'))).toBeInTheDocument();
    expect(screen.getByText('[0.41 to 0.78]')).toBeInTheDocument();
  });

  it('RobustnessLine still renders its leave-one-out range', () => {
    render(
      <RobustnessLine
        robustness={{
          point: 0.62,
          loo_min: 0.55,
          loo_max: 0.68,
          sign_stable: true,
          sign_meaningful: true,
          method: 'leave_one_out',
        }}
        fmt={(n) => n.toFixed(2)}
      />,
    );
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('Leave-one-out'))).toBeInTheDocument();
    expect(screen.getByText('[0.55 to 0.68]')).toBeInTheDocument();
  });
});
