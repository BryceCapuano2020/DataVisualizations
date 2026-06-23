/**
 * SPOT THE LIE tests — the signature side-by-side catch.
 *
 * The LOAD-BEARING property under test: the REJECTED verdict, the recomputed value, and the
 * delta are NOT literals — they come from the SAME live seam (`resolveVerification(...).recompute`)
 * the gate uses, run over the bundled story's FIXED rows. To stay un-brittle the expected
 * recomputed value is COMPUTED in the test from that same seam, then asserted against the render.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { SpotTheLie } from '../components/SpotTheLie';
import exampleStory from '../data/example-story.json';
import type { Story } from '../types/story';
import { resolveVerification } from '../lib/verification';

const FABRICATED_R = -0.93; // mirrors the component's demo lie

// Resolve the SAME live descriptor the component uses, from the bundled story (no API/mocks).
const story = exampleStory as unknown as Story;
const visual = story.visuals.find(
  (v) => v.stats?.relationship === 'correlation' && typeof v.stats?.pearson_r === 'number',
)!;
const descriptor = resolveVerification(visual.stats, story.datasets)!;
if (descriptor.mode !== 'live') throw new Error('expected a live correlation descriptor');
const recomputed = descriptor.recompute()!;
const expectedValue = descriptor.format(recomputed); // e.g. "−0.54"
const expectedDelta = Math.abs(FABRICATED_R - recomputed).toFixed(2); // e.g. "0.39"

describe('SpotTheLie', () => {
  it('renders both newsroom column labels', () => {
    render(<SpotTheLie />);
    expect(screen.getByText('Generic AI')).toBeInTheDocument();
    expect(screen.getByText('Throughline')).toBeInTheDocument();
  });

  it('shows the fabricated −0.93 as plain prose and the Throughline suspect as a flagged button', () => {
    render(<SpotTheLie />);
    // The Generic AI column states −0.93 as ordinary prose text.
    expect(screen.getByText(/correlation of −0\.93/)).toBeInTheDocument();
    // The Throughline suspect is an interactive (button) receipt carrying the same claimed value.
    const suspect = screen.getByRole('button', { name: /tap the flagged figure/i });
    expect(suspect.tagName).toBe('BUTTON');
    expect(suspect).toHaveTextContent('−0.93');
  });

  it('does not reveal the verdict before the suspect is checked', () => {
    render(<SpotTheLie />);
    expect(screen.queryByTestId('spot-reveal')).not.toBeInTheDocument();
    expect(screen.queryByTestId('spot-rejected')).not.toBeInTheDocument();
  });

  it('rejects the lie with the value recomputed LIVE from the real seam', () => {
    render(<SpotTheLie />);
    fireEvent.click(screen.getByTestId('spot-check'));

    // The REJECTED stamp appears.
    expect(screen.getByTestId('spot-rejected')).toHaveTextContent('REJECTED');

    // The recomputed value equals what the REAL seam produces — proving the catch is wired,
    // not hardcoded.
    expect(screen.getByTestId('spot-recomputed')).toHaveTextContent(expectedValue);

    // The reveal carries the REAL computed gap.
    expect(screen.getByTestId('spot-reveal')).toHaveTextContent(`off by ${expectedDelta}`);
  });
});
