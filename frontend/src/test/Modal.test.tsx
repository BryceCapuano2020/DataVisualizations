/**
 * Modal tests — the reusable native-<dialog> shell.
 *
 * jsdom implements <dialog> but its showModal support varies; the component feature-detects
 * and no-ops, so children still render and we assert behavior that holds without top-layer:
 * the label, the close button, backdrop-vs-content click discrimination, and the ESC (`cancel`)
 * route. The <dialog> stays in the tree open or not, so we query it directly for click/event tests.
 */

import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { Modal } from '../components/Modal';

describe('Modal', () => {
  it('renders children and exposes a labelled dialog', () => {
    render(
      <Modal open onClose={() => {}} ariaLabel="Demo">
        <p>Body content</p>
      </Modal>,
    );
    expect(screen.getByText('Body content')).toBeInTheDocument();
    const dialog = screen.getByRole('dialog', { hidden: true });
    expect(dialog.tagName).toBe('DIALOG');
    expect(dialog).toHaveAttribute('aria-label', 'Demo');
  });

  it('supports aria-labelledby for a visible heading', () => {
    render(
      <Modal open onClose={() => {}} labelledBy="modal-title">
        <h2 id="modal-title">Heading</h2>
      </Modal>,
    );
    expect(screen.getByRole('dialog', { hidden: true })).toHaveAttribute(
      'aria-labelledby',
      'modal-title',
    );
  });

  it('calls onClose when the close button is pressed', () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} ariaLabel="Demo">
        <p>Body</p>
      </Modal>,
    );
    fireEvent.click(screen.getByTestId('modal-close'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on a backdrop click but NOT on a content click', () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} ariaLabel="Demo">
        <p>Inner content</p>
      </Modal>,
    );

    // Clicking the panel content must not close.
    fireEvent.click(screen.getByText('Inner content'));
    expect(onClose).not.toHaveBeenCalled();

    // Clicking the dialog element itself (the backdrop layer) closes.
    fireEvent.click(screen.getByRole('dialog', { hidden: true }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('routes ESC (the native cancel event) through onClose', () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} ariaLabel="Demo">
        <p>Body</p>
      </Modal>,
    );
    fireEvent(
      screen.getByRole('dialog', { hidden: true }),
      new Event('cancel', { bubbles: false, cancelable: true }),
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
