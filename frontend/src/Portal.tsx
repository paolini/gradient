import { useEffect, useRef, useState } from 'react';
import type { SyntheticEvent } from 'react';
import { graphql, operations } from './api';
import type { Course, PublicCourse, PublicCourseSummary, PublicExamPage } from './api';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import { LoadError, courseHref, examHref, formatDate, message } from './common';

/*
 * Portale pubblico, visibile anche senza accesso: /corsi, /corsi/{id}, /compiti/{id}/testo e /compiti/{id}/soluzioni. Usa soltanto il campo GraphQL public.
 * Sono indirizzi veri e non dopo il #, perché si danno agli studenti e non si confondano con le pagine dei docenti.
 */

const TITLE = 'Informazioni pubbliche sui corsi';
export const portalHref = (courseId: string) => `/corsi/${encodeURIComponent(courseId)}`;

type ExamDocument = 'testo' | 'soluzioni';
type PortalRoute = { page: 'courses' } | { page: 'course'; id: string } | { page: 'exam'; id: string; document: ExamDocument };
const documentHref = (examId: string, document: ExamDocument) => `/compiti/${encodeURIComponent(examId)}/${document}`;

/** Pagina del portale a un indirizzo; null se non è del portale. */
export function portalRoute(pathname: string): PortalRoute | null {
  const [section, id, document, ...rest] = pathname.split('/').filter(Boolean).map(part => {
    try { return decodeURIComponent(part); } catch { return part; }
  });
  if (rest.length) return null;
  if (section === 'corsi' && !document) return id ? { page: 'course', id } : { page: 'courses' };
  if (section === 'compiti' && id && (document === 'testo' || document === 'soluzioni')) return { page: 'exam', id, document };
  return null;
}

function usePublic<T>(query: string, id: string | null) {
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setError('');
    graphql<{ public: T }>(query, id === null ? {} : { id }).then(
      result => { if (active) setData(result.public); },
      failure => { if (active) setError(message(failure, 'Caricamento non riuscito.')); });
    return () => { active = false; };
  }, [query, id, revision]);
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
function ManageLink({ name, hash }: { name: string; hash: string }) {
  const label = `Gestisci ${name}`;
  return <a className="manage-link" href={`/${hash}`} title={label} aria-label={label}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20l1-4.5L16.5 4a1.8 1.8 0 0 1 2.5 0l1 1a1.8 1.8 0 0 1 0 2.5L8.5 19 4 20zM14.5 6l3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" /></svg></a>;
}

function CourseLinks({ courses, own }: { courses: PublicCourseSummary[]; own?: ReadonlySet<string> }) {
  return <ul className="link-list">{courses.map(course => <li key={course.id} className={own?.has(course.id) ? 'managed' : undefined}><a href={portalHref(course.id)}>
    <strong>{course.name}</strong><span>{course.academicYear}</span><span aria-hidden="true">›</span></a>
    {own?.has(course.id) && <ManageLink name={course.name} hash={courseHref(course.id)} />}</li>)}</ul>;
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
      <p>{course.teachers.length > 0 && `Docenti: ${course.teachers.join(', ')}`}</p>{own.has(course.id) && <ManageLink name={course.name} hash={courseHref(course.id)} />}</div>}
    {!course.tables.length && <p>Nessuna prova pubblicata.</p>}
    {course.tables.map((table, index) => {
      const details = [table.date && formatDate(table.date), table.location].filter(Boolean).join(' · ');
      return <section key={index} className="course-section">
        <h2>{table.name}</h2>
        {details && <p className="hint">{details}</p>}
        {table.exams.map(exam => <div key={exam.id} className="public-exam"><strong>{exam.title}</strong>
          {exam.textUrl && <a href={documentHref(exam.id, 'testo')}>Testo</a>}
          {exam.solutionsUrl && <a href={documentHref(exam.id, 'soluzioni')}>Soluzioni</a>}
          {exam.answersUrl && <a href={exam.answersUrl}>Risposte giuste per codice</a>}</div>)}
      </section>;
    })}
  </>;
}

