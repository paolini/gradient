import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';

/** Finestra modale. onClose riceve anche Esc, la X e, con closeOnBackdrop, il clic fuori dalla finestra. */
export default function Dialog({ title, wide, large, actions, closeOnBackdrop, onClose, children }: {
  title: string; wide?: boolean; large?: boolean; actions?: ReactNode; closeOnBackdrop?: boolean; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return <dialog ref={ref} className={large ? 'dialog large' : wide ? 'dialog wide' : 'dialog'} aria-label={title}
    onCancel={event => { event.preventDefault(); onClose(); }}
    // Il clic sullo sfondo arriva all'elemento dialog stesso, non al suo contenuto.
    onClick={closeOnBackdrop ? event => { if (event.target === event.currentTarget) onClose(); } : undefined}>
    <div className="dialog-heading"><h2>{title}</h2>
      <div className="dialog-heading-actions">{actions}<button type="button" className="icon-button" aria-label="Chiudi" onClick={onClose}>✕</button></div></div>
    {children}
  </dialog>;
}
