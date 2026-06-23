/**
 * Tests for the DemoTour guided-tour controller — verifies:
 *  1. AUTO-ADVANCE (motion allowed): the caption advances to the next step on the timer.
 *  2. REDUCED MOTION: no autoplay — the caption holds until "Next" is pressed manually
 *     (and scrollIntoView being undefined in jsdom must not throw).
 *  3. EXIT: "Let me explore" ends the tour — the caption is gone and the launcher returns.
 */

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { DemoTour } from '../components/DemoTour';
import { site } from '../content/site';

/** Install a matchMedia stub controlling the reduced-motion query. */
function mockMatchMedia(reduced: boolean): void {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      matches: query.includes('prefers-reduced-motion') ? reduced : false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
}

const [step1, step2] = site.tour.steps;

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  // Drop the matchMedia stub so it doesn't bleed into other suites.
  // @ts-expect-error allow deletion of the optional global
  delete window.matchMedia;
});

describe('DemoTour', () => {
  it('auto-advances to the next step on the timer when motion is allowed', () => {
    vi.useFakeTimers();
    mockMatchMedia(false);
    render(<DemoTour />);

    act(() => {
      fireEvent.click(screen.getByTestId('tour-launch'));
    });
    expect(screen.getByTestId('tour-caption')).toHaveTextContent(step1.text);

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(screen.getByTestId('tour-caption')).toHaveTextContent(step2.text);
  });

  it('does NOT auto-advance under reduced motion; "Next" steps manually', () => {
    vi.useFakeTimers();
    mockMatchMedia(true);
    render(<DemoTour />);

    act(() => {
      fireEvent.click(screen.getByTestId('tour-launch'));
    });
    expect(screen.getByTestId('tour-caption')).toHaveTextContent(step1.text);

    // No autoplay: the timer passing must not move the caption (scrollIntoView is
    // undefined in jsdom — the ?. guard must keep this from throwing).
    act(() => {
      vi.advanceTimersByTime(30000);
    });
    expect(screen.getByTestId('tour-caption')).toHaveTextContent(step1.text);

    act(() => {
      fireEvent.click(screen.getByTestId('tour-next'));
    });
    expect(screen.getByTestId('tour-caption')).toHaveTextContent(step2.text);
  });

  it('exits back to the launcher when "Let me explore" is pressed', () => {
    mockMatchMedia(false);
    render(<DemoTour />);

    fireEvent.click(screen.getByTestId('tour-launch'));
    expect(screen.getByTestId('tour-caption')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('tour-exit'));
    expect(screen.queryByTestId('tour-caption')).not.toBeInTheDocument();
    expect(screen.getByTestId('tour-launch')).toBeInTheDocument();
  });
});
