/**
 * Tests for FindingReveal — verifies that:
 *  1. The reveal carries no verbal labels ("What most people assume" / "Actually").
 *  2. variant='flip' (default) strikes the expectation; 'structure' does not.
 *  3. Finding-only behavior is preserved.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { FindingReveal } from '../components/FindingReveal';

const EXPECTATION = 'You would expect one smooth curve.';
const FINDING = 'The data splits into three distinct clusters.';

describe('FindingReveal', () => {
  it('renders no verbal reveal labels in either variant', () => {
    const { rerender } = render(<FindingReveal finding={FINDING} expectation={EXPECTATION} />);
    expect(screen.queryByText('What most people assume')).not.toBeInTheDocument();
    expect(screen.queryByText('Actually')).not.toBeInTheDocument();

    rerender(<FindingReveal finding={FINDING} expectation={EXPECTATION} variant="structure" />);
    expect(screen.queryByText("You'd expect")).not.toBeInTheDocument();
    expect(screen.queryByText('The shape in the data')).not.toBeInTheDocument();
  });

  it('default (flip) variant strikes the expectation', () => {
    render(<FindingReveal finding={FINDING} expectation={EXPECTATION} />);
    expect(screen.getByText(EXPECTATION).className).toContain('line-through');
    expect(screen.getByText(FINDING)).toBeInTheDocument();
  });

  it('structure variant does NOT strike the expectation', () => {
    render(<FindingReveal finding={FINDING} expectation={EXPECTATION} variant="structure" />);
    expect(screen.getByText(EXPECTATION).className).not.toContain('line-through');
    expect(screen.getByText(FINDING)).toBeInTheDocument();
  });

  it('finding-only renders a lede with no expectation framing in either variant', () => {
    const { rerender } = render(<FindingReveal finding={FINDING} />);
    expect(screen.getByText(FINDING)).toBeInTheDocument();

    rerender(<FindingReveal finding={FINDING} variant="structure" />);
    expect(screen.getByText(FINDING)).toBeInTheDocument();
  });
});
