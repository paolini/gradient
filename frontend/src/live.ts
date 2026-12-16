import { useEffect, useRef, useState } from 'react';
import { CLIENT_ID, mutationStamp } from './api';

/* Aggiornamenti in tempo reale con Server-Sent Events (gradient/events.py). Il server avvisa soltanto
 * che qualcosa è cambiato; la pagina rilegge con le query GraphQL. La scheda non riceve gli avvisi
 * delle proprie modifiche. Con la scheda nascosta la connessione si chiude, per non occupare le poche
 * connessioni che il browser apre verso lo stesso server; quando torna visibile si riapre e la pagina
 * rilegge, perché nel frattempo può aver perso avvisi. */

const DELAY_MS = 400;
const RETRY_MS = 30000;

/** Chiama onChange (al massimo una volta ogni DELAY_MS) quando cambia ciò che path osserva;
 *  path null non apre la connessione. Restituisce se la connessione è aperta. */
export function useLiveUpdates(path: string | null, onChange: () => void): boolean {
  const callback = useRef(onChange);
  useEffect(() => { callback.current = onChange; }, [onChange]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!path) return;
    let source: EventSource | null = null;
    let timer: number | undefined;
    let retry: number | undefined;
    let opened = false;
    const fire = () => {
      if (timer === undefined) timer = window.setTimeout(() => { timer = undefined; callback.current(); }, DELAY_MS);
    };
    const connect = () => {
      if (source || document.hidden) return;
      window.clearTimeout(retry);
      const current = new EventSource(`${path}?client=${encodeURIComponent(CLIENT_ID)}`);
      source = current;
      current.addEventListener('change', fire);
      // Ogni apertura dopo la prima segue un'interruzione: si rilegge.
      current.onopen = () => { setConnected(true); if (opened) fire(); opened = true; };
      current.onerror = () => {
        setConnected(false);
        // Il browser riprova da solo, salvo dopo una risposta di errore: allora si riprova più tardi.
        if (current.readyState === EventSource.CLOSED && source === current) { source = null; retry = window.setTimeout(connect, RETRY_MS); }
      };
    };
    const disconnect = () => { source?.close(); source = null; window.clearTimeout(retry); setConnected(false); };
    const visibility = () => { if (document.hidden) disconnect(); else connect(); };
    connect();
    document.addEventListener('visibilitychange', visibility);
    return () => { document.removeEventListener('visibilitychange', visibility); disconnect(); window.clearTimeout(timer); };
  }, [path]);
  return connected;
}

/** Rilettura per un aggiornamento in tempo reale, rimandata finché le mutation di questa scheda non sono
 *  concluse e ripetuta se ne è terminata una nel frattempo; null se non si è stabilizzata. */
export async function stableRead<T>(read: () => Promise<T>): Promise<T | null> {
  for (let attempt = 0; attempt < 20; attempt++) {
    const before = mutationStamp();
    if (before >= 0) {
      const result = await read();
      if (mutationStamp() === before) return result;
    }
    await new Promise(resolve => window.setTimeout(resolve, 500));
  }
  return null;
}
