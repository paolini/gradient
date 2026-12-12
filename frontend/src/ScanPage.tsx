import { Fragment, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ExamScan, MutationResult, ScanSheet } from './api';
import { scanStatusText } from './ExamPage';
import { LoadError, NotFound, examHref, formatDateTime, message } from './common';

type Filter = 'all' | 'review' | 'student' | 'error';

const STATUS_LABELS: Record<ScanSheet['status'], string> = { ok: 'letto', review: 'da rivedere', reviewed: 'rivisto', error: 'illeggibile' };
const QUESTION_LABELS: Record<string, string> = {
  answered: 'risposta', corrected: 'correzione complementare', cancelled: 'annullata', blank: 'vuota', multiple: 'più caselle', uncertain: 'segno incerto',
};

type Student = { id: string; matricola: string | null; lastName: string; firstName: string };

const MATCH_LABELS: Record<NonNullable<ScanSheet['studentMatch']>, string> = { auto: 'riconosciuto', review: 'da confermare', manual: 'scelto a mano' };

/** Foglio anonimo il cui studente va ancora confermato: proposta incerta o nessuno studente. */
const studentPending = (sheet: ScanSheet, scan: ExamScan) => !sheet.personal && sheet.code !== null && scan.tableId !== null
  && (sheet.studentMatch === 'review' || (sheet.studentMatch === null && sheet.handwriting !== null));

function studentName(sheet: ScanSheet) {
  if (sheet.personal) return [sheet.lastName, sheet.firstName].filter(Boolean).join(' ') || '—';
  if (!sheet.student) return sheet.studentMatch === 'manual' ? 'nessuno' : 'anonimo';
  return `${sheet.student.lastName} ${sheet.student.firstName}`.trim();
}

