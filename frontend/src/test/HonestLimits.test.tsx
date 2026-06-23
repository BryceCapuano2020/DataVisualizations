/**
 * HonestLimits (Act 5) tests — the credibility close.
 *
 * The LOAD-BEARING property is COMPOSITION: this section mounts the existing
 * RealIncident (the real miss) and RigorPanel (the derived rigor numbers)
 * UNCHANGED, and adds one new boundary — the causal-overreach bullet, which
 * embeds Act 1's pull-quote (site.stakes.quote) so the two acts stay in sync and
 * names the correlation/causation gap. We assert all three render together.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { HonestLimits } from '../components/HonestLimits';

describe('HonestLimits (composition + causal boundary)', () => {
  it('renders the section heading', () => {
    render(<HonestLimits />);
    expect(screen.getByText('Where it works, and where it stops')).toBeInTheDocument();
  });

  it('composes the RealIncident anchor (the real miss)', () => {
    render(<HonestLimits />);
    const real = screen.getByTestId('real-incident');
    // Stable strings from the fixed 2ea7364 incident.
    expect(real.textContent).toContain('2ea7364');
    expect(real.textContent).toContain('−0.93');
  });

  it('composes the RigorPanel (the derived rigor numbers)', () => {
    render(<HonestLimits />);
    const rigor = screen.getByTestId('rigor-panel');
    // Heading is rendered from site.rigorPanel — RigorPanel derives its counts.
    expect(rigor.textContent).toContain('Fabrications caught');
  });

  it('renders the causal boundary referencing Act 1’s broadband pull-quote', () => {
    render(<HonestLimits />);
    const causal = screen.getByTestId('causal-limit');
    expect(causal.textContent).toMatch(/broadband/);
    expect(causal.textContent).toMatch(/23%/);
    // It must name the correlation/causation gap, never imply the gate certifies cause.
    expect(causal.textContent).toMatch(/correlation/i);
    expect(causal.textContent).toMatch(/causation|cause/i);
  });
});
