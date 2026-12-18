import { useEffect, useSyncExternalStore } from 'react';

/** Segmento delle breadcrumbs nella barra: senza href non è cliccabile (l'ultimo, o un corso condiviso). */
export type Crumb = { label: string; href?: string; detail?: string };
/* detail: dettagli dell'ultimo segmento, mostrati più piccoli dopo il titolo (per esempio data e luogo di una tabella). */

/** Etichetta di un segmento i cui dati sono ancora in caricamento. */
export const LOADING = '…';

let current: Crumb[] = [];
let guard: (() => boolean) | null = null;
const listeners = new Set<() => void>();

function publish(crumbs: Crumb[]) {
  current = crumbs;
  const last = crumbs[crumbs.length - 1];
  document.title = last && last.label !== LOADING ? `${last.label} · gradient` : 'gradient';
  listeners.forEach(listener => listener());
}

/**
 * Segmenti della pagina, dopo «Gradient» che porta alla dashboard; l'ultimo è il titolo della pagina,
 * che non ha un proprio <h1>. Le pagine li dichiarano anche durante il caricamento, con LOADING.
 */
export function useBreadcrumbs(crumbs: Crumb[]) {
  const key = JSON.stringify(crumbs);
  useEffect(() => {
    publish(JSON.parse(key) as Crumb[]);
    return () => publish([]);
  }, [key]);
}

export function useCurrentBreadcrumbs(): Crumb[] {
  return useSyncExternalStore(listener => { listeners.add(listener); return () => listeners.delete(listener); }, () => current);
}

/** Con active la pagina chiede conferma prima che un segmento della barra la lasci, per esempio con modifiche non salvate. */
export function useLeaveGuard(active: boolean, question: string) {
  useEffect(() => {
    if (!active) return;
    const check = () => window.confirm(question);
    guard = check;
    return () => { if (guard === check) guard = null; };
  }, [active, question]);
}

/** Da usare nei clic sui collegamenti della barra: false se la pagina chiede di restare. */
export function mayLeave(): boolean {
  return !guard || guard();
}
