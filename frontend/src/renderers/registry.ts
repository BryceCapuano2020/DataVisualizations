import type React from 'react';
import {
  JournalistStoryRenderer,
  type JournalistStoryRendererProps,
} from './JournalistStoryRenderer';
import { MarketResearchStoryRenderer } from './MarketResearchStoryRenderer';
import { IndustryForecasterStoryRenderer } from './IndustryForecasterStoryRenderer';

/**
 * Props every story-body renderer accepts. The journalist renderer's props are
 * the baseline; alternative genre renderers may ignore the optional fields.
 */
export type StoryRendererProps = JournalistStoryRendererProps;

export type StoryRenderer = React.FC<StoryRendererProps>;

/** The default genre when a story carries no `agent_type`. */
export const DEFAULT_AGENT_TYPE = 'journalist';

/**
 * Maps an agent_type to its story-body renderer. Absent agent_type ==
 * 'journalist'. Add a future genre by registering its renderer here (the key is
 * the genre's agent_type string, matching the schema enum + Go genre key).
 */
const registry: Record<string, StoryRenderer> = {
  journalist: JournalistStoryRenderer,
  'market-research': MarketResearchStoryRenderer,
  'industry-forecaster': IndustryForecasterStoryRenderer,
};

/**
 * Resolve the renderer for a story's `agent_type`. Absent agent_type falls back
 * to 'journalist'; an unknown agent_type also falls back to journalist (with a
 * console.warn) so an unexpected genre never breaks rendering.
 */
export function getRenderer(agentType?: string): StoryRenderer {
  const key = agentType ?? DEFAULT_AGENT_TYPE;
  const renderer = registry[key];
  if (!renderer) {
    console.warn(
      `[renderers] Unknown agent_type "${key}" — falling back to the journalist renderer.`,
    );
    return registry[DEFAULT_AGENT_TYPE];
  }
  return renderer;
}
