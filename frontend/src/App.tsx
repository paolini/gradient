import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseTable, Exam, ExamSummary, ExerciseKind, ExerciseSummary, MutationResult, SharedTable } from './api';
import './style.css';
import CsvImport from './CsvImport';
import Dialog from './Dialog';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import { LoadError, NotFound, PageDetails, courseDetails, courseLabel, courseHref, examHref, formatDateTime, message, sharedTableHref, tableDetails, tableHref, useList, Required, RequiredLegend } from './common';
import ExamPage from './ExamPage';
import ScanPage from './ScanPage';
import TablePage from './TablePage';
import { ExerciseEditor, ExercisesPage, exercisesHref } from './Exercises';
import ApiTokensPage from './ApiTokens';
import { NotesSection } from './CourseNotes';
import { InvitationPage, TeachersSection } from './Teachers';
import { ShareInvitationPage } from './Shares';

type Route = { page: 'home' } | { page: 'course'; courseId: string } | { page: 'table'; courseId: string | null; tableId: string }
  | { page: 'exam'; courseId: string; examId: string } | { page: 'scan'; courseId: string; examId: string; scanId: string }
  | { page: 'exercises'; courseId: string | null } | { page: 'exercise'; courseId: string | null; exerciseId: string | null; kind: ExerciseKind } | { page: 'tokens' } | { page: 'invitation'; token: string } | { page: 'share-invitation'; token: string };

/** Pagina dell'esercizio dall'ultima parte dell'indirizzo: nuovo, nuovo-aperto o l'identificativo. */
const exerciseRoute = (courseId: string | null, part: string): Route =>
  ({ page: 'exercise', courseId, exerciseId: part.startsWith('nuovo') ? null : part, kind: part === 'nuovo-aperto' ? 'OPEN' : 'CHOICE' });

function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
  if (parts[0] === 'corsi' && parts[1] && parts[2] === 'tabelle' && parts[3]) return { page: 'table', courseId: parts[1], tableId: parts[3] };
  if (parts[0] === 'corsi' && parts[1] && parts[2] === 'compiti' && parts[3] && parts[4] === 'scansioni' && parts[5]) return { page: 'scan', courseId: parts[1], examId: parts[3], scanId: parts[5] };
  if (parts[0] === 'corsi' && parts[1] && parts[2] === 'compiti' && parts[3]) return { page: 'exam', courseId: parts[1], examId: parts[3] };
  if (parts[0] === 'corsi' && parts[1] && parts[2] === 'esercizi' && parts[3]) return exerciseRoute(parts[1], parts[3]);
  if (parts[0] === 'corsi' && parts[1] && parts[2] === 'esercizi') return { page: 'exercises', courseId: parts[1] };
  if (parts[0] === 'corsi' && parts[1]) return { page: 'course', courseId: parts[1] };
  if (parts[0] === 'esercizi' && parts[1]) return exerciseRoute(null, parts[1]);
  if (parts[0] === 'esercizi') return { page: 'exercises', courseId: null };
  if (parts[0] === 'token') return { page: 'tokens' };
  if (parts[0] === 'invito' && parts[1]) return { page: 'invitation', token: parts[1] };
  if (parts[0] === 'condivise' && parts[1]) return { page: 'table', courseId: null, tableId: parts[1] };
  if (parts[0] === 'condivisione' && parts[1]) return { page: 'share-invitation', token: parts[1] };
  return { page: 'home' };
}

function useRoute() {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const update = () => { setRoute(parseRoute(window.location.hash)); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);
  return route;
}

function defaultYear() {
  const now = new Date();
  const year = now.getFullYear() - (now.getMonth() < 8 ? 1 : 0);
  return `${year}/${year + 1}`;
}

