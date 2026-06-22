export interface Column {
  name: string;
  type: 'number' | 'string' | 'date';
  unit?: string;
}

export type Row = Record<string, string | number | boolean | null>;

/**
 * Content fingerprint of the RAW bytes a source served at ingest, carried from
 * the catalog sidecar so a later --reverify can re-fetch and re-hash to prove the
 * bundled rows trace to those exact bytes. ONLY root fetched datasets carry it;
 * DERIVED datasets omit it. Mirrors schema/story.schema.json#/$defs/Dataset.source_fingerprint.
 */
export interface SourceFingerprint {
  /** Hash algorithm (currently always 'sha256'). */
  algorithm: string;
  /** Lowercase hex SHA-256 digest of the raw fetched bytes. */
  digest: string;
  /** Total length in bytes of the hashed payload. */
  bytes: number;
  /** Optional. Number of files combined for a multi-file fetch; absent for a single payload. */
  files?: number;
  /** Optional. Retrieval URL of the hashed payload (absent for a multi-file fetch). */
  url?: string;
  /** Optional. RFC3339 timestamp when the source bytes were fetched and hashed. */
  retrieved_at?: string;
}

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
  /** Optional source-byte fingerprint; present only on ROOT fetched datasets. */
  source_fingerprint?: SourceFingerprint;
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

/** One predictor row in a multivariate regression `model` badge. */
export interface ModelPredictor {
  name: string;
  /** Standardized regression coefficient (z-scored predictor & outcome). */
  beta_std: number;
  /** Functional form applied to the raw column before fitting. */
  transform: 'raw' | 'log';
  /** Partial correlation with the outcome, controlling for the other predictors. */
  partial_r?: number;
  /** Variance inflation factor (collinearity diagnostic); null when undefined. */
  vif?: number | null;
  /** Within-model only: the pooled (cross-entity/between) standardized beta on the same rows — the within-vs-pooled contrast. Certified by the integrity gate. */
  pooled_beta_std?: number;
}

/**
 * A multi-predictor OLS fit — the multivariate analogue of a single `pearson_r`.
 * Mirrors what catalog/derive.py::multi_regress emits and the integrity gate
 * recomputes. Descriptive only: a model fit, not proof of cause.
 */
export interface RegressionModel {
  outcome: string;
  predictors: ModelPredictor[];
  r2: number;
  adj_r2?: number;
  n: number;
  /** True when the rows pool a multi-year panel (n double-counts entities). */
  pooled?: boolean;
  /**
   * True for a within-entity (fixed-effects) panel fit: every variable demeaned
   * by its entity mean, so the betas are the within (over-time, per-entity)
   * estimates rather than the pooled cross-entity ones.
   */
  within?: boolean;
  /** Number of entities whose means were absorbed (within fits only). */
  n_entities?: number;
}

/** One adjustor in a decomposition badge. */
export interface DecompositionAdjustor {
  name: string;
  transform: 'raw' | 'log';
  /** Variance inflation factor (collinearity diagnostic); null when undefined. */
  vif?: number | null;
}

/**
 * A DESCRIPTIVE association-decomposition — it reports how an observed focal–outcome
 * association attenuates after adjusting for an adjustor set, and the share accounted
 * for by that set. Mirrors catalog/derive.py::decompose_association and what the
 * integrity gate recomputes. STRICTLY DESCRIPTIVE: it is an attenuation of an observed
 * association under adjustment, never mediation / a pathway / a causal mechanism.
 */
export interface Decomposition {
  outcome: string;
  focal: { name: string; transform: 'raw' | 'log'; vif?: number | null };
  adjustors: DecompositionAdjustor[];
  /** Unadjusted association: Pearson r of the (transformed) focal and the outcome. */
  total_r: number;
  /** Adjusted association: the focal's partial r after adjusting for the adjustor set. */
  adjusted_r: number;
  /** (|total_r| − |adjusted_r|) / |total_r| — share of the association accounted for by Z. */
  share_accounted: number;
  n: number;
}

