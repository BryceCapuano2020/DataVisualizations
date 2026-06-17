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
});
