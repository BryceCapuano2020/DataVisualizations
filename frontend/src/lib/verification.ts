import type { Story, Visual } from '../types/story';
import { pickTamperDataset } from '../components/TamperStudio';

/**
 * The single extension point for "what is verifiable". A visual qualifies when it
 * has a SUPPORTED interactive treatment. TODAY that means a client-recomputable,
 * dataset-linked correlation (`pickTamperDataset(...) != null`) — the same seam the
 * tamper studio / recompute-proof / find-the-limit mount on.
 *
 * A later commit broadens "supported" to more devices by extending THIS predicate;
 * the toggle's self-gating (`available = storyVerifiableVisuals(story).length > 0`)
 * then follows automatically.
 */
export function storyVerifiableVisuals(story: Story): Visual[] {
  return story.visuals.filter((v) => pickTamperDataset(v.stats, story.datasets) !== null);
}
