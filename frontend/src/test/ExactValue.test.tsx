/**
 * ExactValue tests — the "show the exact math" fold.
 *
 * The fold is a native <details>: its children stay mounted in the DOM even when
 * collapsed (so a rounded/plain string on top and the exact string behind the fold
 * coexist), and clicking the summary toggles the element's `open` state.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ExactValue } from '../components/ExactValue';

describe('ExactValue', () => {
  it('renders the summary label and the exact children (both in the DOM)', () => {
    render(
      <div>
        <span>off by 0.39</span>
        <ExactValue summary="Show the exact math">
          stats.pearson_r=−0.93 does NOT match actual r=−0.54 (|Δ|=0.39 &gt; tol 0.02).
        </ExactValue>
      </div>,
    );
    // Plain/rounded string on top and the exact string behind the fold coexist.
    expect(screen.getByText('off by 0.39')).toBeInTheDocument();
    expect(screen.getByText('Show the exact math')).toBeInTheDocument();
    expect(screen.getByText(/actual r=−0.54/)).toBeInTheDocument();
  });

  it('defaults the summary when none is given', () => {
    render(<ExactValue>exact content</ExactValue>);
    expect(screen.getByText('Show the exact math')).toBeInTheDocument();
    expect(screen.getByText('exact content')).toBeInTheDocument();
  });

  it('toggles the <details> open on summary click', () => {
    render(<ExactValue summary="Show the exact math">exact content</ExactValue>);
    const summary = screen.getByText('Show the exact math');
    const details = summary.closest('details') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(summary);
    expect(details.open).toBe(true);
    fireEvent.click(summary);
    expect(details.open).toBe(false);
  });
});
