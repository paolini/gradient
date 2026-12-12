import { useEffect, useState } from 'react';
import { graphql, operations } from './api';
import type { Formula, FormulaFunction, FormulaPreview, StudentRow, TableColumn } from './api';
import { isNumberKind } from './columns';
import { message } from './common';

/** Albero della formula nell'editor: a differenza di quello salvato ammette caselle vuote. */
export type FormulaTree =
  | { t: 'empty' }
  | { t: 'col'; id: string }
  | { t: 'num'; text: string }
  | { t: 'fn'; key: string; args: FormulaTree[] };

const EMPTY: FormulaTree = { t: 'empty' };
const NUMBER = /^-?\d+([.,]\d+)?$/;

export function treeFromFormula(formula: Formula | null): FormulaTree {
  if (!formula) return EMPTY;
  const build = (index: number): FormulaTree => {
    const node = formula.nodes[index];
    if (node.column) return { t: 'col', id: node.column };
    if (node.number !== null) return { t: 'num', text: node.number.replace('.', ',') };
    return { t: 'fn', key: node.function ?? '', args: node.args.map(build) };
  };
  return build(formula.root);
}

export function isComplete(tree: FormulaTree): boolean {
  if (tree.t === 'empty') return false;
  if (tree.t === 'num') return NUMBER.test(tree.text.trim());
  if (tree.t === 'fn') return tree.args.every(isComplete);
  return true;
}

/** Lista piatta del contratto GraphQL; soltanto per alberi completi. */
export function formulaInput(tree: FormulaTree) {
  const nodes: { column?: string; number?: string; function?: string; args?: number[] }[] = [];
  const add = (node: FormulaTree): number => {
    const index = nodes.length;
    nodes.push({});
    if (node.t === 'col') nodes[index] = { column: node.id };
    else if (node.t === 'num') nodes[index] = { number: node.text.trim().replace(',', '.') };
    else if (node.t === 'fn') nodes[index] = { function: node.key, args: node.args.map(add) };
    return index;
  };
  return { root: add(tree), nodes };
}

function references(formula: Formula | null): string[] {
  return formula ? formula.nodes.map(node => node.column).filter(Boolean) as string[] : [];
}

/** Colonne utilizzabili nella formula di columnId: voti e numeri, esclusa la colonna e chi ne dipende. */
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
  return columns.filter(column => isNumberKind(column.kind) && !blocked.has(column.id));
}

