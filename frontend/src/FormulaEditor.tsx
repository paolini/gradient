import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { graphql, operations } from './api';
import type { ColumnKind, Formula, FormulaFunction, FormulaPreview, FormulaValueType, LinkableTable, StudentRow, TableColumn } from './api';
import { message } from './common';
import { studentName } from './columns';

/** Albero della formula nell'editor: a differenza di quello salvato ammette caselle vuote. */
export type FormulaTree =
  | { t: 'empty' }
  | { t: 'col'; id: string }
  | { t: 'num'; text: string }
  | { t: 'bool'; value: boolean }
  | { t: 'text'; text: string }
  | { t: 'fn'; key: string; args: FormulaTree[] };

/** Tipo di un elemento della formula: numero, sì/no, testo o data (soltanto colonne; nessuna formula dà una data). */
export type ValueType = 'NUMBER' | 'BOOLEAN' | 'TEXT' | 'DATE';
type Wanted = ValueType | 'ANY';

export const EMPTY: FormulaTree = { t: 'empty' };
const NUMBER = /^-?\d+([.,]\d+)?$/;
/** Che cosa scegliere in una casella vuota, secondo il tipo richiesto. */
const CHOICES: Record<ValueType, string> = { NUMBER: 'Scegli un numero', BOOLEAN: 'Scegli una condizione', TEXT: 'Scegli un testo', DATE: 'Scegli una data' };
const CHOICE_HINTS: Record<ValueType, string> = {
  NUMBER: 'Una colonna voto o numero, un numero fisso o una funzione che dà un numero',
  BOOLEAN: 'Un confronto, una colonna sì/no o una funzione che dà sì o no',
  TEXT: 'Una colonna di testo, un testo fisso o una funzione che dà un testo',
  DATE: 'Una colonna data',
};

export const COLUMN_TYPES: Partial<Record<ColumnKind, ValueType>> = {
  GRADE: 'NUMBER', NUMBER: 'NUMBER', FLAG: 'BOOLEAN', DSA: 'BOOLEAN', DIS: 'BOOLEAN',
  TEXT: 'TEXT', CODE: 'TEXT', MATRICOLA: 'TEXT', LAST_NAME: 'TEXT', FIRST_NAME: 'TEXT', EMAIL: 'TEXT', DATE: 'DATE',
};

export function treeFromFormula(formula: Formula | null): FormulaTree {
  if (!formula) return EMPTY;
  const build = (index: number): FormulaTree => {
    const node = formula.nodes[index];
    if (node.column) return { t: 'col', id: node.column };
    if (node.number != null) return { t: 'num', text: node.number.replace('.', ',') };
    if (node.boolean != null) return { t: 'bool', value: node.boolean };
    if (node.text != null) return { t: 'text', text: node.text };
    return { t: 'fn', key: node.function ?? '', args: node.args.map(build) };
  };
  return build(formula.root);
}

export function isComplete(tree: FormulaTree): boolean {
  if (tree.t === 'empty') return false;
  if (tree.t === 'num') return NUMBER.test(tree.text.trim());
  if (tree.t === 'text') return tree.text !== '';
  if (tree.t === 'fn') return tree.args.every(isComplete);
  return true;
}

/** Lista piatta del contratto GraphQL; soltanto per alberi completi. */
export function formulaInput(tree: FormulaTree) {
  const nodes: { column?: string; number?: string; boolean?: boolean; text?: string; function?: string; args?: number[] }[] = [];
  const add = (node: FormulaTree): number => {
    const index = nodes.length;
    nodes.push({});
    if (node.t === 'col') nodes[index] = { column: node.id };
    else if (node.t === 'num') nodes[index] = { number: node.text.trim().replace(',', '.') };
    else if (node.t === 'bool') nodes[index] = { boolean: node.value };
    else if (node.t === 'text') nodes[index] = { text: node.text };  // gli spazi contano, per esempio nei separatori
    else if (node.t === 'fn') nodes[index] = { function: node.key, args: node.args.map(add) };
    return index;
  };
  return { root: add(tree), nodes };
}