/**
 * Documento HTML del server in un riquadro isolato: i testi li scrivono i docenti e potrebbero contenere
 * qualunque HTML, quindi sandbox non ammette script. allow-same-origin serve soltanto a misurarne l'altezza.
 */
function DocumentFrame({ html, title }: { html: string; title: string }) {
  const [height, setHeight] = useState(300);
  const observer = useRef<ResizeObserver | null>(null);
  useEffect(() => () => observer.current?.disconnect(), []);
  function loaded(event: SyntheticEvent<HTMLIFrameElement>) {
    const content = event.currentTarget.contentDocument;
    if (!content?.body) return;
    // I collegamenti esterni non si aprono dentro il riquadro.
    content.querySelectorAll('a[href]:not([href^="#"])').forEach(link => { link.setAttribute('target', '_blank'); link.setAttribute('rel', 'noopener noreferrer'); });
    const measure = () => setHeight(Math.ceil(content.body.getBoundingClientRect().height) + 2);
    measure();
    observer.current?.disconnect();
    observer.current = new ResizeObserver(measure);
    observer.current.observe(content.body);
  }
  return <iframe className="exam-document" title={title} srcDoc={html} sandbox="allow-same-origin allow-popups" referrerPolicy="no-referrer" style={{ height }} onLoad={loaded} />;
}

function ExamPage({ examId, document, signedIn }: { examId: string; document: ExamDocument; signedIn: boolean | null }) {
  const own = useOwnCourses(signedIn === true);
  const { data, error, retry } = usePublic<{ exam: PublicExamPage | null }>(operations.publicExam, examId);
  const [html, setHtml] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const found = data?.exam;
  const solutions = document === 'soluzioni';
  const pdf = found && (solutions ? found.exam.solutionsUrl : found.exam.textUrl);
  const label = solutions ? 'Soluzioni' : 'Testo';
  // Percorso breve, leggibile anche sul cellulare: il titolo del compito è nella pagina.
  useBreadcrumbs([found ? { label: found.course.name, href: portalHref(found.course.id) } : { label: 'Corsi', href: '/corsi' },
    { label: pdf ? label : data ? 'Pagina non trovata' : LOADING }]);
  useEffect(() => {
    if (!pdf) return;
    let active = true;
    fetch(`${documentHref(examId, document)}.html`).then(async response => {
      if (!response.ok) throw new Error();
      const text = await response.text();
      if (active) setHtml(text);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [examId, document, pdf]);
  if (error) return <LoadError text={error} onRetry={retry} />;
  if (!data) return <p role="status">Caricamento…</p>;
  if (!found || !pdf) return <div className="empty-state"><p>La pagina non esiste oppure i docenti non l'hanno pubblicata.</p><a href="/corsi">{TITLE}</a></div>;
  const other: ExamDocument = solutions ? 'testo' : 'soluzioni';
  const details = [found.tableName, found.date && formatDate(found.date)].filter(Boolean).join(' · ');
  return <>
    <div className="portal-heading"><p><strong>{found.exam.title}</strong> · {details}</p>
      <div className="portal-actions">
        {(solutions ? found.exam.textUrl : found.exam.solutionsUrl) && <a href={documentHref(examId, other)}>{solutions ? 'Testo' : 'Soluzioni'}</a>}
        <a className="button" href={pdf} download>Scarica PDF</a>
        {own.has(found.course.id) && <ManageLink name={found.exam.title} hash={examHref(found.course.id, examId)} />}
      </div></div>
    {failed ? <p role="alert">Non è possibile mostrare qui il documento: scarica il PDF.</p>
      : html === null ? <p role="status">Preparazione del documento…</p>
      : <DocumentFrame html={html} title={`${label}: ${found.exam.title}`} />}
  </>;
}

/** signedIn: null finché la sessione non è nota. */
export default function Portal({ route, signedIn }: { route: PortalRoute; signedIn: boolean | null }) {
  return <main className="app">
    {route.page === 'courses' && <CourseList signedIn={signedIn} />}
    {route.page === 'course' && <CoursePage courseId={route.id} signedIn={signedIn} />}
    {route.page === 'exam' && <ExamPage examId={route.id} document={route.document} signedIn={signedIn} />}
  </main>;
}
