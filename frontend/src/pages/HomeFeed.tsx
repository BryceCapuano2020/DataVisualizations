import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import Lenis from 'lenis';
import Snap from 'lenis/snap';
import { listStories } from '../api/client';
import type { StorySummary } from '../types/story';
import exampleStory from '../data/example-story.json';
import { Wordmark, ThroughRule } from '../components/Brand';
import { StakesPullQuote } from '../components/StakesPullQuote';
import { VerificationHero } from '../components/VerificationHero';
import { SpotTheLie } from '../components/SpotTheLie';
import { StoryHandoff } from '../components/StoryHandoff';
import { DemoTour } from '../components/DemoTour';
import { DemoDataBanner } from '../components/DemoDataBanner';
import { site } from '../content/site';

function formatDate(iso: string | null): string {
  if (!iso) return '';
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

/** Shared page measure — a slightly wider editorial container. */
const CONTAINER = 'mx-auto w-full max-w-6xl px-5 sm:px-8';

/**
 * A genre-aware preview strip for non-journalist (market-research) cards: a small
 * "AS OF <date>" badge plus the one-line headline. Renders nothing for
 * journalist cards (no genre_preview), so they look exactly as before.
 */
const GenrePreviewLine: React.FC<{ preview: StorySummary['genre_preview'] }> = ({ preview }) => {
  if (!preview) return null;
  return (
    <div className="mb-3" data-testid="genre-preview">
      <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-tint px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-accent">
        {site.provenance.asOf} {formatDate(preview.as_of)}
      </span>
      {preview.headline && (
        <p className="mt-2.5 font-serif text-[15px] font-semibold leading-snug text-ink-light">
          {preview.headline}
        </p>
      )}
    </div>
  );
};

/** A single story card. */
const StoryCard: React.FC<{ story: StorySummary }> = ({ story }) => (
  <Link
    to={`/story/${story.slug}`}
    className="group relative flex h-full flex-col rounded-lg border border-surface-border bg-surface-card p-6 transition-colors duration-150 hover:border-accent/40 hover:bg-surface-raised focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
  >
    {/* Through-line motif: a hairline accent edge that lights on hover. */}
    <span
      aria-hidden
      className="absolute inset-x-0 top-0 h-px scale-x-0 bg-accent/70 transition-transform duration-200 group-hover:scale-x-100"
      style={{ transformOrigin: 'left' }}
    />
    {story.topic_tags.length > 0 && (
      <div className="mb-3.5 flex flex-wrap gap-x-3 gap-y-1">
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
    <h3 className="mb-2.5 font-display text-[1.6rem] font-bold leading-[1.13] tracking-[-0.01em] text-ink decoration-accent/60 decoration-1 underline-offset-[5px] group-hover:underline">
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
      <time className="mt-auto pt-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
        {formatDate(story.published_at)}
      </time>
    )}
  </Link>
);

/** Loading placeholder shaped like the real card grid. */
const SkeletonCard: React.FC = () => (
  <div className="flex h-full animate-pulse flex-col rounded-lg border border-surface-border bg-surface-card p-6">
    <div className="mb-4 h-2 w-20 rounded bg-surface-border-strong/60" />
    <div className="mb-2.5 h-5 w-[88%] rounded bg-surface-border-strong/50" />
    <div className="mb-5 h-5 w-[62%] rounded bg-surface-border-strong/50" />
    <div className="mb-2 h-3 w-full rounded bg-surface-border/70" />
    <div className="mb-2 h-3 w-[80%] rounded bg-surface-border/70" />
    <div className="mt-auto h-2.5 w-24 rounded bg-surface-border/70" />
  </div>
);

export const HomeFeed: React.FC = () => {
  const [stories, setStories] = useState<StorySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [usingMock, setUsingMock] = useState(false);

  const headerRef = useRef<HTMLElement>(null);
  const heroRef = useRef<HTMLDivElement>(null);
  const mainRef = useRef<HTMLElement>(null);

  // Lenis smooth scroll + gentle section snapping, scoped to the home route.
  // Native scroll is restored on unmount (story/review routes) and for users
  // who prefer reduced motion (no Lenis at all → no inertia, no snap).
  useEffect(() => {
    // Skip Lenis without a real browser layout/matchMedia (SSR, tests) or when
    // the user prefers reduced motion → native scroll, no inertia, no snap.
    if (typeof window.matchMedia !== 'function') return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    // Fast, decisive Apple-like glide: quick start, quick settle.
    const duration = 0.8;                                    // ~0.8s glide
    const easing = (t: number) => (t === 1 ? 1 : 1 - Math.pow(2, -10 * t)); // easeOutExpo

    const lenis = new Lenis({
      duration,
      easing,
      smoothWheel: true,
    });

    // Proximity snap: only engages near a boundary, so the taller-than-viewport
    // hero never traps — the grid and page bottom stay reachable. Match the
    // scroll's duration/easing so the snap glide feels identical.
    const snap = new Snap(lenis, {
      type: 'proximity',
      distanceThreshold: '15%',                              // engage only within 15% of viewport
      duration,
      easing,
    });
    [headerRef, heroRef, mainRef].forEach(
      (ref) => ref.current && snap.addElement(ref.current, { align: ['start'] }),
    );

    let rafId = 0;
    const raf = (time: number) => {
      lenis.raf(time);
      rafId = requestAnimationFrame(raf);
    };
    rafId = requestAnimationFrame(raf);

    return () => {
      cancelAnimationFrame(rafId);
      snap.destroy();
      lenis.destroy();
    };
  }, []);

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
    <div className="min-h-screen">
      {/* ── Masthead (full-bleed rules, content to the container) ───────────── */}
      <header ref={headerRef}>

        <div className="border-b border-surface-border">
          <div className={`${CONTAINER} flex flex-col gap-7 py-10 sm:flex-row sm:items-end sm:justify-between sm:py-12`}>
            <Wordmark as="span" size="lg" />
            <p className="max-w-md font-serif text-[1.05rem] leading-relaxed text-ink-light sm:text-right">
              {site.hero.dek}
            </p>
          </div>
        </div>
        {/* The signature through-line, spanning the full viewport. */}
        <ThroughRule />
      </header>

      {/* Act 1 — The stakes: a fabricated, sourceless AI claim, framed so you want to check it. */}
      <StakesPullQuote />

      {/* Act 2 — Spot the lie: generic-AI vs Throughline, with a real live catch. */}
      <section id="spot-the-lie" className={CONTAINER}>
        <SpotTheLie />
      </section>

      {/* The mechanic — the reframed verification hero, an intentional "how the check
          works" illustration on a deliberately simple example (NOT a competing story). */}
      <section id="how-it-works" className="border-t border-surface-border">
        <div className={`${CONTAINER} pt-14 sm:pt-16`}>
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
            {site.landingFlow.heroEyebrow}
          </p>
          <p className="mt-4 max-w-2xl font-serif text-[1.05rem] leading-relaxed text-ink-light sm:text-[1.15rem]">
            {site.landingFlow.heroIntro}
          </p>
        </div>
        <div ref={heroRef}>
          <VerificationHero />
        </div>
      </section>

      {/* The handoff — into the real, certified broadband story (verification pre-enabled). */}
      <StoryHandoff />

      <main ref={mainRef} className={`${CONTAINER} py-12 sm:py-14`}>
        {usingMock && <DemoDataBanner className="mb-10" />}

        <div className="mb-7 flex items-baseline justify-between">
          <h2 className="kicker !text-ink">{site.feed.latest}</h2>
        </div>

        {loading ? (
          <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <li key={i}><SkeletonCard /></li>
            ))}
          </ul>
        ) : stories.length === 0 ? (
          <div className="rounded-lg border border-dashed border-surface-border-strong bg-surface-card/40 px-8 py-16 text-center">
            <p className="font-display text-2xl font-semibold text-ink">{site.feed.empty.title}</p>
            <p className="mx-auto mt-3 max-w-sm font-serif text-[15px] leading-relaxed text-ink-muted">
              {site.feed.empty.body}
            </p>
          </div>
        ) : (
          <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {stories.map(story => (
              <li key={story.slug}><StoryCard story={story} /></li>
            ))}
          </ul>
        )}
      </main>

      {/* The opt-in guided tour — a fixed launcher that walks the landing acts, then frees the visitor. */}
      <DemoTour />
    </div>
  );
};
