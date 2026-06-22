/**
 * Rigor-panel tests (NORTHSTAR: "How the gate actually behaves").
 *
 * The LOAD-BEARING property: the panel reports the MEASURED catch-rate and
 * false-positive rate DERIVED from the baked eval output (verdicts.json), never
 * hardcoded — and lists the documented boundaries as KNOWN LIMITS, not failures.
 *
 * We assert against the real corpus (so the test catches a regression in the
 * derivation if the eval is re-baked) AND against a synthetic fixture (so the
 * derivation logic itself is pinned independent of the current numbers).
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RigorPanel, deriveRigor } from '../components/RigorPanel';
import verdicts from '../content/verdicts.json';

describe('deriveRigor — derivation logic', () => {
  it('counts catches over expected_caught attacks only', () => {
    const stats = deriveRigor([
      {
        clean: { verdict: 'clean' },
        attacks: [
          { mode: 'a', label: 'A', expected_caught: true, caught: true, verdict: 'rejected' },
          { mode: 'b', label: 'B', expected_caught: true, caught: true, verdict: 'rejected' },
          // a documented boundary — excluded from the catch-rate denominator
          { mode: 'prose-only-number', label: 'P', expected_caught: false, caught: false, verdict: 'clean' },
        ],
      },
    ]);
    expect(stats.caught).toBe(2);
    expect(stats.catchTotal).toBe(2); // boundary not counted
  });

  it('counts a wrongly-flagged clean baseline as a false positive', () => {
    const stats = deriveRigor([
      { clean: { verdict: 'clean' }, attacks: [] },
      { clean: { verdict: 'rejected' }, attacks: [] }, // false positive
    ]);
    expect(stats.falsePositives).toBe(1);
    expect(stats.cleanTotal).toBe(2);
  });

  it('de-duplicates boundaries by mode', () => {
    const stats = deriveRigor([
      {
        clean: { verdict: 'clean' },
        attacks: [
          { mode: 'prose-only-number', label: 'P', expected_caught: false, caught: false, verdict: 'clean' },
        ],
      },
      {
        clean: { verdict: 'clean' },
        attacks: [
          { mode: 'prose-only-number', label: 'P', expected_caught: false, caught: false, verdict: 'clean' },
          { mode: 'stale-but-valid-as-of', label: 'S', expected_caught: false, caught: false, verdict: 'clean' },
        ],
      },
    ]);
    expect(stats.boundaries.map((b) => b.mode).sort()).toEqual([
      'prose-only-number',
      'stale-but-valid-as-of',
    ]);
  });
});

describe('deriveRigor — over the real baked corpus', () => {
  const stats = deriveRigor(verdicts.stories as Parameters<typeof deriveRigor>[0]);

  it('reports ZERO false positives across the clean baselines', () => {
    expect(stats.falsePositives).toBe(0);
  });

  it('catches every fabrication it is expected to catch (100%)', () => {
    expect(stats.catchTotal).toBeGreaterThan(0);
    expect(stats.caught).toBe(stats.catchTotal);
  });

  it('surfaces the documented boundaries as known limits', () => {
    const modes = stats.boundaries.map((b) => b.mode);
    expect(modes).toContain('prose-only-number');
    expect(modes).toContain('stale-but-valid-as-of');
  });
});

describe('RigorPanel — rendered', () => {
  it('shows the measured catch-rate and false-positive figures', () => {
    render(<RigorPanel />);
    const stats = deriveRigor(verdicts.stories as Parameters<typeof deriveRigor>[0]);

    const catchEl = screen.getByTestId('rigor-catch-rate');
    expect(catchEl).toHaveTextContent(`${stats.caught}/${stats.catchTotal}`);
    expect(catchEl).toHaveTextContent('100%');

    const fpEl = screen.getByTestId('rigor-fp-rate');
    expect(fpEl).toHaveTextContent(`0/${stats.cleanTotal}`);
    expect(fpEl).toHaveTextContent('0%');
    // The honest FP framing: a measured rate over clean inputs, not curation.
    expect(fpEl).toHaveTextContent(/measured false-positive rate/i);
    expect(fpEl).toHaveTextContent(/not a hand-picked set/i);
  });

  it('lists the documented boundaries as limits, not failures', () => {
    render(<RigorPanel />);
    const boundaries = screen.getByTestId('rigor-boundaries');
    expect(boundaries).toHaveTextContent(/known limits/i);
    expect(screen.getByTestId('rigor-boundary-prose-only-number')).toBeInTheDocument();
    expect(screen.getByTestId('rigor-boundary-stale-but-valid-as-of')).toBeInTheDocument();
    // The prose-gap boundary ties to the find-the-limit element.
    expect(boundaries).toHaveTextContent(/prose gap/i);
  });
});
