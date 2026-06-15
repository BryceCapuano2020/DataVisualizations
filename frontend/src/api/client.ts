import type { Story, StorySummary, DraftSummary } from '../types/story';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8080';

async function apiFetch<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<T>;
}

async function apiFetchAuth<T>(path: string, token: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...(options.headers ?? {}),
      Authorization: `Bearer ${token}`,
    },
  });
  if (res.status === 401) {
    const err = new Error(`API 401: ${path}`) as Error & { status: number };
    err.status = 401;
    throw err;
  }
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<T>;
}

export async function listStories(tag?: string): Promise<StorySummary[]> {
  const qs = tag ? `?tag=${encodeURIComponent(tag)}` : '';
  return apiFetch<StorySummary[]>(`/api/stories${qs}`);
}

export async function getStory(slug: string): Promise<Story> {
  return apiFetch<Story>(`/api/stories/${encodeURIComponent(slug)}`);
}

// --- Admin / review endpoints (require Bearer token) ---

export async function listDrafts(token: string): Promise<DraftSummary[]> {
  return apiFetchAuth<DraftSummary[]>('/api/admin/drafts', token);
}

export async function getDraft(id: string, token: string): Promise<Story> {
  return apiFetchAuth<Story>(`/api/admin/drafts/${encodeURIComponent(id)}`, token);
}

export async function publishStory(id: string, token: string): Promise<void> {
  await apiFetchAuth<unknown>(`/api/stories/${encodeURIComponent(id)}/publish`, token, {
    method: 'POST',
  });
}

export async function rejectStory(id: string, token: string): Promise<void> {
  await apiFetchAuth<unknown>(`/api/stories/${encodeURIComponent(id)}/reject`, token, {
    method: 'POST',
  });
}
