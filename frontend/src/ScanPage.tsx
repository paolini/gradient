import { Fragment, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ExamScan, MutationResult, ScanSheet } from './api';
import { scanStatusText } from './ExamPage';
import { LoadError, NotFound, examHref, formatDateTime, message } from './common';

type Filter = 'all' | 'review' | 'error';

const STATUS_LABELS: Record<ScanSheet['status'], string> = { ok: 'letto', review: 'da rivedere', reviewed: 'rivisto', error: 'illeggibile' };
const QUESTION_LABELS: Record<string, string> = {
  answered: 'risposta', corrected: 'correzione complementare', cancelled: 'annullata', blank: 'vuota', multiple: 'più caselle', uncertain: 'segno incerto',
};

const studentName = (sheet: ScanSheet) => sheet.personal ? [sheet.lastName, sheet.firstName].filter(Boolean).join(' ') || '—' : 'anonimo';

/** Risposte con l'esito di ciascuna rispetto alla chiave. */
function Answers({ answers, answerKey }: { answers: string | null; answerKey: string | null }) {
  if (!answers) return <span className="muted">—</span>;
  return <span className="answers">{[...answers].map((letter, index) => {
    const state = letter === '*' || letter === '?' ? 'doubt' : letter === '-' ? 'blank' : !answerKey ? '' : letter === answerKey[index] ? 'right' : 'wrong';
    return <span key={index} className={state} title={`Domanda ${index + 1}`}>{letter}</span>;
  })}</span>;
}