/** Tipo di un elemento: wanted risolve le funzioni come «Se», che hanno il tipo del contesto. */
function typeOf(node: FormulaTree, context: Context, wanted: Wanted): Wanted {
  switch (node.t) {
    case 'empty': return wanted;
    case 'col': return COLUMN_TYPES[context.kinds.get(node.id) ?? 'TEXT'] ?? 'TEXT';
    case 'num': return 'NUMBER';
    case 'bool': return 'BOOLEAN';
    case 'text': return 'TEXT';
  }
  const fn = context.byKey.get(node.key);
  if (!fn) return wanted;
  if (fn.resultType !== 'SAME') return fn.resultType as ValueType;
  if (wanted !== 'ANY') return wanted;
  const branch = node.args.slice(node.key === 'if' ? 1 : 0).map(arg => typeOf(arg, context, 'ANY')).find(type => type !== 'ANY');
  return branch ?? 'ANY';
}

/** Tipo atteso dall'argomento index di una funzione che deve dare wanted. */
function argType(fn: FormulaFunction, index: number, node: FormulaTree & { t: 'fn' }, context: Context, wanted: Wanted): Wanted {
  const type = fn.argTypes[fn.maxArgs === null ? 0 : index] ?? 'ANY';
  if (type === 'SAME') return typeOf(node, context, wanted);
  return type as Wanted;
}

function fits(type: FormulaValueType | ValueType, wanted: Wanted): boolean {
  return wanted === 'ANY' || type === 'SAME' || type === wanted;
}

function references(formula: Formula | null): string[] {
  return formula ? formula.nodes.map(node => node.column).filter(Boolean) as string[] : [];
}

/** Colonne utilizzabili nella formula di columnId: tutte quelle con un tipo, esclusa la colonna e chi ne dipende. */
function usableColumns(columns: TableColumn[], columnId: string | undefined): TableColumn[] {
  const blocked = new Set<string>();
  if (columnId) {
    blocked.add(columnId);
    let grown = true;
    while (grown) {
      grown = false;
      for (const column of columns) {
        if (!blocked.has(column.id) && references(column.formula).some(id => blocked.has(id))) { blocked.add(column.id); grown = true; }
      }
    }
  }
  return columns.filter(column => COLUMN_TYPES[column.kind] && !blocked.has(column.id));
}

function columnNames(columns: TableColumn[], linked: LinkableTable[]): Map<string, string> {
  return new Map([...columns.map(column => [column.id, column.name] as const),
    ...linked.flatMap(table => table.columns.map(column => [column.id, linkedName(table, column)] as const))]);
}

const INFIX: Record<string, string> = { eq: '=', ne: '≠', lt: '<', le: '≤', gt: '>', ge: '≥', text_eq: '=', contains: 'contiene' };

/** Testo leggibile: Somma con Opposto si legge come sottrazione, Prodotto con Reciproco come divisione,
 * confronti ed E/O fra gli argomenti. */
export function formulaText(tree: FormulaTree, functions: FormulaFunction[], columns: TableColumn[], linked: LinkableTable[] = NO_TABLES): string {
  const names = columnNames(columns, linked);
  const labels = new Map(functions.map(item => [item.key, item.label.toUpperCase()]));
  // Precedenza: -2 O, -1 E, 0 confronto, 1 somma, 2 prodotto, 3 elementi semplici e funzioni.
  const render = (node: FormulaTree): [string, number] => {
    switch (node.t) {
      case 'empty': return ['…', 3];
      case 'col': return [names.get(node.id) ?? '?', 3];
      case 'num': return [node.text || '…', 3];
      case 'bool': return [node.value ? 'sì' : 'no', 3];
      case 'text': return [`«${node.text}»`, 3];
    }
    const wrap = (child: FormulaTree, minimum: number) => { const [text, level] = render(child); return level < minimum ? `(${text})` : text; };
    if (node.key === 'or' || node.key === 'and') {
      const level = node.key === 'or' ? -2 : -1;
      return [node.args.map(arg => wrap(arg, level + 1)).join(node.key === 'or' ? ' O ' : ' E '), level];
    }
    if (node.key in INFIX) return [`${wrap(node.args[0], 1)} ${INFIX[node.key]} ${wrap(node.args[1], 1)}`, 0];
    if (node.key === 'not') return [`NON ${wrap(node.args[0], 3)}`, 3];
    if (node.key === 'sum') {
      return [node.args.map((arg, index) => arg.t === 'fn' && arg.key === 'neg'
        ? `${index ? ' − ' : '−'}${wrap(arg.args[0], 2)}` : `${index ? ' + ' : ''}${wrap(arg, 1)}`).join(''), 1];
    }
    if (node.key === 'product') {
      return [node.args.map((arg, index) => arg.t === 'fn' && arg.key === 'inv'
        ? `${index ? ' / ' : '1 / '}${wrap(arg.args[0], 3)}` : `${index ? ' × ' : ''}${wrap(arg, 2)}`).join(''), 2];
    }
    if (node.key === 'neg') return [`−${wrap(node.args[0], 3)}`, 1];
    if (node.key === 'inv') return [`1 / ${wrap(node.args[0], 3)}`, 2];
    return [`${labels.get(node.key) ?? node.key}(${node.args.map(arg => render(arg)[0]).join('; ')})`, 3];
  };
  return render(tree)[0];
}

