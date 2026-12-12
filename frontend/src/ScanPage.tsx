import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ColumnKind, ExamScan, MutationResult, ScanRecordColumn, ScanRecordPreview, ScanRecordSummary, ScanSheet } from './api';
import Dialog from './Dialog';
import { scanStatusText } from './ExamPage';
import { LoadError, NotFound, examHref, formatDateTime, message } from './common';
import { isNumberKind, isTextKind } from './columns';

type Filter = 'all' | 'review' | 'error';

const STATUS_LABELS: Record<ScanSheet['status'], string> = { ok: 'letto', review: 'da rivedere', reviewed: 'rivisto', error: 'illeggibile' };
const QUESTION_LABELS: Record<string, string> = {
  answered: 'risposta', corrected: 'correzione complementare', cancelled: 'annullata', blank: 'vuota', multiple: 'più caselle', uncertain: 'segno incerto',
};

type Student = { id: string; matricola: string | null; lastName: string; firstName: string };

const MATCH_LABELS: Record<NonNullable<ScanSheet['studentMatch']>, string> = { auto: 'riconosciuto', review: 'da confermare', manual: 'scelto a mano', new: 'nuovo studente' };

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
  const data = sheet.studentUpdate ?? sheet.student;
  return `${data.lastName} ${data.firstName}`.trim();
}

/** Dati da aggiornare indicati sul foglio e diversi da quelli attuali della tabella. */
const updatePending = (sheet: ScanSheet) => !!sheet.studentUpdate && !!sheet.student && (sheet.studentUpdate.lastName !== sheet.student.lastName
  || sheet.studentUpdate.firstName !== sheet.student.firstName || (sheet.studentUpdate.matricola ?? null) !== (sheet.student.matricola ?? null));

/** Matricola nell'elenco: quella da aggiornare nella tabella, se indicata sul foglio. */
function studentMatricola(sheet: ScanSheet) {
  if (sheet.personal) return sheet.matricola ?? '';
  if (sheet.studentMatch === 'new') return newStudentData(sheet).matricola;
  return sheet.studentUpdate ? sheet.studentUpdate.matricola ?? '' : sheet.student?.matricola ?? '';
}

const NEW = '__new__';

type Choice = { field: ScanRecordColumn['field']; target: string; name: string };
const NONE = '';
const CREATE = '__create__';

