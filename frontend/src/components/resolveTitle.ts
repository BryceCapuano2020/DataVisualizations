import type { Visual } from '../types/story';

/** Prefer the visual's own `title`; fall back to the Vega spec title (string or {text}). */
export function resolveTitle(visual: Visual): string | undefined {
  if (visual.title && visual.title.trim()) return visual.title.trim();
  const t = (visual.vega_lite as { title?: unknown }).title;
  if (typeof t === 'string' && t.trim()) return t.trim();
  if (t && typeof t === 'object' && typeof (t as { text?: unknown }).text === 'string') {
    return ((t as { text: string }).text).trim() || undefined;
  }
  return undefined;
}