/**
 * A DESCRIPTIVE concentration/inequality summary — the Gini coefficient (and optional
 * top-k share) of how unevenly one column is distributed across rows. Mirrors
 * catalog/derive.py::gini_from_rows / topk_share_from_rows and what the integrity gate
 * recomputes. STRICTLY DESCRIPTIVE: it reports how uneven a distribution is, never why.
 */
export interface Concentration {
  /** Column whose distribution is summarized. */
  value_column: string;
  /** Gini coefficient in [0, 1] (0 = perfectly even, higher = more concentrated). */
  gini: number;
  /** Number of clean (drop-missing) values the concentration was computed on. */
  n: number;
  /** OPTIONAL. The k of the top-k share. */
  top_k?: number;
  /** OPTIONAL. Share of the column total held by the top `top_k` rows. */
  top_k_share?: number;
}

/**
 * A DESCRIPTIVE between-group variance decomposition — eta², the share of a continuous
 * outcome's variance accounted for by a categorical grouping (between-group SS / total SS,
 * equivalently a one-way ANOVA R²). Mirrors catalog/derive.py::eta_squared_from_rows and what
 * the integrity gate recomputes. STRICTLY DESCRIPTIVE: a variance-accounted-for fact, never a
 * claim that the grouping causes, drives, or determines the outcome.
 */
export interface CategoricalDecomposition {
  /** Continuous outcome column whose variance is decomposed. */
  outcome: string;
  /** Categorical grouping column the variance is apportioned by. */
  group: string;
  /** Share of the outcome's variance accounted for by the grouping, in [0, 1]. */
  eta_squared: number;
  /** Number of distinct groups (>= 2). */
  k: number;
  /** Number of clean (drop-missing) rows the decomposition was computed on. */
  n: number;
}

/**
 * A DESCRIPTIVE realized period return — the total move of a price series over a fixed
 * window, plus the per-period percent changes that compose it. Mirrors
 * core/bundle_builder.py's period_return payload and what the integrity gate recomputes.
 * STRICTLY DESCRIPTIVE: a realized past move over a fixed window, never a forecast.
 */
export interface PeriodReturn {
  /** Column holding the price/level whose return is measured. */
  price_field: string;
  /** Column holding the period (e.g. year/date) the return is indexed by. */
  period_field: string;
  /** Number of periods spanned. */
  n: number;
  /** OPTIONAL. First period in the window. */
  first_period?: string | number;
  /** OPTIONAL. Last period in the window. */
  last_period?: string | number;
  /** OPTIONAL. Price at the first period. */
  first_price?: number;
  /** OPTIONAL. Price at the last period. */
  last_price?: number;
  /** Total fractional return over the window (e.g. 0.21 = +21%). */
  total_return: number;
  /** Per-period rows, each carrying its fractional change plus the period key. */
  returns: Array<{ pct_change: number } & Record<string, string | number>>;
}

/**
 * A DESCRIPTIVE historical-percentile read — where an observed value sits within the
 * empirical distribution of its own history. Mirrors core/bundle_builder.py's
 * historical_percentile payload and what the integrity gate recomputes. STRICTLY
 * DESCRIPTIVE: it locates a value in its own past, never a prediction.
 */
export interface HistoricalPercentile {
  /** Column whose value is ranked against its history. */
  move_field: string;
  /** The observed value being located. */
  observed: number;
  /** Percentile rank of `observed` in its history, in [0, 1]. */
  percentile_rank: number;
  /** Number of historical observations the rank was computed against. */
  n: number;
  /** OPTIONAL. Minimum value in the history. */
  min?: number;
  /** OPTIONAL. Maximum value in the history. */
  max?: number;
}

/**
 * Honest "curiosity, not causation" statistics for a relationship chart. Part of
 * the editorial voice — surfaced as a deliberate badge near the caption. A
 * `correlation` carries a single bivariate `pearson_r`; a `regression` carries a
 * multi-predictor `model`; a `decomposition` carries a `decomposition` badge; a
 * `concentration` carries a `concentration` badge; a `categorical_decomposition` carries a
 * `categorical_decomposition` badge. All are descriptive, never causal.
 */
