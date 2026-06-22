import React from 'react';
import type {
  VisualStats,
  RegressionModel,
  Decomposition,
  Concentration,
  CategoricalDecomposition,
  PeriodReturn,
  HistoricalPercentile,
  Dataset,
  Story,
} from '../types/story';
import { site } from '../content/site';
import { formatValue, formatFixed } from '../lib/format';
import {
  CiLine,
  RobustnessLine,
  DropOutlierControl,
  ControlSwapControl,
  RecomputeProof,
  CertifiedOfflineProof,
} from './StatInspector';
import exampleStory from '../data/example-story.json';
import { useVerificationMode } from '../context/VerificationMode';

interface StatsBadgeProps {
  stats: VisualStats;
  /**
   * Story datasets — the row source the Depth-2 RecomputeProof recomputes r from.
   * VisualBlock does not yet thread these down, so we fall back to the bundled
   * example story (the demo's flagship correlation), keeping the proof live without
   * a wider wiring change. A real story passes its own datasets here when wired.
   */
  datasets?: Dataset[];
  /** Story slug — keys the heavy-device baked-rejection replay (verdicts.json). Optional. */
  slug?: string;
  /** This visual's id — the other half of the baked-rejection lookup key. Optional. */
  visualId?: string;
}

/** Datasets backing the live recompute: the caller's when threaded, else the demo's. */
const FALLBACK_DATASETS = (exampleStory as Story).datasets;

function fmt(n: number): string {
  // Keep a clean two-decimal read, trimming a trailing zero pair.
  const s = n.toFixed(2);
  return s.replace(/\.00$/, '');
}

/** Signed standardized beta, e.g. "+0.42" / "−0.18" — a coefficient convention (2dp). */
function fmtBeta(n: number): string {
  return formatFixed(n, 2, true);
}

/**
 * A variance-share / proportion as a percent. Integer above 1% ("65%"), but keeps a
 * decimal below 1% ("0.7%") and never rounds a small-but-nonzero share down to a
 * misleading "0%" ("<0.1%"). Generalizable to any 0–1 share badge.
 */
function fmtSharePct(fraction: number): string {
  const pct = fraction * 100;
  if (pct >= 1) return `${Math.round(pct)}%`;
  if (pct >= 0.05) return `${pct.toFixed(1)}%`;
  return pct <= 0 ? '0%' : '<0.1%';
}

const VIF_COLLINEAR = 5;

/**
 * Multivariate regression badge — the multi-predictor analogue of the
 * correlation read. Shows R² (and adj R² if present), n, and each predictor's
 * standardized beta, flagging collinear predictors (VIF ≥ 5) so the read stays
 * honest. Descriptive only: a model fit, not proof of cause.
 */
