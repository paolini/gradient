import { useEffect, useState } from 'react';
import { graphql, operations } from './api';
import type { Course, PublicCourse, PublicCourseSummary } from './api';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import { LoadError, courseHref, formatDate, message } from './common';

/*
 * Portale pubblico, visibile anche senza accesso: /corsi e /corsi/{id}. Usa soltanto il campo GraphQL public.
 * Sono indirizzi veri e non dopo il #, perché si danno agli studenti e non si confondano con le pagine dei docenti.
 */

const TITLE = 'Informazioni pubbliche sui corsi';
export const portalHref = (courseId: string) => `/corsi/${encodeURIComponent(courseId)}`;

/** Pagina del portale a un indirizzo: null se non è del portale, courseId null per l'elenco. */
export function portalRoute(pathname: string): { courseId: string | null } | null {
  const parts = pathname.split('/').filter(Boolean);
  if (parts[0] !== 'corsi' || parts.length > 2) return null;
  try { return { courseId: parts[1] ? decodeURIComponent(parts[1]) : null }; }
  catch { return { courseId: parts[1] }; }
}

function usePublic<T>(query: string, courseId: string | null) {
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setError('');
    graphql<{ public: T }>(query, courseId === null ? {} : { id: courseId }).then(
      result => { if (active) setData(result.public); },
      failure => { if (active) setError(message(failure, 'Caricamento non riuscito.')); });
    return () => { active = false; };
  }, [query, courseId, revision]);
  return { data, error, retry: () => setRevision(value => value + 1) };
}

/** Identificativi dei corsi di cui l'utente è docente; vuoto senza accesso o se non si caricano. */
function useOwnCourses(signedIn: boolean) {
  const [own, setOwn] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    let active = true;
    setOwn(new Set());
    if (signedIn) graphql<{ courses: Course[] }>(operations.courses).then(
      data => { if (active) setOwn(new Set(data.courses.map(course => course.id))); }, () => {});
    return () => { active = false; };
  }, [signedIn]);
  return own;
}

/** Icona che porta dalla pagina pubblica a quella riservata ai docenti del corso. */
function ManageLink({ course }: { course: PublicCourseSummary }) {
  const label = `Gestisci ${course.name}`;
  return <a className="manage-link" href={`/${courseHref(course.id)}`} title={label} aria-label={label}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20l1-4.5L16.5 4a1.8 1.8 0 0 1 2.5 0l1 1a1.8 1.8 0 0 1 0 2.5L8.5 19 4 20zM14.5 6l3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" /></svg></a>;
}

function CourseLinks({ courses, own }: { courses: PublicCourseSummary[]; own?: ReadonlySet<string> }) {
  return <ul className="link-list">{courses.map(course => <li key={course.id} className={own?.has(course.id) ? 'managed' : undefined}><a href={portalHref(course.id)}>
    <strong>{course.name}</strong><span>{course.academicYear}</span><span aria-hidden="true">›</span></a>
    {own?.has(course.id) && <ManageLink course={course} />}</li>)}</ul>;
}

/** Riquadro della pagina iniziale, con o senza accesso; se l'elenco non si carica resta il link alla pagina. */
export function PublishedCourses() {
  const { data, error } = usePublic<{ courses: PublicCourseSummary[] }>(operations.publicCourses, null);
  if (error) return <p><a href="/corsi">{TITLE} ›</a></p>;
  if (!data?.courses.length) return null;
  return <section className="course-section"><h2>{TITLE}</h2><CourseLinks courses={data.courses} /></section>;
}

function CourseList({ signedIn }: { signedIn: boolean | null }) {
  const own = useOwnCourses(signedIn === true);
  const { data, error, retry } = usePublic<{ courses: PublicCourseSummary[] }>(operations.publicCourses, null);
  useBreadcrumbs([{ label: TITLE }]);
  if (error) return <LoadError text={error} onRetry={retry} />;
  if (!data) return <p role="status">Caricamento…</p>;
  return <>
    <section>{data.courses.length ? <CourseLinks courses={data.courses} own={own} /> : <p>Nessun corso pubblicato.</p>}</section>
    {signedIn === false && <p className="course-section"><a href="/">Accesso per i docenti</a></p>}
  </>;
}

function CoursePage({ courseId, signedIn }: { courseId: string; signedIn: boolean | null }) {
  const own = useOwnCourses(signedIn === true);
  const { data, error, retry } = usePublic<{ course: PublicCourse | null }>(operations.publicCourse, courseId);
  const course = data?.course;
  useBreadcrumbs([{ label: 'Corsi', href: '/corsi' },
    course ? { label: course.name, detail: course.academicYear } : { label: data ? 'Pagina non trovata' : LOADING }]);
  if (error) return <LoadError text={error} onRetry={retry} />;
  if (!data) return <p role="status">Caricamento…</p>;
  if (!course) return <div className="empty-state"><p>Il corso non esiste oppure i docenti non l'hanno pubblicato.</p><a href="/corsi">{TITLE}</a></div>;
  return <>
    {(course.teachers.length > 0 || own.has(course.id)) && <div className="portal-heading">
      <p>{course.teachers.length > 0 && `Docenti: ${course.teachers.join(', ')}`}</p>{own.has(course.id) && <ManageLink course={course} />}</div>}
    {!course.tables.length && <p>Nessuna prova pubblicata.</p>}
    {course.tables.map((table, index) => {
      const details = [table.date && formatDate(table.date), table.location].filter(Boolean).join(' · ');
      return <section key={index} className="course-section">
        <h2>{table.name}</h2>
        {details && <p className="hint">{details}</p>}
        {table.exams.map(exam => <div key={exam.id} className="public-exam"><strong>{exam.title}</strong>
          {exam.textUrl && <a href={exam.textUrl}>Testo (PDF)</a>}
          {exam.solutionsUrl && <a href={exam.solutionsUrl}>Soluzioni (PDF)</a>}
          {exam.answersUrl && <a href={exam.answersUrl}>Risposte giuste per codice</a>}</div>)}
      </section>;
    })}
  </>;
}

/** signedIn: null finché la sessione non è nota. */
export default function Portal({ courseId, signedIn }: { courseId: string | null; signedIn: boolean | null }) {
  return <main className="app">{courseId === null ? <CourseList signedIn={signedIn} /> : <CoursePage courseId={courseId} signedIn={signedIn} />}</main>;
}
