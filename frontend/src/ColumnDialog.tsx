import { useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ColumnKind, GradeScale, GradeState, MutationResult, StudentRow, TableColumn } from './api';
import { message, Required, RequiredLegend } from './common';
import { isBuiltin, isNumberKind, isTextKind } from './columns';
import Dialog from './Dialog';
import FormulaEditor, { EMPTY, formulaInput, isComplete, treeFromFormula } from './FormulaEditor';
import type { FormulaTree, ValueType } from './FormulaEditor';

/** Tipi di colonna che possono essere calcolati, con il tipo del risultato della formula. */
const FORMULA_TYPES: Partial<Record<ColumnKind, ValueType>> = { GRADE: 'NUMBER', NUMBER: 'NUMBER', FLAG: 'BOOLEAN', TEXT: 'TEXT', CODE: 'TEXT' };

const CODE_LABEL = 'Codice: risposte, codici, sigle (spaziatura fissa)';
const GRADE_LABEL = 'Voto (anche punteggio di un esercizio)';
const DATE_LABEL = 'Data: giorno, mese e anno';
const NUMBER_LABEL = 'Numero: conteggi e altre quantità che non sono voti';

const MODIFIERS: [string, string][] = [['+', '+ (più)'], ['-', '− (meno)'], ['L', 'L (lode)'], ['R', 'R (rifiutato)'], ['C', 'C (congelato)']];

/** Stati proposti per le colonne voto, da aggiungere con un clic. */
const SUGGESTED_STATES: GradeState[] = [{ abbreviation: 'R', word: 'ritirato' }, { abbreviation: 'X', word: 'respinto' }, { abbreviation: 'A', word: 'assente' }];

/**
 * Crea una colonna (column assente) oppure ne modifica nome e scala, o il tipo fra testo, codice, voto e numero: fra testo
 * o codice e voto o numero le celle si convertono, e il server chiede conferma se la conversione perde qualcosa.
 * Le colonne voto, numero e flag possono essere calcolate, con una formula scelta alla creazione: columns e rows servono
 * all'editor della formula e alla sua anteprima.
 */
