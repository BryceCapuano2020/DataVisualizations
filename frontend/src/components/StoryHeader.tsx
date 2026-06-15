import React from 'react';
import type { Story } from '../types/story';

interface StoryHeaderProps {
  story: Pick<Story, 'title' | 'dek' | 'published_at' | 'topic_tags'>;
}

function formatDate(iso: string | null): string {
  if (!iso) return 'Unpublished';
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

export const StoryHeader: React.FC<StoryHeaderProps> = ({ story }) => (
  <header className="mb-12 border-b border-surface-border pb-9">
    {story.topic_tags.length > 0 && (
      <div className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-1">
        {story.topic_tags.map(tag => (
          <span
            key={tag}
            className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent"
          >
            {tag.replace(/-/g, ' ')}
          </span>
        ))}
      </div>
    )}
    <h1 className="font-display text-4xl sm:text-[2.9rem] font-bold leading-[1.08] tracking-[-0.01em] text-ink mb-5">
      {story.title}
    </h1>
    <p className="font-serif text-xl sm:text-[1.35rem] leading-relaxed text-ink-light mb-6 max-w-2xl">
      {story.dek}
    </p>
    <time className="block text-xs font-semibold uppercase tracking-[0.14em] text-ink-muted">
      {formatDate(story.published_at)}
    </time>
  </header>
);