function CourseForm({ onCreated }: { onCreated: (course: Course) => void }) {
  const [name, setName] = useState('');
  const [degreeProgram, setDegreeProgram] = useState('');
  const [year, setYear] = useState(defaultYear);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try {
      const data = await graphql<{ createCourse: MutationResult<{ course: Course | null }> }>(operations.createCourse, { input: { name, academicYear: year, degreeProgram: degreeProgram || null } });
      const result = requireSuccess(data.createCourse);
      if (!result.course) throw new Error('Corso non restituito dal server.');
      onCreated(result.course);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <RequiredLegend />
      <label><span>Nome del corso<Required /></span><input value={name} onChange={event => setName(event.target.value)} maxLength={200} required autoFocus /></label>
      <label>Corso di laurea<input value={degreeProgram} onChange={event => setDegreeProgram(event.target.value)} maxLength={200} /></label>
      <label><span>Anno accademico<Required /> <small>(nella forma 2026/2027)</small></span><input value={year} onChange={event => setYear(event.target.value)} required /></label>
      <div className="dialog-actions"><button>Crea corso</button></div>
    </fieldset>
  </form>;
}

function TableForm({ courseId, onCreated }: { courseId: string; onCreated: (table: CourseTable) => void }) {
  const [name, setName] = useState('');
  const [date, setDate] = useState('');
  const [location, setLocation] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try {
      const data = await graphql<{ createTable: MutationResult<{ table: CourseTable | null }> }>(operations.createTable, { input: { courseId, name, date: date || null, location: location || null } });
      const result = requireSuccess(data.createTable);
      if (!result.table) throw new Error('Tabella non restituita dal server.');
      onCreated(result.table);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <RequiredLegend />
      <label><span>Nome della tabella<Required /></span><input value={name} onChange={event => setName(event.target.value)} required maxLength={200} autoFocus /></label>
      <label>Data<input type="date" value={date} onChange={event => setDate(event.target.value)} min="1000-01-01" max="9999-12-31" /></label>
      <label>Luogo<input value={location} onChange={event => setLocation(event.target.value)} maxLength={200} /></label>
      <div className="dialog-actions"><button>Crea tabella</button></div>
    </fieldset>
  </form>;
}

function ExamForm({ courseId, onCreated }: { courseId: string; onCreated: (exam: Exam) => void }) {
  const [title, setTitle] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try {
      const data = await graphql<{ createExam: MutationResult<{ exam: Exam | null }> }>(operations.createExam, { input: { courseId, title } });
      const result = requireSuccess(data.createExam);
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onCreated(result.exam);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <RequiredLegend />
      <label><span>Titolo del compito<Required /></span><input value={title} onChange={event => setTitle(event.target.value)} required maxLength={200} autoFocus /></label>
      <p className="hint">Il compito è indipendente dalle tabelle: puoi prepararlo anche prima di importare gli iscritti.</p>
      <div className="dialog-actions"><button>Crea compito</button></div>
    </fieldset>
  </form>;
}

function HomePage() {
  const [revision, setRevision] = useState(0);
  const [creating, setCreating] = useState(false);
  const courses = useList<Course>(operations.courses, 'courses', null, revision);
  const shared = useList<SharedTable>(operations.sharedTables, 'sharedTables', null, revision);
  useBreadcrumbs([]);
  return <>
    <section>
    <div className="section-heading"><h2>I tuoi corsi</h2>
      <button type="button" onClick={() => setCreating(true)}>+ Nuovo corso</button></div>
    <p className="hint">Ogni corso è una specifica edizione dell'insegnamento.</p>
    {courses.error && <LoadError text={courses.error} onRetry={() => setRevision(value => value + 1)} />}
    {courses.loading ? <p role="status">Caricamento…</p> : !courses.error && !courses.items.length
      ? <div className="empty-state"><p>Non hai ancora creato corsi.</p><button type="button" onClick={() => setCreating(true)}>Crea il primo corso</button></div>
      : <ul className="card-grid">{courses.items.map(course => <li key={course.id}><a className="card" href={courseHref(course.id)}>
          <strong>{course.name}</strong><span>{courseDetails(course)}</span></a></li>)}</ul>}
    </section>
    {shared.items.length > 0 && <section className="course-section">
      <h2>Tabelle condivise con te</h2>
      <p className="hint">Tabelle di corsi di cui non sei docente, condivise da un docente del corso: vedi soltanto le colonne condivise con te.</p>
      <ul className="link-list">{shared.items.map(({ table, course }) => <li key={table.id}><a href={sharedTableHref(table.id)}>
        <strong>{table.name}</strong><span>{[course.name, courseDetails(course), tableDetails(table)].filter(Boolean).join(' · ')}</span><span aria-hidden="true">›</span></a></li>)}</ul>
    </section>}
    <section className="course-section">
      <h2>Esercizi</h2>
      <ul className="link-list"><li><a href={exercisesHref(null)}>
        <strong>Esercizi personali</strong>
        <span>Archivio personale degli esercizi a risposta multipla e aperta, utilizzabile in tutti i tuoi corsi</span>
        <span aria-hidden="true">›</span></a></li></ul>
      <p className="hint">Gli esercizi di un corso sono nella pagina del corso.</p>
    </section>
    {creating && <Dialog title="Nuovo corso" onClose={() => setCreating(false)}>
      <CourseForm onCreated={course => { window.location.hash = courseHref(course.id); }} />
    </Dialog>}
  </>;
}

function CoursePage({ courseId }: { courseId: string }) {
  const [revision, setRevision] = useState(0);
  const [dialog, setDialog] = useState<'' | 'table' | 'csv' | 'exam'>('');
  const [busy, setBusy] = useState(false);
  const courses = useList<Course>(operations.courses, 'courses', null, revision);
  const tables = useList<CourseTable>(operations.tables, 'courseTables', courseId, revision);
  const exams = useList<ExamSummary>(operations.exams, 'exams', courseId, revision);
  const exercises = useList<ExerciseSummary>(operations.exercises, 'exercises', courseId, revision);
  const course = courses.items.find(item => item.id === courseId);
  useBreadcrumbs([{ label: course ? courseLabel(course) : LOADING }]);
  const loadError = courses.error || tables.error || exams.error || exercises.error;
  if (loadError) return <LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} />;
  if (courses.loading) return <p role="status">Caricamento…</p>;
  if (!course) return <NotFound text="Corso non trovato." />;
  return <>
    <div className="page-heading"><div><PageDetails title={course.name}>{courseDetails(course)}</PageDetails></div>
      <div className="actions"><button type="button" className="secondary" onClick={() => setDialog('csv')}>Importa da CSV</button>
        <button type="button" onClick={() => setDialog('table')}>+ Nuova tabella</button></div></div>
    <section>
      <h2>Tabelle</h2>
      {tables.loading ? <p role="status">Caricamento…</p> : !tables.items.length
        ? <p className="muted-text">Nessuna tabella. Creane una vuota o importa gli iscritti da un CSV.</p>
        : <ul className="link-list">{tables.items.map(table => <li key={table.id}><a href={tableHref(courseId, table.id)}>
            <strong>{table.name}</strong><span>{tableDetails(table)}</span><span aria-hidden="true">›</span></a></li>)}</ul>}
    </section>
    <section className="course-section">
      <div className="section-heading"><h2>Compiti</h2>
        <button type="button" className="secondary" onClick={() => setDialog('exam')}>+ Nuovo compito</button></div>
      {exams.loading ? <p role="status">Caricamento…</p> : !exams.items.length
        ? <p className="muted-text">Nessun compito. Un compito raccoglie esercizi del corso o dell'archivio e genera i codici per i fogli.</p>
        : <ul className="link-list">{exams.items.map(exam => <li key={exam.id}><a href={examHref(courseId, exam.id)}>
            <strong>{exam.title}</strong>
            <span>{exam.exerciseCount} esercizi · {exam.variantCount} varianti · {exam.submissionCount} elaborati · {formatDateTime(exam.updatedAt)}</span><span aria-hidden="true">›</span></a></li>)}</ul>}
    </section>
    <section className="course-section">
      <h2>Esercizi del corso</h2>
      <ul className="link-list"><li><a href={exercisesHref(courseId)}>
        <strong>Proposte di esercizi</strong>
        <span>{exercises.loading ? 'Caricamento…' : exercises.items.length === 1 ? '1 esercizio' : `${exercises.items.length} esercizi`} · da cui scegliere per i compiti del corso</span>
        <span aria-hidden="true">›</span></a></li></ul>
    </section>
    <NotesSection courseId={courseId} />
    <TeachersSection course={course} />
    {dialog === 'table' && <Dialog title="Nuova tabella" onClose={() => setDialog('')}>
      <TableForm courseId={courseId} onCreated={table => { window.location.hash = tableHref(courseId, table.id); }} />
    </Dialog>}
    {dialog === 'exam' && <Dialog title="Nuovo compito" onClose={() => setDialog('')}>
      <ExamForm courseId={courseId} onCreated={exam => { window.location.hash = examHref(courseId, exam.id); }} />
    </Dialog>}
    {dialog === 'csv' && <Dialog title="Nuova tabella da CSV" wide onClose={() => { if (!busy) setDialog(''); }}>
      <CsvImport courseId={courseId} disabled={false} onBusy={setBusy} onCreated={table => { window.location.hash = tableHref(courseId, table.id); }} />
    </Dialog>}
  </>;
}

export default function App() {
  const route = useRoute();
  const wide = route.page === 'table';
  useEffect(() => {
    document.body.classList.toggle('wide', wide);
  }, [wide]);
  return <main className="app">
    {route.page === 'home' && <HomePage />}
    {route.page === 'course' && <CoursePage key={route.courseId} courseId={route.courseId} />}
    {route.page === 'table' && <TablePage key={`${route.courseId}-${route.tableId}`} courseId={route.courseId} tableId={route.tableId} />}
    {route.page === 'exam' && <ExamPage key={route.examId} courseId={route.courseId} examId={route.examId} />}
    {route.page === 'scan' && <ScanPage key={route.scanId} courseId={route.courseId} examId={route.examId} scanId={route.scanId} />}
    {route.page === 'exercises' && <ExercisesPage key={route.courseId ?? 'personal'} courseId={route.courseId} />}
    {route.page === 'tokens' && <ApiTokensPage />}
    {route.page === 'invitation' && <InvitationPage key={route.token} token={route.token} />}
    {route.page === 'share-invitation' && <ShareInvitationPage key={route.token} token={route.token} />}
    {route.page === 'exercise' && <ExerciseEditor key={`${route.courseId}-${route.exerciseId ?? `nuovo-${route.kind}`}`} exerciseId={route.exerciseId} newKind={route.kind} courseId={route.courseId} />}
  </main>;
}