const RegressionBadge: React.FC<{
  stats: VisualStats;
  model: RegressionModel;
  enabled: boolean;
  datasets?: Dataset[];
  slug?: string;
  visualId?: string;
}> = ({ stats, model, enabled, datasets, slug, visualId }) => {
  const hasR2 = typeof model.r2 === 'number';
  const hasAdjR2 = typeof model.adj_r2 === 'number';
  const n = typeof model.n === 'number' ? model.n : stats.n;
  const hasN = typeof n === 'number';
  const predictors = Array.isArray(model.predictors) ? model.predictors : [];

  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {model.within ? site.statsBadges.regression.withinLabel : site.statsBadges.regression.multivariateLabel}
        </span>
        {hasR2 && (
          <span className="font-serif text-[15px] text-ink">
            R²&nbsp;=&nbsp;
            <span className="font-semibold tabular-nums">{fmt(model.r2)}</span>
          </span>
        )}
        {hasAdjR2 && (
          <span className="font-serif text-[15px] text-ink-light">
            adj&nbsp;R²&nbsp;=&nbsp;
            <span className="tabular-nums">{fmt(model.adj_r2 as number)}</span>
          </span>
        )}
        {hasN && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{n}</span>
          </span>
        )}
        {model.within && (
          <span className="text-[12px] text-ink-muted">
            fixed effects
            {typeof model.n_entities === 'number'
              ? ` · ${model.n_entities} entities`
              : ''}
          </span>
        )}
        {model.pooled && !model.within && (
          <span className="text-[12px] text-ink-muted">pooled panel</span>
        )}
        <CiLine ci={stats.ci} fmt={(n) => fmt(n)} />
        <RobustnessLine robustness={stats.robustness} fmt={(n) => fmt(n)} />
      </div>
      {typeof model.outcome === 'string' && model.outcome && (
        <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-muted">
          <span className="font-semibold text-ink-light">Outcome:</span> {model.outcome}
        </p>
      )}
      {predictors.length > 0 && (
        <ul className="mt-1.5 space-y-1">
          {predictors.map((p, i) => {
            const beta = typeof p.beta_std === 'number' ? p.beta_std : null;
            const collinear = typeof p.vif === 'number' && p.vif >= VIF_COLLINEAR;
            return (
              <li
                key={p.name ?? i}
                className="flex flex-wrap items-baseline gap-x-2 text-[13px] text-ink-light"
              >
                <span className="text-ink">{p.name}</span>
                {p.transform === 'log' && (
                  <span className="text-[11px] text-ink-muted">(log)</span>
                )}
                {beta !== null && (
                  <span className="font-serif tabular-nums text-ink">
                    {model.within ? 'within β' : 'β'}&nbsp;=&nbsp;
                    <span className="font-semibold">{fmtBeta(beta)}</span>
                  </span>
                )}
                {model.within && typeof p.pooled_beta_std === 'number' && (
                  <span className="text-[12px] text-ink-muted">
                    pooled&nbsp;β&nbsp;
                    <span className="font-serif tabular-nums">{fmtBeta(p.pooled_beta_std)}</span>
                  </span>
                )}
                {typeof p.partial_r === 'number' && (
                  <span className="text-[12px] text-ink-muted">
                    partial&nbsp;r&nbsp;<span className="tabular-nums">{fmt(p.partial_r)}</span>
                  </span>
                )}
                {collinear && (
                  <span className="text-[11.5px] italic text-ink-muted">
                    collinear (VIF {(p.vif as number).toFixed(1)})
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {model.within && (
        <p className="mt-2 text-[12.5px] leading-relaxed text-ink-muted">
          <span className="font-semibold text-ink-light">Within-entity:</span> each variable is
          demeaned by its entity, so this is the over-time relationship inside entities (stable
          entity differences are held out) — it can differ from the cross-entity pattern.
        </p>
      )}
      <ControlSwapControl swap={stats.control_swap} fmt={fmtR} />
      <DropOutlierControl robustness={stats.robustness} fmt={(n) => fmt(n)} />
      {enabled && (
        <CertifiedOfflineProof
          stats={stats}
          datasets={datasets}
          slug={slug}
          visualId={visualId}
        />
      )}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.regression.disclaimer}
      </p>
    </div>
  );
};

/** Signed r, e.g. "+0.72" / "−0.01" — a coefficient convention (2dp). */
function fmtR(n: number): string {
  return formatFixed(n, 2, true);
}

/**
 * DESCRIPTIVE association-decomposition badge. Shows the unadjusted association,
 * the adjusted association (after holding the adjustor set constant), and the
 * share of the association accounted for by the adjustors. STRICTLY DESCRIPTIVE:
 * an attenuation of an observed association under adjustment — never mediation,
 * a pathway, or a causal mechanism. The honesty line says so plainly.
 */
const DecompositionBadge: React.FC<{
  stats: VisualStats;
  decomp: Decomposition;
  enabled: boolean;
  datasets?: Dataset[];
  slug?: string;
  visualId?: string;
}> = ({ stats, decomp, enabled, datasets, slug, visualId }) => {
  const adjustorNames = decomp.adjustors.map((a) => a.name).join(', ');
  const sharePct = Math.round(decomp.share_accounted * 100);
  const n = decomp.n;
  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.decomposition.label}
        </span>
        <span className="font-serif text-[15px] text-ink">
          unadjusted&nbsp;r&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums">{fmtR(decomp.total_r)}</span>
        </span>
        <span className="font-serif text-[15px] text-ink">
          adjusted&nbsp;r&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums">{fmtR(decomp.adjusted_r)}</span>
        </span>
        {typeof n === 'number' && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{n}</span>
          </span>
        )}
        <CiLine ci={stats.ci} fmt={fmtR} />
        <RobustnessLine robustness={stats.robustness} fmt={fmtR} />
      </div>
      <p className="mt-2.5 text-[13px] leading-relaxed text-ink-light">
        <span className="font-semibold tabular-nums text-ink">{sharePct}%</span> of the{' '}
        {decomp.focal.name}–{decomp.outcome} association is accounted for by{' '}
        <span className="text-ink">{adjustorNames}</span> (the association attenuates from r=
        {fmtR(decomp.total_r)} to r={fmtR(decomp.adjusted_r)} after adjusting for it).
      </p>
      <ControlSwapControl swap={stats.control_swap} fmt={fmtR} />
      <DropOutlierControl robustness={stats.robustness} fmt={fmtR} />
      {enabled && (
        <CertifiedOfflineProof
          stats={stats}
          datasets={datasets}
          slug={slug}
          visualId={visualId}
        />
      )}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.decomposition.disclaimer}
      </p>
    </div>
  );
};

/**
 * DESCRIPTIVE concentration/inequality badge. Shows the Gini coefficient of one
 * column and, when present, the share of the column total held by its top k rows.
 * STRICTLY DESCRIPTIVE: a description of how unevenly the column is distributed —
 * never a claim about why. The honesty line says so plainly.
 */
const ConcentrationBadge: React.FC<{
  stats: VisualStats;
  conc: Concentration;
  enabled: boolean;
  datasets?: Dataset[];
}> = ({ stats, conc, enabled, datasets }) => {
  const n = conc.n;
  const hasTopK = typeof conc.top_k === 'number' && typeof conc.top_k_share === 'number';
  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.concentration.label}
        </span>
        <span className="font-serif text-[15px] text-ink">
          Gini&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums">{conc.gini.toFixed(2)}</span>
        </span>
        {hasTopK && (
          <span className="font-serif text-[15px] text-ink">
            top&nbsp;{conc.top_k}&nbsp;=&nbsp;
            <span className="font-semibold tabular-nums">
              {Math.round((conc.top_k_share as number) * 100)}%
            </span>
          </span>
        )}
        {typeof n === 'number' && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{n}</span>
          </span>
        )}
        <CiLine ci={stats.ci} fmt={(g) => g.toFixed(2)} />
        <RobustnessLine robustness={stats.robustness} fmt={(g) => g.toFixed(2)} />
      </div>
      <DropOutlierControl robustness={stats.robustness} fmt={(g) => g.toFixed(2)} />
      {enabled && <RecomputeProof stats={stats} datasets={datasets ?? FALLBACK_DATASETS} />}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.concentration.disclaimer(conc.value_column)}
      </p>
    </div>
  );
};

