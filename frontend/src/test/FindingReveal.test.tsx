/**
 * Tests for FindingReveal — verifies that:
 *  1. variant='flip' (default) strikes the expectation and uses negation framing.
 *  2. variant='structure' does NOT strike and drops the "What most people assume" /
 *     "Actually" negation framing.
 *  3. Finding-only behavior is preserved.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { FindingReveal } from '../components/FindingReveal';

const EXPECTATION = 'You would expect one smooth curve.';
const FINDING = 'The data splits into three distinct clusters.';

describe('FindingReveal', () => {
  it('default (flip) variant strikes the expectation and uses negation framing', () => {
    render(<FindingReveal finding={FINDING} expectation={EXPECTATION} />);
    expect(screen.getByText('What most people assume')).toBeInTheDocument();
    expect(screen.getByText('Actually')).toBeInTheDocument();
    const exp = screen.getByText(EXPECTATION);
    expect(exp.className).toContain('line-through');
  });

  it('structure variant does NOT strike and drops the negation framing', () => {
    render(<FindingReveal finding={FINDING} expectation={EXPECTATION} variant="structure" />);
    expect(screen.queryByText('What most people assume')).not.toBeInTheDocument();
    expect(screen.queryByText('Actually')).not.toBeInTheDocument();
    expect(screen.getByText("You'd expect")).toBeInTheDocument();
    expect(screen.getByText('The shape in the data')).toBeInTheDocument();
    const exp = screen.getByText(EXPECTATION);
    expect(exp.className).not.toContain('line-through');
  });

  it('finding-only renders a lede with no expectation framing in either variant', () => {
    const { rerender } = render(<FindingReveal finding={FINDING} />);
    expect(screen.getByText(FINDING)).toBeInTheDocument();
    expect(screen.queryByText('What most people assume')).not.toBeInTheDocument();
    expect(screen.queryByText("You'd expect")).not.toBeInTheDocument();

    rerender(<FindingReveal finding={FINDING} variant="structure" />);
    expect(screen.getByText(FINDING)).toBeInTheDocument();
    expect(screen.queryByText('The shape in the data')).not.toBeInTheDocument();
  });
});
