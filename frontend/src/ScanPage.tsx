import { Fragment, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ExamScan, MutationResult, ScanRecordColumn, ScanRecordPreview, ScanRecordSummary, ScanSheet } from './api';
import { scanStatusText } from './ExamPage';
import { LoadError, NotFound, examHref, formatDateTime, message } from './common';

type Filter = 'all' | 'review' | 'student' | 'error';

const STATUS_LABELS: Record<ScanSheet['status'], string> = { ok: 'letto', review: 'da rivedere', reviewed: 'rivisto', error: 'illeggibile' };
const QUESTION_LABELS: Record<string, string> = {
  answered: 'risposta', corrected: 'correzione complementare', cancelled: 'annullata', blank: 'vuota', multiple: 'più caselle', uncertain: 'segno incerto',
};

type Student = { id: string; matricola: string | null; lastName: string; firstName: string };

const MATCH_LABELS: Record<NonNullable<ScanSheet['studentMatch']>, string> = { auto: 'riconosciuto', review: 'da confermare', manual: 'scelto a mano', new: 'nuovo studente' };

/** Foglio anonimo il cui studente va ancora confermato: proposta incerta o nessuno studente. */
const studentPending = (sheet: ScanSheet, scan: ExamScan) => !sheet.personal && sheet.code !== null && scan.tableId !== null
  && (sheet.studentMatch === 'review' || (sheet.studentMatch === null && sheet.handwriting !== null));

/** Stato nella colonna dell'elenco: risposte da rivedere e studente da confermare sono controlli indipendenti. */
function sheetStatus(sheet: ScanSheet, scan: ExamScan) {
  if (!studentPending(sheet, scan)) return STATUS_LABELS[sheet.status];
  return sheet.status === 'review' ? 'da rivedere, da confermare' : 'da confermare';
}

/** Dati dello studente nuovo: quelli corretti a mano, altrimenti la lettura della scrittura. */
function newStudentData(sheet: ScanSheet) {
  if (sheet.newStudent) return { matricola: sheet.newStudent.matricola ?? '', lastName: sheet.newStudent.lastName, firstName: sheet.newStudent.firstName };
  const read = sheet.handwriting;
  return { matricola: (read?.matricola ?? '').replace(/\D/g, ''), lastName: read?.lastName.trim() ?? '', firstName: read?.firstName.trim() ?? '' };
}

function studentName(sheet: ScanSheet) {
  if (sheet.personal) return [sheet.lastName, sheet.firstName].filter(Boolean).join(' ') || '—';
  if (sheet.studentMatch === 'new') {
    const data = newStudentData(sheet);
    return `${data.lastName} ${data.firstName}`.trim() || 'nuovo';
  }
  if (!sheet.student) return sheet.studentMatch === 'manual' ? 'nessuno' : 'anonimo';
  return `${sheet.student.lastName} ${sheet.student.firstName}`.trim();
}

const NEW = '__new__';

type Choice = { field: ScanRecordColumn['field']; target: string; name: string };
const NONE = '';
const CREATE = '__create__';