/**
 * DESCRIPTIVE between-group variance-decomposition badge. Shows eta² — the share of the
 * outcome's variance accounted for by the categorical grouping — as a percentage, plus the
 * number of groups and n. STRICTLY DESCRIPTIVE: a variance-accounted-for fact, never a claim
 * that the grouping causes the outcome. The honesty line says so plainly.
 */
const CategoricalDecompositionBadge: React.FC<{
  stats: VisualStats;
  cat: CategoricalDecomposition;
  enabled: boolean;
  datasets?: Dataset[];
  slug?: string;
  visualId?: string;
}> = ({ stats, cat, enabled, datasets, slug, visualId }) => {
  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.categorical.label}
        </span>
        <span className="font-serif text-[15px] text-ink">
          η²&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums">
            {fmtSharePct(cat.eta_squared)}
          </span>
        </span>
        <span className="font-serif text-[15px] text-ink-light">
          {cat.k}&nbsp;groups
        </span>
        <span className="font-serif text-[15px] text-ink-light">
          n&nbsp;=&nbsp;<span className="tabular-nums">{cat.n}</span>
        </span>
        <CiLine ci={stats.ci} fmt={fmtSharePct} />
        <RobustnessLine robustness={stats.robustness} fmt={fmtSharePct} />
      </div>
      <DropOutlierControl robustness={stats.robustness} fmt={fmtSharePct} />
      {enabled && (
        <CertifiedOfflineProof
          stats={stats}
          datasets={datasets}
          slug={slug}
          visualId={visualId}
        />
      )}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.categorical.disclaimer(cat.outcome, cat.group)}
      </p>
    </div>
  );
};