/** Testo leggibile: Somma con Opposto si legge come sottrazione, Prodotto con Reciproco come divisione. */
export function formulaText(tree: FormulaTree, functions: FormulaFunction[], columns: TableColumn[]): string {
  const names = new Map(columns.map(column => [column.id, column.name]));
  const labels = new Map(functions.map(item => [item.key, item.label.toUpperCase()]));
  // Precedenza: 1 somma, 2 prodotto, 3 elementi semplici e funzioni.
  const render = (node: FormulaTree): [string, number] => {
    switch (node.t) {
      case 'empty': return ['…', 3];
      case 'col': return [names.get(node.id) ?? '?', 3];
      case 'num': return [node.text || '…', 3];
    }
    const wrap = (child: FormulaTree, minimum: number) => { const [text, level] = render(child); return level < minimum ? `(${text})` : text; };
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

type Context = { functions: FormulaFunction[]; byKey: Map<string, FormulaFunction>; columns: TableColumn[]; names: Map<string, string> };

function fitArgs(args: FormulaTree[], fn: FormulaFunction): FormulaTree[] {
  const kept = fn.maxArgs === null ? args : args.slice(0, fn.maxArgs);
  return [...kept, ...Array.from({ length: Math.max(0, fn.minArgs - kept.length) }, () => EMPTY)];
}

function newFunction(fn: FormulaFunction, first?: FormulaTree): FormulaTree {
  return { t: 'fn', key: fn.key, args: fitArgs(first ? [first] : [], fn) };
}

/** Scelta del contenuto di una casella vuota: colonna, numero o funzione. */
function Chooser({ context, onChange }: { context: Context; onChange: (node: FormulaTree) => void }) {
  return <select className="formula-choose" value="" aria-label="Scegli colonna, numero o funzione" onChange={event => {
    const [type, value] = event.target.value.split(':');
    if (type === 'col') onChange({ t: 'col', id: value });
    else if (type === 'num') onChange({ t: 'num', text: '' });
    else if (type === 'fn') onChange(newFunction(context.byKey.get(value)!));
  }}>
    <option value="">Scegli…</option>
    <optgroup label="Colonne">{context.columns.map(column => <option key={column.id} value={`col:${column.id}`}>{column.name}</option>)}</optgroup>
    <optgroup label="Valore"><option value="num:">Numero</option></optgroup>
    <optgroup label="Funzioni">{context.functions.map(fn => <option key={fn.key} value={`fn:${fn.key}`} title={fn.description}>{fn.label}</option>)}</optgroup>
  </select>;
}

/** Azioni su un elemento già scelto: avvolgerlo in una funzione, cambiarne la funzione, toglierla, svuotarlo. */
function Actions({ node, context, onChange }: { node: FormulaTree; context: Context; onChange: (node: FormulaTree) => void }) {
  return <select className="formula-actions" value="" aria-label="Azioni sull'elemento" title="Azioni" onChange={event => {
    const [action, key] = event.target.value.split(':');
    if (action === 'wrap') onChange(newFunction(context.byKey.get(key)!, node));
    else if (action === 'change' && node.t === 'fn') onChange({ t: 'fn', key, args: fitArgs(node.args, context.byKey.get(key)!) });
    else if (action === 'unwrap' && node.t === 'fn') onChange(node.args[0] ?? EMPTY);
    else if (action === 'clear') onChange(EMPTY);
  }}>
    <option value="">⋮</option>
    <optgroup label="Applica una funzione">{context.functions.map(fn => <option key={fn.key} value={`wrap:${fn.key}`}>Applica {fn.label}</option>)}</optgroup>
    {node.t === 'fn' && <optgroup label="Cambia funzione">
      {context.functions.filter(fn => fn.key !== node.key).map(fn => <option key={fn.key} value={`change:${fn.key}`}>Cambia in {fn.label}</option>)}
    </optgroup>}
    <optgroup label="Altro">
      {node.t === 'fn' && <option value="unwrap">Togli la funzione (resta il primo argomento)</option>}
      <option value="clear">Svuota</option>
    </optgroup>
  </select>;
}

function NodeView({ node, label, context, onChange, onRemove }: {
  node: FormulaTree; label?: string; context: Context; onChange: (node: FormulaTree) => void; onRemove?: () => void;
}) {
  const fn = node.t === 'fn' ? context.byKey.get(node.key) : undefined;
  const head = <div className="formula-node">
    {label && <span className="formula-arg-label">{label}:</span>}
    {node.t === 'empty' && <Chooser context={context} onChange={onChange} />}
    {node.t === 'col' && <span className="formula-column">{context.names.get(node.id) ?? 'colonna eliminata'}</span>}
    {node.t === 'num' && <input className={`formula-number${NUMBER.test(node.text.trim()) ? '' : ' invalid'}`} value={node.text} inputMode="decimal"
      aria-label="Numero" autoFocus={!node.text} onChange={event => onChange({ t: 'num', text: event.target.value })} />}
    {node.t === 'fn' && <span className="formula-function" title={fn?.description}>{fn?.label ?? node.key}</span>}
    {node.t !== 'empty' && <Actions node={node} context={context} onChange={onChange} />}
    {onRemove && <button type="button" className="icon-button" aria-label="Togli l'argomento" title="Togli l'argomento" onClick={onRemove}>✕</button>}
  </div>;
  if (node.t !== 'fn' || !fn) return head;
  const variadic = fn.maxArgs === null;
  const setArg = (index: number, value: FormulaTree) => onChange({ ...node, args: node.args.map((arg, at) => at === index ? value : arg) });
  return <div className="formula-branch">
    {head}
    <div className="formula-args">
      {node.args.map((arg, index) => <NodeView key={index} node={arg} label={variadic ? undefined : fn.argLabels[index]} context={context}
        onChange={value => setArg(index, value)}
        onRemove={variadic && node.args.length > fn.minArgs ? () => onChange({ ...node, args: node.args.filter((_, at) => at !== index) }) : undefined} />)}
      {variadic && <button type="button" className="secondary small formula-add" onClick={() => onChange({ ...node, args: [...node.args, EMPTY] })}>+ aggiungi</button>}
    </div>
  </div>;
}

/** Editor della formula di una colonna calcolata, con testo leggibile e anteprima sulle prime righe. */
export default function FormulaEditor({ tableId, columnId, columns, rows, tree, onChange }: {
  tableId: string; columnId?: string; columns: TableColumn[]; rows: StudentRow[]; tree: FormulaTree; onChange: (tree: FormulaTree) => void;
}) {
  const [functions, setFunctions] = useState<FormulaFunction[]>([]);
  const [preview, setPreview] = useState<FormulaPreview | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    graphql<{ formulaFunctions: FormulaFunction[] }>(operations.formulaFunctions)
      .then(data => setFunctions(data.formulaFunctions)).catch(failure => setError(message(failure, 'Funzioni non disponibili.')));
  }, []);
  const complete = isComplete(tree);
  const sample = rows.slice(0, 5);
  const input = complete ? JSON.stringify(formulaInput(tree)) : '';
  useEffect(() => {
    if (!input || !sample.length) { setPreview(null); return; }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      graphql<{ formulaPreview: FormulaPreview }>(operations.formulaPreview, { tableId, columnId: columnId ?? null, formula: JSON.parse(input), rowIds: sample.map(row => row.id) })
        .then(data => { if (!cancelled) setPreview(data.formulaPreview); })
        .catch(failure => { if (!cancelled) setPreview({ values: [], error: message(failure, 'Anteprima non disponibile.') }); });
    }, 300);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [input, tableId, columnId, sample.map(row => row.id).join()]);

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!functions.length) return <p role="status">Caricamento delle funzioni…</p>;
  const usable = usableColumns(columns, columnId);
  const context: Context = { functions, byKey: new Map(functions.map(fn => [fn.key, fn])), columns: usable, names: new Map(columns.map(column => [column.id, column.name])) };
  const values = new Map(preview?.values.map(item => [item.rowId, item.display]) ?? []);
  return <div className="formula-editor">
    <NodeView node={tree} context={context} onChange={onChange} />
    <p className="formula-text"><span className="muted">Formula:</span> {formulaText(tree, functions, columns)}</p>
    <p className="hint">Un valore vuoto rende vuoto il risultato, come la divisione per zero: per contare zero, inserire 0 nella cella.</p>
    {!complete && <p className="hint">Completa le caselle vuote per salvare.</p>}
    {preview?.error && <p role="alert" className="error">{preview.error}</p>}
    {complete && sample.length > 0 && !preview?.error && <table className="formula-preview">
      <thead><tr><th>Studente</th><th>Risultato</th></tr></thead>
      <tbody>{sample.map(row => <tr key={row.id}><td>{`${row.lastName} ${row.firstName}`.trim() || row.matricola || 'Senza nome'}</td>
        <td>{values.has(row.id) ? (values.get(row.id) ?? <span className="muted">vuoto</span>) : '…'}</td></tr>)}</tbody>
    </table>}
  </div>;
}
