import React from 'react';
import type { Dataset, Story } from '../types/story';
import { StoryHeader } from '../components/StoryHeader';
import { VisualBlock } from '../components/VisualBlock';
import { SourceList } from '../components/SourceList';
import { RelatedArticles } from '../components/RelatedArticles';
import { FindingReveal } from '../components/FindingReveal';
import { VerifyHook } from '../components/VerifyHook';

export interface JournalistStoryRendererProps {
  story: Story;
  /**
   * FindingReveal variant. StoryPage passes 'structure' for typology/defiers
   * stories and 'flip' otherwise; DraftReview omits it so FindingReveal keeps its
   * own default — both preserved exactly as before this extraction.
   */
  findingVariant?: 'flip' | 'structure';
  /**
   * Optional slot for the source list. DraftReview wraps it in review chrome;
   * StoryPage (and the default here) renders it plain. Lets each caller keep its
   * exact prior markup while sharing the rest of the body.
   */
  renderSourceList?: (datasets: Dataset[]) => React.ReactNode;
}

/**
 * The journalist story body — extracted from StoryPage so a genre registry can
 * route to alternative renderers. Order, class names, and props otherwise match
 * the original inline body: StoryHeader → FindingReveal → VerifyHook (the orient
 * frame, self-gated to stories with a tamperable visual) → visuals (VisualBlock
 * map) → SourceList → RelatedArticles.
 */
export const JournalistStoryRenderer: React.FC<JournalistStoryRendererProps> = ({
  story,
  findingVariant,
  renderSourceList,
}) => {
  const datasetMap = Object.fromEntries(story.datasets.map(d => [d.id, d]));

  return (
    <>
      <StoryHeader story={story} />
      <FindingReveal
        finding={story.finding}
        expectation={story.expectation}
        variant={findingVariant}
      />
      {/* Orienting frame for the <60s read: states the verification premise and
          points down to the interactive hook. Self-gates to stories that carry
          a tamperable visual, so it never promises a hook that isn't there. */}
      <VerifyHook story={story} />
      {story.visuals.map(visual => {
        const dataset = datasetMap[visual.dataset_id];
        if (!dataset) return null;
        return <VisualBlock key={visual.id} visual={visual} dataset={dataset} datasets={story.datasets} />;
      })}
      {renderSourceList ? renderSourceList(story.datasets) : <SourceList datasets={story.datasets} />}
      <RelatedArticles articles={story.articles} />
    </>
  );
};