/** Nome di una colonna di un'altra prova nelle formule. */
const linkedName = (table: LinkableTable, column: TableColumn) => `${table.table.name} › ${column.name}`;

const NO_TABLES: LinkableTable[] = [];

/** Altre prove del corso con le loro colonne, rilette ogni volta che servono; nessuna se enabled è falso
 *  (chi riceve una condivisione non le vede). */
export function useLinkableTables(tableId: string, enabled: boolean): { tables: LinkableTable[]; error: string } {
  const [state, setState] = useState({ tables: NO_TABLES, error: '' });
  useEffect(() => {
    if (!enabled) { setState({ tables: NO_TABLES, error: '' }); return; }
    let active = true;
    graphql<{ linkableTables: LinkableTable[] }>(operations.linkableTables, { tableId }).then(
      data => { if (active) setState({ tables: data.linkableTables, error: '' }); },
      failure => { if (active) setState({ tables: NO_TABLES, error: message(failure, 'Colonne delle altre prove non disponibili.') }); });
    return () => { active = false; };
  }, [tableId, enabled]);
  return state;
}

type Context = { functions: FormulaFunction[]; byKey: Map<string, FormulaFunction>; columns: TableColumn[]; linked: LinkableTable[]; names: Map<string, string>; kinds: Map<string, ColumnKind> };

function fitArgs(args: FormulaTree[], fn: FormulaFunction): FormulaTree[] {
  const kept = fn.maxArgs === null ? args : args.slice(0, fn.maxArgs);
  return [...kept, ...Array.from({ length: Math.max(0, fn.minArgs - kept.length) }, () => EMPTY)];
}

function newFunction(fn: FormulaFunction, first?: FormulaTree): FormulaTree {
  return { t: 'fn', key: fn.key, args: fitArgs(first ? [first] : [], fn) };
}

/** Scelta del contenuto di una casella vuota: colonna, valore o funzione, soltanto del tipo richiesto. Senza
 *  constants non propone valori fissi: un filtro sempre sì o sempre no non serve. */
function Chooser({ context, wanted, constants, onChange }: { context: Context; wanted: Wanted; constants: boolean; onChange: (node: FormulaTree) => void }) {
  const fitting = (columns: TableColumn[]) => columns.filter(column => fits(COLUMN_TYPES[column.kind]!, wanted));
  const columns = fitting(context.columns);
  const linked = context.linked.map(table => ({ ...table, columns: fitting(table.columns) })).filter(table => table.columns.length);
  const functions = context.functions.filter(fn => fits(fn.resultType, wanted));
  const can = (type: ValueType) => wanted === 'ANY' || wanted === type;
  return <select className="formula-choose" value="" aria-label={wanted === 'ANY' ? 'Scegli colonna, valore o funzione' : CHOICES[wanted]}
    title={wanted === 'ANY' ? undefined : CHOICE_HINTS[wanted]} onChange={event => {
      const [type, value] = event.target.value.split(':');
      if (type === 'col') onChange({ t: 'col', id: value });
      else if (type === 'num') onChange({ t: 'num', text: '' });
      else if (type === 'bool') onChange({ t: 'bool', value: value === 'yes' });
      else if (type === 'text') onChange({ t: 'text', text: '' });
      else if (type === 'fn') onChange(newFunction(context.byKey.get(value)!));
    }}>
    <option value="">{wanted === 'ANY' ? 'Scegli…' : `${CHOICES[wanted]}…`}</option>
    {columns.length > 0 && <optgroup label="Colonne">{columns.map(column => <option key={column.id} value={`col:${column.id}`}>{column.name}</option>)}</optgroup>}
    {linked.map(table => <optgroup key={table.table.id} label={`Prova «${table.table.name}» (stessa matricola)`}>
      {table.columns.map(column => <option key={column.id} value={`col:${column.id}`}>{linkedName(table, column)}</option>)}</optgroup>)}
    {constants && <optgroup label="Valore">
      {can('NUMBER') && <option value="num:">Numero</option>}
      {can('BOOLEAN') && <><option value="bool:yes">Sì</option><option value="bool:no">No</option></>}
      {can('TEXT') && <option value="text:">Testo</option>}
    </optgroup>}
    {functions.length > 0 && <optgroup label="Funzioni">{functions.map(fn => <option key={fn.key} value={`fn:${fn.key}`} title={fn.description}>{fn.label}</option>)}</optgroup>}
  </select>;
}

