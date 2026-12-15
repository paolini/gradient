import { useEffect, useState } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseInvitation, CourseTeacher, MutationResult } from './api';
import Dialog from './Dialog';
import { LoadError, courseDetails, courseHref, formatDateTime, message } from './common';

export const invitationHref = (token: string) => `#/invito/${encodeURIComponent(token)}`;
const PROVIDERS: Record<string, string> = { google: 'Google', unipi: 'UniPi' };

/** Docenti del corso, inviti in attesa, abbandono ed eliminazione del corso. */
export function TeachersSection({ course }: { course: Course }) {
  const [data, setData] = useState<{ teachers: CourseTeacher[]; invitations: CourseInvitation[] } | null>(null);
  const [loadError, setLoadError] = useState('');
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    graphql<{ courseTeachers: CourseTeacher[]; courseInvitations: CourseInvitation[] }>(operations.courseTeachers, { courseId: course.id }).then(
      result => { if (active) { setData({ teachers: result.courseTeachers, invitations: result.courseInvitations }); setLoadError(''); } },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [course.id, revision]);

  async function run(action: () => Promise<void>, fallback: string) {
    setPending(true); setError('');
    try { await action(); } catch (failure) { setError(message(failure, fallback)); } finally { setPending(false); }
  }

  const invite = () => run(async () => {
    const result = await graphql<{ createCourseInvitation: MutationResult<{ token: string | null }> }>(operations.createCourseInvitation, { courseId: course.id });
    const { token } = requireSuccess(result.createCourseInvitation);
    if (!token) throw new Error('Invito non restituito dal server.');
    setCreated(`${window.location.origin}${window.location.pathname}${invitationHref(token)}`);
    setRevision(value => value + 1);
  }, 'Creazione dell\'invito non riuscita.');

  const revoke = (invitation: CourseInvitation) => run(async () => {
    if (!window.confirm('Revocare l\'invito? Il link non funzionerà più.')) return;
    requireSuccess((await graphql<{ revokeCourseInvitation: MutationResult<object> }>(operations.revokeCourseInvitation, { id: invitation.id })).revokeCourseInvitation);
    setRevision(value => value + 1);
  }, 'Revoca non riuscita.');

  const leave = () => run(async () => {
    if (!window.confirm(`Abbandonare il corso «${course.name}»? Non potrai più vederlo né modificarlo, a meno di un nuovo invito da un altro docente.`)) return;
    requireSuccess((await graphql<{ leaveCourse: MutationResult<object> }>(operations.leaveCourse, { courseId: course.id })).leaveCourse);
    window.location.hash = '#/';
  }, 'Abbandono non riuscito.');

  const remove = () => run(async () => {
    const answer = window.prompt(`Eliminare definitivamente il corso «${course.name}» con tutte le tabelle, i voti, i compiti, le scansioni e gli esercizi del corso? L'operazione non si può annullare.\n\nPer confermare scrivi il nome del corso.`);
    if (answer === null) return;
    if (answer.trim() !== course.name) throw new Error('Il nome non corrisponde: il corso non è stato eliminato.');
    requireSuccess((await graphql<{ deleteCourse: MutationResult<object> }>(operations.deleteCourse, { id: course.id })).deleteCourse);
    window.location.hash = '#/';
  }, 'Eliminazione non riuscita.');

  if (loadError) return <section className="course-section"><h2>Docenti</h2><LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} /></section>;
  const alone = data?.teachers.length === 1;
  return <section className="course-section">
    <div className="section-heading"><h2>Docenti</h2>
      <button type="button" className="secondary" disabled={pending || !data} onClick={() => void invite()}>+ Invita un docente</button></div>
    <p className="hint">Tutti i docenti gestiscono il corso con gli stessi permessi e possono invitarne altri. Nessuno può rimuovere gli altri: ognuno può soltanto abbandonare il corso, e soltanto l'ultimo docente rimasto può eliminarlo.</p>
    {error && <p role="alert" className="error">{error}</p>}
    {!data ? <p role="status">Caricamento…</p> : <>
      <ul className="plain-list">{data.teachers.map(teacher => <li key={teacher.userId}>
        <strong>{teacher.name}</strong>{teacher.me && <span className="badge">tu</span>} <small>{teacher.email} · {teacher.providers.map(provider => PROVIDERS[provider] ?? provider).join(', ')} · dal {formatDateTime(teacher.since)}</small>
      </li>)}</ul>
      {data.invitations.length > 0 && <>
        <h3>Inviti in attesa</h3>
        <ul className="plain-list">{data.invitations.map(invitation => <li key={invitation.id}>
          <span>Creato il {formatDateTime(invitation.createdAt)}{invitation.createdBy ? ` da ${invitation.createdBy}` : ''}, scade il {formatDateTime(invitation.expiresAt)}</span>
          {' '}<button type="button" className="secondary small" disabled={pending} onClick={() => void revoke(invitation)}>Revoca</button>
        </li>)}</ul>
      </>}
      <div className="actions">
        {alone
          ? <button type="button" className="secondary danger" disabled={pending} onClick={() => void remove()}>Elimina corso</button>
          : <button type="button" className="secondary danger" disabled={pending} onClick={() => void leave()}>Abbandona il corso</button>}
      </div>
      {alone ? <p className="hint">Sei l'unico docente: puoi eliminare il corso, ma non abbandonarlo.</p>
        : <p className="hint">Il corso ha altri docenti: puoi abbandonarlo; potrà eliminarlo soltanto l'ultimo docente rimasto.</p>}
    </>}
    {created && <Dialog title="Invito creato" onClose={() => setCreated(null)}><CreatedInvitation link={created} onClose={() => setCreated(null)} /></Dialog>}
  </section>;
}

