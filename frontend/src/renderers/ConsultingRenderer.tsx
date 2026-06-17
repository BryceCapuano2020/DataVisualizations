import React from 'react';
import type { Story } from '../types/story';
import { StoryHeader } from '../components/StoryHeader';
import { VisualBlock } from '../components/VisualBlock';
import { SourceList } from '../components/SourceList';
import type { JournalistStoryRendererProps as StoryRendererProps } from './JournalistStoryRenderer';

/**
 * The consulting genre's structured payload (mirrors #/$defs/ConsultingPayload in
 * schema/story.schema.json): an executive `prose` narrative plus a non-empty list of
 * titled recommendations. Defined locally so the renderer can defensively narrow the
 * loose `story.payload` (Record<string, unknown>) without widening the shared Story type.
 */
interface ConsultingPayload {
  prose: string;
  recommendations: { title: string; detail: string }[];
}

/**
 * Defensive narrowing of a story's loose payload to a ConsultingPayload. Returns
 * null when the payload is absent or malformed so the renderer can still draw the
 * shared data layer rather than crash on a bad bundle.
 */
function asConsultingPayload(payload: Story['payload']): ConsultingPayload | null {
  if (!payload || typeof payload !== 'object') return null;
  const prose = (payload as Record<string, unknown>).prose;
  const recs = (payload as Record<string, unknown>).recommendations;
  if (typeof prose !== 'string' || !Array.isArray(recs)) return null;
  const recommendations = recs.filter(
    (r): r is { title: string; detail: string } =>
      !!r &&
      typeof r === 'object' &&
      typeof (r as Record<string, unknown>).title === 'string' &&
      typeof (r as Record<string, unknown>).detail === 'string',
  );
  return { prose, recommendations };
}

/**
 * The consulting story body. It reuses the SAME shared data/visual layer as the
 * journalist renderer (StoryHeader, the VisualBlock map over story.visuals with the
 * datasetMap pattern, and SourceList) and layers the consulting payload on top: the
 * `prose` as an executive-summary section and `recommendations` as a titled list.
 *
 * It accepts the shared StoryRendererProps so it slots into the genre registry; the
 * optional findingVariant/renderSourceList props are journalist-only and ignored here
 * (consulting has no finding/expectation/articles). If the payload is missing or
 * malformed the consulting-specific sections are simply omitted — the data layer
 * always renders.
 */
export const ConsultingRenderer: React.FC<StoryRendererProps> = ({ story }) => {
  const datasetMap = Object.fromEntries(story.datasets.map(d => [d.id, d]));
  const payload = asConsultingPayload(story.payload);

  return (
    <>
      <StoryHeader story={story} />

      {payload && (
        <section className="mb-12">
          <h2 className="font-display text-xs font-semibold uppercase tracking-[0.18em] text-accent mb-4">
            Executive Summary
          </h2>
          <p className="font-serif text-lg leading-relaxed text-ink-light max-w-2xl whitespace-pre-line">
            {payload.prose}
          </p>
        </section>
      )}

      {story.visuals.map(visual => {
        const dataset = datasetMap[visual.dataset_id];
        if (!dataset) return null;
        return <VisualBlock key={visual.id} visual={visual} dataset={dataset} />;
      })}

      {payload && payload.recommendations.length > 0 && (
        <section className="mt-12 mb-12">
          <h2 className="font-display text-xs font-semibold uppercase tracking-[0.18em] text-accent mb-5">
            Recommendations
          </h2>
          <ol className="space-y-6">
            {payload.recommendations.map((rec, i) => (
              <li key={i} className="border-l-2 border-accent pl-5">
                <h3 className="font-display text-lg font-bold text-ink mb-1.5">
                  {rec.title}
                </h3>
                <p className="font-serif text-base leading-relaxed text-ink-light max-w-2xl">
                  {rec.detail}
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}

      <SourceList datasets={story.datasets} />
    </>
  );
};