/**
 * DESCRIPTIVE realized period-return badge. Shows the total return over the window as a
 * signed percent, the window (first→last period when present), and the number of periods.
 * STRICTLY DESCRIPTIVE: a realized past move over a fixed window — never a forecast. The
 * honesty line says so plainly.
 */
const PeriodReturnBadge: React.FC<{
  stats: VisualStats;
  ret: PeriodReturn;
  enabled: boolean;
  datasets?: Dataset[];
}> = ({ stats, ret, enabled, datasets }) => {
  const n = typeof ret.n === 'number' ? ret.n : undefined;
  const hasWindow = ret.first_period != null && ret.last_period != null;
  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.periodReturn.label}
        </span>
        <span className="font-serif text-[15px] text-ink">
          return&nbsp;=&nbsp;
          <span className="font-semibold tabular-nums">
            {formatValue(ret.total_return, { unitSpec: { kind: 'fraction' }, signed: true })}
          </span>
        </span>
        {hasWindow && (
          <span className="font-serif text-[15px] text-ink-light tabular-nums">
            {ret.first_period}&nbsp;→&nbsp;{ret.last_period}
          </span>
        )}
        {typeof n === 'number' && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{n}</span>
            {n === 1 ? ' period' : ' periods'}
          </span>
        )}
      </div>
      {enabled && <RecomputeProof stats={stats} datasets={datasets ?? FALLBACK_DATASETS} />}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.periodReturn.disclaimer}
      </p>
    </div>
  );
};

/** English ordinal suffix: 1→1st, 2→2nd, 3→3rd, 11/12/13→th, 21→21st… */
function ordinal(n: number): string {
  const v = Math.abs(n) % 100;
  if (v >= 11 && v <= 13) return `${n}th`;
  switch (Math.abs(n) % 10) {
    case 1:
      return `${n}st`;
    case 2:
      return `${n}nd`;
    case 3:
      return `${n}rd`;
    default:
      return `${n}th`;
  }
}

/** Percentile rank from a fraction, e.g. 0.9 → "90th percentile", 0.02 → "2nd percentile". */
function fmtPercentile(fraction: number): string {
  return `${ordinal(Math.round(fraction * 100))} percentile`;
}

/**
 * DESCRIPTIVE historical-percentile badge. Shows the observed value, where it sits in its
 * own history as a percentile, n, and the historical range when present. STRICTLY
 * DESCRIPTIVE: where a value sits in its own past — never a prediction. The honesty line
 * says so plainly.
 */
const HistoricalPercentileBadge: React.FC<{
  stats: VisualStats;
  hp: HistoricalPercentile;
  enabled: boolean;
  datasets?: Dataset[];
}> = ({ stats, hp, enabled, datasets }) => {
  const hasRange = typeof hp.min === 'number' && typeof hp.max === 'number';
  // The observed value and range are DATA values: the central formatter resolves
  // their unit from move_field + the values in hand (a fraction move → "−2.6%", a
  // percent-unit move → "45.2%", a plain level → "7,311"), so the badge reads in
  // the same unit the chart axis does — no local fraction guard needed.
  const sample = [hp.observed, hp.min, hp.max].filter((v): v is number => typeof v === 'number');
  const fmtVal = (v: number): string => formatValue(v, { field: hp.move_field, values: sample });
  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.historicalPercentile.label}
        </span>
        <span className="font-serif text-[15px] text-ink">
          <span className="font-semibold tabular-nums">{fmtPercentile(hp.percentile_rank)}</span>
        </span>
        <span className="font-serif text-[15px] text-ink-light">
          observed&nbsp;=&nbsp;<span className="tabular-nums">{fmtVal(hp.observed)}</span>
        </span>
        {typeof hp.n === 'number' && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{hp.n}</span>
          </span>
        )}
        {hasRange && (
          <span className="text-[12px] text-ink-muted">
            range{' '}
            <span className="tabular-nums">
              [{fmtVal(hp.min as number)}, {fmtVal(hp.max as number)}]
            </span>
          </span>
        )}
      </div>
      {enabled && <RecomputeProof stats={stats} datasets={datasets ?? FALLBACK_DATASETS} />}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.historicalPercentile.disclaimer}
      </p>
    </div>
  );
};

