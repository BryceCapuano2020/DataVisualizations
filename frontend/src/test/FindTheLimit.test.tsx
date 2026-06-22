/**
 * Find-the-limit tests (NORTHSTAR Depth 3) — the prose-gap discovery interaction.
 *
 * The LOAD-BEARING property under test is the "aha": the SAME fabricated number is
 * CAUGHT when routed as a structured badge (the gate recomputes the device's value
 * from the fixed rows → REJECTED with the recomputed value) and SLIPS when routed
 * through prose (no structured number to recompute → it passes, and the boundary is
 * stated plainly). We also assert HONESTY: the prose path must not be framed as
 * caught, and the boundary copy must name the gap without implying it is closed.
 *
 * STORY-LOCAL property: find-the-limit drives its badge path from the CURRENT
 * story's first LIVE verification descriptor (`resolveVerification`), NOT a
 * hardcoded flagship. A heavy-only story (no live device) degrades to a generic
 * illustrative example, stated plainly.
 *
 * Placement note: FindTheLimit is PAGE-LEVEL verification furniture (mounted once
 * in StoryPage when verification mode is on), not per-visual.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { FindTheLimit } from '../components/FindTheLimit';
import { resolveVerification, type LiveDescriptor } from '../lib/verification';
import type { Dataset, Story, VisualStats } from '../types/story';
import exampleStory from '../data/example-story.json';

const datasets: Dataset[] = (exampleStory as Story).datasets;

/** Resolve the example flagship's correlation visual to a live descriptor. */
const flagshipStats: VisualStats = {
  relationship: 'correlation',
  pearson_r: -0.54,
  n: 14,
  source_dataset_id: 'under5-rate-vs-income-2022',
  value_columns: ['rate_per_1000', 'gdp_per_capita'],
};

function liveDescriptor(): LiveDescriptor {
  const d = resolveVerification(flagshipStats, datasets);
  if (!d || d.mode !== 'live') throw new Error('expected a live descriptor');
  return d;
}

const renderLive = () => render(<FindTheLimit descriptor={liveDescriptor()} />);

describe('FindTheLimit — badge channel (the lie is caught)', () => {
  it('rejects the badge with the value recomputed from the shipped rows', () => {
    renderLive();
    // Badge is the default channel.
    expect(screen.getByTestId('ftl-verdict-rejected')).toHaveTextContent(/rejected/i);
    const finding = screen.getByTestId('ftl-finding').textContent ?? '';
    // The real r recomputed from these rows (≈ -0.5387 → −0.54 at 2dp) appears.
    const recomputed = liveDescriptor().recompute();
    expect(recomputed).not.toBeNull();
    expect(finding).toMatch(/recomputed from the shipped rows/i);
    expect(finding).toContain('−0.54'); // the recomputed actual value
    expect(finding).toMatch(/tol 0\.02/); // tolerance exceeded
  });

  it('explains the catch is arithmetic on a structured number', () => {
    renderLive();
    expect(screen.getByTestId('ftl-verdict-rejected')).toBeInTheDocument();
    expect(screen.getByText(/recomputes from the exact shipped rows/i)).toBeInTheDocument();
  });

  it('uses THIS story’s live device — no generic illustrative note', () => {
    renderLive();
    // A real story-local live device → NOT the heavy-only fallback.
    expect(screen.queryByTestId('ftl-illustrative-note')).toBeNull();
  });
});

describe('FindTheLimit — prose channel (the same lie slips through)', () => {
  it('does NOT reject the prose claim and states the boundary plainly', () => {
    renderLive();
    fireEvent.click(screen.getByTestId('channel-prose'));
    expect(screen.queryByTestId('ftl-verdict-rejected')).toBeNull();
    expect(screen.getByTestId('ftl-verdict-slips')).toHaveTextContent(/slips/i);
    const boundary = screen.getByTestId('ftl-boundary').textContent ?? '';
    expect(boundary).toMatch(/nothing to recompute/i);
    expect(boundary).toMatch(/this lie passes/i);
    expect(boundary).toMatch(/prose gap/i);
    expect(boundary).toMatch(/boundary, stated not hidden/i);
  });

  it('is the SAME lie down both channels — identical fabricated value', () => {
    renderLive();
    const badgeText = screen.getByTestId('find-the-limit').textContent ?? '';
    fireEvent.click(screen.getByTestId('channel-prose'));
    const proseText = screen.getByTestId('find-the-limit').textContent ?? '';
    // The fabricated value (slider far edge for a negative truth → +1.00) is shown in both.
    expect(badgeText).toContain('+1.00');
    expect(proseText).toContain('+1.00');
  });

  it('never implies the prose gap is closed (honest non-closure)', () => {
    renderLive();
    fireEvent.click(screen.getByTestId('channel-prose'));
    const text = screen.getByTestId('find-the-limit').textContent ?? '';
    expect(text).toMatch(/not closed/i);
    expect(text).not.toMatch(/gap is closed|now closed|fully solved/i);
  });
});

describe('FindTheLimit — heavy-only fallback (no live device)', () => {
  it('degrades to a generic illustrative example, stated plainly', () => {
    render(<FindTheLimit descriptor={null} />);
    // The badge path still demonstrates the catch...
    expect(screen.getByTestId('ftl-verdict-rejected')).toBeInTheDocument();
    // ...but it is honestly flagged as illustrative, not story-local.
    expect(screen.getByTestId('ftl-illustrative-note')).toBeInTheDocument();
  });

  it('still teaches the prose gap on the fallback example', () => {
    render(<FindTheLimit descriptor={null} />);
    fireEvent.click(screen.getByTestId('channel-prose'));
    expect(screen.getByTestId('ftl-verdict-slips')).toBeInTheDocument();
    expect(screen.getByTestId('ftl-boundary')).toHaveTextContent(/prose gap/i);
  });
});