function SheetReview({ sheet, onSaved }: { sheet: ScanSheet; onSaved: (scan: ExamScan) => void }) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  const [answers, setAnswers] = useState(sheet.reviewedAnswers ?? (sheet.readAnswers ?? '').replace(/[*?]/g, ''));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ scanSheetImage: string | null }>(operations.scanSheetImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetImage); },
      () => { if (active) setImage(null); },
    );
    return () => { active = false; };
  }, [sheet.id]);

  async function save(value: string | null) {
    setPending(true); setError('');
    try {
      const data = await graphql<{ reviewScanSheet: MutationResult<{ scan: ExamScan | null }> }>(operations.reviewScanSheet, { input: { id: sheet.id, answers: value } });
      const result = requireSuccess(data.reviewScanSheet);
      if (!result.scan) throw new Error('Scansione non restituita dal server.');
      onSaved(result.scan);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  function submit(event: FormEvent) { event.preventDefault(); void save(answers); }

  return <div className="sheet-review">
    <div className="sheet-image">
      {image === undefined ? <p role="status">Caricamento dell'immagine…</p>
        : image ? <img alt={`Foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
        : <p className="muted-text">Immagine non disponibile.</p>}
    </div>
    <div className="sheet-details">
      {sheet.error && <p className="error">{sheet.error}</p>}
      {sheet.warnings.length > 0 && <ul className="sheet-warnings">{sheet.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      {sheet.questions.length > 0 && <table className="question-table">
        <thead><tr><th>Domanda</th><th>Lettura</th><th>Annerimento</th></tr></thead>
        <tbody>{sheet.questions.map((question, index) => <tr key={index} className={question.status === 'multiple' || question.status === 'uncertain' ? 'doubt' : undefined}>
          <td>{index + 1}</td><td>{sheet.readAnswers?.[index]} <small>{QUESTION_LABELS[question.status] ?? question.status}</small></td>
          <td className="levels">{question.levels.map((level, option) => <span key={option} title={`${'ABCDEFGHIJ'[option]}: ${level}`}
            style={{ opacity: Math.min(1, Math.max(0.12, level)) }}>{'ABCDEFGHIJ'[option]}</span>)}</td>
        </tr>)}</tbody>
      </table>}
      {sheet.code !== null && sheet.key && <form onSubmit={submit}>
        {error && <p role="alert" className="error">{error}</p>}
        <label>Risposte confermate <small>una lettera per domanda, «-» per la vuota</small>
          <input className="answers-input" value={answers} onChange={event => setAnswers(event.target.value.toUpperCase())} maxLength={sheet.key.length} spellCheck={false} />
        </label>
        <div className="form-actions">
          {sheet.reviewedAnswers && <button type="button" className="secondary" disabled={pending} onClick={() => void save(null)}>Torna alla lettura ottica</button>}
          <button disabled={pending || answers.length !== sheet.key.length}>Conferma risposte</button>
        </div>
      </form>}
    </div>
  </div>;
}

export default function ScanPage({ courseId, examId, scanId }: { courseId: string; examId: string; scanId: string }) {
  const [scan, setScan] = useState<ExamScan | null>(null);
  const [revision, setRevision] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [notFound, setNotFound] = useState(false);
  const [filter, setFilter] = useState<Filter>('all');
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState('');
  const running = scan?.status === 'queued' || scan?.status === 'running';

  useEffect(() => {
    let active = true;
    graphql<{ examScan: ExamScan }>(operations.examScan, { id: scanId }).then(
      data => { if (active) { setScan(data.examScan); setLoadError(''); } },
      failure => { if (!active) return; const text = message(failure, 'Caricamento non riuscito.'); if (/non trovat/i.test(text)) setNotFound(true); else setLoadError(text); },
    );
    return () => { active = false; };
  }, [scanId, revision]);

  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(() => setRevision(value => value + 1), 1500);
    return () => clearTimeout(timer);
  }, [running, scan]);

  async function remove() {
    if (!scan || !window.confirm(`Eliminare la scansione «${scan.filename}» con le letture e le revisioni?`)) return;
    try {
      requireSuccess((await graphql<{ deleteExamScan: MutationResult<object> }>(operations.deleteExamScan, { id: scan.id })).deleteExamScan);
      window.location.hash = examHref(courseId, examId);
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); }
  }

  const back = <a className="back" href={examHref(courseId, examId)}>‹ Compito</a>;
  if (notFound || (scan && scan.examId !== examId)) return <NotFound text="Scansione non trovata." />;
  if (loadError) return <>{back}<LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} /></>;
  if (!scan) return <p role="status">Caricamento…</p>;

  const sheets = (scan.sheets ?? []).filter(sheet => filter === 'all' || sheet.status === filter);
  const progress = scan.pagesTotal ? Math.round(100 * scan.pagesDone / scan.pagesTotal) : 0;
  return <>
    {back}
    <div className="page-heading"><div><h1>{scan.filename}</h1><p>Caricata il {formatDateTime(scan.createdAt)} · {scanStatusText(scan)}</p></div>
      <button type="button" className="secondary danger" disabled={running} onClick={() => void remove()}>Elimina scansione</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    {running && <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${progress}%` }} /></div>}
    <section>
      <div className="toolbar" role="group" aria-label="Filtro">
        {(['all', 'review', 'error'] as Filter[]).map(value => <button key={value} type="button" className={filter === value ? 'small' : 'secondary small'} aria-pressed={filter === value} onClick={() => setFilter(value)}>
          {value === 'all' ? `Tutti (${scan.sheetCount})` : value === 'review' ? `Da rivedere (${scan.reviewCount})` : `Illeggibili (${scan.errorCount})`}</button>)}
      </div>
      {!sheets.length ? <p className="muted-text">{running ? 'Nessun foglio ancora letto.' : 'Nessun foglio.'}</p>
        : <div className="table-scroll"><table className="sheet scan-table">
          <thead><tr><th>Pagina</th><th>Codice</th><th>Studente</th><th>Matricola</th><th>Risposte</th><th>Chiave</th><th>Punteggio</th><th>Stato</th></tr></thead>
          <tbody>{sheets.map(sheet => <Fragment key={sheet.id}>
            <tr className={`status-${sheet.status}${open === sheet.id ? ' open' : ''}`} onClick={() => setOpen(current => current === sheet.id ? null : sheet.id)}>
              <td>{sheet.page}</td><td className="code">{sheet.code ?? '—'}</td><td>{sheet.code === null ? '—' : studentName(sheet)}</td>
              <td>{sheet.matricola ?? ''}</td><td><Answers answers={sheet.answers} answerKey={sheet.key} /></td>
              <td className="key">{sheet.key ?? ''}</td><td className="score">{sheet.score ?? '—'}</td>
              <td><button type="button" className="link-button" aria-expanded={open === sheet.id}>{STATUS_LABELS[sheet.status]}</button></td>
            </tr>
            {open === sheet.id && <tr className="review-row"><td colSpan={8}>
              <SheetReview key={sheet.id + (sheet.reviewedAnswers ?? '')} sheet={sheet} onSaved={setScan} />
            </td></tr>}
          </Fragment>)}</tbody>
        </table></div>}
      <p className="hint">Fai clic su un foglio per vedere la griglia scansionata, l'annerimento di ogni casella e per confermare o correggere le risposte. Le lettere in verde sono giuste, in rosso sbagliate, in giallo da rivedere.</p>
    </section>
  </>;
}
