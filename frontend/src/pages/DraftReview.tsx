import React, { useEffect, useState, useCallback } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { getDraft, publishStory, rejectStory } from '../api/client';
import type { Story } from '../types/story';
import { SourceList } from '../components/SourceList';
import { getRenderer } from '../renderers/registry';
import { site } from '../content/site';

const TOKEN_KEY = 'dataviz_admin_token';

type ActionState = 'idle' | 'publishing' | 'rejecting' | 'done';

export const DraftReview: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [token] = useState<string>(() => localStorage.getItem(TOKEN_KEY) ?? '');
  const [story, setStory] = useState<Story | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionState, setActionState] = useState<ActionState>('idle');
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmingReject, setConfirmingReject] = useState(false);

  const load = useCallback(async () => {
    if (!id) return;
    if (!token) {
      setError(site.admin.review.noToken);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await getDraft(id, token);
      setStory(data);
    } catch (err) {
      const e = err as Error & { status?: number };
      if (e.status === 401) {
        setError(site.admin.review.tokenRejected);
      } else {
        setError(site.admin.review.loadError);
      }
    } finally {
      setLoading(false);
    }
  }, [id, token]);

  useEffect(() => { load(); }, [load]); // eslint-disable-line react-hooks/set-state-in-effect

  async function handlePublish() {
    if (!id || !token || actionState !== 'idle') return;
    setActionState('publishing');
    setActionError(null);
    try {
      await publishStory(id, token);
      setActionState('done');
      setTimeout(() => navigate('/review'), 1200);
    } catch {
      setActionError(site.admin.review.publishFailed);
      setActionState('idle');
    }
  }

  // Reject permanently deletes the draft, so require an explicit confirm click
  // first rather than firing on the initial press.
  function requestReject() {
    if (busy) return;
    setActionError(null);
    setConfirmingReject(true);
  }

  function cancelReject() {
    setConfirmingReject(false);
  }

  async function handleReject() {
    if (!id || !token || actionState !== 'idle') return;
    setConfirmingReject(false);
    setActionState('rejecting');
    setActionError(null);
    try {
      await rejectStory(id, token);
      setActionState('done');
      setTimeout(() => navigate('/review'), 1200);
    } catch (err) {
      const e = err as Error & { status?: number };
      setActionError(
        e.status === 409
          ? site.admin.review.rejectConflict
          : site.admin.review.rejectFailed,
      );
      setActionState('idle');
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[40vh]">
        <div className="animate-pulse text-ink-muted">{site.admin.review.loading}</div>
      </div>
    );
  }

  if (error || !story) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-20 text-center">
        <p className="mb-4 text-ink-light">{error ?? site.admin.review.notFound}</p>
        <Link to="/review" className="text-accent hover:text-accent-strong hover:underline">{site.admin.review.backToQueue}</Link>
      </div>
    );
  }

  const busy = actionState === 'publishing' || actionState === 'rejecting';
  const done = actionState === 'done';
  const renderer = getRenderer(story.agent_type);

  // Shared action buttons for both the top and bottom bars. Rejecting is a
  // two-step confirm so a single misclick can't delete a draft.
  const renderActions = () =>
    confirmingReject ? (
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-medium text-red-300">{site.admin.review.confirmDelete}</span>
        <button
          onClick={handleReject}
          disabled={busy}
          className="rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-red-500 disabled:opacity-50"
        >
          {actionState === 'rejecting' ? site.admin.review.deleting : site.admin.review.yesDelete}
        </button>
        <button
          onClick={cancelReject}
          disabled={busy}
          className="rounded-lg border border-surface-border px-4 py-2 text-sm font-medium text-ink-muted transition-colors hover:bg-surface-border/30 disabled:opacity-50"
        >
          {site.admin.review.cancel}
        </button>
      </div>
    ) : (
      <div className="flex flex-wrap items-center gap-3">
        {actionError && <span className="text-sm text-red-400">{actionError}</span>}
        <button
          onClick={requestReject}
          disabled={busy}
          className="rounded-lg border border-red-500/40 px-4 py-2 text-sm font-medium text-red-400 transition-colors hover:bg-red-500/10 disabled:opacity-50"
        >
          {site.admin.review.reject}
        </button>
        <button
          onClick={handlePublish}
          disabled={busy}
          className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-emerald-500 disabled:opacity-50"
        >
          {actionState === 'publishing' ? site.admin.review.publishing : site.admin.review.publish}
        </button>
      </div>
    );

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-12">
      {/* Action bar — pinned above the story */}
      <div className="sticky top-4 z-10 mb-8 rounded-xl border border-surface-border-strong bg-surface-card/95 px-6 py-4 shadow-[0_12px_32px_-16px_rgba(0,0,0,0.8)] backdrop-blur">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link to="/review" className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted hover:text-accent">
              {site.admin.review.backToQueueShort}
            </Link>
            <span className="text-sm text-surface-border-strong">|</span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 px-3 py-0.5 text-xs font-semibold uppercase tracking-wide text-amber-300">
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-amber-400" />
              {site.admin.review.draftBadge}
            </span>
          </div>

          {done ? (
            <span className="text-sm font-medium text-emerald-400">
              {site.admin.review.done}
            </span>
          ) : (
            renderActions()
          )}
        </div>
      </div>

      {/* Full story rendering — identical to StoryPage, via the genre registry.
          The source list slot adds the prominent review chrome — the whole
          point of review — without changing the rest of the body. */}
      <article>
        {React.createElement(renderer, {
          story,
          renderSourceList: datasets => (
            <div className="mb-2 mt-14">
              <p className="mb-3 text-[11px] font-semibold uppercase tracking-[0.18em] text-amber-300/90">
                {site.admin.review.reviewSourcing}
              </p>
              <SourceList datasets={datasets} />
            </div>
          ),
        })}
      </article>

      {/* Secondary action bar at the bottom for long stories */}
      <div className="mt-14 flex flex-wrap items-center justify-between gap-4 border-t border-surface-border pt-6">
        <Link to="/review" className="text-[11px] font-semibold uppercase tracking-[0.16em] text-ink-muted hover:text-accent">
          {site.admin.review.backToQueue}
        </Link>
        {!done && renderActions()}
      </div>
    </div>
  );
};
