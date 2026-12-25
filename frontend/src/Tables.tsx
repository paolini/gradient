import { useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { CourseTable, Exam, MutationResult } from './api';
import { message, Required, RequiredLegend } from './common';

/** Nome, data e luogo di una prova: nuova nel corso oppure, con table, da modificare. */
export function TableForm({ courseId, table, onSaved }: { courseId: string; table?: CourseTable; onSaved: (table: CourseTable) => void }) {
  const [name, setName] = useState(table?.name ?? '');
  const [date, setDate] = useState(table?.date ?? '');
  const [location, setLocation] = useState(table?.location ?? '');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    const values = { name, date: date || null, location: location || null };
    try {
      type Result = MutationResult<{ table: CourseTable | null }>;
      const result = requireSuccess(table
        ? (await graphql<{ updateTable: Result }>(operations.updateTable, { input: { id: table.id, ...values } })).updateTable
        : (await graphql<{ createTable: Result }>(operations.createTable, { input: { courseId, ...values } })).createTable);
      if (!result.table) throw new Error('Prova non restituita dal server.');
      onSaved(result.table);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <RequiredLegend />
      <label><span>Nome della prova<Required /></span><input value={name} onChange={event => setName(event.target.value)} required maxLength={200} autoFocus /></label>
      <label>Data<input type="date" value={date} onChange={event => setDate(event.target.value)} min="1000-01-01" max="9999-12-31" /></label>
      <label>Luogo<input value={location} onChange={event => setLocation(event.target.value)} maxLength={200} /></label>
      {table && <p className="hint">La data vale per tutti i compiti della prova ed è stampata sui loro fogli.</p>}
      <div className="dialog-actions"><button>{table ? 'Salva' : 'Crea prova'}</button></div>
    </fieldset>
  </form>;
}

/** Nuovo compito di una prova, che all'inizio ne propone il nome come titolo. */
export function ExamForm({ table, onCreated }: { table: CourseTable; onCreated: (exam: Exam) => void }) {
  const [title, setTitle] = useState(table.name);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try {
      const data = await graphql<{ createExam: MutationResult<{ exam: Exam | null }> }>(operations.createExam, { input: { tableId: table.id, title } });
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
      <p className="hint">Il titolo è stampato sui fogli. Puoi preparare il compito anche prima di importare gli iscritti nella prova «{table.name}».</p>
      <div className="dialog-actions"><button>Crea compito</button></div>
    </fieldset>
  </form>;
}
