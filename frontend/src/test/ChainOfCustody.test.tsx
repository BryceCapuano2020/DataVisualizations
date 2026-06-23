/**
 * Tests for ChainOfCustody (Act 6) — the "follow this number to its source"
 * affordance. The certified HEADLINE number is a click target that opens the
 * ChartSource panel, surfacing the REAL bundle provenance behind it: the exact
 * rows, the dataset card, the source URL, retrieval date, and SHA-256 digest.
 * Nothing here is fabricated — every value comes from the fixture's own bundle.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ChainOfCustody } from '../components/ChartSource';
import type { Dataset, Visual } from '../types/story';

const DIGEST = 'abcdef0123456789aabbccddeeff00112233445566778899aabbccddeeff0011';

// A real-shaped dataset carrying genuine provenance: source URL, publisher,
// license, retrieval date, rows, columns, and a source_fingerprint.
const dataset: Dataset = {
  id: 'ds-main',
  columns: [
    { name: 'income', type: 'number' },
    { name: 'lifespan', type: 'number' },
  ],
  rows: [
    { income: 10, lifespan: 60 },
    { income: 20, lifespan: 65 },
    { income: 30, lifespan: 70 },
    { income: 40, lifespan: 76 },
  ],
  source_url: 'https://ourworldindata.org/grapher/income-vs-lifespan',
  publisher: 'Our World in Data',
  license: 'CC BY 4.0',
  retrieved_at: '2026-01-15T00:00:00Z',
  source_fingerprint: {
    algorithm: 'sha256',
    digest: DIGEST,
    bytes: 1234,
    retrieved_at: '2026-01-15T00:00:00Z',
  },
};

const visual: Visual = {
  id: 'v1',
  dataset_id: 'ds-main',
  caption: 'Income tracks lifespan.',
  stats: {
    relationship: 'correlation',
    pearson_r: 0.99,
    source_dataset_id: 'ds-main',
    value_columns: ['income', 'lifespan'],
  },
  vega_lite: {
    mark: 'point',
    encoding: {
      x: { field: 'income', type: 'quantitative' },
      y: { field: 'lifespan', type: 'quantitative' },
    },
  },
};

describe('ChainOfCustody — Act 6 follow-the-number', () => {
  it('renders the certified headline number as a clickable receipt button', () => {
    render(<ChainOfCustody visual={visual} dataset={dataset} datasets={[dataset]} />);
    const btn = screen.getByRole('button', {
      name: /Open the source rows, dataset, URL, retrieval date, and fingerprint/,
    });
    // Headline reads "r = <signed 2dp>" — the claimed value, formatted.
    expect(btn).toHaveTextContent(/r = /);
    expect(btn).toHaveTextContent('+0.99');
  });

  it('keeps the source panel collapsed until the receipt is clicked', () => {
    render(<ChainOfCustody visual={visual} dataset={dataset} datasets={[dataset]} />);
    expect(screen.queryByText('Source bytes')).not.toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('clicking the headline opens the panel and lists the REAL provenance', () => {
    render(<ChainOfCustody visual={visual} dataset={dataset} datasets={[dataset]} />);
    // scrollIntoView is undefined in jsdom — the guard must keep the click from throwing.
    fireEvent.click(
      screen.getByRole('button', {
        name: /Open the source rows, dataset, URL, retrieval date, and fingerprint/,
      }),
    );
    // The real source URL surfaces as an anchor.
    const link = screen.getByRole('link', { name: 'Our World in Data' });
    expect(link).toHaveAttribute('href', dataset.source_url);
    // The real fingerprint digest (truncated 12-char prefix).
    expect(screen.getByText('Source bytes')).toBeInTheDocument();
    expect(screen.getByText(`${DIGEST.slice(0, 12)}…`)).toBeInTheDocument();
  });
});