export interface VisualStats {
  relationship:
    | 'correlation'
    | 'regression'
    | 'decomposition'
    | 'concentration'
    | 'categorical_decomposition'
    | 'period_return'
    | 'historical_percentile';
  pearson_r?: number;
  /**
   * The dataset whose SHIPPED rows the headline statistic was computed from — the
   * explicit recompute linkage the integrity gate (and the in-browser tamper studio)
   * use to re-derive the value from ground truth. Present whenever the statistic is
   * recomputable client-side.
   */
  source_dataset_id?: string;
  /**
   * The numeric columns the statistic was computed over, in pair order — for a
   * `correlation`, the two columns of the Pearson r ([x, y]). Lets a client recompute
   * the exact value `pearson_r` claims from `source_dataset_id`'s rows.
   */
  value_columns?: string[];
  /** Multivariate OLS fit, present for `relationship === 'regression'`. */
  model?: RegressionModel;
  /** Association-decomposition, present for `relationship === 'decomposition'`. */
  decomposition?: Decomposition;
  /** Concentration/inequality summary, present for `relationship === 'concentration'`. */
  concentration?: Concentration;
  /** Between-group variance decomposition, present for `relationship === 'categorical_decomposition'`. */
  categorical_decomposition?: CategoricalDecomposition;
  /** Realized period return, present for `relationship === 'period_return'`. */
  period_return?: PeriodReturn;
  /** Historical-percentile read, present for `relationship === 'historical_percentile'`. */
  historical_percentile?: HistoricalPercentile;
  n?: number;
  ci_low?: number;
  ci_high?: number;
  /**
   * Integrity-certified confidence interval on the badge's headline statistic
   * (percentile bootstrap). OPTIONAL — omitted for small-n/degenerate cases, in
   * which case no interval renders. `level` is the fraction (0.95 → "95%").
   */
  ci?: ConfidenceInterval;
  /**
   * Integrity-certified leave-one-out robustness of the badge's headline
   * statistic. OPTIONAL — omitted when not computed, in which case nothing
   * renders. See the `Robustness` interface.
   */
  robustness?: Robustness;
  /**
   * Integrity-certified control-swap explorer for a decomposition/regression badge's
   * focal–outcome association. OPTIONAL — present only when the source dataset carries
   * leftover covariates to screen. Drives the interactive control-swap toggle; absent →
   * no toggle renders. See the `ControlSwap` interface.
   */
  control_swap?: ControlSwap;
}

/**
 * A leave-one-out (LOO) robustness read certified by the integrity gate: the
 * estimate is re-computed dropping each single observation/entity in turn, and
 * the range it spans across those refits is reported. Rendered as a compact
 * secondary line next to the badge's headline statistic. `sign_stable` is true
 * when the estimate keeps its sign under every single leave-out;
 * `sign_meaningful` is true only for SIGNED statistics (a magnitude stat like
 * gini/eta²/r² reports it false, since its sign is not informative).
 */
export interface Robustness {
  /** The full-sample point estimate the LOO range is measured against. */
  point: number;
  /** Smallest value the estimate takes across all single-point leave-outs. */
  loo_min: number;
  /** Largest value the estimate takes across all single-point leave-outs. */
  loo_max: number;
  /** True when the estimate keeps its sign under every single leave-out. */
  sign_stable: boolean;
  /** True only for signed stats (false for magnitude stats whose sign is uninformative). */
  sign_meaningful: boolean;
  /** Largest absolute shift from `point` across the leave-outs. */
  max_abs_shift?: number;
  /** Index of the observation/entity whose removal moves the estimate most. */
  most_influential_index?: number;
  /** Number of observations/entities the estimate was recomputed on. */
  n?: number;
  /** Number of distinct entities, when the leave-out unit is an entity. */
  n_units?: number;
  /** Number of leave-out refits that succeeded. */
  n_loo_ok?: number;
  method?: string;
  /**
   * The per-dropped-unit jackknife VECTOR behind the summary — element `i` is the
   * estimate recomputed with unit `i` left out (null when that refit is undefined),
   * aligned to the leave-out grain (per-row, or per-entity for within/panel badges).
   * Certified element-wise by the integrity gate. OPTIONAL — the interactive
   * drop-outlier control reads these PRECOMPUTED values and never re-fits in the
   * browser; absent → the control degrades to the static leave-one-out range.
   */
  loo_values?: Array<number | null>;
}

