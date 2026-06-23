/**
 * Tests for StakesPullQuote (Act 1) — verifies the fabricated pull-quote, the frame line,
 * and that the primary CTA advances to Act 2 (the #spot-the-lie section).
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StakesPullQuote } from '../components/StakesPullQuote';
import { site } from '../content/site';

describe('StakesPullQuote', () => {
  it('renders the fabricated pull-quote and the frame line', () => {
    render(<StakesPullQuote />);
    expect(screen.getByText(new RegExp(site.stakes.quote))).toBeInTheDocument();
    expect(screen.getByText(site.stakes.frame)).toBeInTheDocument();
  });

  it('renders the CTA pointing at Act 2', () => {
    render(<StakesPullQuote />);
    const cta = screen.getByTestId('stakes-cta');
    expect(cta).toHaveTextContent(site.stakes.cta);
    expect(cta).toHaveAttribute('href', '#spot-the-lie');
  });
});
