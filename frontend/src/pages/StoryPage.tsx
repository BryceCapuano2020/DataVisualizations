import React, { useEffect, useMemo, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { getStory } from '../api/client';
import type { Story } from '../types/story';
import { getRenderer } from '../renderers/registry';
import exampleStory from '../data/example-story.json';
import demoStory from '../data/demo-story.json';
import { Wordmark, ThroughRule } from '../components/Brand';
import { DemoDataBanner } from '../components/DemoDataBanner';
import { HonestLimits } from '../components/HonestLimits';
import { FindTheLimit } from '../components/FindTheLimit';
import { VerificationToggle } from '../components/VerificationToggle';
import {
  VerificationModeProvider,
  useVerificationMode,
} from '../context/VerificationMode';
import {
  resolveVerification,
  storyVerifiableVisuals,
  type LiveDescriptor,
} from '../lib/verification';
import { site } from '../content/site';
import { isStructureFirstStory } from './storyKind';

/** Shared reading measure for article prose + chrome. */
const CONTAINER = 'mx-auto w-full max-w-3xl px-5 sm:px-8';

/** Full-bleed brand bar shown atop every article, consistent with the landing. */
const ArticleMasthead: React.FC = () => (
  <header>
    <div className="border-b border-surface-border">
      <div className={`${CONTAINER} flex items-center justify-between py-3.5`}>
        <Wordmark as="link" size="sm" />
        <Link
          to="/"
          className="kicker transition-colors hover:text-accent"
        >
          {site.article.backToStories}
        </Link>
      </div>
    </div>
    <ThroughRule />
  </header>
);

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
        // API unreachable — fall back to a bundled story when the slug is one we ship offline.
        if (slug === (demoStory as Story).slug) {
          setStory(demoStory as Story);
          setUsingMock(true);
        } else if (slug === (exampleStory as Story).slug || slug === 'example') {
          setStory(exampleStory as Story);
          setUsingMock(true);
        } else {
          setError(site.article.loadError);
        }
        setLoading(false);
      });
  }, [slug]);

  if (loading) {
    return (
      <div className="min-h-screen">
        <ArticleMasthead />
        <div className={`${CONTAINER} animate-pulse py-16`}>
          <div className="mb-5 h-2.5 w-32 rounded bg-surface-border-strong/60" />
          <div className="mb-3 h-9 w-[92%] rounded bg-surface-border-strong/50" />
          <div className="mb-7 h-9 w-[70%] rounded bg-surface-border-strong/50" />
          <div className="mb-2.5 h-4 w-full rounded bg-surface-border/70" />
          <div className="h-4 w-[85%] rounded bg-surface-border/70" />
        </div>
      </div>
    );
  }

  if (error || !story) {
    return (
      <div className="min-h-screen">
        <ArticleMasthead />
        <div className="py-24 text-center">
          <p className="font-display text-2xl font-semibold text-ink">{site.article.notFound.title}</p>
          <p className="mx-auto mt-3 max-w-sm font-serif text-[15px] leading-relaxed text-ink-muted">
            {error ?? site.article.notFound.body}
          </p>
          <Link
            to="/"
            className="mt-6 inline-block kicker text-accent hover:text-accent-strong"
          >
            {site.article.backToBrand}
          </Link>
        </div>
      </div>
    );
  }

  const verifiable = storyVerifiableVisuals(story);

  return (
    <div className="min-h-screen">
      <ArticleMasthead />
      <article className={`${CONTAINER} py-12 sm:py-16`}>
        {usingMock && <DemoDataBanner className="mb-8" />}
        <VerificationModeProvider available={verifiable.length > 0}>
          <StoryBody story={story} />
        </VerificationModeProvider>
        <div className="mt-16">
          <ThroughRule />
          <div className="flex items-center justify-between pt-6">
            <Link
              to="/"
              className="kicker text-ink-muted transition-colors hover:text-accent"
            >
              {site.article.backToStories}
            </Link>
            <Wordmark as="link" size="sm" />
          </div>
        </div>
      </article>
    </div>
  );
};

/**
 * The loaded-story body, inside the verification-mode provider. Renders the
 * genre body, the reader-facing toggle (self-gated to verifiable stories), and —
 * ONLY in verification mode — the page-level verification furniture
 * (find-the-limit, then HonestLimits = real incident + causal limit + rigor
 * panel), each mounted ONCE per page.
 */
const StoryBody: React.FC<{ story: Story }> = ({ story }) => {
  const { enabled } = useVerificationMode();
  const structureFirst = isStructureFirstStory(story);
  const renderer = getRenderer(story.agent_type);

  // Find-the-limit's badge path is the CURRENT story's first LIVE (client-
  // recomputable) visual — its device, rows, and tolerance, not a hardcoded
  // flagship. When the story carries only heavy certified-offline visuals (no
  // live device), it stays null and FindTheLimit degrades to a generic
  // illustrative example. Resolved through the same seam the toggle is gated on.
  const liveDescriptor = useMemo<LiveDescriptor | null>(() => {
    for (const v of story.visuals) {
      const d = resolveVerification(v.stats, story.datasets);
      if (d && d.mode === 'live') return d;
    }
    return null;
  }, [story]);

  return (
    <>
      {/* Genre-agnostic reading↔verification toggle, mounted prominently at the
          top — replaces the old in-renderer VerifyHook; self-gated to stories
          with verifiable content. */}
      <VerificationToggle />
      {React.createElement(renderer, {
        story,
        findingVariant: structureFirst ? 'structure' : 'flip',
      })}
      {enabled && (
        <div className="mt-12 flex flex-col gap-8">
          {/* Page-level verification furniture — mounted ONCE, not per visual.
              FindTheLimit drives its badge path from THIS story's first live
              device (or a generic illustrative example when the story is
              heavy-only); HonestLimits composes the real miss, the causal
              boundary, and the derived rigor numbers into the credibility close. */}
          <FindTheLimit descriptor={liveDescriptor} />
          <HonestLimits />
        </div>
      )}
    </>
  );
};