/**
 * One candidate covariate in a control-swap explorer: the focal's association with
 * the outcome after adjusting for THIS ONE covariate (a single-adjustor screen).
 * Every value is recomputed and certified by the integrity gate — the UI only
 * displays it.
 */
export interface ControlSwapCandidate {
  /** The candidate covariate screened as the single adjustor. */
  field: string;
  /** The focal's partial r with the outcome after adjusting for this candidate alone. */
  adjusted_r: number;
  /** (|total_r|−|adjusted_r|)/|total_r| — the share of the focal association it accounts for. */
  share_accounted?: number | null;
  /** Variance-inflation factor of the candidate in the adjusted fit (collinearity diagnostic). */
  vif?: number | null;
}

/**
 * The certified control-swap explorer: for a focal–outcome association, the focal's
 * association AFTER adjusting for each candidate covariate one at a time, so a reader
 * can toggle a control and see the certified attenuation vs the unadjusted `total_r`.
 * STRICTLY DESCRIPTIVE — each number is the focal's adjusted association controlling
 * for one covariate, never a mediation/pathway/causal claim. The integrity gate
 * recomputes every value; the UI only displays the precomputed certified numbers.
 */
export interface ControlSwap {
  /** The outcome column Y the focal association is measured against. */
  outcome: string;
  /** The focal variable X (and its functional form) the candidates adjust. */
  focal: { field: string; transform: 'raw' | 'log' };
  /** The UNADJUSTED focal–outcome association (the default the toggle swaps away from). */
  total_r: number;
  /** Clean rows the screen fit on. */
  n: number;
  /** Context only: the covariates the headline model already adjusts for. */
  base_adjustors?: string[];
  /** One entry per screenable candidate covariate, each with its certified single-adjustor screen. */
  candidates: ControlSwapCandidate[];
}

/**
 * A bootstrap confidence interval certified by the integrity gate. Rendered as a
 * compact secondary range next to the badge's headline statistic.
 */
export interface ConfidenceInterval {
  point: number;
  low: number;
  high: number;
  /** Confidence level as a fraction, e.g. 0.95. */
  level: number;
  iterations?: number;
  n_resamples_ok?: number;
  n?: number;
  method?: string;
}