/**
 * "Curiosity, not causation" — a deliberate editorial badge for a relationship
 * chart. A `correlation` surfaces Pearson r, n, optional 95% CI, and a
 * robustness note; a `regression` surfaces a multivariate model badge; a
 * `decomposition` surfaces a descriptive association-decomposition; a
 * `concentration` surfaces a descriptive inequality summary; a
 * `categorical_decomposition` surfaces a descriptive between-group variance share. All carry
 * an honest reminder that this is an association, not a cause.
 */
export const StatsBadge: React.FC<StatsBadgeProps> = ({ stats, datasets, slug, visualId }) => {
  // The RecomputeProof is part of the interactive verification layer — shown only
  // in verification mode. Outside a provider (e.g. in isolated tests) this defaults
  // to false, so the badge body renders clean.
  const { enabled } = useVerificationMode();
  if (
    stats.relationship === 'categorical_decomposition' ||
    stats.categorical_decomposition
  ) {
    if (!stats.categorical_decomposition) return null;
    return (
      <CategoricalDecompositionBadge
        stats={stats}
        cat={stats.categorical_decomposition}
        enabled={enabled}
        datasets={datasets ?? FALLBACK_DATASETS}
        slug={slug}
        visualId={visualId}
      />
    );
  }
  if (stats.relationship === 'period_return' || stats.period_return) {
    if (!stats.period_return) return null;
    return (
      <PeriodReturnBadge stats={stats} ret={stats.period_return} enabled={enabled} datasets={datasets} />
    );
  }
  if (stats.relationship === 'historical_percentile' || stats.historical_percentile) {
    if (!stats.historical_percentile) return null;
    return (
      <HistoricalPercentileBadge
        stats={stats}
        hp={stats.historical_percentile}
        enabled={enabled}
        datasets={datasets}
      />
    );
  }
  if (stats.relationship === 'concentration' || stats.concentration) {
    if (!stats.concentration) return null;
    return (
      <ConcentrationBadge stats={stats} conc={stats.concentration} enabled={enabled} datasets={datasets} />
    );
  }
  if (stats.relationship === 'decomposition' || stats.decomposition) {
    if (!stats.decomposition) return null;
    return (
      <DecompositionBadge
        stats={stats}
        decomp={stats.decomposition}
        enabled={enabled}
        datasets={datasets ?? FALLBACK_DATASETS}
        slug={slug}
        visualId={visualId}
      />
    );
  }
  if (stats.relationship === 'regression' || stats.model) {
    if (!stats.model) return null;
    return (
      <RegressionBadge
        stats={stats}
        model={stats.model}
        enabled={enabled}
        datasets={datasets ?? FALLBACK_DATASETS}
        slug={slug}
        visualId={visualId}
      />
    );
  }

  const hasR = typeof stats.pearson_r === 'number';
  const hasN = typeof stats.n === 'number';
  const hasCi = typeof stats.ci_low === 'number' && typeof stats.ci_high === 'number';

  return (
    <div className="mt-5 rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.16em] text-accent">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          {site.statsBadges.correlation.label}
        </span>
        {hasR && (
          <span className="font-serif text-[15px] text-ink">
            r&nbsp;=&nbsp;
            <span className="font-semibold tabular-nums">{fmt(stats.pearson_r as number)}</span>
          </span>
        )}
        {hasN && (
          <span className="font-serif text-[15px] text-ink-light">
            n&nbsp;=&nbsp;<span className="tabular-nums">{stats.n}</span>
          </span>
        )}
        {hasCi && (
          <span className="text-[12px] text-ink-muted">
            95% CI{' '}
            <span className="tabular-nums">
              [{fmt(stats.ci_low as number)}, {fmt(stats.ci_high as number)}]
            </span>
          </span>
        )}
        <CiLine ci={stats.ci} fmt={fmt} />
        <RobustnessLine robustness={stats.robustness} fmt={fmt} />
      </div>
      <DropOutlierControl robustness={stats.robustness} fmt={fmt} />
      {enabled && <RecomputeProof stats={stats} datasets={datasets ?? FALLBACK_DATASETS} />}
      <p className="mt-2 text-[12px] italic leading-relaxed text-ink-muted">
        {site.statsBadges.correlation.disclaimer}
      </p>
    </div>
  );
};
