import { useEffect, useState } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { MutationResult } from './api';
import { LoadError, message } from './common';

const MAX_NOTES = 10000;

/** Note libere del corso, visibili soltanto ai docenti; il testo non viene interpretato. */
export function NotesSection({ courseId }: { courseId: string }) {
  const [saved, setSaved] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [loadError, setLoadError] = useState('');
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ courseNotes: string }>(operations.courseNotes, { courseId }).then(
      data => { if (active) { setSaved(data.courseNotes); setDraft(data.courseNotes); setLoadError(''); } },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [courseId, revision]);

  async function save() {
    setPending(true); setError('');
    try {
      const data = await graphql<{ updateCourseNotes: MutationResult<{ notes: string | null }> }>(operations.updateCourseNotes, { courseId, notes: draft });
      const notes = requireSuccess(data.updateCourseNotes).notes ?? '';
      setSaved(notes); setDraft(notes);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); } finally { setPending(false); }
  }

  if (loadError) return <section className="course-section"><h2>Note</h2><LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} /></section>;
  const changed = saved !== null && draft !== saved;
  return <section className="course-section">
    <h2>Note</h2>
    <p className="hint">Informazioni libere sul corso, per esempio le email dei tutor, visibili soltanto ai docenti del corso.</p>
    {saved === null ? <p role="status">Caricamento…</p> : <>
      <textarea className="notes" rows={Math.min(20, Math.max(4, draft.split('\n').length + 1))} value={draft} maxLength={MAX_NOTES}
        aria-label="Note del corso" spellCheck={false} onChange={event => setDraft(event.target.value)} />
      {error && <p role="alert" className="error">{error}</p>}
      <div className="actions">
        <button type="button" disabled={pending || !changed} onClick={() => void save()}>{pending ? 'Salvataggio…' : 'Salva note'}</button>
        {changed && <button type="button" className="secondary" disabled={pending} onClick={() => setDraft(saved)}>Annulla modifiche</button>}
      </div>
    </>}
  </section>;
}