export interface Visual {
  id: string;
  dataset_id: string;
  /**
   * Short plain-language headline (the chart's takeaway), rendered as a heading
   * ABOVE the chart — distinct from `caption` (the factual sentence below). The
   * bundle contract makes this required; typed optional here so the frontend
   * degrades gracefully on in-flight bundles (we fall back to `vega_lite.title`).
   */
  title?: string;
  caption: string;
  vega_lite: VegaLiteSpec;
  /**
   * Authoritative audit stamp from the builder: the dataset columns this chart
   * encodes and the contributing row count. Optional until the backend stamps it;
   * when absent the renderer derives the columns from the spec encoding and `n`
   * from the shipped rows.
   */
  provenance?: { columns: string[]; n: number };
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

/**
 * The market-research genre's `payload`: a focused, on-demand explainer (the
 * report unit). Mirrors schema/story.schema.json#/$defs/MarketResearchPayload and
 * agents/market_research/genre.py. Prose + structure live here; charts and stats
 * reuse the shared top-level datasets/visuals, referenced by visual id. STRICTLY
 * DESCRIPTIVE — no forecast, no advice.
 */
export interface MarketResearchPayload {
  /** RFC3339 timestamp the explainer's data/claims are current as of. */
  as_of: string;
  /** What the explainer covers — name + kind + data provenance. */
  subject: {
    kind: string;
    name: string;
    ticker?: string;
    source: string;
  };
  /** What was covered, plus honest dated gaps for what could not be. */
  coverage: {
    covered: string[];
    gaps: Array<{ what: string; reason: string; as_of: string }>;
  };
  /** Ordered explainer sections; prose + structure here, charts by visual id. */
  sections: Array<{
    kind: string;
    heading: string;
    prose: string;
    visual_ids?: string[];
  }>;
  /** OPTIONAL forward-looking-but-non-predictive things to watch (NOT forecasts). */
  watch_items?: string[];
  /** Honest limits prose — what this explainer does NOT establish. */
  limits: string;
}

/**
 * The industry-forecaster genre's `payload`: a forward-looking explainer built
 * around a single throughline `thesis` and a set of `forward_claims`, each
 * ATTRIBUTED to a cited source (never the site's own prediction). Mirrors
 * schema/story.schema.json#/$defs/IndustryForecasterPayload and
 * agents/industry_forecaster/genre.py. Like the market-research payload, prose +
 * structure live here; charts/stats reuse the shared top-level datasets/visuals,
 * referenced by visual id.
 */
export interface IndustryForecasterPayload {
  /** RFC3339 timestamp the explainer's data/claims are current as of. */
  as_of: string;
  /** What the explainer covers — name + kind + data provenance. */
  subject: {
    kind: string;
    name: string;
    ticker?: string;
    source: string;
  };
  /** The forward throughline — the report's central forward-looking statement. */
  thesis: string;
  /** What was covered, plus honest dated gaps for what could not be. */
  coverage: {
    covered: string[];
    gaps: Array<{ what: string; reason: string; as_of: string }>;
  };
  /**
   * Attributed forward-looking claims. Each is a projection sourced to a named
   * basis (analyst-projection | company-guidance | trend-extrapolation |
   * primary-projection | survey). Each justifies itself by EITHER `source` (an
   * external citation — an attributed projection, never the site's own) OR
   * `grounds` (a non-empty list of ids resolving to this bundle's datasets/visuals
   * — the agent's own data-grounded inference). At least one is present.
   */
  forward_claims: Array<{ claim: string; basis: string; source?: string; grounds?: string[] }>;
  /** Ordered explainer sections; prose + structure here, charts by visual id. */
  sections: Array<{
    kind: string;
    heading: string;
    prose: string;
    visual_ids?: string[];
  }>;
  /** OPTIONAL forward-looking-but-non-predictive things to watch. */
  watch_items?: string[];
  /** Honest limits prose — what this explainer does NOT establish. */
  limits: string;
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
  /** Optional: the genre-permissive bundle contract allows bundles with no articles. */
  articles?: Article[];
  /**
   * Genre of the producing agent, used to pick a frontend renderer. ABSENT means
   * 'journalist' (the original, default genre) — existing data without this field
   * stays valid and renders via the journalist renderer.
   */
  agent_type?: string;
  /**
   * Optional genre-specific payload carried by non-journalist agents. The
   * market-research genre carries a `MarketResearchPayload`; other genres (and
   * the loose journalist back-compat case) carry an unconstrained object.
   */
  payload?: MarketResearchPayload | IndustryForecasterPayload | Record<string, unknown>;
}

/**
 * A small, genre-specific teaser surfaced on list/feed cards for non-journalist
 * genres. Present only for market-research summaries (an as-of + one-line
 * headline); ABSENT for journalist / default-genre summaries, which render
 * exactly as before.
 */
export interface GenrePreview {
  as_of: string;
  headline: string;
}

// Summary shape returned by GET /api/stories (list)
export interface StorySummary {
  slug: string;
  title: string;
  dek: string;
  topic_tags: string[];
  published_at: string | null;
  /** Genre teaser for non-journalist cards; absent for journalist summaries. */
  genre_preview?: GenrePreview;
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
  /** Genre teaser for non-journalist drafts; absent for journalist drafts. */
  genre_preview?: GenrePreview;
}