/** Intestazione scritta a mano e scelta dello studente della tabella per un foglio anonimo. */
function StudentChoice({ sheet, tableId, onSaved }: { sheet: ScanSheet; tableId: string; onSaved: (scan: ExamScan) => void }) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  const [students, setStudents] = useState<Student[] | null>(null);
  const [rowId, setRowId] = useState(sheet.student?.rowId ?? '');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ scanSheetHeaderImage: string | null }>(operations.scanSheetHeaderImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetHeaderImage); }, () => { if (active) setImage(null); });
    graphql<{ studentRows: Student[] }>(operations.scanStudents, { tableId }).then(
      data => { if (active) setStudents([...data.studentRows].sort((a, b) => `${a.lastName} ${a.firstName}`.localeCompare(`${b.lastName} ${b.firstName}`, 'it'))); },
      failure => { if (active) setError(message(failure, 'Caricamento degli studenti non riuscito.')); });
    return () => { active = false; };
  }, [sheet.id, tableId]);

  async function assign(input: { rowId?: string | null; automatic?: boolean }) {
    setPending(true); setError('');
    try {
      const data = await graphql<{ assignScanSheetStudent: MutationResult<{ scan: ExamScan | null }> }>(operations.assignScanSheetStudent, { input: { id: sheet.id, ...input } });
      const result = requireSuccess(data.assignScanSheetStudent);
      if (!result.scan) throw new Error('Scansione non restituita dal server.');
      onSaved(result.scan);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  return <div className="student-choice">
    {image === undefined ? <p role="status">Caricamento dell'intestazione…</p>
      : image ? <img alt={`Intestazione del foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
      : <p className="muted-text">Intestazione non disponibile.</p>}
    {sheet.handwriting && <p className="hint">Letto: {sheet.handwriting.lastName || '—'} · {sheet.handwriting.firstName || '—'} · {sheet.handwriting.matricola || '—'}
      {sheet.matchMargin !== null && ` · scarto dal secondo candidato ${sheet.matchMargin.toLocaleString('it')}`}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    <form onSubmit={(event: FormEvent) => { event.preventDefault(); void assign({ rowId: rowId || null }); }}>
      <label>Studente<select value={rowId} disabled={!students || pending} onChange={event => setRowId(event.target.value)}>
        <option value="">Nessuno</option>
        {(students ?? []).map(student => <option key={student.id} value={student.id}>{student.lastName} {student.firstName}{student.matricola ? ` · ${student.matricola}` : ''}</option>)}
      </select></label>
      <div className="form-actions">
        {sheet.studentMatch === 'manual' && sheet.handwriting && <button type="button" className="secondary" disabled={pending} onClick={() => void assign({ automatic: true })}>Torna al riconoscimento</button>}
        <button disabled={pending || !students}>{sheet.studentMatch === 'review' && rowId === (sheet.student?.rowId ?? '') ? 'Conferma studente' : 'Scegli studente'}</button>
      </div>
    </form>
  </div>;
}

/** Risposte con l'esito di ciascuna rispetto alla chiave. */
function Answers({ answers, answerKey }: { answers: string | null; answerKey: string | null }) {
  if (!answers) return <span className="muted">—</span>;
  return <span className="answers">{[...answers].map((letter, index) => {
    const state = letter === '*' || letter === '?' ? 'doubt' : letter === '-' ? 'blank' : !answerKey ? '' : letter === answerKey[index] ? 'right' : 'wrong';
    return <span key={index} className={state} title={`Domanda ${index + 1}`}>{letter}</span>;
  })}</span>;
}

function SheetReview({ sheet, tableId, onSaved }: { sheet: ScanSheet; tableId: string | null; onSaved: (scan: ExamScan) => void }) {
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
      {tableId && !sheet.personal && sheet.code !== null && <StudentChoice key={sheet.id + (sheet.student?.rowId ?? '') + (sheet.studentMatch ?? '')} sheet={sheet} tableId={tableId} onSaved={onSaved} />}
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

  const sheets = (scan.sheets ?? []).filter(sheet => filter === 'all' || (filter === 'student' ? studentPending(sheet, scan) : sheet.status === filter));
  const studentCount = (scan.sheets ?? []).filter(sheet => studentPending(sheet, scan)).length;
  const progress = scan.pagesTotal ? Math.round(100 * scan.pagesDone / scan.pagesTotal) : 0;
  return <>
    {back}
    <div className="page-heading"><div><h1>{scan.filename}</h1><p>Caricata il {formatDateTime(scan.createdAt)} · {scanStatusText(scan)}</p></div>
      <button type="button" className="secondary danger" disabled={running} onClick={() => void remove()}>Elimina scansione</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    {running && <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${progress}%` }} /></div>}
    <section>
      <div className="toolbar" role="group" aria-label="Filtro">
        {(['all', 'review', ...(scan.tableId ? ['student'] : []), 'error'] as Filter[]).map(value => <button key={value} type="button" className={filter === value ? 'small' : 'secondary small'} aria-pressed={filter === value} onClick={() => setFilter(value)}>
          {value === 'all' ? `Tutti (${scan.sheetCount})` : value === 'review' ? `Da rivedere (${scan.reviewCount})` : value === 'student' ? `Studenti da confermare (${studentCount})` : `Illeggibili (${scan.errorCount})`}</button>)}
      </div>
      {!sheets.length ? <p className="muted-text">{running ? 'Nessun foglio ancora letto.' : 'Nessun foglio.'}</p>
        : <div className="table-scroll"><table className="sheet scan-table">
          <thead><tr><th>Pagina</th><th>Codice</th><th>Studente</th><th>Matricola</th><th>Risposte</th><th>Chiave</th><th>Punteggio</th><th>Stato</th></tr></thead>
          <tbody>{sheets.map(sheet => <Fragment key={sheet.id}>
            <tr className={`status-${sheet.status}${open === sheet.id ? ' open' : ''}`} onClick={() => setOpen(current => current === sheet.id ? null : sheet.id)}>
              <td>{sheet.page}</td><td className="code">{sheet.code ?? '—'}</td><td>{sheet.code === null ? '—' : studentName(sheet)}
                {sheet.studentMatch && <small className={`match match-${sheet.studentMatch}`}> {MATCH_LABELS[sheet.studentMatch]}</small>}</td>
              <td>{sheet.personal ? sheet.matricola ?? '' : sheet.student?.matricola ?? ''}</td><td><Answers answers={sheet.answers} answerKey={sheet.key} /></td>
              <td className="key">{sheet.key ?? ''}</td><td className="score">{sheet.score ?? '—'}</td>
              <td><button type="button" className="link-button" aria-expanded={open === sheet.id}>{STATUS_LABELS[sheet.status]}</button></td>
            </tr>
            {open === sheet.id && <tr className="review-row"><td colSpan={8}>
              <SheetReview key={sheet.id + (sheet.reviewedAnswers ?? '')} sheet={sheet} tableId={scan.tableId} onSaved={setScan} />
            </td></tr>}
          </Fragment>)}</tbody>
        </table></div>}
      <p className="hint">Fai clic su un foglio per vedere la griglia scansionata, l'annerimento di ogni casella e per confermare o correggere le risposte; nei fogli anonimi anche l'intestazione scritta a mano, per confermare o cambiare lo studente. Le lettere in verde sono giuste, in rosso sbagliate, in giallo da rivedere.</p>
    </section>
  </>;
}