export default function ColumnDialog({ tableId, column, columns, rows, onSaved, onClose }: {
  tableId: string; column?: TableColumn; columns: TableColumn[]; rows: StudentRow[]; onSaved: (column: TableColumn) => void; onClose: () => void;
}) {
  const [computed, setComputed] = useState(Boolean(column?.formula));
  const [tree, setTree] = useState<FormulaTree>(() => treeFromFormula(column?.formula ?? null));
  const [name, setName] = useState(column?.name ?? '');
  const [kind, setKind] = useState<ColumnKind>(column?.kind ?? 'GRADE');
  const scale: GradeScale = column?.grade ?? { maximum: null, allowAboveMaximum: false, allowNegative: false, passThreshold: null, modifiers: [], states: [] };
  const [maximum, setMaximum] = useState(scale.maximum ?? '');
  const [threshold, setThreshold] = useState(scale.passThreshold ?? '');
  const [aboveMaximum, setAboveMaximum] = useState(scale.allowAboveMaximum);
  const [negative, setNegative] = useState(scale.allowNegative);
  const [modifiers, setModifiers] = useState<string[]>(scale.modifiers);
  const [states, setStates] = useState<GradeState[]>(scale.states);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  const fromText = Boolean(column && isTextKind(column.kind));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const calculated = computed && Boolean(FORMULA_TYPES[kind]);
    if (calculated && !isComplete(tree)) { setError('Completa la formula prima di salvare.'); return; }
    setPending(true); setError('');
    // Le colonne calcolate usano della scala soltanto massimo e sufficienza, per i colori.
    // Da testo a voto il server ricava la scala dai valori: massimo e sufficienza si impostano dopo.
    const grade = kind === 'GRADE' && !fromText ? {
      maximum: maximum.trim() || null, passThreshold: threshold.trim() || null,
      allowAboveMaximum: calculated ? false : aboveMaximum, allowNegative: calculated ? false : negative, modifiers: calculated ? [] : modifiers,
      states: calculated ? [] : states.map(state => ({ word: state.word.trim(), abbreviation: state.abbreviation.trim() })).filter(state => state.word || state.abbreviation),
    } : null;
    const formula = calculated ? formulaInput(tree) : null;
    try {
      let saved: TableColumn | null;
      if (column) {
        const input = { columnId: column.id, name, ...(grade ? { grade } : {}), ...(kind !== column.kind ? { kind } : {}), ...(formula && column.formula ? { formula } : {}) };
        let data = await graphql<{ updateColumn: MutationResult<{ column: TableColumn | null }> }>(operations.updateColumn, { input });
        const loss = data.updateColumn.errors.find(item => item.code === 'CONFIRMATION_REQUIRED');
        if (loss) {
          if (!window.confirm(`${loss.message}\n\nProcedere con la conversione?`)) return;
          data = await graphql<{ updateColumn: MutationResult<{ column: TableColumn | null }> }>(operations.updateColumn, { input: { ...input, confirm: true } });
        }
        saved = requireSuccess(data.updateColumn).column;
      } else {
        const data = await graphql<{ addColumn: MutationResult<{ column: TableColumn | null }> }>(operations.addColumn, {
          input: { tableId, kind, name, grade, formula },
        });
        saved = requireSuccess(data.addColumn).column;
      }
      if (!saved) throw new Error('Colonna non restituita dal server.');
      onSaved(saved);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  const setState = (index: number, change: Partial<GradeState>) => setStates(current => current.map((state, at) => at === index ? { ...state, ...change } : state));
  const known = new Set(states.flatMap(state => [state.word.trim().toLowerCase(), state.abbreviation.trim().toLowerCase()]));
  const suggestions = SUGGESTED_STATES.filter(state => !known.has(state.word) && !known.has(state.abbreviation.toLowerCase()));
  const toggle = (modifier: string) => setModifiers(current => current.includes(modifier) ? current.filter(item => item !== modifier) : [...current, modifier]);
  const formulaType = FORMULA_TYPES[kind];
  const calculated = computed && Boolean(formulaType);
  const convertible = Boolean(column && (isNumberKind(column.kind) || isTextKind(column.kind) || column.kind === 'DATE'));
  // Una data si converte soltanto da e verso testo e codice.
  const toDate = Boolean(column && kind === 'DATE' && column.kind !== 'DATE');
  const fromDate = Boolean(column && column.kind === 'DATE' && kind !== 'DATE');
  const crossing = Boolean(column && convertible && !toDate && !fromDate && isNumberKind(column.kind) !== isNumberKind(kind));
  return <Dialog title={column ? `Colonna «${column.name}»` : 'Nuova colonna'} wide={calculated} onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <RequiredLegend />
        <label><span>Nome<Required /></span><input value={name} onChange={event => setName(event.target.value)} required maxLength={100} autoFocus /></label>
        <p className="hint">Con «|» il nome si divide su più righe dell'intestazione e le colonne vicine con la stessa parte iniziale si raggruppano: «Voto|1», «Voto|2».</p>
        {!column && <label>Tipo<select value={kind} onChange={event => {
          const next = event.target.value as ColumnKind;
          if (FORMULA_TYPES[next] !== FORMULA_TYPES[kind]) setTree(EMPTY);  // la formula dipende dal tipo del risultato
          setKind(next);
        }}>
          <option value="GRADE">{GRADE_LABEL}</option>
          <option value="NUMBER">{NUMBER_LABEL}</option>
          <option value="FLAG">Flag: sì, no o vuoto (presente, consegna…)</option>
          <option value="TEXT">Testo</option>
          <option value="CODE">{CODE_LABEL}</option>
          <option value="DATE">{DATE_LABEL}</option>
        </select></label>}
        {convertible && <label>Tipo<select value={kind} onChange={event => setKind(event.target.value as ColumnKind)}>
          {column!.kind !== 'DATE' && <><option value="GRADE">{GRADE_LABEL}</option>
          <option value="NUMBER">{NUMBER_LABEL}</option></>}
          <option value="TEXT">Testo</option>
          <option value="CODE">{CODE_LABEL}</option>
          {!isNumberKind(column!.kind) && <option value="DATE">{DATE_LABEL}</option>}
        </select></label>}
        {toDate && <p className="hint">{column?.formula ? 'La formula si elimina e si fissano i valori calcolati ora. ' : ''}I testi che si leggono come date (16.7.2026, 16/7/2026, con il giorno prima del mese) si convertono, gli altri si cancellano. Se si perde qualcosa viene chiesta conferma.</p>}
        {fromDate && <p className="hint">Le date diventano testo, scritte come nella griglia (16.7.2026).</p>}
        {crossing && <p className="hint">{isTextKind(kind)
          ? `I valori diventano testo, con il punto come separatore decimale (7.5, 28+).${column?.formula ? ' La formula si elimina: restano i valori calcolati ora.' : ''}`
          : `${column?.formula ? 'La formula si elimina e si fissano i valori calcolati ora. ' : ''}I testi che si leggono come ${kind === 'GRADE' ? 'voti' : 'numeri'} si convertono, gli altri si cancellano.${kind === 'GRADE' ? ' Massimo e sufficienza si impostano dopo la conversione.' : ''}`}
          {' '}Se si perde qualcosa viene chiesta conferma.</p>}
        {!column && formulaType && <label className="check"><input type="checkbox" checked={computed} onChange={event => setComputed(event.target.checked)} />
          {' '}Calcolata con una formula dalle altre colonne (si sceglie soltanto alla creazione)</label>}
        {kind === 'GRADE' && !fromText && (!column || !isBuiltin(column)) && <>
          <div className="field-row">
            <label>Massimo<input value={maximum} onChange={event => setMaximum(event.target.value)} inputMode="decimal" /></label>
            <label>Sufficienza<input value={threshold} onChange={event => setThreshold(event.target.value)} inputMode="decimal" /></label>
          </div>
          {!calculated && <>
          <div className="checks">
            <label className="check"><input type="checkbox" checked={aboveMaximum} onChange={event => setAboveMaximum(event.target.checked)} /> Ammetti valori sopra il massimo</label>
            <label className="check"><input type="checkbox" checked={negative} onChange={event => setNegative(event.target.checked)} /> Ammetti valori negativi</label>
          </div>
          <fieldset className="checks"><legend>Modificatori ammessi</legend>
            {MODIFIERS.map(([value, label]) => <label key={value} className="check"><input type="checkbox" checked={modifiers.includes(value)} onChange={() => toggle(value)} /> {label}</label>)}
            <p className="hint">Un voto rifiutato (22R) o congelato (17C) resta nella cella, ma nei calcoli vale come una cella vuota.</p>
          </fieldset>
          <fieldset className="grade-states"><legend>Stati al posto del voto</legend>
            {states.map((state, index) => <div key={index} className="field-row">
              <label>Abbreviazione<input value={state.abbreviation} onChange={event => setState(index, { abbreviation: event.target.value })} maxLength={8} required /></label>
              <label>Parola<input value={state.word} onChange={event => setState(index, { word: event.target.value })} maxLength={40} required /></label>
              <button type="button" className="secondary small" onClick={() => setStates(current => current.filter((_, at) => at !== index))} aria-label={`Togli lo stato ${state.word}`}>Togli</button>
            </div>)}
            <div className="actions">
              {suggestions.map(state => <button key={state.word} type="button" className="secondary small" onClick={() => setStates(current => [...current, state])}>+ {state.abbreviation} ({state.word})</button>)}
              <button type="button" className="secondary small" onClick={() => setStates(current => [...current, { abbreviation: '', word: '' }])}>+ Altro stato</button>
            </div>
            <p className="hint">Uno stato, come «ritirato», si scrive nella cella al posto del voto, con l'abbreviazione o la parola; la griglia mostra l'abbreviazione. Nei calcoli vale come una cella vuota.</p>
          </fieldset>
          </>}
        </>}
        {calculated && <fieldset><legend>Formula</legend>
          <FormulaEditor tableId={tableId} columnId={column?.id} columns={columns} rows={rows} tree={tree} type={formulaType!} onChange={setTree} />
        </fieldset>}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>{column ? 'Salva' : 'Aggiungi colonna'}</button></div>
      </fieldset>
    </form>
  </Dialog>;
}
