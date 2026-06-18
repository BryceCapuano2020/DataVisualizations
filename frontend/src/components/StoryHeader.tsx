import React from 'react';
import type { Story } from '../types/story';
import { site } from '../content/site';

interface StoryHeaderProps {
  story: Pick<Story, 'title' | 'dek' | 'published_at' | 'topic_tags'>;
}

function formatDate(iso: string | null): string {
  if (!iso) return site.article.unpublished;
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

export const StoryHeader: React.FC<StoryHeaderProps> = ({ story }) => (
  <header className="mb-12">
    {story.topic_tags.length > 0 && (
      <div className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-1">
        {story.topic_tags.map((tag, i) => (
          <React.Fragment key={tag}>
            {i > 0 && <span aria-hidden className="text-ink-muted/40">·</span>}
            <span className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
              {tag.replace(/-/g, ' ')}
            </span>
          </React.Fragment>
        ))}
      </div>
    )}
    <h1 className="font-display text-[2.1rem] font-bold leading-[1.06] tracking-[-0.015em] text-ink sm:text-[2.9rem]">
      {story.title}
    </h1>
    {/* Through-line: a short accent thread under the headline. */}
    <div aria-hidden className="through-line mt-6 mb-6" />
    <p className="max-w-2xl font-serif text-xl leading-relaxed text-ink-light sm:text-[1.35rem]">
      {story.dek}
    </p>
    <div className="mt-7 flex items-center gap-3 border-t border-surface-border pt-5">
      <span className="kicker">{site.brand.name}</span>
      <span aria-hidden className="h-3 w-px bg-surface-border-strong" />
      <time className="kicker">{formatDate(story.published_at)}</time>
    </div>
  </header>
);
