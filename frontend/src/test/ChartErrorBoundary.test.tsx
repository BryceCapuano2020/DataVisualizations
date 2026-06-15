/**
 * Tests for ChartErrorBoundary — verifies that:
 *  1. A component that throws renders the fallback UI instead of crashing.
 *  2. A sibling good chart still renders when a neighbour throws.
 *  3. The visual id is surfaced in the fallback.
 */

import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ChartErrorBoundary } from '../components/ChartErrorBoundary';

// A component that unconditionally throws on render.
function AlwaysThrows(): React.ReactNode {
  throw new Error('Deliberate render failure');
}

// A component that renders normally.
function GoodChart({ label }: { label: string }): React.ReactNode {
  return <div data-testid="good-chart">{label}</div>;
}

describe('ChartErrorBoundary', () => {
  // Suppress React's console.error noise from expected throw during tests.
  beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders children when no error is thrown', () => {
    render(
      <ChartErrorBoundary visualId="good-visual">
        <GoodChart label="visible" />
      </ChartErrorBoundary>,
    );
    expect(screen.getByTestId('good-chart')).toBeInTheDocument();
    expect(screen.getByText('visible')).toBeInTheDocument();
  });

  it('renders fallback when a child throws — not a blank page', () => {
    render(
      <ChartErrorBoundary visualId="broken-visual">
        <AlwaysThrows />
      </ChartErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByText("This chart couldn't be rendered.")).toBeInTheDocument();
  });

  it('shows the visual id in the fallback', () => {
    render(
      <ChartErrorBoundary visualId="my-visual-123">
        <AlwaysThrows />
      </ChartErrorBoundary>,
    );
    expect(screen.getByText('Visual ID: my-visual-123')).toBeInTheDocument();
  });

  it('sibling good chart still renders when a neighbour throws', () => {
    render(
      <div>
        <ChartErrorBoundary visualId="broken-1">
          <AlwaysThrows />
        </ChartErrorBoundary>
        <ChartErrorBoundary visualId="good-2">
          <GoodChart label="sibling-ok" />
        </ChartErrorBoundary>
      </div>,
    );

    // Fallback for the broken chart.
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByText("This chart couldn't be rendered.")).toBeInTheDocument();

    // Sibling good chart still present.
    expect(screen.getByTestId('good-chart')).toBeInTheDocument();
    expect(screen.getByText('sibling-ok')).toBeInTheDocument();
  });

  it('logs the visual id when a chart fails', () => {
    render(
      <ChartErrorBoundary visualId="failing-id">
        <AlwaysThrows />
      </ChartErrorBoundary>,
    );
    // console.error is called by React and by our componentDidCatch; at least
    // one call should contain our visual id.
    const calls = (console.error as ReturnType<typeof vi.spyOn>).mock.calls as unknown[][];
    const hasId = calls.some((args: unknown[]) =>
      args.some((a: unknown) => typeof a === 'string' && a.includes('failing-id')),
    );
    expect(hasId).toBe(true);
  });
});
