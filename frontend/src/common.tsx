import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { graphql } from './api';
import type { Course, CourseTable } from './api';
import { LOADING } from './breadcrumbs';
import type { Crumb } from './breadcrumbs';

export const courseHref = (courseId: string) => `#/corsi/${encodeURIComponent(courseId)}`;
export const examHref = (courseId: string, examId: string) => `${courseHref(courseId)}/compiti/${encodeURIComponent(examId)}`;
export const scanHref = (courseId: string, examId: string, scanId: string) => `${examHref(courseId, examId)}/scansioni/${encodeURIComponent(scanId)}`;
/** Vista con nome aperta, in fondo all'indirizzo della tabella. */
export const viewSegment = (viewId: string) => `/vista/${encodeURIComponent(viewId)}`;
export const tableHref = (courseId: string, tableId: string) => `${courseHref(courseId)}/tabelle/${encodeURIComponent(tableId)}`;
/** Tabella condivisa con l'utente, che non è docente del corso. */
export const sharedTableHref = (tableId: string) => `#/condivise/${encodeURIComponent(tableId)}`;

export function useList<T>(query: string, field: string, parent: string | null, revision: number) {
  const key = JSON.stringify([query, parent, revision]);
  const [state, setState] = useState<{ key: string; items: T[]; loading: boolean; error: string }>({ key, items: [], loading: true, error: '' });
  useEffect(() => {
    let active = true;
    setState({ key, items: [], loading: true, error: '' });
    const variables = field === 'courseTables' || field === 'exams' || field === 'exercises' ? { courseId: parent } : field === 'studentRows' ? { tableId: parent } : {};
    graphql<Record<string, T[]>>(query, variables).then(
      data => { if (active) setState({ key, items: data[field], loading: false, error: '' }); },
      error => { if (active) setState({ key, items: [], loading: false, error: String(error.message) }); },
    );
    return () => { active = false; };
  }, [query, field, parent, key]);
  return state.key === key ? state : { items: [], loading: true, error: '' };
}

/** Data nel formato g.m.aaaa, senza zeri iniziali (20.1.2027): dd/mm/yyyy è ambiguo. */
export function formatDate(value: string) {
  const [year, month, day] = value.split('-');
  return `${Number(day)}.${Number(month)}.${year}`;
}

/** Repository pubblico del codice sorgente (AGPL). */
export const SOURCE_URL = 'https://codeberg.org/paolini/gradient';

export function formatDateTime(value: string) {
  // Il server memorizza l'ora UTC senza fuso: data come formatDate, ora locale hh:mm.
  const moment = new Date(value.endsWith('Z') ? value : `${value}Z`);
  const time = moment.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  return `${moment.getDate()}.${moment.getMonth() + 1}.${moment.getFullYear()} ${time}`;
}

export const courseDetails = (course: Pick<Course, 'academicYear' | 'degreeProgram'>) => [course.degreeProgram, course.academicYear].filter(Boolean).join(' · ');
export const tableDetails = (table: CourseTable) => [table.date && formatDate(table.date), table.location].filter(Boolean).join(' · ');
export const message = (failure: unknown, fallback: string) => failure instanceof Error ? failure.message : fallback;

export function LoadError({ text, onRetry }: { text: string; onRetry: () => void }) {
  return <div role="alert" className="error">{text} <button type="button" onClick={onRetry}>Riprova</button></div>;
}

export function NotFound({ text }: { text: string }) {
  return <div className="empty-state"><p>{text}</p><a href="#/">Torna ai corsi</a></div>;
}


/** Asterisco dei campi obbligatori; l'obbligatorietà è già comunicata dall'attributo required. */
export const Required = () => <span className="required" aria-hidden="true"> *</span>;

/** Legenda dell'asterisco, da mostrare nei form che hanno campi obbligatori. */
export const RequiredLegend = () => <p className="required-legend"><span className="required" aria-hidden="true">*</span> campo obbligatorio</p>;

/**
 * Apre in una nuova scheda un PDF del backend, che con il cookie richiede l'intestazione dell'applicazione.
 * La scheda si apre subito, durante il clic, perché il browser non la blocchi; se la richiesta fallisce
 * si chiude e l'errore passa al chiamante.
 */
export async function openPdf(path: string) {
  const tab = window.open('', '_blank');
  try {
    let response: Response;
    try {
      response = await fetch(path, { headers: { 'X-Gradient-Request': '1' } });
    } catch {
      throw new Error('Backend non raggiungibile. Verifica che sia avviato.');
    }
    if (response.status === 401) {
      window.dispatchEvent(new Event('gradient-session-expired'));
      throw new Error('Sessione scaduta. Accedi nuovamente.');
    }
    if (!response.ok) {
      const body = await response.json().catch(() => null) as { detail?: string } | null;
      throw new Error(body?.detail ?? `Il backend ha risposto con errore HTTP ${response.status}.`);
    }
    const url = URL.createObjectURL(await response.blob());
    if (tab) tab.location.href = url; else window.location.href = url;
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (failure) {
    tab?.close();
    throw failure;
  }
}

/** Corso nelle breadcrumbs: con corso di laurea e anno accademico, perché lo stesso insegnamento ha più edizioni. */
export const courseCrumb = (course: Pick<Course, 'name' | 'academicYear' | 'degreeProgram'> | null | undefined): Crumb =>
  course ? { label: course.name, detail: courseDetails(course) } : { label: LOADING };

export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = name;
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** Scarica un file generato dal backend con il nome indicato nella risposta; con post, invia i dati in
 *  JSON e usa sempre il nome indicato qui. */
export async function downloadFile(path: string, name: string, post?: unknown) {
  let response: Response;
  try {
    response = await fetch(path, post === undefined ? { headers: { 'X-Gradient-Request': '1' } }
      : { method: 'POST', headers: { 'X-Gradient-Request': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(post) });
  } catch {
    throw new Error('Backend non raggiungibile. Verifica che sia avviato.');
  }
  if (response.status === 401) {
    window.dispatchEvent(new Event('gradient-session-expired'));
    throw new Error('Sessione scaduta. Accedi nuovamente.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === 'string' ? body.detail : `Il backend ha risposto con errore HTTP ${response.status}.`);
  }
  const disposition = response.headers.get('Content-Disposition') ?? '';
  saveBlob(await response.blob(), post === undefined ? /filename="([^"]+)"/.exec(disposition)?.[1] ?? name : name);
}
