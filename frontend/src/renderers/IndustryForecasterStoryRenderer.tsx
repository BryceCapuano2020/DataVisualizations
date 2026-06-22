import React from 'react';
import type { IndustryForecasterPayload } from '../types/story';
import { StoryHeader } from '../components/StoryHeader';
import { VisualBlock } from '../components/VisualBlock';
import { SourceList } from '../components/SourceList';
import { ThroughDivider } from '../components/Brand';
import { site } from '../content/site';
import type { StoryRendererProps } from './registry';

function formatAsOf(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

/**
 * The industry-forecaster story body — a forward-looking, on-demand explainer
 * driven by the bundle's `payload` (IndustryForecasterPayload). It mirrors the
 * market-research renderer (header card, ordered sections referencing charts by
 * visual id, dated coverage gaps, watch items, honest limits) but adds two
 * forward-specific beats: a lead `thesis` statement, and a signature
 * "Forward claims" block that lists each ATTRIBUTED projection with its basis
 * and cited source. The site never makes its own predictions — every
 * forward-looking claim is sourced to a named basis.
 */
export const IndustryForecasterStoryRenderer: React.FC<StoryRendererProps> = ({
  story,
  renderSourceList,
}) => {
  const payload = story.payload as IndustryForecasterPayload | undefined;

  // A valid industry-forecaster story always carries a payload; if it is missing,
  // fall back to the base header so the page never renders blank.
  if (!payload) {
    return <StoryHeader story={story} />;
  }

  const datasetMap = Object.fromEntries(story.datasets.map(d => [d.id, d]));
  const visualMap = Object.fromEntries(story.visuals.map(v => [v.id, v]));

  // Resolve a `grounds` id to a human-readable label: a dataset's
  // name/label/publisher or a visual's title, falling back to the raw id when it
  // doesn't resolve. Fully defensive — never throws on an unknown/odd id.
  const groundsLabel = (id: string): string => {
    const dataset = datasetMap[id] as
      | { name?: string; label?: string; publisher?: string }
      | undefined;
    if (dataset) {
      const fromDataset = dataset.name || dataset.label || dataset.publisher;
      if (typeof fromDataset === 'string' && fromDataset.trim()) return fromDataset;
    }
    const visualTitle = visualMap[id]?.title;
    if (typeof visualTitle === 'string' && visualTitle.trim()) return visualTitle;
    return id;
  };

  const {
    subject,
    coverage,
    sections,
    forward_claims: forwardClaims,
    watch_items: watchItems,
    limits,
  } = payload;

  return (
    <>
      <StoryHeader story={story} />

      {/* Explainer header: as-of, subject, the forward thesis, and what it covers. */}
      <section className="mb-12 rounded-xl border border-surface-border bg-surface-card p-7">
        <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1.5">
          <span className="rounded bg-accent/10 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-accent">
            {subject.kind}
          </span>
          <span className="text-base font-semibold text-ink">{subject.name}</span>
          {subject.ticker && (
            <span className="rounded bg-surface-inset px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-ink-muted">
              {subject.ticker}
            </span>
          )}
          <span className="text-xs text-ink-muted">{site.provenance.source} · {subject.source}</span>
        </div>
        <time className="block text-xs font-semibold uppercase tracking-[0.14em] text-ink-muted">
          {site.provenance.asOf} {formatAsOf(payload.as_of)}
        </time>

        {/* The forward throughline — rendered as a prominent lead statement. */}
        {payload.thesis && (
          <div className="mt-5 border-t border-surface-border pt-5">
            <h2 className="mb-2 text-xs font-bold uppercase tracking-[0.2em] text-accent">
              {site.industryForecaster.thesisLabel}
            </h2>
            <p className="font-serif text-xl font-medium leading-relaxed text-ink max-w-2xl">
              {payload.thesis}
            </p>
          </div>
        )}

        {coverage.covered.length > 0 && (
          <div className="mt-5 border-t border-surface-border pt-5">
            <h2 className="mb-3 text-xs font-bold uppercase tracking-[0.2em] text-ink">
              {site.industryForecaster.covers}
            </h2>
            <ul className="list-disc space-y-1.5 pl-5 font-serif text-sm leading-relaxed text-ink-light">
              {coverage.covered.map((item, i) => (
                <li key={i}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* Ordered explainer sections; each references charts by visual id. The
          through-line divider carries the brand motif between sections. */}
      {sections.map((section, i) => (
        <section key={i} className="mb-12">
          {i > 0 && <ThroughDivider className="mb-12" />}
          <div className="mb-3 flex items-baseline gap-2.5">
            <span className="kicker text-accent">{String(i + 1).padStart(2, '0')}</span>
            <span aria-hidden className="kicker text-ink-muted/50">—</span>
          </div>
          <h2 className="mb-4 font-display text-[1.65rem] font-bold leading-tight tracking-[-0.01em] text-ink">
            {section.heading}
          </h2>
          <p className="font-serif text-lg leading-relaxed text-ink-light max-w-2xl">
            {section.prose}
          </p>
          {(section.visual_ids ?? []).map(vid => {
            const visual = visualMap[vid];
            if (!visual) return null;
            const dataset = datasetMap[visual.dataset_id];
            if (!dataset) return null;
            return <VisualBlock key={vid} visual={visual} dataset={dataset} datasets={story.datasets} slug={story.slug} />;
          })}
        </section>
      ))}

      {/* Forward claims — the genre's signature block. Every projection is
          ATTRIBUTED to a named basis + cited source; none is the site's own
          prediction. */}
      {forwardClaims && forwardClaims.length > 0 && (
        <section className="my-12 rounded-xl border border-accent/25 bg-accent/[0.05] p-7">
          <div className="mb-3 flex items-center gap-3">
            <span className="h-3 w-[3px] rounded-full bg-accent" />
            <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-accent">
              {site.industryForecaster.forwardClaims}
            </h2>
          </div>
          <p className="mb-5 font-serif text-sm italic leading-relaxed text-ink-muted">
            {site.industryForecaster.forwardClaimsNote}
          </p>
          <ul className="space-y-4">
            {forwardClaims.map((fc, i) => {
              const hasSource = typeof fc.source === 'string' && fc.source.trim().length > 0;
              const grounds = Array.isArray(fc.grounds)
                ? fc.grounds.filter((g): g is string => typeof g === 'string' && g.trim().length > 0)
                : [];
              return (
                <li key={i} className="border-t border-accent/15 pt-4 first:border-t-0 first:pt-0">
                  <p className="font-serif text-sm leading-relaxed text-ink-light">{fc.claim}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                    {fc.basis && (
                      <span className="rounded bg-accent/10 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-accent">
                        {fc.basis}
                      </span>
                    )}
                    {hasSource ? (
                      <span className="text-xs text-ink-muted">
                        {site.provenance.source} · {fc.source}
                      </span>
                    ) : grounds.length > 0 ? (
                      <span className="text-xs text-ink-muted">
                        <span className="font-semibold uppercase tracking-wide text-ink-muted">
                          {site.industryForecaster.groundedIn}
                        </span>{' '}
                        {grounds.map(groundsLabel).join(' · ')}
                      </span>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {/* Honest, dated coverage gaps — never fabricated to fill a gap. */}
      {coverage.gaps.length > 0 && (
        <section className="my-12 rounded-xl border border-amber-500/25 bg-amber-500/[0.06] p-7">
          <div className="mb-5 flex items-center gap-3">
            <span className="h-3 w-[3px] rounded-full bg-amber-400" />
            <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-amber-300">
              {site.industryForecaster.coverageGaps}
            </h2>
          </div>
          <ul className="space-y-4">
            {coverage.gaps.map((gap, i) => (
              <li key={i} className="border-t border-amber-500/15 pt-4 first:border-t-0 first:pt-0">
                <p className="text-sm font-semibold text-ink">{gap.what}</p>
                <p className="mt-1 font-serif text-sm leading-relaxed text-ink-muted">
                  {gap.reason}{' '}
                  <span className="text-xs italic">(as of {formatAsOf(gap.as_of)})</span>
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Forward-looking-but-non-predictive watch items (NOT forecasts). */}
      {watchItems && watchItems.length > 0 && (
        <section className="my-12 rounded-xl border border-surface-border bg-surface-card p-7">
          <div className="mb-3 flex items-center gap-3">
            <span className="h-3 w-[3px] rounded-full bg-accent" />
            <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-ink">
              {site.industryForecaster.whatToWatch}
            </h2>
          </div>
          <p className="mb-4 font-serif text-sm italic leading-relaxed text-ink-muted">
            {site.industryForecaster.watchNote}
          </p>
          <ul className="list-disc space-y-1.5 pl-5 font-serif text-sm leading-relaxed text-ink-light">
            {watchItems.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </section>
      )}

      {/* Honest limits — what this explainer does NOT establish. */}
      <section className="my-12 border-t border-surface-border pt-7">
        <h2 className="mb-3 text-xs font-bold uppercase tracking-[0.2em] text-ink-muted">
          {site.industryForecaster.honestLimits}
        </h2>
        <p className="font-serif text-sm leading-relaxed text-ink-muted max-w-2xl">
          {limits}
        </p>
      </section>

      {renderSourceList ? renderSourceList(story.datasets) : <SourceList datasets={story.datasets} />}
    </>
  );
};
