/**
 * Tests for the per-chart transparency footer (ChartSource) and the title
 * resolver (VisualBlock.resolveTitle). Covers:
 *  1. The sourcing strip surfaces publisher, license, row/column counts, date.
 *  2. Contributing columns are derived from the spec encoding when provenance
 *     is absent, and computed (non-dataset) fields are excluded.
 *  3. An explicit `provenance` stamp overrides the spec-derived columns/n.
 *  4. Derived datasets surface a lineage chip resolved transitively to roots.
 *  5. The "View the numbers" expander reveals the exact contributing rows.
 *  6. resolveTitle prefers visual.title, falls back to the spec title.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { ChartSource } from '../components/ChartSource';
import { resolveTitle } from '../components/resolveTitle';
import type { Dataset, Visual } from '../types/story';

const baseDataset: Dataset = {
  id: 'ds-main',
  columns: [
    { name: 'region', type: 'string' },
    { name: 'lpr_count', type: 'number', unit: 'people' },
  ],
  rows: [
    { region: 'East Asia', lpr_count: 100 },
    { region: 'South Asia', lpr_count: 200 },
  ],
  source_url: 'https://dhs.gov/data',
  publisher: 'DHS OHSS',
  license: 'Public Domain',
  retrieved_at: '2026-01-15T00:00:00Z',
};

const baseVisual: Visual = {
  id: 'v1',
  dataset_id: 'ds-main',
  caption: 'A factual sentence.',
  vega_lite: {
    mark: 'bar',
    encoding: {
      x: { field: 'region', type: 'nominal' },
      y: { field: 'lpr_count', type: 'quantitative' },
      // A computed field that is NOT a real dataset column — must be excluded.
      tooltip: [{ field: '_computed_share', type: 'quantitative' }],
    },
  },
};

describe('ChartSource — sourcing strip', () => {
  it('shows publisher, license, row/column counts and retrieval date', () => {
    render(<ChartSource visual={baseVisual} dataset={baseDataset} datasets={[baseDataset]} />);
    const link = screen.getByRole('link', { name: 'DHS OHSS' });
    expect(link).toHaveAttribute('href', 'https://dhs.gov/data');
    expect(screen.getByText('Public Domain')).toBeInTheDocument();
    // 2 rows, 2 contributing columns (region + lpr_count; _computed_share excluded).
    expect(screen.getByText(/2 rows · 2 columns/)).toBeInTheDocument();
    expect(screen.getByText(/Retrieved January \d{1,2}, 2026/)).toBeInTheDocument();
  });

  it('prefers an explicit provenance stamp over spec-derived columns/n', () => {
    const v: Visual = { ...baseVisual, provenance: { columns: ['region'], n: 999 } };
    render(<ChartSource visual={v} dataset={baseDataset} datasets={[baseDataset]} />);
    expect(screen.getByText(/999 rows · 1 column/)).toBeInTheDocument();
  });
});

describe('ChartSource — derived lineage', () => {
  it('resolves a derived dataset to its root publisher', () => {
    const root: Dataset = { ...baseDataset, id: 'ds-root', publisher: 'US Census', derived_from: undefined };
    const derived: Dataset = {
      ...baseDataset,
      id: 'ds-main',
      publisher: 'Story Pipeline',
      derived_from: ['ds-root'],
      methodology_note: 'Joined on region.',
    };
    render(<ChartSource visual={baseVisual} dataset={derived} datasets={[root, derived]} />);
    expect(screen.getByText(/Derived · US Census/)).toBeInTheDocument();
  });
});

describe('ChartSource — view the numbers', () => {
  it('expands to a table of the exact contributing rows', () => {
    render(<ChartSource visual={baseVisual} dataset={baseDataset} datasets={[baseDataset]} />);
    // Table is hidden until toggled.
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'View the numbers' }));
    const table = screen.getByRole('table');
    expect(within(table).getByText('East Asia')).toBeInTheDocument();
    expect(within(table).getByText('200')).toBeInTheDocument();
    // Header carries the unit.
    expect(within(table).getByText('(people)')).toBeInTheDocument();
    // The excluded computed field never appears as a column header.
    expect(within(table).queryByText('_computed_share')).not.toBeInTheDocument();
    // Toggling hides it again.
    fireEvent.click(screen.getByRole('button', { name: 'Hide the numbers' }));
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});

describe('ChartSource — source-byte fingerprint', () => {
  const fingerprinted: Dataset = {
    ...baseDataset,
    source_fingerprint: {
      algorithm: 'sha256',
      digest: 'abcdef0123456789aabbccddeeff00112233445566778899aabbccddeeff0011',
      bytes: 1234567,
      retrieved_at: '2026-01-15T00:00:00Z',
    },
  };

  it('renders the fingerprint in the expanded panel, absent until expanded', () => {
    render(<ChartSource visual={baseVisual} dataset={fingerprinted} datasets={[fingerprinted]} />);
    // Hidden until the panel is expanded.
    expect(screen.queryByText('Source bytes')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'View the numbers' }));
    expect(screen.getByText('Source bytes')).toBeInTheDocument();
    // Pretty algorithm label.
    expect(screen.getByText('SHA-256')).toBeInTheDocument();
    // Truncated digest (first 12 hex chars + ellipsis).
    expect(screen.getByText('abcdef012345…')).toBeInTheDocument();
    // Formatted byte count and retrieval date (date also appears in the strip).
    expect(screen.getByText(/1,234,567 bytes/)).toBeInTheDocument();
    expect(screen.getAllByText(/Retrieved January \d{1,2}, 2026/).length).toBeGreaterThan(0);
  });

  it('exposes a copy-digest button with an accessible label', () => {
    render(<ChartSource visual={baseVisual} dataset={fingerprinted} datasets={[fingerprinted]} />);
    fireEvent.click(screen.getByRole('button', { name: 'View the numbers' }));
    expect(
      screen.getByRole('button', { name: /Copy the full SHA-256 digest of the DHS OHSS source bytes/ }),
    ).toBeInTheDocument();
  });

  it('renders nothing extra when no dataset or root carries a fingerprint', () => {
    render(<ChartSource visual={baseVisual} dataset={baseDataset} datasets={[baseDataset]} />);
    fireEvent.click(screen.getByRole('button', { name: 'View the numbers' }));
    expect(screen.queryByText('Source bytes')).not.toBeInTheDocument();
  });

  it('shows the recomputed-from-these-rows note in the expanded panel', () => {
    render(<ChartSource visual={baseVisual} dataset={baseDataset} datasets={[baseDataset]} />);
    expect(screen.queryByText(/recomputed from exactly these rows/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'View the numbers' }));
    expect(screen.getByText(/recomputed from exactly these rows/)).toBeInTheDocument();
  });
});

describe('resolveTitle', () => {
  it('prefers the visual title', () => {
    expect(resolveTitle({ ...baseVisual, title: 'My headline' })).toBe('My headline');
  });
  it('falls back to a string spec title', () => {
    const v: Visual = { ...baseVisual, vega_lite: { ...baseVisual.vega_lite, title: 'Spec title' } };
    expect(resolveTitle(v)).toBe('Spec title');
  });
  it('falls back to an object spec title text', () => {
    const v: Visual = { ...baseVisual, vega_lite: { ...baseVisual.vega_lite, title: { text: 'Obj title' } } };
    expect(resolveTitle(v)).toBe('Obj title');
  });
  it('returns undefined when no title anywhere', () => {
    expect(resolveTitle(baseVisual)).toBeUndefined();
  });
});