/** Registrazione dei risultati nella tabella del compito: colonne, anteprima e conferma. */
function RecordPanel({ scan, onClose }: { scan: ExamScan; onClose: () => void }) {
  const [preview, setPreview] = useState<ScanRecordPreview | null>(null);
  const [columns, setColumns] = useState<{ id: string; name: string; kind: string }[]>([]);
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [students, setStudents] = useState<Record<string, { include: boolean; matricola: string; lastName: string; firstName: string }>>({});
  const [overwrite, setOverwrite] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [summary, setSummary] = useState<ScanRecordSummary | null>(null);

  const input = (list: Choice[]) => list.filter(choice => choice.target !== NONE).map(choice => choice.target === CREATE
    ? { field: choice.field, newName: choice.name } : { field: choice.field, columnId: choice.target });

  async function load(list: Choice[] | null) {
    setError('');
    try {
      const data = await graphql<{ scanRecordPreview: ScanRecordPreview }>(operations.scanRecordPreview, { scanId: scan.id, columns: list ? input(list) : null });
      const result = data.scanRecordPreview;
      setPreview(result);
      if (!list) {
        setChoices(result.columns.map(column => ({ field: column.field, target: column.columnId ?? CREATE, name: column.newName ?? column.label })));
        const tableColumns = await graphql<{ tableColumns: { id: string; name: string; kind: string }[] }>(operations.recordColumns, { tableId: result.tableId });
        setColumns(tableColumns.tableColumns);
      }
      setStudents(current => Object.fromEntries(result.entries.filter(entry => !entry.rowId).map(entry => [entry.sheetId,
        current[entry.sheetId] ?? { include: true, matricola: entry.matricola ?? '', lastName: entry.lastName, firstName: entry.firstName }])));
    } catch (failure) { setError(message(failure, 'Anteprima non riuscita.')); }
  }

  useEffect(() => { void load(null); }, [scan.id]);  // eslint-disable-line react-hooks/exhaustive-deps

  function change(field: Choice['field'], update: Partial<Choice>) {
    if (!choices) return;
    const next = choices.map(choice => choice.field === field ? { ...choice, ...update } : choice);
    setChoices(next);
    if (update.target !== undefined) void load(next);
  }

  async function record() {
    if (!choices) return;
    setPending(true); setError(''); setSummary(null);
    try {
      const newStudents = Object.entries(students).filter(([, student]) => student.include)
        .map(([sheetId, student]) => ({ sheetId, matricola: student.matricola || null, lastName: student.lastName, firstName: student.firstName }));
      const data = await graphql<{ recordScanResults: MutationResult<{ summary: ScanRecordSummary | null }> }>(operations.recordScanResults,
        { input: { scanId: scan.id, columns: input(choices), overwrite, newStudents } });
      const result = requireSuccess(data.recordScanResults);
      setSummary(result.summary);
      setOverwrite(false);
      const tableColumns = await graphql<{ tableColumns: { id: string; name: string; kind: string }[] }>(operations.recordColumns, { tableId: preview!.tableId });
      setColumns(tableColumns.tableColumns);
      setStudents({});
      await load(null);
    } catch (failure) { setError(message(failure, 'Registrazione non riuscita.')); }
    finally { setPending(false); }
  }

  if (!preview || !choices) return <section className="record-panel">{error ? <p role="alert" className="error">{error}</p> : <p role="status">Preparazione dell'anteprima…</p>}</section>;
  const labels = Object.fromEntries(preview.columns.map(column => [column.field, column.label])) as Record<string, string>;
  const differences = preview.entries.flatMap(entry => entry.values.filter(item => item.status === 'different').map(item => ({ entry, item })));
  const writes = preview.entries.reduce((total, entry) => total + entry.values.filter(item => item.status === 'new').length, 0);
  const newEntries = preview.entries.filter(entry => !entry.rowId);
  const fieldLabel = (field: string) => labels[field] ?? choices.find(choice => choice.field === field)?.name ?? field;
  const allFields: { field: Choice['field']; label: string; kind: 'TEXT' | 'GRADE' }[] = [
    { field: 'CODE', label: 'Codice', kind: 'TEXT' }, { field: 'ANSWERS', label: 'Risposte', kind: 'TEXT' }, { field: 'KEY', label: 'Risposte attese', kind: 'TEXT' },
    { field: 'SCORE', label: 'Punteggio', kind: 'GRADE' }, { field: 'CORRECT', label: 'Esatte', kind: 'GRADE' }, { field: 'WRONG', label: 'Sbagliate', kind: 'GRADE' }, { field: 'BLANK', label: 'Vuote', kind: 'GRADE' }];

  return <section className="record-panel">
    <div className="section-heading"><h2>Registra nella tabella</h2><button type="button" className="secondary small" onClick={onClose}>Chiudi</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    {summary && <p role="status" className="notice">Registrato: {summary.written} celle scritte{summary.overwritten ? ` (${summary.overwritten} sovrascritte)` : ''}
      {summary.addedStudents ? `, ${summary.addedStudents} studenti aggiunti` : ''}{summary.createdColumns ? `, ${summary.createdColumns} colonne create` : ''}
      {summary.kept ? `, ${summary.kept} valori diversi lasciati invariati` : ''}.</p>}
    <fieldset disabled={pending}>
      <table className="record-columns">
        <thead><tr><th>Dato</th><th>Colonna della tabella</th></tr></thead>
        <tbody>{allFields.map(({ field, label, kind }) => {
          const choice = choices.find(item => item.field === field) ?? { field, target: NONE, name: label };
          return <tr key={field}><td>{label}</td><td>
            <select value={choice.target} onChange={event => choices.some(item => item.field === field)
              ? change(field, { target: event.target.value })
              : (() => { const next = [...choices, { ...choice, target: event.target.value }]; setChoices(next); void load(next); })()}>
              <option value={NONE}>Non registrare</option>
              <option value={CREATE}>Nuova colonna</option>
              {columns.filter(column => column.kind === kind).map(column => <option key={column.id} value={column.id}>{column.name}</option>)}
            </select>
            {choice.target === CREATE && <input aria-label={`Nome della nuova colonna per ${label}`} value={choice.name} maxLength={100}
              onChange={event => change(field, { name: event.target.value })} onBlur={() => void load(choices)} />}
          </td></tr>;
        })}</tbody>
      </table>
      <p className="hint">{preview.entries.length} fogli da registrare{newEntries.length ? `, di cui ${newEntries.length} di studenti nuovi` : ''}; {writes} celle vuote da scrivere
        {differences.length ? `, ${differences.length} valori diversi da quelli già nella tabella` : ''}; {preview.skipped.length} fogli esclusi.</p>
      {newEntries.length > 0 && <>
        <h3>Studenti da aggiungere alla tabella</h3>
        <table className="record-students"><thead><tr><th>Aggiungi</th><th>Pagina</th><th>Matricola</th><th>Cognome</th><th>Nome</th></tr></thead>
          <tbody>{newEntries.map(entry => {
            const student = students[entry.sheetId];
            if (!student) return null;
            const update = (values: Partial<typeof student>) => setStudents(current => ({ ...current, [entry.sheetId]: { ...student, ...values } }));
            return <tr key={entry.sheetId}>
              <td><input type="checkbox" aria-label={`Aggiungi lo studente della pagina ${entry.page}`} checked={student.include} onChange={event => update({ include: event.target.checked })} /></td>
              <td>{entry.page}</td>
              <td><input aria-label="Matricola" value={student.matricola} onChange={event => update({ matricola: event.target.value })} maxLength={64} /></td>
              <td><input aria-label="Cognome" value={student.lastName} onChange={event => update({ lastName: event.target.value })} maxLength={200} /></td>
              <td><input aria-label="Nome" value={student.firstName} onChange={event => update({ firstName: event.target.value })} maxLength={200} /></td>
            </tr>;
          })}</tbody></table>
        <p className="hint">I dati sono quelli letti dalla scansione: controllarli e correggerli prima di registrare. Gli studenti non spuntati non vengono registrati.</p>
      </>}
      {differences.length > 0 && <>
        <h3>Valori diversi da quelli già nella tabella</h3>
        <ul className="record-differences">{differences.map(({ entry, item }) => <li key={entry.sheetId + item.field}>
          Pagina {entry.page}, {entry.lastName} {entry.firstName}: {fieldLabel(item.field)} <s>{item.current}</s> → <strong>{item.value}</strong></li>)}</ul>
        <label className="check"><input type="checkbox" checked={overwrite} onChange={event => setOverwrite(event.target.checked)} />
          Sovrascrivi i {differences.length} valori diversi <small>senza conferma restano quelli già nella tabella</small></label>
      </>}
      {preview.skipped.length > 0 && <details><summary>Fogli esclusi ({preview.skipped.length})</summary>
        <ul>{preview.skipped.map(item => <li key={item.sheetId}>Pagina {item.page}{item.code !== null ? `, codice ${item.code}` : ''}: {item.reason}</li>)}</ul></details>}
      <div className="form-actions">
        <button type="button" disabled={pending || (!preview.entries.length) || !choices.some(choice => choice.target !== NONE)} onClick={() => void record()}>Registra nella tabella</button>
      </div>
    </fieldset>
  </section>;
}

/** Intestazione scritta a mano e scelta dello studente della tabella per un foglio anonimo. */
function StudentChoice({ sheet, tableId, onSaved }: { sheet: ScanSheet; tableId: string; onSaved: (scan: ExamScan) => void }) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  const [students, setStudents] = useState<Student[] | null>(null);
  const [rowId, setRowId] = useState(sheet.studentMatch === 'new' ? NEW : sheet.student?.rowId ?? '');
  const [newStudent, setNewStudent] = useState(() => newStudentData(sheet));
  const savedRowId = sheet.studentMatch === 'new' ? NEW : sheet.student?.rowId ?? '';
  const saved = newStudentData(sheet);
  const unsaved = rowId !== savedRowId || (rowId === NEW && (sheet.studentMatch !== 'new'
    || newStudent.lastName !== saved.lastName || newStudent.firstName !== saved.firstName || newStudent.matricola !== saved.matricola));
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

  async function assign(input: { rowId?: string | null; automatic?: boolean; new?: boolean; newStudent?: { matricola: string | null; lastName: string; firstName: string } }) {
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
    <form onSubmit={(event: FormEvent) => { event.preventDefault(); void assign(rowId === NEW ? { new: true, newStudent: { ...newStudent, matricola: newStudent.matricola.trim() || null } } : { rowId: rowId || null }); }}>
      <label>Studente<select value={rowId} disabled={!students || pending} onChange={event => setRowId(event.target.value)}>
        <option value="">Nessuno</option>
        <option value={NEW}>Nuovo studente, da aggiungere alla tabella</option>
        {(students ?? []).map(student => <option key={student.id} value={student.id}>{student.lastName} {student.firstName}{student.matricola ? ` · ${student.matricola}` : ''}</option>)}
      </select></label>
      {rowId === NEW && <>
        <div className="new-student">
          <label>Cognome<input value={newStudent.lastName} maxLength={200} onChange={event => setNewStudent({ ...newStudent, lastName: event.target.value })} /></label>
          <label>Nome<input value={newStudent.firstName} maxLength={200} onChange={event => setNewStudent({ ...newStudent, firstName: event.target.value })} /></label>
          <label>Matricola<input value={newStudent.matricola} maxLength={64} inputMode="numeric" onChange={event => setNewStudent({ ...newStudent, matricola: event.target.value })} /></label>
        </div>
        {(() => {
          const same = (students ?? []).find(student => student.matricola && student.matricola === newStudent.matricola.trim());
          return same ? <p className="hint warning">La matricola è già nella tabella, di {same.lastName} {same.firstName}: se è lo stesso studente sceglierlo dall'elenco.</p>
            : <p className="hint">Dati letti dalla scrittura, da correggere guardando l'intestazione: si usano quando si registrano i risultati nella tabella.</p>;
        })()}
      </>}
      <div className="form-actions">
        {unsaved && <small className="unsaved" role="status">Scelta non salvata</small>}
        {sheet.studentMatch === 'manual' && sheet.handwriting && <button type="button" className="secondary" disabled={pending} onClick={() => void assign({ automatic: true })}>Torna al riconoscimento</button>}
        <button disabled={pending || !students}>{rowId === NEW ? (sheet.studentMatch === 'new' ? 'Salva i dati' : 'Scegli nuovo studente') : sheet.studentMatch === 'review' && rowId === (sheet.student?.rowId ?? '') ? 'Conferma studente' : 'Scegli studente'}</button>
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
  const savedAnswers = sheet.reviewedAnswers ?? (sheet.readAnswers ?? '').replace(/[*?]/g, '');
  const [answers, setAnswers] = useState(savedAnswers);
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
      {tableId && !sheet.personal && sheet.code !== null && <StudentChoice key={sheet.id + (sheet.student?.rowId ?? '') + (sheet.studentMatch ?? '') + JSON.stringify(sheet.newStudent)} sheet={sheet} tableId={tableId} onSaved={onSaved} />}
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
          {answers !== savedAnswers && <small className="unsaved" role="status">Modifica non salvata</small>}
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
  const [recording, setRecording] = useState(false);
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
      <div className="heading-actions">
        <button type="button" disabled={running || scan.status !== 'done'} onClick={() => setRecording(true)}>Registra nella tabella</button>
        <button type="button" className="secondary danger" disabled={running} onClick={() => void remove()}>Elimina scansione</button></div></div>
    {recording && <RecordPanel key={scan.id} scan={scan} onClose={() => { setRecording(false); setRevision(value => value + 1); }} />}
    {error && <p role="alert" className="error">{error}</p>}
    {running && <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${progress}%` }} /></div>}
    <section>
      <div className="toolbar" role="group" aria-label="Filtro">
        {(['all', 'review', ...(scan.tableId ? ['student'] : []), 'error'] as Filter[]).map(value => <button key={value} type="button" className={filter === value ? 'small' : 'secondary small'} aria-pressed={filter === value} onClick={() => setFilter(value)}>
          {value === 'all' ? `Tutti (${scan.sheetCount})` : value === 'review' ? `Risposte da rivedere (${scan.reviewCount})` : value === 'student' ? `Studenti da confermare (${studentCount})` : `Illeggibili (${scan.errorCount})`}</button>)}
      </div>
      {!sheets.length ? <p className="muted-text">{running ? 'Nessun foglio ancora letto.' : 'Nessun foglio.'}</p>
        : <div className="table-scroll"><table className="sheet scan-table">
          <thead><tr><th>Pagina</th><th>Codice</th><th>Studente</th><th>Matricola</th><th>Risposte</th><th>Chiave</th><th>Punteggio</th><th>Stato</th></tr></thead>
          <tbody>{sheets.map(sheet => <Fragment key={sheet.id}>
            <tr className={`status-${sheet.status}${studentPending(sheet, scan) ? ' student-pending' : ''}${open === sheet.id ? ' open' : ''}`} onClick={() => setOpen(current => current === sheet.id ? null : sheet.id)}>
              <td>{sheet.page}</td><td className="code">{sheet.code ?? '—'}</td><td>{sheet.code === null ? '—' : studentName(sheet)}
                {sheet.studentMatch && <small className={`match match-${sheet.studentMatch}`}> {MATCH_LABELS[sheet.studentMatch]}</small>}</td>
              <td>{sheet.personal ? sheet.matricola ?? '' : sheet.studentMatch === 'new' ? newStudentData(sheet).matricola : sheet.student?.matricola ?? ''}</td><td><Answers answers={sheet.answers} answerKey={sheet.key} /></td>
              <td className="key">{sheet.key ?? ''}</td><td className="score">{sheet.score ?? '—'}</td>
              <td><button type="button" className="link-button" aria-expanded={open === sheet.id}>{sheetStatus(sheet, scan)}</button></td>
            </tr>
            {open === sheet.id && <tr className="review-row"><td colSpan={8}>
              <SheetReview key={sheet.id + (sheet.reviewedAnswers ?? '')} sheet={sheet} tableId={scan.tableId} onSaved={setScan} />
            </td></tr>}
          </Fragment>)}</tbody>
        </table></div>}
      <p className="hint">Fai clic su un foglio per vedere la griglia scansionata, l'annerimento di ogni casella e per confermare o correggere le risposte; nei fogli anonimi anche l'intestazione scritta a mano, per confermare o cambiare lo studente. Le lettere in verde sono giuste, in rosso sbagliate, in giallo da rivedere. «Da rivedere» (le risposte): la lettura delle caselle è incerta (per esempio due risposte annerite). «Da confermare» (lo studente): in un foglio anonimo il riconoscimento della scrittura non ha trovato uno studente della tabella con sufficiente sicurezza, o due fogli sembrano dello stesso studente; se lo studente non è nella tabella si sceglie «Nuovo studente».</p>
    </section>
  </>;
}
