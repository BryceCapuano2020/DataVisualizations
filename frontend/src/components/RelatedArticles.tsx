import React from 'react';
import type { Article } from '../types/story';
import { site } from '../content/site';

interface RelatedArticlesProps {
  articles?: Article[];
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

export const RelatedArticles: React.FC<RelatedArticlesProps> = ({ articles }) => {
  if (!articles || articles.length === 0) return null;
  return (
    <section className="mt-12">
      <div className="mb-6 flex items-center gap-3">
        <span className="h-3 w-[3px] rounded-full bg-ink-muted" />
        <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-ink">
          {site.relatedArticles.heading}
        </h2>
      </div>
      <ul className="divide-y divide-surface-border border-y border-surface-border">
        {articles.map(article => (
          <li key={article.url} className="py-3.5">
            <a
              href={article.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4"
            >
              <span className="font-serif leading-snug text-ink-light group-hover:text-accent">
                {article.title}
              </span>
              <span className="shrink-0 text-xs uppercase tracking-wide text-ink-muted">
                {article.publisher} · {formatDate(article.published_at)}
              </span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
};
