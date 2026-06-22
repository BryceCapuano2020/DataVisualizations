/**
 * Real-incident anchor tests — the anti-"it's circular" element (NORTHSTAR).
 *
 * The LOAD-BEARING property under test is HONESTY OF FRAMING: the card must state
 * the real figures (−0.93 claimed vs −0.958 actual), name the commit, and credit
 * the catch to HUMAN REVIEW — never to the gate (overclaiming here is self-
 * defeating for a project branded on not overclaiming).
 *
 * Placement note: RealIncident is now PAGE-LEVEL verification furniture (mounted
 * once in StoryPage when verification mode is on), not per-visual. Its mount
 * gating is covered by the verification-mode context + toggle tests; here we test
 * the card's honest framing in isolation.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RealIncident } from '../components/RealIncident';

describe('RealIncident (honest framing)', () => {
  it('states the real claimed vs. actual figures and the commit', () => {
    render(<RealIncident />);
    const card = screen.getByTestId('real-incident');
    expect(card.textContent).toContain('−0.93'); // the agent's fabricated claim
    expect(card.textContent).toContain('−0.958'); // the real r on its rows
    expect(card.textContent).toContain('2ea7364'); // the removal commit
  });

  it('credits the catch to human review, NOT the gate', () => {
    render(<RealIncident />);
    const text = screen.getByTestId('real-incident').textContent ?? '';
    expect(text).toMatch(/human/i); // caught in human review
    expect(text).toMatch(/gate did not catch/i); // explicit: not a gate catch
    // It must explain the slip: prose, no badge to recompute.
    expect(text).toMatch(/prose/i);
    expect(text).toMatch(/badge/i);
  });

  it('names the prose gap as why every number must be a recomputed badge', () => {
    render(<RealIncident />);
    const text = screen.getByTestId('real-incident').textContent ?? '';
    expect(text).toMatch(/recomputed badge/i);
  });
});