/** Azioni su un elemento già scelto: avvolgerlo in una funzione, cambiarne la funzione, toglierla, svuotarlo. */
function Actions({ node, context, wanted, onChange }: { node: FormulaTree; context: Context; wanted: Wanted; onChange: (node: FormulaTree) => void }) {
  const own = typeOf(node, context, wanted);
  // Funzioni che danno il tipo richiesto e accettano l'elemento come primo argomento.
  const wrappers = context.functions.filter(fn => fits(fn.resultType, wanted) && fn.argTypes[0] !== undefined
    && (fn.argTypes[0] === 'ANY' || fn.argTypes[0] === own || own === 'ANY' || (fn.argTypes[0] === 'SAME' && fits(own, wanted))));
  const current = node.t === 'fn' ? context.byKey.get(node.key) : undefined;
  const changes = context.functions.filter(fn => fn.key !== current?.key && fits(fn.resultType, wanted)
    && (!current || JSON.stringify(fn.argTypes) === JSON.stringify(current.argTypes)));
  return <select className="formula-actions" value="" aria-label="Azioni sull'elemento" title="Azioni" onChange={event => {
    const [action, key] = event.target.value.split(':');
    if (action === 'wrap') onChange(newFunction(context.byKey.get(key)!, node));
    else if (action === 'change' && node.t === 'fn') onChange({ t: 'fn', key, args: fitArgs(node.args, context.byKey.get(key)!) });
    else if (action === 'unwrap' && node.t === 'fn') onChange(node.args[0] ?? EMPTY);
    else if (action === 'clear') onChange(EMPTY);
  }}>
    <option value="">⋮</option>
    {wrappers.length > 0 && <optgroup label="Applica una funzione">{wrappers.map(fn => <option key={fn.key} value={`wrap:${fn.key}`}>Applica {fn.label}</option>)}</optgroup>}
    {node.t === 'fn' && changes.length > 0 && <optgroup label="Cambia funzione">
      {changes.map(fn => <option key={fn.key} value={`change:${fn.key}`}>Cambia in {fn.label}</option>)}
    </optgroup>}
    <optgroup label="Altro">
      {node.t === 'fn' && <option value="unwrap">Togli la funzione (resta il primo argomento)</option>}
      <option value="clear">Svuota</option>
    </optgroup>
  </select>;
}