/** Registrazione dei risultati nella tabella del compito: colonne, anteprima e conferma. */
function RecordPanel({ scan }: { scan: ExamScan }) {
  const [preview, setPreview] = useState<ScanRecordPreview | null>(null);
  const [columns, setColumns] = useState<{ id: string; name: string; kind: ColumnKind; formula: { root: number } | null }[]>([]);
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [students, setStudents] = useState<Record<string, { include: boolean; matricola: string; lastName: string; firstName: string }>>({});
  const [overwrite, setOverwrite] = useState(false);
  // Fogli i cui dati anagrafici da aggiornare non si applicano (gli altri sì: indicati a mano sul foglio).
  const [skipUpdates, setSkipUpdates] = useState<Set<string>>(new Set());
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
        const tableColumns = await graphql<{ tableColumns: { id: string; name: string; kind: ColumnKind; formula: { root: number } | null }[] }>(operations.recordColumns, { tableId: result.tableId });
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
        { input: { scanId: scan.id, columns: input(choices), overwrite, newStudents,
          updateStudents: preview!.entries.filter(entry => entry.studentChanges.length && !skipUpdates.has(entry.sheetId)).map(entry => entry.sheetId) } });
      const result = requireSuccess(data.recordScanResults);
      setSummary(result.summary);
      setOverwrite(false);
      const tableColumns = await graphql<{ tableColumns: { id: string; name: string; kind: ColumnKind; formula: { root: number } | null }[] }>(operations.recordColumns, { tableId: preview!.tableId });
      setColumns(tableColumns.tableColumns);
      setStudents({});
      await load(null);
    } catch (failure) { setError(message(failure, 'Registrazione non riuscita.')); }
    finally { setPending(false); }
  }

  if (!preview || !choices) return <div className="record-panel">{error ? <p role="alert" className="error">{error}</p> : <p role="status">Preparazione dell'anteprima…</p>}</div>;
  const labels = Object.fromEntries(preview.columns.map(column => [column.field, column.label])) as Record<string, string>;
  const differences = preview.entries.flatMap(entry => entry.values.filter(item => item.status === 'different').map(item => ({ entry, item })));
  const writes = preview.entries.reduce((total, entry) => total + entry.values.filter(item => item.status === 'new').length, 0);
  const newEntries = preview.entries.filter(entry => !entry.rowId);
  const updateEntries = preview.entries.filter(entry => entry.studentChanges.length > 0);
  const CHANGE_LABELS = { matricola: 'matricola', lastName: 'cognome', firstName: 'nome' } as const;
  const fieldLabel = (field: string) => labels[field] ?? choices.find(choice => choice.field === field)?.name ?? field;
  const allFields: { field: Choice['field']; label: string; kind: 'CODE' | 'GRADE' | 'NUMBER' }[] = [
    { field: 'CODE', label: 'Codice', kind: 'CODE' }, { field: 'ANSWERS', label: 'Risposte', kind: 'CODE' }, { field: 'KEY', label: 'Risposte attese', kind: 'CODE' },
    { field: 'SCORE', label: 'Punteggio', kind: 'GRADE' }, { field: 'CORRECT', label: 'Esatte', kind: 'NUMBER' }, { field: 'WRONG', label: 'Sbagliate', kind: 'NUMBER' }, { field: 'BLANK', label: 'Vuote', kind: 'NUMBER' }];

  return <div className="record-panel">
    <p className="hint">Scegli in quali colonne della tabella registrare ogni dato e controlla l'anteprima: la tabella cambia soltanto con il pulsante «Registra nella tabella» in fondo.</p>
    {error && <p role="alert" className="error">{error}</p>}
    {summary && <p role="status" className="notice">Registrato: {summary.written} celle scritte{summary.overwritten ? ` (${summary.overwritten} sovrascritte)` : ''}
      {summary.addedStudents ? `, ${summary.addedStudents} studenti aggiunti` : ''}{summary.createdColumns ? `, ${summary.createdColumns} colonne create` : ''}
      {summary.kept ? `, ${summary.kept} valori diversi lasciati invariati` : ''}{summary.updatedStudents ? `, dati anagrafici aggiornati per ${summary.updatedStudents} studenti` : ''}.</p>}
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
              {columns.filter(column => !column.formula).filter(column => kind === 'CODE' ? isTextKind(column.kind) : kind === 'NUMBER' ? isNumberKind(column.kind) : column.kind === kind).map(column => <option key={column.id} value={column.id}>{column.name}</option>)}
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
      {updateEntries.length > 0 && <>
        <h3>Dati anagrafici da aggiornare</h3>
        <ul className="record-differences">{updateEntries.map(entry => <li key={entry.sheetId}>
          <label className="check"><input type="checkbox" checked={!skipUpdates.has(entry.sheetId)} onChange={event => setSkipUpdates(current => {
            const next = new Set(current); if (event.target.checked) next.delete(entry.sheetId); else next.add(entry.sheetId); return next; })} />
            Pagina {entry.page}, {entry.lastName} {entry.firstName}: {entry.studentChanges.map((change, index) => <span key={change.field}>{index ? '; ' : ''}
              {CHANGE_LABELS[change.field]} {change.current ? <s>{change.current}</s> : <em>mancante</em>} → <strong>{change.value || '(vuoto)'}</strong></span>)}</label></li>)}</ul>
        <p className="hint">Indicati sui fogli: si applicano alle righe della tabella quando registri, se spuntati.</p>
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
  </div>;
}

type NewStudent = { matricola: string; lastName: string; firstName: string };

/** Intestazione scritta a mano e scelta dello studente della tabella per un foglio anonimo. */
function StudentFields({ sheet, students, rowId, onRowId, newStudent, onNewStudent, update, onUpdate, disabled }: {
  sheet: ScanSheet; students: Student[] | null; rowId: string; onRowId: (value: string) => void;
  newStudent: NewStudent; onNewStudent: (value: NewStudent) => void; update: NewStudent | null; onUpdate: (value: NewStudent | null) => void; disabled: boolean;
}) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let active = true;
    graphql<{ scanSheetHeaderImage: string | null }>(operations.scanSheetHeaderImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetHeaderImage); }, () => { if (active) setImage(null); });
    return () => { active = false; };
  }, [sheet.id]);
  const same = rowId === NEW ? (students ?? []).find(student => student.matricola && student.matricola === newStudent.matricola.trim()) : undefined;
  const chosen = rowId && rowId !== NEW ? (students ?? []).find(student => student.id === rowId) : undefined;
  const taken = chosen && update ? (students ?? []).find(student => student.id !== chosen.id && student.matricola && student.matricola === update.matricola.trim()) : undefined;

  return <div className="student-choice">
    {image === undefined ? <p role="status">Caricamento dell'intestazione…</p>
      : image ? <img alt={`Intestazione del foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
      : <p className="muted-text">Intestazione non disponibile.</p>}
    {sheet.handwriting && <p className="hint">Letto: {sheet.handwriting.lastName || '—'} · {sheet.handwriting.firstName || '—'} · {sheet.handwriting.matricola || '—'}
      {sheet.matchMargin !== null && ` · scarto dal secondo candidato ${sheet.matchMargin.toLocaleString('it')}`}</p>}
    <label>Studente{sheet.studentToConfirm && <small className="match match-review"> da confermare</small>}
      <select value={rowId} disabled={!students || disabled} onChange={event => onRowId(event.target.value)}>
        <option value="">Nessuno</option>
        <option value={NEW}>Nuovo studente, da aggiungere alla tabella</option>
        {(students ?? []).map(student => <option key={student.id} value={student.id}>{student.lastName} {student.firstName}{student.matricola ? ` · ${student.matricola}` : ''}</option>)}
      </select></label>
    {rowId === NEW && <>
      <div className="new-student">
        <label>Cognome<input value={newStudent.lastName} maxLength={200} disabled={disabled} onChange={event => onNewStudent({ ...newStudent, lastName: event.target.value })} /></label>
        <label>Nome<input value={newStudent.firstName} maxLength={200} disabled={disabled} onChange={event => onNewStudent({ ...newStudent, firstName: event.target.value })} /></label>
        <label>Matricola<input value={newStudent.matricola} maxLength={64} inputMode="numeric" disabled={disabled} onChange={event => onNewStudent({ ...newStudent, matricola: event.target.value })} /></label>
      </div>
      {same ? <p className="hint warning">La matricola è già nella tabella, di {same.lastName} {same.firstName}: se è lo stesso studente sceglierlo dall'elenco.</p>
        : <p className="hint">Dati letti dalla scrittura, da correggere guardando l'intestazione.</p>}
    </>}
    {chosen && !update && <p className="hint">Nella tabella: {chosen.lastName} {chosen.firstName} · {chosen.matricola ?? 'matricola mancante'}{' '}
      <button type="button" className="link-button" disabled={disabled}
        onClick={() => onUpdate({
          // Matricola mancante nella tabella: si propone quella letta sul foglio, da controllare.
          matricola: chosen.matricola ?? (sheet.handwriting?.matricola ?? '').replace(/\D/g, ''), lastName: chosen.lastName, firstName: chosen.firstName,
        })}>Aggiorna i dati nella tabella</button></p>}
    {chosen && update && <>
      <p className="hint">Dati da aggiornare nella tabella, per esempio una matricola mancante o un nome sbagliato:{' '}
        <button type="button" className="link-button" disabled={disabled} onClick={() => onUpdate(null)}>Non aggiornare</button></p>
      <div className="new-student">
        <label>Cognome<input value={update.lastName} maxLength={200} disabled={disabled} onChange={event => onUpdate({ ...update, lastName: event.target.value })} /></label>
        <label>Nome<input value={update.firstName} maxLength={200} disabled={disabled} onChange={event => onUpdate({ ...update, firstName: event.target.value })} /></label>
        <label>Matricola<input value={update.matricola} maxLength={64} inputMode="numeric" disabled={disabled} onChange={event => onUpdate({ ...update, matricola: event.target.value })} /></label>
      </div>
      {taken ? <p className="hint warning">La matricola è già di {taken.lastName} {taken.firstName} nella tabella.</p>
        : <p className="hint">Nella tabella: {chosen.lastName} {chosen.firstName} · {chosen.matricola ?? 'matricola mancante'}.{!chosen.matricola && sheet.handwriting?.matricola ? ' La matricola proposta è quella letta sul foglio: controllala sull\'intestazione.' : ''} La riga cambia soltanto con «Registra nella tabella», confermando l'aggiornamento.</p>}
    </>}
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

/** Revisione di un foglio: studente (codici anonimi) e risposte, confermati insieme. */
function SheetReview({ sheet, tableId, onSaved, onClose, onDirty }: {
  sheet: ScanSheet; tableId: string | null; onSaved: (scan: ExamScan) => void; onClose: () => void; onDirty: (dirty: boolean) => void;
}) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  const [students, setStudents] = useState<Student[] | null>(null);
  const withStudent = tableId !== null && !sheet.personal && sheet.code !== null;
  const withAnswers = sheet.code !== null && sheet.key !== null;
  const savedAnswers = sheet.reviewedAnswers ?? (sheet.readAnswers ?? '').replace(/[*?]/g, '');
  const savedRowId = sheet.studentMatch === 'new' ? NEW : sheet.student?.rowId ?? '';
  const savedNew = newStudentData(sheet);
  const [answers, setAnswers] = useState(savedAnswers);
  const [rowId, setRowId] = useState(savedRowId);
  const [newStudent, setNewStudent] = useState<NewStudent>(savedNew);
  const savedUpdate: NewStudent | null = sheet.studentUpdate ? { ...sheet.studentUpdate, matricola: sheet.studentUpdate.matricola ?? '' } : null;
  const [update, setUpdate] = useState<NewStudent | null>(savedUpdate);
  const sameData = (a: NewStudent | null, b: NewStudent | null) => a === b || (!!a && !!b && a.lastName === b.lastName && a.firstName === b.firstName && a.matricola.trim() === b.matricola.trim());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  const answersChanged = withAnswers && answers !== savedAnswers;
  const studentChanged = withStudent && (rowId !== savedRowId || (rowId === NEW && (sheet.studentMatch !== 'new'
    || newStudent.lastName !== savedNew.lastName || newStudent.firstName !== savedNew.firstName || newStudent.matricola !== savedNew.matricola))
    || (rowId !== NEW && rowId !== '' && !sameData(update, rowId === savedRowId ? savedUpdate : null)));
  useEffect(() => { onDirty(answersChanged || studentChanged); }, [answersChanged, studentChanged, onDirty]);
  const sendAnswers = withAnswers && (sheet.answersToReview || answersChanged);
  const sendStudent = withStudent && (sheet.studentToConfirm || studentChanged);

  useEffect(() => {
    let active = true;
    graphql<{ scanSheetImage: string | null }>(operations.scanSheetImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetImage); }, () => { if (active) setImage(null); });
    if (withStudent && tableId) graphql<{ studentRows: Student[] }>(operations.scanStudents, { tableId }).then(
      data => { if (active) setStudents([...data.studentRows].sort((a, b) => `${a.lastName} ${a.firstName}`.localeCompare(`${b.lastName} ${b.firstName}`, 'it'))); },
      failure => { if (active) setError(message(failure, 'Caricamento degli studenti non riuscito.')); });
    return () => { active = false; };
  }, [sheet.id, tableId, withStudent]);

  async function send(operation: 'confirmScanSheet' | 'reviewScanSheet' | 'assignScanSheetStudent', input: Record<string, unknown>, close: boolean) {
    setPending(true); setError('');
    try {
      const data = await graphql<Record<string, MutationResult<{ scan: ExamScan | null }>>>(operations[operation], { input: { id: sheet.id, ...input } });
      const result = requireSuccess(data[operation]);
      if (!result.scan) throw new Error('Scansione non restituita dal server.');
      onSaved(result.scan);
      if (close) onClose();
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  function confirm() {
    if (!sendAnswers && !sendStudent) { onClose(); return; }
    const input: Record<string, unknown> = {};
    if (sendAnswers) input.answers = answers;
    if (sendStudent) input.student = rowId === NEW
      ? { new: true, newStudent: { ...newStudent, matricola: newStudent.matricola.trim() || null } }
      : { rowId: rowId || null, ...(rowId ? { update: update ? { ...update, matricola: update.matricola.trim() || null } : null } : {}) };
    void send('confirmScanSheet', input, true);
  }

  const notes: string[] = [];
  if (sheet.answersToReview) notes.push('Controlla le risposte: la lettura di alcune caselle è incerta (righe in giallo nell\'elenco delle domande). Correggi le lettere nel campo «Risposte», una per domanda, «-» per la vuota.');
  if (sheet.studentToConfirm) notes.push(sheet.student
    ? 'Controlla se il nome scritto nell\'intestazione corrisponde allo studente proposto. Se non è lui, sceglilo dall\'elenco; se non è nella tabella, scegli «Nuovo studente» e correggi cognome, nome e matricola.'
    : 'Scegli dall\'elenco lo studente che ha scritto l\'intestazione; se non è nella tabella, scegli «Nuovo studente» e correggi cognome, nome e matricola.');
  if (!notes.length && sheet.status !== 'error') notes.push(withStudent
    ? 'Il foglio non richiede revisioni, ma puoi comunque correggere lo studente e le risposte guardando la scansione.'
    : 'Il foglio non richiede revisioni, ma puoi comunque correggere le risposte guardando la scansione.');

  return <div className="sheet-review">
    <div className="sheet-image">
      {image === undefined ? <p role="status">Caricamento dell'immagine…</p>
        : image ? <img alt={`Foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
        : <p className="muted-text">Immagine non disponibile.</p>}
    </div>
    <form className="sheet-details" onSubmit={event => { event.preventDefault(); confirm(); }}>
      <div className={sheet.status === 'review' ? 'review-notes pending' : 'review-notes'}>
        {notes.map((note, index) => <p key={index}>{note}</p>)}
        {withAnswers && <p className="muted-text">«Conferma» salva la revisione di questo foglio nella scansione. La tabella non cambia finché non premi «Registra nella tabella», che mostra un riepilogo da confermare.</p>}
      </div>
      {withStudent && <StudentFields sheet={sheet} students={students} rowId={rowId}
        onRowId={value => { setRowId(value); setUpdate(value === savedRowId ? savedUpdate : null); }}
        newStudent={newStudent} onNewStudent={setNewStudent} update={update} onUpdate={setUpdate} disabled={pending} />}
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
      {withAnswers && <label>Risposte{sheet.answersToReview && <small className="match match-review"> da rivedere</small>} <small>una lettera per domanda, «-» per la vuota</small>
        <input className="answers-input" value={answers} disabled={pending} onChange={event => setAnswers(event.target.value.toUpperCase())} maxLength={sheet.key!.length} spellCheck={false} />
      </label>}
      {error && <p role="alert" className="error">{error}</p>}
      <div className="form-actions">
        {withStudent && (sheet.studentMatch === 'manual' || sheet.studentMatch === 'new') && sheet.handwriting && <button type="button" className="secondary" disabled={pending}
          onClick={() => void send('assignScanSheetStudent', { automatic: true }, false)}>Torna al riconoscimento</button>}
        {sheet.reviewedAnswers && <button type="button" className="secondary" disabled={pending} onClick={() => void send('reviewScanSheet', { answers: null }, false)}>Torna alla lettura ottica</button>}
        {(answersChanged || studentChanged) && <small className="unsaved" role="status">Modifiche non salvate</small>}
        {(withAnswers || withStudent) && <button disabled={pending || (sendAnswers && answers.length !== sheet.key!.length) || (sendStudent && !students)}>Conferma</button>}
      </div>
    </form>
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
  // Modifiche non salvate nel foglio aperto: chiudere o passare a un altro foglio chiede conferma.
  const dirty = useRef(false);
  const onDirty = useCallback((value: boolean) => { dirty.current = value; }, []);
  const show = useCallback((id: string | null) => {
    if (dirty.current && !window.confirm('Chiudere senza salvare le modifiche?')) return;
    dirty.current = false;
    setOpen(id);
  }, []);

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
  // Frecce: fogli dell'elenco filtrato prima e dopo quello aperto, anche se questo non vi compare più.
  const current = (scan.sheets ?? []).find(sheet => sheet.id === open) ?? null;
  const previous = current ? [...sheets].reverse().find(sheet => sheet.page < current.page) ?? null : null;
  const following = current ? sheets.find(sheet => sheet.page > current.page) ?? null : null;
  return <>
    {back}
    <div className="page-heading"><div><h1>{scan.filename}</h1><p>Caricata il {formatDateTime(scan.createdAt)} · {scanStatusText(scan)}</p></div>
      <div className="heading-actions">
        <button type="button" disabled={running || scan.status !== 'done'} onClick={() => setRecording(true)}>Registra nella tabella…</button>
        <button type="button" className="secondary danger" disabled={running} onClick={() => void remove()}>Elimina scansione</button></div></div>
    {recording && <Dialog large title="Registra nella tabella" onClose={() => { setRecording(false); setRevision(value => value + 1); }}>
      <RecordPanel key={scan.id} scan={scan} />
    </Dialog>}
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
            <tr className={`status-${sheet.status}${open === sheet.id ? ' open' : ''}`} onClick={() => show(sheet.id)}>
              <td>{sheet.page}</td><td className="code">{sheet.code ?? '—'}</td><td>{sheet.code === null ? '—' : studentName(sheet)}
                {sheet.studentMatch && <small className={`match match-${sheet.studentMatch}`}> {MATCH_LABELS[sheet.studentMatch]}</small>}</td>
              <td>{studentMatricola(sheet)}{updatePending(sheet) && <small className="match match-review" title="Dati indicati sul foglio: entrano nella tabella con «Registra nella tabella»"> da registrare</small>}</td><td><Answers answers={sheet.answers} answerKey={sheet.key} /></td>
              <td className="key">{sheet.key ?? ''}</td><td className="score">{sheet.score ?? '—'}</td>
              <td><button type="button" className="link-button" aria-haspopup="dialog">{STATUS_LABELS[sheet.status]}</button></td>
            </tr>
          </Fragment>)}</tbody>
        </table></div>}
      <p className="hint">Fai clic su un foglio per aprirlo in una finestra, vedere la scansione e rivederlo; le frecce passano agli altri fogli dell'elenco: risposte e, nei codici anonimi, studente. «Da rivedere» indica una lettura incerta delle caselle o uno studente da confermare. Le lettere in verde sono giuste, in rosso sbagliate, in giallo da rivedere. Le revisioni modificano soltanto la scansione: la tabella cambia con «Registra nella tabella».</p>
    </section>
    {current && <Dialog large closeOnBackdrop onClose={() => show(null)}
      title={`Pagina ${current.page}${current.code !== null ? ` · codice ${current.code}` : ''} · ${STATUS_LABELS[current.status]}`}
      actions={<div className="sheet-nav">
        <button type="button" className="secondary small" disabled={!previous} onClick={() => previous && show(previous.id)}
          title={previous ? `Pagina ${previous.page}` : undefined}>‹ Precedente</button>
        <button type="button" className="secondary small" disabled={!following} onClick={() => following && show(following.id)}
          title={following ? `Pagina ${following.page}` : undefined}>Successivo ›</button>
      </div>}>
      <SheetReview key={[current.id, current.reviewedAnswers, current.studentMatch, current.student?.rowId, JSON.stringify(current.newStudent), JSON.stringify(current.studentUpdate)].join('|')}
        sheet={current} tableId={scan.tableId} onSaved={setScan} onDirty={onDirty} onClose={() => { dirty.current = false; setOpen(null); }} />
    </Dialog>}
  </>;
}
