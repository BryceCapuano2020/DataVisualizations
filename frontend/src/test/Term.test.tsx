/**
 * Tests for the inline <Term> gloss component. The contract: it renders a
 * focusable token (children or the glossary's canonical `term`), exposes the
 * plain-language gloss via `aria-describedby`, and toggles the popover open on
 * click (reflected by `aria-expanded`). The gloss text is always in the DOM so
 * the description resolves whether or not the popover is visually shown.
 */

import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { Term } from '../components/Term';
import { site } from '../content/site';

describe('Term', () => {
  it('renders its children as the visible token', () => {
    render(<Term name="eta2">η-squared</Term>);
    expect(screen.getByRole('button', { name: /η-squared/ })).toBeInTheDocument();
  });

  it('falls back to the glossary entry’s term when children are omitted', () => {
    render(<Term name="gini" />);
    expect(screen.getByRole('button')).toHaveTextContent(site.glossary.gini.term);
  });

  it('ties the trigger to an element carrying the gloss via aria-describedby', () => {
    render(<Term name="pearson_r" />);
    const trigger = screen.getByRole('button');
    const describedById = trigger.getAttribute('aria-describedby');
    expect(describedById).toBeTruthy();
    const gloss = document.getElementById(describedById as string);
    expect(gloss).not.toBeNull();
    expect(gloss).toHaveTextContent(site.glossary.pearson_r.gloss);
  });

  it('toggles the popover open and closed on click (aria-expanded tracks state)', () => {
    render(<Term name="tolerance" />);
    const trigger = screen.getByRole('button');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('tooltip')).toHaveTextContent(site.glossary.tolerance.gloss);
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
  });
});