function NodeView({ node, label, context, wanted, constants = true, onChange, onRemove }: {
  node: FormulaTree; label?: string; context: Context; wanted: Wanted; constants?: boolean; onChange: (node: FormulaTree) => void; onRemove?: () => void;
}) {
  const fn = node.t === 'fn' ? context.byKey.get(node.key) : undefined;
  const head = <div className="formula-node">
    {label && <span className="formula-arg-label">{label}:</span>}
    {node.t === 'empty' && <Chooser context={context} wanted={wanted} constants={constants} onChange={onChange} />}
    {node.t === 'col' && <span className="formula-column">{context.names.get(node.id) ?? 'colonna eliminata'}</span>}
    {node.t === 'num' && <input className={`formula-number${NUMBER.test(node.text.trim()) ? '' : ' invalid'}`} value={node.text} inputMode="decimal"
      aria-label="Numero" autoFocus={!node.text} onChange={event => onChange({ t: 'num', text: event.target.value })} />}
    {node.t === 'text' && <input className={`formula-text-value${node.text ? '' : ' invalid'}`} value={node.text} maxLength={200}
      aria-label="Testo" autoFocus={!node.text} onChange={event => onChange({ t: 'text', text: event.target.value })} />}
    {node.t === 'bool' && <select className="formula-bool" value={node.value ? 'yes' : 'no'} aria-label="Sì o no"
      onChange={event => onChange({ t: 'bool', value: event.target.value === 'yes' })}><option value="yes">sì</option><option value="no">no</option></select>}
    {node.t === 'fn' && <span className="formula-function" title={fn?.description}>{fn?.label ?? node.key}</span>}
    {node.t !== 'empty' && <Actions node={node} context={context} wanted={wanted} onChange={onChange} />}
    {onRemove && <button type="button" className="icon-button" aria-label="Togli l'argomento" title="Togli l'argomento" onClick={onRemove}>✕</button>}
  </div>;
  if (node.t !== 'fn' || !fn) return head;
  if (node.key === 'concat') return <ConcatView node={node} head={head} context={context} onChange={onChange} />;
  const variadic = fn.maxArgs === null;
  const setArg = (index: number, value: FormulaTree) => onChange({ ...node, args: node.args.map((arg, at) => at === index ? value : arg) });
  return <div className="formula-branch">
    {head}
    <div className="formula-args">
      {node.args.map((arg, index) => <NodeView key={index} node={arg} label={variadic ? undefined : fn.argLabels[index]} context={context}
        wanted={argType(fn, index, node, context, wanted)}
        onChange={value => setArg(index, value)}
        onRemove={variadic && node.args.length > fn.minArgs ? () => onChange({ ...node, args: node.args.filter((_, at) => at !== index) }) : undefined} />)}
      {variadic && <button type="button" className="secondary small formula-add" onClick={() => onChange({ ...node, args: [...node.args, EMPTY] })}>+ aggiungi</button>}
    </div>
  </div>;
}

/** Separatori proposti per «Concatena»: nella formula sono testi inseriti fra un valore e l'altro. */
const SEPARATORS: [string, string][] = [['', 'nessuno'], [' ', 'spazio'], [', ', 'virgola'], ['; ', 'punto e virgola'], [' - ', 'trattino'], ['/', 'barra']];

/** Separatore di una concatenazione: lo stesso testo proposto in tutte le posizioni dispari, oppure nessuno. */
function separatorOf(args: FormulaTree[]): string {
  if (args.length < 3 || args.length % 2 === 0) return '';
  const first = args[1];
  if (first.t !== 'text' || !SEPARATORS.some(([value]) => value && value === first.text)) return '';
  return args.every((arg, index) => index % 2 === 0 || (arg.t === 'text' && arg.text === first.text)) ? first.text : '';
}

/** Valori separati: con un separatore gli argomenti dispari diventano copie del separatore. */
function separated(values: FormulaTree[], separator: string): FormulaTree[] {
  return separator ? values.flatMap((value, index) => index ? [{ t: 'text' as const, text: separator }, value] : [value]) : values;
}

/** «Concatena» con la scelta del separatore: l'utente vede soltanto i valori. */
function ConcatView({ node, head, context, onChange }: { node: FormulaTree & { t: 'fn' }; head: ReactNode; context: Context; onChange: (node: FormulaTree) => void }) {
  const separator = separatorOf(node.args);
  const values = separator ? node.args.filter((_, index) => index % 2 === 0) : node.args;
  const set = (next: FormulaTree[], nextSeparator = separator) => onChange({ ...node, args: separated(next, nextSeparator) });
  return <div className="formula-branch">
    {head}
    <div className="formula-args">
      <label className="formula-separator">Separatore <select value={separator} onChange={event => set(values, event.target.value)}>
        {SEPARATORS.map(([value, label]) => <option key={label} value={value}>{label}{value.trim() ? ` «${value.trim()}»` : ''}</option>)}
      </select></label>
      {values.map((value, index) => <NodeView key={index} node={value} context={context} wanted="ANY"
        onChange={next => set(values.map((item, at) => at === index ? next : item))}
        onRemove={values.length > 2 ? () => set(values.filter((_, at) => at !== index)) : undefined} />)}
      <button type="button" className="secondary small formula-add" onClick={() => set([...values, EMPTY])}>+ aggiungi</button>
    </div>
  </div>;
}

let functionCache: Promise<FormulaFunction[]> | null = null;

/** Catalogo delle funzioni, caricato una volta sola. */
export function useFormulaFunctions(): { functions: FormulaFunction[]; error: string } {
  const [functions, setFunctions] = useState<FormulaFunction[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    functionCache ??= graphql<{ formulaFunctions: FormulaFunction[] }>(operations.formulaFunctions).then(data => data.formulaFunctions);
    let active = true;
    functionCache.then(result => { if (active) setFunctions(result); }, failure => {
      functionCache = null;
      if (active) setError(message(failure, 'Funzioni non disponibili.'));
    });
    return () => { active = false; };
  }, []);
  return { functions, error };
}

