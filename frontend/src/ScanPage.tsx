import { useCallback, useEffect, useState } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Exam, ExamScan, MutationResult } from './api';
import { scanStatusText } from './ExamPage';
import SubmissionList from './SubmissionList';
import { useLiveUpdates } from './live';
import { LoadError, NotFound, examHref, formatDateTime, message } from './common';

/** Scansione: intestazione e lo stesso elenco della pagina del compito, limitato alle righe dei suoi fogli. */
export default function ScanPage({ courseId, examId, scanId }: { courseId: string; examId: string; scanId: string }) {
  const [scan, setScan] = useState<ExamScan | null>(null);
  const [exam, setExam] = useState<Exam | null>(null);
  const [revision, setRevision] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState('');
  const running = scan?.status === 'queued' || scan?.status === 'running';

  useEffect(() => {
    let active = true;
    Promise.all([
      graphql<{ examScans: ExamScan[] }>(operations.examScans, { examId }),
      graphql<{ exam: Exam }>(operations.exam, { id: examId }),
    ]).then(
      ([scans, data]) => {
        if (!active) return;
        const found = scans.examScans.find(item => item.id === scanId);
        if (!found) { setNotFound(true); return; }
        setScan(found); setExam(data.exam); setLoadError('');
      },
      failure => { if (!active) return; const text = message(failure, 'Caricamento non riuscito.'); if (/non trovat/i.test(text)) setNotFound(true); else setLoadError(text); },
    );
    return () => { active = false; };
  }, [examId, scanId, revision]);

  const reload = useCallback(() => setRevision(value => value + 1), []);
  // Avanzamento della lettura e modifiche di colleghi arrivano come avvisi in tempo reale.
  const live = useLiveUpdates(scan ? `/events/exams/${examId}` : null, reload);

  // Senza avvisi in tempo reale, durante la lettura la pagina si aggiorna da sola.
  useEffect(() => {
    if (!running || live) return;
    const timer = setTimeout(() => setRevision(value => value + 1), 1500);
    return () => clearTimeout(timer);
  }, [running, live, scan]);

  async function remove() {
    if (!scan || !window.confirm(`Eliminare la scansione «${scan.filename}» con le letture? Gli elaborati conservano risposte e studenti già confermati.`)) return;
    try {
      requireSuccess((await graphql<{ deleteExamScan: MutationResult<object> }>(operations.deleteExamScan, { id: scan.id })).deleteExamScan);
      window.location.hash = examHref(courseId, examId);
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); }
  }

  const back = <a className="back" href={examHref(courseId, examId)}>‹ {exam?.title ?? 'Compito'}</a>;
  if (notFound || (scan && scan.examId !== examId)) return <NotFound text="Scansione non trovata." />;
  if (loadError) return <>{back}<LoadError text={loadError} onRetry={reload} /></>;
  if (!scan || !exam) return <p role="status">Caricamento…</p>;

  const progress = scan.pagesTotal ? Math.round(100 * scan.pagesDone / scan.pagesTotal) : 0;
  return <>
    {back}
    <div className="page-heading"><div><h1>{scan.filename}</h1><p>Caricata il {formatDateTime(scan.createdAt)} · {scanStatusText(scan)}</p></div>
      <div className="heading-actions">
        <button type="button" className="secondary danger" disabled={running} onClick={() => void remove()}>Elimina scansione</button></div></div>
    {error && <p role="alert" className="error">{error}</p>}
    {running && <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${progress}%` }} /></div>}
    <section>
      <SubmissionList exam={exam} courseId={courseId} scanId={scan.id} version={revision} onChange={setExam} onReload={reload} />
    </section>
  </>;
}
