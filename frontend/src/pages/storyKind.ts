import type { Story } from '../types/story';

/** Residual columns that mark a "defiers" (residuals-as-subject) dataset. */
const DEFIER_COLUMNS = ['predicted', 'residual', 'residual_z'];

/**
 * A story is "structure-first" (typology or defiers) — not a belief-flip — when
 * any dataset either declares a `cluster` label column, or declares all of the
 * residual columns (`predicted`, `residual`, `residual_z`). These shapes ADD
 * texture to a flat prior rather than overturning a wrong belief, so the
 * FindingReveal should not strike the expectation.
 */
export function isStructureFirstStory(story: Story): boolean {
  return story.datasets.some(d => {
    const names = new Set(d.columns.map(c => c.name));
    if (names.has('cluster')) return true;
    return DEFIER_COLUMNS.every(c => names.has(c));
  });
}
