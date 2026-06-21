/**
 * Snapshot pin for StatsBadge — renders every relationship variant and freezes
 * its DOM. The baseline is generated against the PRE-refactor component, so a
 * later presentational extraction (CiLine/RobustnessLine moving to StatInspector)
 * must leave these snapshots BYTE-IDENTICAL. A diff here means the refactor
 * changed rendered output.
 */

import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';
import { StatsBadge } from '../components/StatsBadge';
import type { VisualStats } from '../types/story';

describe('StatsBadge snapshots', () => {
  it('correlation', () => {
    const stats: VisualStats = { relationship: 'correlation', pearson_r: 0.62, n: 40 };
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('correlation with ci and robustness', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('regression (multivariate)', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('regression (within-entity)', () => {
    const stats: VisualStats = {
      relationship: 'regression',
      model: {
        outcome: 'happiness',
        r2: 0.12,
        n: 104,
        within: true,
        n_entities: 8,
        predictors: [
          { name: 'gdp_per_capita', beta_std: 0.11, transform: 'log', pooled_beta_std: 0.4 },
        ],
      },
    };
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('decomposition', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('concentration', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('categorical_decomposition', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('period_return', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });

  it('historical_percentile', () => {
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
    const { container } = render(<StatsBadge stats={stats} />);
    expect(container).toMatchSnapshot();
  });
});
