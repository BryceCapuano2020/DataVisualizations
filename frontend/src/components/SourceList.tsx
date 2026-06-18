import React from 'react';
import type { Dataset } from '../types/story';
import { site } from '../content/site';

interface SourceListProps {
  datasets: Dataset[];
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

export const SourceList: React.FC<SourceListProps> = ({ datasets }) => {
  // Resolve a dataset id to its publisher for derived-dataset lineage labels.
  const publisherById = Object.fromEntries(datasets.map(d => [d.id, d.publisher]));

  return (
    <section className="mt-14 rounded-xl border border-surface-border bg-surface-card p-7">
      <div className="mb-6 flex items-center gap-3">
        <span className="h-3 w-[3px] rounded-full bg-accent" />
        <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-ink">
          {site.provenance.dataSourcesHeading}
        </h2>
      </div>
      <ul className="space-y-5">
        {datasets.map(ds => {
          const lineage = (ds.derived_from ?? [])
            .map(id => publisherById[id] ?? id)
            .filter((v, i, a) => a.indexOf(v) === i);
          return (
            <li key={ds.id} className="border-t border-surface-border pt-5 first:border-t-0 first:pt-0">
              <div className="mb-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-1.5">
                <a
                  href={ds.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-sm font-semibold text-accent decoration-accent/40 underline-offset-2 hover:text-accent-strong hover:underline"
                >
                  {ds.publisher}
                </a>
                <span className="rounded bg-surface-inset px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-ink-muted">
                  {ds.license}
                </span>
                {lineage.length > 0 && (
                  <span className="rounded bg-accent/10 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-accent">
                    {site.provenance.derived} · {lineage.join(' + ')}
                  </span>
                )}
                <span className="text-xs text-ink-muted">
                  {site.provenance.retrieved} {formatDate(ds.retrieved_at)}
                </span>
              </div>
              {ds.methodology_note && (
                <p className="mt-1 font-serif text-sm leading-relaxed text-ink-muted">
                  {ds.methodology_note}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
};
