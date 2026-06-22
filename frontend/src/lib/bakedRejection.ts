import verdicts from '../content/verdicts.json';

/**
 * BAKED-REJECTION LOOKUP — the offline gate's recorded "this fabrication was caught" replay.
 *
 * `verdicts.json` is genuine, deterministic gate output baked offline (eval/bake_verdicts.py): for
 * each story, a clean baseline plus injected attacks. An attack that targets a specific visual and
 * carries a numeric `claimed` vs `recomputed` is a recorded stat-verification rejection — the gate
 * caught a tampered value. We surface it READ-ONLY next to that visual's certified-offline proof so
 * a reader sees the gate did, in fact, reject a fabrication on this exact figure. Absent is fine:
 * not every heavy-device visual has a baked numeric rejection, and we render nothing when so.
 */

/** A recorded gate Finding (the real message, severity, and where it fired). */
export interface BakedFinding {
  check: string;
  severity: string;
  message: string;
  where: string;
}

/** A recorded tampered-value rejection: the lie, the recomputed truth, and the gate's Finding(s). */
export interface BakedRejection {
  /** A short human label for the attack (e.g. "Fabricated correlation (Pearson r)"). */
  label: string;
  /** The claimed (tampered) value the gate rejected. */
  claimed: string;
  /** The value the gate recomputed from the shipped rows. */
  recomputed: string;
  /** The real Finding message(s) the gate emitted. */
  findings: BakedFinding[];
}

interface RawAttack {
  label?: string;
  verdict?: string;
  claimed?: string | null;
  recomputed?: string | null;
  target?: { visual_id?: string | null } | null;
  findings?: BakedFinding[];
}
interface RawStory {
  slug?: string;
  attacks?: RawAttack[];
}

const STORIES = (verdicts as { stories?: RawStory[] }).stories ?? [];

/**
 * The recorded rejection for `slug` + `visualId`, or null if none. Matches a rejected attack that
 * targets this visual and carries a numeric `claimed`/`recomputed` (a stat-verification catch). The
 * Finding shown is the one that fired on this visual's stats (else the first), so the message reads
 * as the gate's real verdict on this figure, not an unrelated lint.
 */
export function bakedRejectionFor(slug: string, visualId: string): BakedRejection | null {
  const story = STORIES.find((s) => s.slug === slug);
  if (!story || !Array.isArray(story.attacks)) return null;
  for (const a of story.attacks) {
    if (a.verdict !== 'rejected') continue;
    if (!a.target || a.target.visual_id !== visualId) continue;
    if (typeof a.claimed !== 'string' || typeof a.recomputed !== 'string') continue;
    const findings = Array.isArray(a.findings) ? a.findings : [];
    const onVisual = findings.filter((f) => f.where?.includes('stats'));
    return {
      label: a.label ?? 'Fabricated value',
      claimed: a.claimed,
      recomputed: a.recomputed,
      findings: onVisual.length > 0 ? onVisual : findings,
    };
  }
  return null;
}
