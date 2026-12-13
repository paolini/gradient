import { useEffect, useState } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ColumnKind, MutationResult, RecordColumn, RecordPreview, RecordSummary } from './api';
import { message } from './common';
import { isNumberKind, isTextKind } from './columns';

const NONE = '';
const CREATE = '__create__';
const codeLabel = (code: number | null) => code !== null ? `Codice ${code}, ` : '';

type Choice = { field: RecordColumn['field']; target: string; name: string };

/** Registrazione dei risultati degli elaborati nella tabella del compito: colonne, anteprima e conferma. */
export default function RecordPanel({ examId }: { examId: string }) {
  const [preview, setPreview] = useState<RecordPreview | null>(null);
  const [columns, setColumns] = useState<{ id: string; name: string; kind: ColumnKind; formula: { root: number } | null }[]>([]);
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [students, setStudents] = useState<Record<string, { include: boolean; matricola: string; lastName: string; firstName: string }>>({});
  const [overwrite, setOverwrite] = useState(false);
  // Elaborati i cui dati anagrafici da aggiornare non si applicano (gli altri sì: indicati a mano).
  const [skipUpdates, setSkipUpdates] = useState<Set<string>>(new Set());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [summary, setSummary] = useState<RecordSummary | null>(null);

  const input = (list: Choice[]) => list.filter(choice => choice.target !== NONE).map(choice => choice.target === CREATE
    ? { field: choice.field, newName: choice.name } : { field: choice.field, columnId: choice.target });

  async function load(list: Choice[] | null) {
    setError('');
    try {
      const data = await graphql<{ examRecordPreview: RecordPreview }>(operations.examRecordPreview, { examId, columns: list ? input(list) : null });
      const result = data.examRecordPreview;
      setPreview(result);
      if (!list) {
        setChoices(result.columns.map(column => ({ field: column.field, target: column.columnId ?? CREATE, name: column.newName ?? column.label })));
        const tableColumns = await graphql<{ tableColumns: { id: string; name: string; kind: ColumnKind; formula: { root: number } | null }[] }>(operations.recordColumns, { tableId: result.tableId });
        setColumns(tableColumns.tableColumns);
      }
      setStudents(current => Object.fromEntries(result.entries.filter(entry => !entry.rowId).map(entry => [entry.submissionId,
        current[entry.submissionId] ?? { include: true, matricola: entry.matricola ?? '', lastName: entry.lastName, firstName: entry.firstName }])));
    } catch (failure) { setError(message(failure, 'Anteprima non riuscita.')); }
  }

  useEffect(() => { void load(null); }, [examId]);  // eslint-disable-line react-hooks/exhaustive-deps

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
        .map(([submissionId, student]) => ({ submissionId, matricola: student.matricola || null, lastName: student.lastName, firstName: student.firstName }));
      const data = await graphql<{ recordExamResults: MutationResult<{ summary: RecordSummary | null }> }>(operations.recordExamResults,
        { input: { examId, columns: input(choices), overwrite, newStudents,
          updateStudents: preview!.entries.filter(entry => entry.studentChanges.length && !skipUpdates.has(entry.submissionId)).map(entry => entry.submissionId) } });
      const result = requireSuccess(data.recordExamResults);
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
      <p className="hint">{preview.entries.length} elaborati da registrare{newEntries.length ? `, di cui ${newEntries.length} di studenti nuovi` : ''}; {writes} celle vuote da scrivere
        {differences.length ? `, ${differences.length} valori diversi da quelli già nella tabella` : ''}; {preview.skipped.length} elaborati esclusi.</p>
      {newEntries.length > 0 && <>
        <h3>Studenti da aggiungere alla tabella</h3>
        <table className="record-students"><thead><tr><th>Aggiungi</th><th>Codice</th><th>Matricola</th><th>Cognome</th><th>Nome</th></tr></thead>
          <tbody>{newEntries.map(entry => {
            const student = students[entry.submissionId];
            if (!student) return null;
            const update = (values: Partial<typeof student>) => setStudents(current => ({ ...current, [entry.submissionId]: { ...student, ...values } }));
            return <tr key={entry.submissionId}>
              <td><input type="checkbox" aria-label={`Aggiungi lo studente dell'elaborato ${entry.code ?? ''}`} checked={student.include} onChange={event => update({ include: event.target.checked })} /></td>
              <td>{entry.code ?? '—'}</td>
              <td><input aria-label="Matricola" value={student.matricola} onChange={event => update({ matricola: event.target.value })} maxLength={64} /></td>
              <td><input aria-label="Cognome" value={student.lastName} onChange={event => update({ lastName: event.target.value })} maxLength={200} /></td>
              <td><input aria-label="Nome" value={student.firstName} onChange={event => update({ firstName: event.target.value })} maxLength={200} /></td>
            </tr>;
          })}</tbody></table>
        <p className="hint">I dati sono quelli letti dalla scansione o inseriti negli elaborati: controllarli e correggerli prima di registrare. Gli studenti non spuntati non vengono registrati.</p>
      </>}
      {updateEntries.length > 0 && <>
        <h3>Dati anagrafici da aggiornare</h3>
        <ul className="record-differences">{updateEntries.map(entry => <li key={entry.submissionId}>
          <label className="check"><input type="checkbox" checked={!skipUpdates.has(entry.submissionId)} onChange={event => setSkipUpdates(current => {
            const next = new Set(current); if (event.target.checked) next.delete(entry.submissionId); else next.add(entry.submissionId); return next; })} />
            {codeLabel(entry.code)}{entry.lastName} {entry.firstName}: {entry.studentChanges.map((change, index) => <span key={change.field}>{index ? '; ' : ''}
              {CHANGE_LABELS[change.field]} {change.current ? <s>{change.current}</s> : <em>mancante</em>} → <strong>{change.value || '(vuoto)'}</strong></span>)}</label></li>)}</ul>
        <p className="hint">Indicati negli elaborati: si applicano alle righe della tabella quando registri, se spuntati.</p>
      </>}
      {differences.length > 0 && <>
        <h3>Valori diversi da quelli già nella tabella</h3>
        <ul className="record-differences">{differences.map(({ entry, item }) => <li key={entry.submissionId + item.field}>
          {codeLabel(entry.code)}{entry.lastName} {entry.firstName}: {fieldLabel(item.field)} <s>{item.current}</s> → <strong>{item.value}</strong></li>)}</ul>
        <label className="check"><input type="checkbox" checked={overwrite} onChange={event => setOverwrite(event.target.checked)} />
          Sovrascrivi i {differences.length} valori diversi <small>senza conferma restano quelli già nella tabella</small></label>
      </>}
      {preview.skipped.length > 0 && <details><summary>Elaborati esclusi ({preview.skipped.length})</summary>
        <ul>{preview.skipped.map(item => <li key={item.submissionId}>{item.code !== null ? `Codice ${item.code}` : 'Senza codice'}: {item.reason}</li>)}</ul></details>}
      <div className="form-actions">
        <button type="button" disabled={pending || (!preview.entries.length) || !choices.some(choice => choice.target !== NONE)} onClick={() => void record()}>Registra nella tabella</button>
      </div>
    </fieldset>
  </div>;
}
