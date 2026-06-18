import React from 'react';
import { site } from '../content/site';

interface Props {
  visualId?: string;
  children: React.ReactNode;
}

interface State {
  hasError: boolean;
  errorMessage: string;
}

/**
 * Per-chart error boundary. Wraps a single chart so that ONE malformed Vega
 * spec renders a localized fallback instead of crashing the whole page. Logs
 * the failing visual id to the console so it can be tracked down.
 */
export class ChartErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, errorMessage: '' };
  }

  static getDerivedStateFromError(error: unknown): State {
    const message = error instanceof Error ? error.message : String(error);
    return { hasError: true, errorMessage: message };
  }

  override componentDidCatch(error: unknown, info: React.ErrorInfo): void {
    const { visualId } = this.props;
    const id = visualId ?? '(unknown)';
    console.error(`[ChartErrorBoundary] Visual "${id}" failed to render.`, error, info.componentStack);
  }

  override render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div
          className="flex min-h-[160px] items-center justify-center rounded-lg border border-surface-border bg-surface-card/50 px-6 py-8 text-center"
          role="alert"
          aria-label="Chart render error"
        >
          <div>
            <p className="text-sm font-medium text-ink-muted">{site.chartError.message}</p>
            {this.props.visualId && (
              <p className="mt-1 text-xs text-ink-muted/60">{site.chartError.visualIdLabel} {this.props.visualId}</p>
            )}
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
