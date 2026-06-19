/**
 * Tests for StatsBadge — verifies that:
 *  1. A correlation badge renders r and n.
 *  2. A regression `model` badge renders R²/n/predictors and a VIF collinearity flag.
 *  3. A regression badge survives a missing field without crashing.
 */

import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StatsBadge } from '../components/StatsBadge';
import type { VisualStats } from '../types/story';

describe('StatsBadge', () => {
  it('renders a correlation badge with r and n', () => {
    const stats: VisualStats = { relationship: 'correlation', pearson_r: 0.62, n: 40 };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Correlation')).toBeInTheDocument();
    // r = 0.62 (the value lives in a nested span)
    expect(screen.getByText('0.62')).toBeInTheDocument();
    expect(screen.getByText('40')).toBeInTheDocument();
    expect(
      screen.getByText(/association, not proof of cause/i),
    ).toBeInTheDocument();
  });

  it('renders a certified CI inline when stats.ci is present, at its own level', () => {
    const stats: VisualStats = {
      relationship: 'correlation',
      pearson_r: 0.62,
      n: 40,
      ci: {
        point: 0.62,
        low: 0.41,
        high: 0.78,
        level: 0.95,
        iterations: 2000,
        n_resamples_ok: 2000,
        n: 40,
        method: 'percentile_bootstrap',
      },
    };
    render(<StatsBadge stats={stats} />);
    // Level computed from ci.level (0.95 → "95%"), not hardcoded.
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('95% CI'))).toBeInTheDocument();
    // Both bounds formatted via the badge's own (correlation) formatter.
    expect(screen.getByText('[0.41–0.78]')).toBeInTheDocument();
  });

  it('computes the CI level from ci.level (0.9 → "90%")', () => {
    const stats: VisualStats = {
      relationship: 'correlation',
      pearson_r: 0.3,
      n: 25,
      ci: { point: 0.3, low: 0.05, high: 0.52, level: 0.9, method: 'percentile_bootstrap' },
    };
    render(<StatsBadge stats={stats} />);
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('90% CI'))).toBeInTheDocument();
    expect(screen.queryByText(spanHas('95% CI'))).not.toBeInTheDocument();
  });

  it('renders NO CI node when stats.ci is absent (backward-compatible)', () => {
    const stats: VisualStats = { relationship: 'correlation', pearson_r: 0.62, n: 40 };
    const { container } = render(<StatsBadge stats={stats} />);
    expect(screen.queryByText(/CI/)).not.toBeInTheDocument();
    expect(container.querySelector('[aria-label*="confidence interval"]')).toBeNull();
  });

  it('renders a leave-one-out robustness line when stats.robustness is present, in the badge formatter', () => {
    const stats: VisualStats = {
      relationship: 'correlation',
      pearson_r: 0.62,
      n: 40,
      robustness: {
        point: 0.62,
        loo_min: 0.55,
        loo_max: 0.68,
        sign_stable: true,
        sign_meaningful: true,
        method: 'leave_one_out',
      },
    };
    render(<StatsBadge stats={stats} />);
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    // Prefix from site.ts, both bounds via the correlation formatter (2dp).
    expect(screen.getByText(spanHas('Leave-one-out'))).toBeInTheDocument();
    expect(screen.getByText('[0.55–0.68]')).toBeInTheDocument();
    // A sign-stable finding shows NO fragile marker.
    expect(screen.queryByText(/sign flips/i)).not.toBeInTheDocument();
  });

  it('appends the sign-fragile marker only when sign_meaningful && !sign_stable', () => {
    const stats: VisualStats = {
      relationship: 'correlation',
      pearson_r: 0.08,
      n: 30,
      robustness: {
        point: 0.08,
        loo_min: -0.04,
        loo_max: 0.19,
        sign_stable: false,
        sign_meaningful: true,
        method: 'leave_one_out',
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText(/sign flips if one point is dropped/i)).toBeInTheDocument();
    // Range still spaces the dash because a bound carries a sign char. The
    // correlation formatter uses toFixed, so the lower bound is an ASCII "-".
    expect(screen.getByText('[-0.04 – 0.19]')).toBeInTheDocument();
  });

  it('omits the sign-fragile marker for a magnitude stat (sign_meaningful false) even if sign unstable', () => {
    const stats: VisualStats = {
      relationship: 'concentration',
      concentration: { value_column: 'co2_emissions', gini: 0.61, n: 194 },
      robustness: {
        point: 0.61,
        loo_min: 0.58,
        loo_max: 0.64,
        sign_stable: false,
        sign_meaningful: false,
        method: 'leave_one_out',
      },
    };
    render(<StatsBadge stats={stats} />);
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('Leave-one-out'))).toBeInTheDocument();
    expect(screen.getByText('[0.58–0.64]')).toBeInTheDocument();
    expect(screen.queryByText(/sign flips/i)).not.toBeInTheDocument();
  });

  it('renders NO robustness node when stats.robustness is absent (backward-compatible)', () => {
    const stats: VisualStats = { relationship: 'correlation', pearson_r: 0.62, n: 40 };
    const { container } = render(<StatsBadge stats={stats} />);
    expect(screen.queryByText(/Leave-one-out/)).not.toBeInTheDocument();
    expect(container.querySelector('[aria-label*="Leave-one-out range"]')).toBeNull();
  });

  it('renders the CI and robustness lines together cleanly on one badge', () => {
    const stats: VisualStats = {
      relationship: 'correlation',
      pearson_r: 0.62,
      n: 40,
      ci: { point: 0.62, low: 0.41, high: 0.78, level: 0.95, method: 'percentile_bootstrap' },
      robustness: {
        point: 0.62,
        loo_min: 0.55,
        loo_max: 0.68,
        sign_stable: true,
        sign_meaningful: true,
        method: 'leave_one_out',
      },
    };
    render(<StatsBadge stats={stats} />);
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanHas('95% CI'))).toBeInTheDocument();
    expect(screen.getByText('[0.41–0.78]')).toBeInTheDocument();
    expect(screen.getByText(spanHas('Leave-one-out'))).toBeInTheDocument();
    expect(screen.getByText('[0.55–0.68]')).toBeInTheDocument();
  });

  it('renders a regression model badge with R², n, predictors and a VIF flag', () => {
    const stats: VisualStats = {
      relationship: 'regression',
      model: {
        outcome: 'life_expectancy',
        r2: 0.71,
        adj_r2: 0.68,
        n: 120,
        predictors: [
          { name: 'gdp_per_capita', beta_std: 0.42, transform: 'log', partial_r: 0.55, vif: 1.8 },
          { name: 'health_spend', beta_std: -0.18, transform: 'raw', vif: 6.4 },
        ],
      },
    };
    render(<StatsBadge stats={stats} />);

    expect(screen.getByText('Multivariate model')).toBeInTheDocument();
    expect(screen.getByText('0.71')).toBeInTheDocument(); // R²
    expect(screen.getByText('0.68')).toBeInTheDocument(); // adj R²
    expect(screen.getByText('120')).toBeInTheDocument(); // n
    expect(screen.getByText('gdp_per_capita')).toBeInTheDocument();
    expect(screen.getByText('health_spend')).toBeInTheDocument();
    expect(screen.getByText('+0.42')).toBeInTheDocument();
    expect(screen.getByText('−0.18')).toBeInTheDocument();

    // Collinearity flag only on the high-VIF predictor. The text node is split
    // by the {fmt(vif)} interpolation, so match the SPAN by its own textContent.
    const spanText = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanText('collinear (VIF 6.4)'))).toBeInTheDocument();
    expect(screen.queryByText(spanText('collinear (VIF 1.8)'))).not.toBeInTheDocument();

    // Honesty reminder adapted for a model fit.
    expect(screen.getByText(/a model fit, not proof of cause/i)).toBeInTheDocument();
  });

  it('labels a within-entity (fixed-effects) badge and shows the entity count', () => {
    const stats: VisualStats = {
      relationship: 'regression',
      model: {
        outcome: 'happiness',
        r2: 0.12,
        n: 104,
        within: true,
        n_entities: 8,
        predictors: [{ name: 'gdp_per_capita', beta_std: 0.11, transform: 'log' }],
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Within-entity model')).toBeInTheDocument();
    const spanText = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' && (el.textContent ?? '').includes(substr);
    expect(screen.getByText(spanText('fixed effects · 8 entities'))).toBeInTheDocument();
    expect(screen.getByText(/each variable is.*demeaned by its entity/i)).toBeInTheDocument();
    // Not labeled the ordinary multivariate way, and not flagged as a pooled panel.
    expect(screen.queryByText('Multivariate model')).not.toBeInTheDocument();
    expect(screen.queryByText('pooled panel')).not.toBeInTheDocument();
  });

  it('renders a descriptive decomposition badge with the share and a no-cause line', () => {
    const stats: VisualStats = {
      relationship: 'decomposition',
      decomposition: {
        outcome: 'life_expectancy',
        focal: { name: 'co2_per_capita', transform: 'log', vif: 4.9 },
        adjustors: [{ name: 'gdp_per_capita', transform: 'log', vif: 4.9 }],
        total_r: 0.72,
        adjusted_r: 0.01,
        share_accounted: 0.99,
        n: 194,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Association decomposition')).toBeInTheDocument();
    expect(screen.getByText('+0.72')).toBeInTheDocument(); // unadjusted r
    expect(screen.getByText('+0.01')).toBeInTheDocument(); // adjusted r
    expect(screen.getByText('194')).toBeInTheDocument();
    expect(screen.getByText('99%')).toBeInTheDocument();
    expect(screen.getByText(/not evidence of a causal mechanism/i)).toBeInTheDocument();
    // It must not present itself as a regression/correlation badge.
    expect(screen.queryByText('Multivariate model')).not.toBeInTheDocument();
    expect(screen.queryByText('Correlation')).not.toBeInTheDocument();
  });

  it('renders a concentration badge with Gini, top-k share and a no-why line', () => {
    const stats: VisualStats = {
      relationship: 'concentration',
      concentration: {
        value_column: 'co2_emissions',
        gini: 0.61,
        n: 194,
        top_k: 5,
        top_k_share: 0.58,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Concentration')).toBeInTheDocument();
    expect(screen.getByText('0.61')).toBeInTheDocument(); // Gini
    expect(screen.getByText('58%')).toBeInTheDocument(); // top-5 share
    expect(screen.getByText('194')).toBeInTheDocument();
    expect(screen.getByText(/not a claim about why/i)).toBeInTheDocument();
    // It must not present itself as another badge.
    expect(screen.queryByText('Multivariate model')).not.toBeInTheDocument();
    expect(screen.queryByText('Association decomposition')).not.toBeInTheDocument();
  });

  it('renders a categorical-decomposition badge with eta² share, groups and a no-cause line', () => {
    const stats: VisualStats = {
      relationship: 'categorical_decomposition',
      categorical_decomposition: {
        outcome: 'women_parliament_share',
        group: 'has_legislated_quota',
        eta_squared: 0.34,
        k: 2,
        n: 168,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Variance share')).toBeInTheDocument();
    expect(screen.getByText('34%')).toBeInTheDocument(); // eta² as a percentage
    expect(screen.getByText('2 groups')).toBeInTheDocument();
    expect(screen.getByText('168')).toBeInTheDocument();
    expect(screen.getByText(/not a claim that the grouping causes it/i)).toBeInTheDocument();
    // It must not present itself as another badge.
    expect(screen.queryByText('Concentration')).not.toBeInTheDocument();
    expect(screen.queryByText('Multivariate model')).not.toBeInTheDocument();
  });

  it('keeps sub-1% precision on a tiny eta² (never rounds a real share down to "0%")', () => {
    const stats: VisualStats = {
      relationship: 'categorical_decomposition',
      categorical_decomposition: {
        outcome: 'apr1_swe',
        group: 'enso_phase',
        eta_squared: 0.006892, // the Tahoe ENSO case — 0.69%, not "1%" and not "0%"
        k: 3,
        n: 45,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('0.7%')).toBeInTheDocument();
    expect(screen.queryByText('1%')).not.toBeInTheDocument();
    expect(screen.queryByText('0%')).not.toBeInTheDocument();
  });

  it('renders a period-return badge with the total return, window and a not-a-forecast line', () => {
    const stats: VisualStats = {
      relationship: 'period_return',
      period_return: {
        price_field: 'close',
        period_field: 'year',
        n: 5,
        first_period: 2019,
        last_period: 2023,
        first_price: 100,
        last_price: 121,
        total_return: 0.21,
        returns: [
          { year: 2020, pct_change: 0.05 },
          { year: 2021, pct_change: 0.06 },
        ],
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Period return')).toBeInTheDocument();
    expect(screen.getByText('+21.0%')).toBeInTheDocument(); // total return
    // The window span joins the periods with an arrow and non-breaking spaces;
    // match on the SPAN's normalized textContent (digits + arrow).
    const spanHas = (substr: string) => (_c: string, el: Element | null) =>
      el?.tagName === 'SPAN' &&
      ((el.textContent ?? '').replace(/\u00a0/g, ' ').includes(substr));
    expect(screen.getByText(spanHas('2019 → 2023'))).toBeInTheDocument();
    expect(screen.getByText(/not a forecast/i)).toBeInTheDocument();
    // It must not present itself as another badge.
    expect(screen.queryByText('Concentration')).not.toBeInTheDocument();
    expect(screen.queryByText('Correlation')).not.toBeInTheDocument();
  });

  it('renders a historical-percentile badge with the percentile, observed and a not-a-prediction line', () => {
    const stats: VisualStats = {
      relationship: 'historical_percentile',
      historical_percentile: {
        move_field: 'daily_return',
        observed: 3.2,
        percentile_rank: 0.9,
        n: 250,
        min: -8.1,
        max: 4.5,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('Historical percentile')).toBeInTheDocument();
    expect(screen.getByText('90th percentile')).toBeInTheDocument();
    const spanIs = (val: string) => (content: string, el: Element | null) =>
      el?.tagName === 'SPAN' && content === val;
    // observed: a "daily_return" move with values > 1 reads as already-percent.
    expect(screen.getByText(spanIs('3.2%'))).toBeInTheDocument();
    expect(screen.getByText(spanIs('250'))).toBeInTheDocument(); // n
    expect(screen.getByText(/not a prediction/i)).toBeInTheDocument();
    // It must not present itself as another badge.
    expect(screen.queryByText('Period return')).not.toBeInTheDocument();
    expect(screen.queryByText('Correlation')).not.toBeInTheDocument();
  });

  it('reads a percent-unit move (values > 1) as a percent in observed and range', () => {
    const stats: VisualStats = {
      relationship: 'historical_percentile',
      historical_percentile: {
        // The used-vehicle case: yoy_pct already in percent units (45.24 = 45.24%).
        move_field: 'yoy_pct',
        observed: 45.2384,
        percentile_rank: 1,
        n: 869,
        min: -19.08,
        max: 45.2384,
      },
    };
    render(<StatsBadge stats={stats} />);
    const spanIs = (val: string) => (content: string, el: Element | null) =>
      el?.tagName === 'SPAN' && content === val;
    expect(screen.getByText(spanIs('45.2%'))).toBeInTheDocument(); // observed, not "45.24"
    expect(screen.getByText(/−19\.1%, 45\.2%/)).toBeInTheDocument(); // range reads as percent too
  });

  it('renders a regression badge without crashing when predictors are missing fields', () => {
    const stats = {
      relationship: 'regression',
      model: {
        outcome: 'y',
        r2: 0.5,
        n: 10,
        // predictor missing beta_std / vif on purpose
        predictors: [{ name: 'x', transform: 'raw' }],
      },
    } as unknown as VisualStats;
    expect(() => render(<StatsBadge stats={stats} />)).not.toThrow();
    expect(screen.getByText('Multivariate model')).toBeInTheDocument();
    expect(screen.getByText('x')).toBeInTheDocument();
  });

  it('uses a correct ordinal suffix and percent move on a historical_percentile badge', () => {
    const stats: VisualStats = {
      relationship: 'historical_percentile',
      historical_percentile: {
        move_field: 'daily_pct_change',
        observed: -0.0264,
        percentile_rank: 0.0197,
        n: 2512,
        min: -0.12,
        max: 0.1,
      },
    };
    render(<StatsBadge stats={stats} />);
    // 2nd, not "2th".
    expect(screen.getByText('2nd percentile')).toBeInTheDocument();
    expect(screen.queryByText('2th percentile')).not.toBeInTheDocument();
    // A fractional return move reads as a signed percent, not a raw decimal.
    expect(screen.getByText('−2.6%')).toBeInTheDocument();
    expect(screen.queryByText('-0.03')).not.toBeInTheDocument();
  });

  it('keeps a non-fractional move on a plain number (no percent coercion)', () => {
    const stats: VisualStats = {
      relationship: 'historical_percentile',
      historical_percentile: {
        // A price level, not a ratio — must stay a plain number.
        move_field: 'close',
        observed: 7311,
        percentile_rank: 0.11,
        n: 2512,
      },
    };
    render(<StatsBadge stats={stats} />);
    expect(screen.getByText('11th percentile')).toBeInTheDocument();
    // No false percent coercion — a plain level, but now with a thousands separator.
    expect(screen.getByText('7,311')).toBeInTheDocument();
  });
});