const TEACHER_INVITATION = "Manda questo link al collega: aprendolo dopo aver fatto l'accesso con l'account che vuole usare, Google o UniPi, diventerà docente del corso.";

/** Link di invito appena creato, con il pulsante per copiarlo; text spiega a cosa serve. */
export function CreatedInvitation({ link, text = TEACHER_INVITATION, onClose }: { link: string; text?: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(link); setCopied(true); } catch { setCopied(false); }
  }
  return <>
    <p>{text} Il link vale una sola volta e scade fra 7 giorni; copialo ora, perché non verrà più mostrato.</p>
    <div className="token-secret">
      <input readOnly value={link} aria-label="Link di invito" onFocus={event => event.target.select()} />
      <button type="button" className="secondary" onClick={copy}>{copied ? 'Copiato' : 'Copia'}</button>
    </div>
    <div className="dialog-actions"><button type="button" onClick={onClose}>Fatto</button></div>
  </>;
}

/** Pagina aperta dal link di invito: mostra il corso e chiede conferma prima di entrare. */
export function InvitationPage({ token }: { token: string }) {
  const [preview, setPreview] = useState<{ course: Course; alreadyTeacher: boolean } | null>(null);
  const [loadError, setLoadError] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ invitationPreview: { course: Course; alreadyTeacher: boolean } }>(operations.invitationPreview, { token }).then(
      data => { if (active) setPreview(data.invitationPreview); },
      failure => { if (active) setLoadError(message(failure, 'Invito non disponibile.')); },
    );
    return () => { active = false; };
  }, [token]);

  async function accept() {
    setPending(true); setError('');
    try {
      const data = await graphql<{ acceptCourseInvitation: MutationResult<{ course: { id: string } | null }> }>(operations.acceptCourseInvitation, { token });
      const result = requireSuccess(data.acceptCourseInvitation);
      if (!result.course) throw new Error('Corso non restituito dal server.');
      window.location.hash = courseHref(result.course.id);
    } catch (failure) { setError(message(failure, 'Accettazione non riuscita.')); setPending(false); }
  }

  if (loadError) return <><a className="back" href="#/">‹ Corsi</a><h1>Invito</h1><p role="alert" className="error">{loadError}</p></>;
  if (!preview) return <p role="status">Caricamento…</p>;
  const { course } = preview;
  return <>
    <a className="back" href="#/">‹ Corsi</a>
    <h1>Invito al corso</h1>
    <p>Hai ricevuto un invito come docente del corso <strong>{course.name}</strong> ({courseDetails(course)}).</p>
    {preview.alreadyTeacher
      ? <p>Sei già docente di questo corso. <a href={courseHref(course.id)}>Apri il corso ›</a></p>
      : <>
        <p className="hint">Accettando potrai vedere e modificare tutto il corso, come gli altri docenti. Se vuoi usare un altro account, esci e accedi con quello prima di accettare.</p>
        {error && <p role="alert" className="error">{error}</p>}
        <div className="actions"><button type="button" disabled={pending} onClick={() => void accept()}>Accetta l'invito</button></div>
      </>}
  </>;
}
