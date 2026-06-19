/**
 * Tests for the renderer registry — getRenderer resolves a story's agent_type to
 * a renderer. Absent agent_type == 'journalist'; an explicit 'journalist'
 * resolves to the same renderer; an unknown genre falls back to journalist and
 * warns (so an unexpected genre never breaks rendering).
 */

import { describe, it, expect, vi, afterEach } from 'vitest';
import { getRenderer } from '../renderers/registry';
import { JournalistStoryRenderer } from '../renderers/JournalistStoryRenderer';
import { MarketResearchStoryRenderer } from '../renderers/MarketResearchStoryRenderer';
import { IndustryForecasterStoryRenderer } from '../renderers/IndustryForecasterStoryRenderer';

describe('getRenderer', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('returns the journalist renderer when agent_type is absent', () => {
    expect(getRenderer(undefined)).toBe(JournalistStoryRenderer);
  });

  it("returns the journalist renderer for agent_type 'journalist'", () => {
    expect(getRenderer('journalist')).toBe(JournalistStoryRenderer);
  });

  it("returns the market-research renderer for agent_type 'market-research'", () => {
    expect(getRenderer('market-research')).toBe(MarketResearchStoryRenderer);
  });

  it("returns the industry-forecaster renderer for agent_type 'industry-forecaster'", () => {
    expect(getRenderer('industry-forecaster')).toBe(IndustryForecasterStoryRenderer);
  });

  it('falls back to the journalist renderer for an unknown genre and warns', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(getRenderer('unknownGenre')).toBe(JournalistStoryRenderer);
    expect(warn).toHaveBeenCalledOnce();
  });
});
