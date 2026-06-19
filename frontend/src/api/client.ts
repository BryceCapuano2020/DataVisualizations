import type { Story, StorySummary, DraftSummary } from '../types/story';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8080';

// --- Lightweight runtime validation at the API boundary ---
//
// fetch().json() is `any`; casting it straight to a typed shape means a
// malformed/empty response (e.g. missing `datasets`, or fields of the wrong
// type) silently renders an empty/broken story instead of an error. These
// guards check only the load-bearing shape and throw a clear Error so the
// existing `loadError` UI states surface — never a silent empty story.

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Throws a labeled validation Error. */
function invalid(path: string, detail: string): never {
  throw new Error(`API malformed response: ${path} — ${detail}`);
}

/** Minimal Dataset shape check: id string + columns/rows arrays. */
function isDatasetShape(v: unknown): boolean {
  return (
    isObject(v) &&
    typeof v.id === 'string' &&
    Array.isArray(v.columns) &&
    Array.isArray(v.rows)
  );
}

/** Minimal Visual shape check: id + dataset_id strings + a vega_lite object. */
function isVisualShape(v: unknown): boolean {
  return (
    isObject(v) &&
    typeof v.id === 'string' &&
    typeof v.dataset_id === 'string' &&
    isObject(v.vega_lite)
  );
}

/** Validate the load-bearing top-level Story shape, then narrow to Story. */
function assertStory(data: unknown, path: string): Story {
  if (!isObject(data)) invalid(path, 'expected a story object');
  if (typeof data.slug !== 'string') invalid(path, 'missing string `slug`');
  if (typeof data.title !== 'string') invalid(path, 'missing string `title`');
  if (!Array.isArray(data.datasets)) invalid(path, '`datasets` is not an array');
  if (!Array.isArray(data.visuals)) invalid(path, '`visuals` is not an array');
  if (!data.datasets.every(isDatasetShape)) {
    invalid(path, '`datasets` contains a malformed entry');
  }
  if (!data.visuals.every(isVisualShape)) {
    invalid(path, '`visuals` contains a malformed entry');
  }
  return data as unknown as Story;
}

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

/** A list endpoint must return an array of objects each carrying a string id field. */
function assertSummaryList<T>(data: unknown, path: string, idField: string): T[] {
  if (!Array.isArray(data)) invalid(path, 'expected an array of summaries');
  if (!data.every(item => isObject(item) && typeof item[idField] === 'string')) {
    invalid(path, `a summary is missing string \`${idField}\``);
  }
  return data as T[];
}

export async function listStories(tag?: string): Promise<StorySummary[]> {
  const qs = tag ? `?tag=${encodeURIComponent(tag)}` : '';
  const path = `/api/stories${qs}`;
  return assertSummaryList<StorySummary>(await apiFetch<unknown>(path), path, 'slug');
}

export async function getStory(slug: string): Promise<Story> {
  const path = `/api/stories/${encodeURIComponent(slug)}`;
  return assertStory(await apiFetch<unknown>(path), path);
}

// --- Admin / review endpoints (require Bearer token) ---

export async function listDrafts(token: string): Promise<DraftSummary[]> {
  const path = '/api/admin/drafts';
  return assertSummaryList<DraftSummary>(await apiFetchAuth<unknown>(path, token), path, 'id');
}

export async function getDraft(id: string, token: string): Promise<Story> {
  const path = `/api/admin/drafts/${encodeURIComponent(id)}`;
  return assertStory(await apiFetchAuth<unknown>(path, token), path);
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
