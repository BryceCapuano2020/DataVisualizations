import React, { useEffect, useRef } from 'react';

/**
 * Modal — a reusable presentational shell built on the native HTML <dialog>.
 *
 * Leaning on the platform buys top-layer stacking, a dimmable ::backdrop, ESC-to-close,
 * focus trapping, and background inert-ing for free — no portal/focus-trap library. The
 * <dialog> stays mounted; `showModal()`/`close()` drive visibility so entrance motion plays.
 * The <dialog> element IS the backdrop layer; all content lives in an inner panel <div>,
 * which lets us distinguish a backdrop click (target === dialog) from a content click.
 */
export interface ModalProps {
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
  /** id of the heading labelling the dialog (preferred) … */
  labelledBy?: string;
  /** … or a literal label when there's no visible heading. */
  ariaLabel?: string;
  /** Extra classes for the inner panel. */
  className?: string;
}

export const Modal: React.FC<ModalProps> = ({
  open,
  onClose,
  children,
  labelledBy,
  ariaLabel,
  className = '',
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null);

  // Drive the native dialog from `open`. Feature-detect showModal/close so jsdom/SSR no-op.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open && typeof dialog.showModal === 'function') {
      dialog.showModal();
    } else if (!open && dialog.open && typeof dialog.close === 'function') {
      dialog.close();
    }
  }, [open]);

  // Body scroll-lock while open; reversible on close/unmount.
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  // ESC fires `cancel`; route it through onClose so React state stays in sync.
  const handleCancel = (e: React.SyntheticEvent<HTMLDialogElement>) => {
    e.preventDefault();
    onClose();
  };

  // Native `close` reconciles both external and internal closes — only fire onClose if
  // we still think we're open, so external close + internal close don't loop.
  const handleClose = () => {
    if (open) onClose();
  };

  // Backdrop click: the dialog element itself is the dim layer; a hit on it (not the
  // inner panel) closes.
  const handleClick = (e: React.MouseEvent<HTMLDialogElement>) => {
    if (e.target === dialogRef.current) onClose();
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={labelledBy}
      aria-label={ariaLabel}
      onCancel={handleCancel}
      onClose={handleClose}
      onClick={handleClick}
      className="m-auto bg-transparent p-0"
    >
      <div
        className={`modal-panel relative flex w-[min(92vw,1100px)] max-h-[88vh] flex-col overflow-y-auto rounded-xl border border-surface-border bg-surface-card text-ink shadow-2xl max-sm:w-screen max-sm:max-h-[100dvh] max-sm:rounded-none ${className}`}
      >
        {/* Sticky close — ≥44px touch target, codebase focus-ring pattern. */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          data-testid="modal-close"
          className="sticky top-0 z-10 ml-auto -mb-11 flex h-11 w-11 items-center justify-center self-end rounded-full text-ink-muted transition-colors hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span aria-hidden className="text-xl leading-none">✕</span>
        </button>
        {children}
      </div>
    </dialog>
  );
};
