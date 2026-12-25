import { useState } from 'react';
import type { ReactNode } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseTable, Exam, MutationResult } from './api';
import { courseHref, message, tableHref } from './common';

export const portalHref = (courseId: string) => `/portale/corsi/${encodeURIComponent(courseId)}`;

/**
 * Esegue una mutation che pubblica qualcosa di un compito: se la prova non è certamente passata il
 * server chiede conferma, e la richiesta si ripete soltanto se il docente la dà. Null se rinuncia.
 */
export async function publishExam(operation: string, field: string, variables: Record<string, unknown>): Promise<Exam | null> {
  const send = async (confirm: boolean) =>
    (await graphql<Record<string, MutationResult<{ exam: Exam | null }>>>(operation, { ...variables, confirm }))[field];
  let result = await send(false);
  const question = result.errors.find(item => item.code === 'CONFIRMATION_REQUIRED');
  if (question) {
    if (!window.confirm(question.message)) return null;
    result = await send(true);
  }
  return requireSuccess(result).exam;
}

/** Una voce da pubblicare: si salva subito, a ogni clic. */
function Choice({ checked, disabled = false, onChange, children }: { checked: boolean; disabled?: boolean; onChange: (value: boolean) => Promise<unknown>; children: ReactNode }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function change(value: boolean) {
    setPending(true); setError('');
    try { await onChange(value); }
    catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <>
    <label className="check"><input type="checkbox" checked={checked} disabled={disabled || pending} onChange={event => void change(event.target.checked)} />{children}</label>
    {error && <p role="alert" className="error">{error}</p>}
  </>;
}

/** Che cosa del corso compare nel portale pubblico. */
export function CoursePublication({ course: initial }: { course: Course }) {
  const [course, setCourse] = useState(initial);
  const save = async (values: { published?: boolean; teachers?: boolean }) => {
    const data = await graphql<{ setCoursePublication: MutationResult<{ course: Course | null }> }>(operations.setCoursePublication, { courseId: course.id, ...values });
    const saved = requireSuccess(data.setCoursePublication).course;
    if (saved) setCourse(saved);
  };
  return <section className="course-section">
    <h2>Portale pubblico</h2>
    <p className="hint">Il portale si vede senza login. Prove e compiti si pubblicano dalle loro pagine e compaiono soltanto se il corso è pubblicato.</p>
    <Choice checked={course.published} onChange={published => save({ published })}>Pubblica nome e anno del corso</Choice>
    <Choice checked={course.teachersPublished} onChange={teachers => save({ teachers })}>Pubblica i nomi dei docenti</Choice>
    {course.published && <p><a href={portalHref(course.id)} target="_blank" rel="noreferrer">Vedi la pagina pubblica ›</a></p>}
  </section>;
}

/** Che cosa della prova compare nel portale pubblico. */
export function TablePublication({ course, table: initial, onSaved }: { course: Course; table: CourseTable; onSaved: () => void }) {
  const [table, setTable] = useState(initial);
  const save = async (values: { published?: boolean; location?: boolean }) => {
    const data = await graphql<{ setTablePublication: MutationResult<{ table: CourseTable | null }> }>(operations.setTablePublication, { tableId: table.id, ...values });
    const saved = requireSuccess(data.setTablePublication).table;
    if (saved) { setTable(saved); onSaved(); }
  };
  return <>
    {!course.published && <p className="hint warning">Il corso non è pubblicato: nel portale non si vede nulla finché non lo pubblichi dalla <a href={courseHref(course.id)}>pagina del corso</a>.</p>}
    <Choice checked={table.published} onChange={published => save({ published })}>Pubblica nome e data della prova</Choice>
    <Choice checked={table.locationPublished} onChange={location => save({ location })}>Pubblica il luogo</Choice>
    <p className="hint">Voti e studenti non si pubblicano. Testo, soluzioni e risposte si pubblicano dalla pagina di ogni compito.</p>
    {course.published && table.published && <p><a href={portalHref(course.id)} target="_blank" rel="noreferrer">Vedi la pagina pubblica ›</a></p>}
  </>;
}

/** Testo e soluzioni del compito nel portale pubblico. */
export function ExamPublication({ exam, course, table, onChange }: { exam: Exam; course: Course | undefined; table: CourseTable | undefined; onChange: (exam: Exam) => void }) {
  const save = async (values: { text?: boolean; solutions?: boolean }) => {
    const saved = await publishExam(operations.setExamPublication, 'setExamPublication', { examId: exam.id, ...values });
    if (saved) onChange(saved);
  };
  const visible = course?.published && table?.published;
  return <>
    <div className="section-heading subsection"><h3>Portale pubblico</h3></div>
    <Choice checked={exam.textPublished} onChange={text => save({ text })}>Pubblica il testo degli esercizi</Choice>
    <Choice checked={exam.solutionsPublished} onChange={solutions => save({ solutions })}>Pubblica le soluzioni</Choice>
    <p className="hint">Sono gli stessi PDF qui sopra, con tutte le varianti e sempre aggiornati. Anche le risposte giuste per codice compaiono nel portale, quando il loro link è attivo.</p>
    {course && table && (visible
      ? <p><a href={portalHref(course.id)} target="_blank" rel="noreferrer">Vedi la pagina pubblica ›</a></p>
      : <p className="hint warning">Per ora nel portale non si vede nulla di questo compito: {!course.published
          ? <>va pubblicato il corso, dalla <a href={courseHref(course.id)}>sua pagina</a>{!table.published && ', e poi la prova'}</>
          : <>va pubblicata la prova, da «Prova ▾» nella <a href={tableHref(course.id, table.id)}>sua pagina</a></>}.</p>)}
  </>;
}
