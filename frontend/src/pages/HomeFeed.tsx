import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { listStories } from '../api/client';
import type { StorySummary } from '../types/story';
import exampleStory from '../data/example-story.json';

function formatDate(iso: string | null): string {
  if (!iso) return '';
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

/**
 * A genre-aware preview strip for non-journalist (market-research) cards: a small
 * "AS OF <date>" badge plus the one-line headline. Renders nothing for
 * journalist cards (no genre_preview), so they look exactly as before.
 */
const GenrePreviewLine: React.FC<{ preview: StorySummary['genre_preview'] }> = ({ preview }) => {
  if (!preview) return null;
  return (
    <div className="mb-3" data-testid="genre-preview">
      <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-accent">
        As of {formatDate(preview.as_of)}
      </span>
      {preview.headline && (
        <p className="mt-2 font-serif text-[15px] font-semibold leading-snug text-ink-light">
          {preview.headline}
        </p>
      )}
    </div>
  );
};

export const HomeFeed: React.FC = () => {
  const [stories, setStories] = useState<StorySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [usingMock, setUsingMock] = useState(false);

  useEffect(() => {
    listStories()
      .then(data => { setStories(data); setLoading(false); })
      .catch(() => {
        // Fall back to example story as a card
        const ex = exampleStory as { slug: string; title: string; dek: string; topic_tags: string[]; published_at: string | null };
        setStories([{
          slug: ex.slug,
          title: ex.title,
          dek: ex.dek,
          topic_tags: ex.topic_tags,
          published_at: ex.published_at,
        }]);
        setUsingMock(true);
        setLoading(false);
      });
  }, []);

  return (
    <div className="mx-auto max-w-5xl px-4 sm:px-6">
      {/* Masthead */}
      <header className="border-b border-surface-border-strong">
        <div className="flex items-center justify-between py-3">
          <span className="text-[11px] font-semibold uppercase tracking-[0.18em] text-ink-muted">
            Sourced · Traceable · Twice Weekly
          </span>
          <Link
            to="/review"
            className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted hover:text-accent"
            title="Admin review queue"
          >
            Review
          </Link>
        </div>
        <div className="border-t border-surface-border py-10 text-center sm:py-14">
          <h1 className="font-display text-6xl font-black tracking-[-0.02em] text-ink sm:text-7xl">
            DataViz
          </h1>
          <p className="mx-auto mt-5 max-w-xl font-serif text-lg leading-relaxed text-ink-light">
            Trustworthy data on under-reported stories — every number drawn
            from a sourced, traceable dataset.
          </p>
        </div>
      </header>

      <main className="py-12">
        {usingMock && (
          <div className="mb-10 rounded-lg border border-amber-500/25 bg-amber-500/10 px-4 py-2.5 text-sm text-amber-300">
            Dev mode — showing example story (API not reachable).
          </div>
        )}

        <div className="mb-8 flex items-center gap-3">
          <span className="h-3 w-[3px] rounded-full bg-accent" />
          <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-ink">
            Latest Stories
          </h2>
        </div>

        {loading ? (
          <div className="animate-pulse text-ink-muted">Loading…</div>
        ) : stories.length === 0 ? (
          <p className="text-ink-muted">No published stories yet.</p>
        ) : (
          <ul className="grid gap-5 sm:grid-cols-2">
            {stories.map(story => (
              <li key={story.slug}>
                <Link
                  to={`/story/${story.slug}`}
                  className="group flex h-full flex-col rounded-xl border border-surface-border bg-surface-card p-7 transition-colors duration-150 hover:border-surface-border-strong hover:bg-surface-raised"
                >
                  {story.topic_tags.length > 0 && (
                    <div className="mb-3 flex flex-wrap gap-x-3 gap-y-1">
                      {story.topic_tags.map(tag => (
                        <span
                          key={tag}
                          className="text-[10px] font-semibold uppercase tracking-[0.18em] text-accent"
                        >
                          {tag.replace(/-/g, ' ')}
                        </span>
                      ))}
                    </div>
                  )}
                  <h3 className="mb-2.5 font-display text-2xl font-bold leading-[1.12] tracking-[-0.01em] text-ink decoration-2 underline-offset-4 group-hover:underline">
                    {story.title}
                  </h3>
                  {story.genre_preview ? (
                    <GenrePreviewLine preview={story.genre_preview} />
                  ) : (
                    <p className="mb-5 font-serif text-[15px] leading-relaxed text-ink-light">
                      {story.dek}
                    </p>
                  )}
                  {story.published_at && (
                    <time className="mt-auto text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
                      {formatDate(story.published_at)}
                    </time>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>

      <footer className="border-t border-surface-border py-8 text-center text-xs text-ink-muted">
        Every chart renders only numbers that exist in a committed, sourced dataset.
      </footer>
    </div>
  );
};