/** Editor della formula di una colonna calcolata o del filtro di una vista, con testo leggibile e anteprima
 * sulle prime righe; per le formule sì/no anche il numero di righe in cui dà sì. */
export default function FormulaEditor({ tableId, columnId, columns, rows, tree, type, filter = false, shared = false, onChange }: {
  tableId: string; columnId?: string; columns: TableColumn[]; rows: StudentRow[]; tree: FormulaTree; type: ValueType; filter?: boolean; shared?: boolean; onChange: (tree: FormulaTree) => void;
}) {
  const { functions, error } = useFormulaFunctions();
  const { tables: linked, error: linkedError } = useLinkableTables(tableId, !shared);
  const [preview, setPreview] = useState<FormulaPreview | null>(null);
  const complete = isComplete(tree);
  const sample = rows.slice(0, 5);
  const input = complete ? JSON.stringify(formulaInput(tree)) : '';
  useEffect(() => {
    if (!input || !sample.length) { setPreview(null); return; }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      graphql<{ formulaPreview: FormulaPreview }>(operations.formulaPreview, { tableId, columnId: columnId ?? null, formula: JSON.parse(input), rowIds: sample.map(row => row.id), type })
        .then(data => { if (!cancelled) setPreview(data.formulaPreview); })
        .catch(failure => { if (!cancelled) setPreview({ values: [], error: message(failure, 'Anteprima non disponibile.'), matchCount: null }); });
    }, 300);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [input, tableId, columnId, type, sample.map(row => row.id).join()]);

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!functions.length) return <p role="status">Caricamento delle funzioni…</p>;
  // Anche le colonne di altre prove che dipendono da questa formerebbero un ciclo.
  const everything = [...columns, ...linked.flatMap(table => table.columns)];
  const usable = new Set(usableColumns(everything, columnId).map(column => column.id));
  const offered = (items: TableColumn[]) => items.filter(column => usable.has(column.id));
  const context: Context = {
    functions, byKey: new Map(functions.map(fn => [fn.key, fn])), columns: offered(columns),
    linked: linked.map(table => ({ ...table, columns: offered(table.columns) })), names: columnNames(columns, linked), kinds: new Map(everything.map(column => [column.id, column.kind])),
  };
  const values = new Map(preview?.values.map(item => [item.rowId, item.display]) ?? []);
  return <div className="formula-editor">
    <NodeView node={tree} context={context} wanted={type} constants={!filter} onChange={onChange} />
    <p className="formula-text"><span className="muted">{filter ? 'Condizione' : 'Formula'}:</span> {formulaText(tree, functions, columns, linked)}</p>
    {linkedError && <p role="alert" className="error">{linkedError}</p>}
    <p className="hint">Un valore vuoto rende vuoto il risultato, anche nei confronti e in E/O, come la divisione per zero; fanno eccezione «È vuoto»,
      «Se», che valuta soltanto il ramo scelto, e «Primo non vuoto». Un voto copiato o scelto resta intero (30L, 7+). Le colonne delle altre prove valgono
      per la riga con la stessa matricola, e sono vuote se non c'è.{filter && ' Gli studenti con risultato vuoto non si mostrano.'}</p>
    {complete && preview?.matchCount != null && <p className="formula-count">{filter
      ? `La condizione vale per ${preview.matchCount} di ${rows.length} ${rows.length === 1 ? 'studente' : 'studenti'}.`
      : `Risultato sì in ${preview.matchCount} di ${rows.length} ${rows.length === 1 ? 'riga' : 'righe'}.`}</p>}
    {!complete && <p className="hint">Completa le caselle vuote per {filter ? 'applicare il filtro' : 'salvare'}.</p>}
    {preview?.error && <p role="alert" className="error">{preview.error}</p>}
    {complete && sample.length > 0 && !preview?.error && <table className="formula-preview">
      <thead><tr><th>Studente</th><th>Risultato</th></tr></thead>
      <tbody>{sample.map(row => <tr key={row.id}><td>{studentName(row) || row.matricola || 'Senza nome'}</td>
        <td>{values.has(row.id) ? (values.get(row.id) ?? <span className="muted">vuoto</span>) : '…'}</td></tr>)}</tbody>
    </table>}
  </div>;
}
