import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { getStory } from '../api/client';
import type { Story } from '../types/story';
import { StoryHeader } from '../components/StoryHeader';
import { VisualBlock } from '../components/VisualBlock';
import { SourceList } from '../components/SourceList';
import { RelatedArticles } from '../components/RelatedArticles';
import { FindingReveal } from '../components/FindingReveal';
import exampleStory from '../data/example-story.json';

/** Residual columns that mark a "defiers" (residuals-as-subject) dataset. */
const DEFIER_COLUMNS = ['predicted', 'residual', 'residual_z'];

/**
 * A story is "structure-first" (typology or defiers) — not a belief-flip — when
 * any dataset either declares a `cluster` label column, or declares all of the
 * residual columns (`predicted`, `residual`, `residual_z`). These shapes ADD
 * texture to a flat prior rather than overturning a wrong belief, so the
 * FindingReveal should not strike the expectation.
 */
export function isStructureFirstStory(story: Story): boolean {
  return story.datasets.some(d => {
    const names = new Set(d.columns.map(c => c.name));
    if (names.has('cluster')) return true;
    return DEFIER_COLUMNS.every(c => names.has(c));
  });
}

export const StoryPage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>();
  const [story, setStory] = useState<Story | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [usingMock, setUsingMock] = useState(false);

  useEffect(() => {
    if (!slug) return;
    setLoading(true); // eslint-disable-line react-hooks/set-state-in-effect
    setError(null);

    getStory(slug)
      .then(s => { setStory(s); setLoading(false); })
      .catch(() => {
        // API unreachable — fall back to bundled example
        if (slug === (exampleStory as Story).slug || slug === 'example') {
          setStory(exampleStory as Story);
          setUsingMock(true);
        } else {
          setError('Story not found or API unavailable.');
        }
        setLoading(false);
      });
  }, [slug]);

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[40vh]">
        <div className="animate-pulse text-ink-muted">Loading story…</div>
      </div>
    );
  }

  if (error || !story) {
    return (
      <div className="text-center py-20">
        <p className="text-ink-muted mb-4">{error ?? 'Story not found.'}</p>
        <Link to="/" className="text-accent hover:underline">← Back to home</Link>
      </div>
    );
  }

  const datasetMap = Object.fromEntries(story.datasets.map(d => [d.id, d]));
  const structureFirst = isStructureFirstStory(story);

  return (
    <article className="mx-auto max-w-3xl px-4 py-12 sm:px-6 sm:py-16">
      <Link
        to="/"
        className="mb-10 inline-block text-[11px] font-semibold uppercase tracking-[0.16em] text-ink-muted hover:text-accent"
      >
        ← DataViz
      </Link>
      {usingMock && (
        <div className="mb-6 rounded-lg border border-amber-500/25 bg-amber-500/10 px-4 py-2.5 text-sm text-amber-300">
          Dev mode — rendering bundled example story (API not reachable).
        </div>
      )}
      <StoryHeader story={story} />
      <FindingReveal
        finding={story.finding}
        expectation={story.expectation}
        variant={structureFirst ? 'structure' : 'flip'}
      />
      {story.visuals.map(visual => {
        const dataset = datasetMap[visual.dataset_id];
        if (!dataset) return null;
        return <VisualBlock key={visual.id} visual={visual} dataset={dataset} />;
      })}
      <SourceList datasets={story.datasets} />
      <RelatedArticles articles={story.articles} />
      <div className="mt-14 border-t border-surface-border pt-6">
        <Link
          to="/"
          className="text-[11px] font-semibold uppercase tracking-[0.16em] text-ink-muted hover:text-accent"
        >
          ← All stories
        </Link>
      </div>
    </article>
  );
};
