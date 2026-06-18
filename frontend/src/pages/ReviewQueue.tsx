import React, { useEffect, useState, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { listDrafts } from '../api/client';
import type { DraftSummary } from '../types/story';
import { site } from '../content/site';

const TOKEN_KEY = 'dataviz_admin_token';

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
  });
}

export const ReviewQueue: React.FC = () => {
  const [token, setToken] = useState<string>(() => localStorage.getItem(TOKEN_KEY) ?? '');
  const [tokenInput, setTokenInput] = useState('');
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsToken, setNeedsToken] = useState(!token);

  const fetchDrafts = useCallback(async (t: string) => {
    setLoading(true);
    setError(null);
    try {
      const data = await listDrafts(t);
      setDrafts(data);
      setNeedsToken(false);
    } catch (err) {
      const e = err as Error & { status?: number };
      if (e.status === 401) {
        setNeedsToken(true);
        localStorage.removeItem(TOKEN_KEY);
        setToken('');
        setError(site.admin.queue.tokenRejected);
      } else {
        setError(site.admin.queue.loadError);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (token) fetchDrafts(token); // eslint-disable-line react-hooks/set-state-in-effect
  }, [token, fetchDrafts]);

  function handleSetToken(e: React.FormEvent) {
    e.preventDefault();
    const t = tokenInput.trim();
    if (!t) return;
    localStorage.setItem(TOKEN_KEY, t);
    setToken(t);
    setTokenInput('');
  }

  return (
    <div className="mx-auto max-w-4xl px-4 py-12 sm:px-6">
      <header className="mb-10 flex flex-wrap items-start justify-between gap-4 border-b border-surface-border pb-8">
        <div>
          <Link to="/" className="mb-3 inline-block text-[11px] font-semibold uppercase tracking-[0.16em] text-ink-muted hover:text-accent">
            {site.admin.queue.backHome}
          </Link>
          <h1 className="mb-2 font-display text-4xl font-bold tracking-[-0.01em] text-ink">{site.admin.queue.title}</h1>
          <p className="font-serif text-ink-light">{site.admin.queue.subtitle}</p>
        </div>

        {/* Token control — always visible so it can be changed */}
        <form onSubmit={handleSetToken} className="flex flex-wrap items-center gap-2">
          <input
            type="password"
            placeholder={site.admin.queue.tokenPlaceholder}
            value={tokenInput}
            onChange={e => setTokenInput(e.target.value)}
            className="w-44 rounded-lg border border-surface-border bg-surface-card px-3 py-1.5 text-sm text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent"
            aria-label={site.admin.queue.tokenPlaceholder}
          />
          <button
            type="submit"
            className="rounded-lg bg-accent px-4 py-1.5 text-sm font-semibold text-on-accent hover:bg-accent-strong"
          >
            {site.admin.queue.setToken}
          </button>
          {token && (
            <span className="text-xs font-medium text-emerald-400">{site.admin.queue.tokenSet}</span>
          )}
        </form>
      </header>

      {needsToken && !loading && (
        <div className="rounded-lg border border-amber-500/25 bg-amber-500/10 px-5 py-4 text-sm text-amber-300">
          {error ?? site.admin.queue.enterToken}
        </div>
      )}

      {!needsToken && error && (
        <div className="mb-6 rounded-lg border border-red-500/25 bg-red-500/10 px-5 py-4 text-sm text-red-300">
          {error}
        </div>
      )}

      {loading && (
        <div className="animate-pulse py-12 text-center text-ink-muted">{site.admin.queue.loading}</div>
      )}

      {!loading && !needsToken && drafts.length === 0 && !error && (
        <div className="py-20 text-center">
          <p className="text-lg text-ink-light">{site.admin.queue.emptyTitle}</p>
          <p className="mt-2 text-sm text-ink-muted">{site.admin.queue.emptyBody}</p>
        </div>
      )}

      {!loading && drafts.length > 0 && (
        <ul className="space-y-4">
          {drafts.map(draft => (
            <li key={draft.id}>
              <div className="rounded-xl border border-surface-border bg-surface-card p-6">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    {draft.topic_tags.length > 0 && (
                      <div className="mb-2 flex flex-wrap gap-x-3 gap-y-1">
                        {draft.topic_tags.map(tag => (
                          <span
                            key={tag}
                            className="text-[10px] font-semibold uppercase tracking-[0.18em] text-accent"
                          >
                            {tag.replace(/-/g, ' ')}
                          </span>
                        ))}
                      </div>
                    )}
                    <h2 className="mb-1.5 font-display text-xl font-bold leading-snug text-ink">
                      {draft.title}
                    </h2>
                    {draft.genre_preview ? (
                      <div className="mb-2" data-testid="genre-preview">
                        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-accent">
                          {site.provenance.asOf} {formatDate(draft.genre_preview.as_of)}
                        </span>
                        {draft.genre_preview.headline && (
                          <p className="mt-1.5 font-serif text-sm font-semibold leading-snug text-ink-light">
                            {draft.genre_preview.headline}
                          </p>
                        )}
                      </div>
                    ) : (
                      <p className="mb-2 font-serif text-sm leading-relaxed text-ink-light">{draft.dek}</p>
                    )}
                    <time className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
                      {site.admin.queue.submitted} {formatDate(draft.created_at)}
                    </time>
                  </div>
                  <Link
                    to={`/review/${draft.id}`}
                    className="shrink-0 rounded-lg border border-accent px-4 py-2 text-sm font-semibold text-accent transition-colors hover:bg-accent hover:text-on-accent"
                  >
                    {site.admin.queue.review}
                  </Link>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
