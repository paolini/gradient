import { useEffect, useState } from 'react';
import { graphql } from './api';
import type { Course, CourseTable } from './api';

export const courseHref = (courseId: string) => `#/corsi/${encodeURIComponent(courseId)}`;
export const examHref = (courseId: string, examId: string) => `${courseHref(courseId)}/compiti/${encodeURIComponent(examId)}`;
export const scanHref = (courseId: string, examId: string, scanId: string) => `${examHref(courseId, examId)}/scansioni/${encodeURIComponent(scanId)}`;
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

export function formatDateTime(value: string) {
  // Il server memorizza l'ora UTC senza fuso: data come formatDate, ora locale hh:mm.
  const moment = new Date(value.endsWith('Z') ? value : `${value}Z`);
  const time = moment.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  return `${moment.getDate()}.${moment.getMonth() + 1}.${moment.getFullYear()} ${time}`;
}

export const courseDetails = (course: Course) => [course.degreeProgram, course.academicYear].filter(Boolean).join(' · ');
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
