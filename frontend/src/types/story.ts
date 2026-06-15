export interface Column {
  name: string;
  type: 'number' | 'string' | 'date';
  unit?: string;
}

export type Row = Record<string, string | number | boolean | null>;

export interface Dataset {
  id: string;
  columns: Column[];
  rows: Row[];
  source_url: string;
  publisher: string;
  license: string;
  retrieved_at: string;
  methodology_note?: string;
  /** IDs of other datasets in this story this one was computed from (e.g. a join). */
  derived_from?: string[];
}

/**
 * A "big number" card shown alongside a visual. `value` is rendered VERBATIM —
 * the agent pre-formats it (e.g. "-62%", "3×", "+1.4°C"), so the frontend must
 * never reformat or recompute it.
 */
export interface VisualCallout {
  value: string;
  label: string;
  sublabel?: string;
}

/**
 * A literal-valued annotation composed as an extra Vega layer on top of the
 * chart. Coordinates are literals on the base chart's own x/y scales: use the
 * string value for temporal/ordinal axes and the number for quantitative ones.
 */
export type VisualAnnotation =
  | {
      type: 'point';
      x: number | string;
      y: number | string;
      text: string;
      dx?: number;
      dy?: number;
    }
  | { type: 'x-threshold'; value: number; label?: string }
  | { type: 'y-threshold'; value: number; label?: string }
  | { type: 'x-band'; start: number | string; end: number | string; label?: string }
  | { type: 'y-band'; start: number | string; end: number | string; label?: string };

/**
 * Honest "curiosity, not causation" statistics for a relationship chart. Part of
 * the editorial voice — surfaced as a deliberate badge near the caption.
 */
export interface VisualStats {
  relationship: 'correlation';
  pearson_r?: number;
  n?: number;
  ci_low?: number;
  ci_high?: number;
  robustness?: string;
}

export interface Visual {
  id: string;
  dataset_id: string;
  caption: string;
  vega_lite: VegaLiteSpec;
  /** Optional "big number" stat card shown with the chart. */
  callout?: VisualCallout;
  /** Optional literal annotations composed as extra Vega layers on the chart. */
  annotations?: VisualAnnotation[];
  /** Optional correlation stats, rendered as an honest "association" badge. */
  stats?: VisualStats;
}

// Vega-Lite spec — intentionally loose; the agent produces valid specs
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type VegaLiteSpec = Record<string, any>;

export interface Article {
  title: string;
  url: string;
  publisher: string;
  published_at: string;
}

export interface Story {
  slug: string;
  title: string;
  dek: string;
  /** Optional emphasized payoff for the expectation→reveal treatment. */
  finding?: string;
  /** Optional naive prior shown (muted/struck) before the finding. */
  expectation?: string;
  topic_tags: string[];
  status: 'draft' | 'published';
  published_at: string | null;
  datasets: Dataset[];
  visuals: Visual[];
  articles: Article[];
}

// Summary shape returned by GET /api/stories (list)
export interface StorySummary {
  slug: string;
  title: string;
  dek: string;
  topic_tags: string[];
  published_at: string | null;
}

// Summary shape returned by GET /api/admin/drafts
export interface DraftSummary {
  id: string;
  slug: string;
  title: string;
  dek: string;
  status: string;
  published_at: string | null;
  topic_tags: string[];
  created_at: string;
}
