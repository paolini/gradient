import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseTable, Formula, MutationResult, RowSort, SharedTable, StudentRow, TableColumn, TableView } from './api';
import ColumnDialog from './ColumnDialog';
import FormulaEditor, { formulaInput, formulaText, isComplete, treeFromFormula, useFormulaFunctions } from './FormulaEditor';
import type { FormulaTree } from './FormulaEditor';
import type { CsvOptions } from './columns';
import CsvImport from './CsvImport';
import { DEFAULT_CSV_OPTIONS, KIND_LABELS, csvContent, isBuiltin, isNumberKind, isTextKind, sortRows, studentName } from './columns';
import { LoadError, NotFound, courseDetails, courseHref, courseLabel, message, tableDetails, Required, RequiredLegend } from './common';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import Dialog from './Dialog';
import DistributionDialog from './Distribution';
import { hasDistribution } from './distribution';
import Grid from './Grid';
import { stableRead, useLiveUpdates } from './live';
import SharesDialog from './Shares';

type TableData = { tableColumns: TableColumn[]; studentRows: StudentRow[]; tableViews: TableView[] };

/** Colonne e righe rilette dopo un avviso in tempo reale. Le viste restano quelle della pagina (ordine
 *  delle righe e filtro non cambiano finché non si riapplicano), con le colonne nuove in fondo, come sul
 *  server, e senza quelle eliminate o non più visibili. */
function mergeLive(current: TableData, fresh: Pick<TableData, 'tableColumns' | 'studentRows'>): TableData {
  const ids = fresh.tableColumns.map(column => column.id);
  const known = new Set(ids);
  return {
    ...fresh,
    tableViews: current.tableViews.map(view => {
      const order = view.columnOrder.filter(id => known.has(id));
      const present = new Set(order);
      return { ...view, columnOrder: [...order, ...ids.filter(id => !present.has(id))], hiddenColumns: view.hiddenColumns.filter(id => known.has(id)) };
    }),
  };
}
type ViewSettings = Pick<TableView, 'columnOrder' | 'hiddenColumns' | 'uncoloredColumns' | 'rowSort' | 'filter' | 'matchingRows'>;

/** Campi della vista per saveTableView. */
function viewInput(view: TableView) {
  return { columnOrder: view.columnOrder, hiddenColumns: view.hiddenColumns, uncoloredColumns: view.uncoloredColumns, rowSort: view.rowSort, filter: view.filter };
}

/** Filtro delle righe della vista: una formula sì/no, scelta con lo stesso editor delle colonne calcolate. */
function FilterDialog({ tableId, columns, rows, filter, onApply, onClose }: {
  tableId: string; columns: TableColumn[]; rows: StudentRow[]; filter: Formula | null; onApply: (filter: Formula | null) => void; onClose: () => void;
}) {
  const [tree, setTree] = useState<FormulaTree>(() => treeFromFormula(filter));
  const [error, setError] = useState('');
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!isComplete(tree)) { setError('Completa la condizione prima di applicarla.'); return; }
    onApply(formulaInput(tree) as Formula);
  }
  return <Dialog title="Filtro delle righe" wide onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <p className="hint">La vista mostra soltanto le righe in cui la condizione è sì; il filtro si salva nella vista e i dati non cambiano.</p>
      <FormulaEditor tableId={tableId} columns={columns} rows={rows} tree={tree} type="BOOLEAN" onChange={setTree} />
      <div className="dialog-actions">
        {filter && <button type="button" className="secondary danger" onClick={() => onApply(null)}>Togli il filtro</button>}
        <span className="spacer" />
        <button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Applica filtro</button>
      </div>
    </form>
  </Dialog>;
}

/** Testo del filtro per la barra sopra la griglia. */
function downloadCsv(name: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${name.replace(/[\\/:*?"<>|]+/g, '_').trim() || 'tabella'}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const CSV_OPTIONS_KEY = 'gradient-csv-export';

function savedCsvOptions(): CsvOptions {
  try {
    const saved = JSON.parse(localStorage.getItem(CSV_OPTIONS_KEY) ?? '{}') as Partial<CsvOptions>;
    return {
      delimiter: saved.delimiter === ';' || saved.delimiter === '\t' ? saved.delimiter : DEFAULT_CSV_OPTIONS.delimiter,
      decimal: saved.decimal === ',' ? ',' : DEFAULT_CSV_OPTIONS.decimal,
      grades: saved.grades === 'number' || saved.grades === 'split' ? saved.grades : DEFAULT_CSV_OPTIONS.grades,
    };
  } catch { return DEFAULT_CSV_OPTIONS; }
}

/* Opzioni dell'esportazione CSV della vista; le scelte si ricordano nel browser. */
function ExportDialog({ fileName, columns, rows, selected, onClose }: {
  fileName: string; columns: TableColumn[]; rows: StudentRow[]; selected: Set<string>; onClose: () => void;
}) {
  const [options, setOptions] = useState(savedCsvOptions);
  const chosen = rows.filter(row => selected.has(row.id));
  const [onlySelected, setOnlySelected] = useState(chosen.length > 0);
  const modifiers = columns.some(column => column.kind === 'GRADE' && !column.computed && (column.grade?.modifiers.length ?? 0) > 0);
  const set = (change: Partial<CsvOptions>) => setOptions(current => ({ ...current, ...change }));
  function submit(event: FormEvent) {
    event.preventDefault();
    localStorage.setItem(CSV_OPTIONS_KEY, JSON.stringify(options));
    downloadCsv(fileName, csvContent(columns, onlySelected ? chosen : rows, options));
    onClose();
  }
  const count = (n: number) => n === 1 ? '1 studente' : `${n} studenti`;
  return <Dialog title="Esporta CSV" onClose={onClose}>
    <form onSubmit={submit}>
      <p className="hint">Si esportano le colonne visibili della vista, nell'ordine mostrato, con i valori come nella griglia.</p>
      {chosen.length > 0 && <label>Righe
        <select value={onlySelected ? 'selected' : 'all'} onChange={event => setOnlySelected(event.target.value === 'selected')}>
          <option value="selected">Soltanto le selezionate ({count(chosen.length)})</option>
          <option value="all">Tutte quelle mostrate ({count(rows.length)})</option>
        </select></label>}
      <div className="field-row">
        <label>Separatore di colonna
          <select value={options.delimiter} onChange={event => set({ delimiter: event.target.value as CsvOptions['delimiter'] })}>
            <option value=",">Virgola ( , )</option><option value=";">Punto e virgola ( ; )</option><option value={'\t'}>Tabulazione</option>
          </select></label>
        <label>Separatore decimale
          <select value={options.decimal} onChange={event => set({ decimal: event.target.value as CsvOptions['decimal'] })}>
            <option value=".">Punto (7.5)</option><option value=",">Virgola (7,5)</option>
          </select></label>
      </div>
      {modifiers && <label>Voti con modificatore
        <select value={options.grades} onChange={event => set({ grades: event.target.value as CsvOptions['grades'] })}>
          <option value="text">Come nella griglia (27+, 30L)</option>
          <option value="number">Numero: + e − valgono 1/3, la lode 0 (27+ → {options.decimal === '.' ? '27.33' : '27,33'})</option>
          <option value="split">Voto e modificatore in due colonne (27 | +)</option>
        </select></label>}
      {options.delimiter === options.decimal && <p className="hint">I valori con la virgola decimale saranno racchiusi tra virgolette.</p>}
      <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Scarica</button></div>
    </form>
  </Dialog>;
}

function FilterText({ filter, columns }: { filter: Formula; columns: TableColumn[] }) {
  const { functions } = useFormulaFunctions();
  return <span className="filter-text">{functions.length ? formulaText(treeFromFormula(filter), functions, columns) : '…'}</span>;
}

function Menu({ label, title, children }: { label: ReactNode; title: string; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey); };
  }, [open]);
  return <div className="menu" ref={ref}>
    <button type="button" className="menu-button" aria-haspopup="menu" aria-expanded={open} aria-label={title} title={title} onClick={() => setOpen(value => !value)}>{label}</button>
    {open && <div className="menu-list" role="menu">{children(() => setOpen(false))}</div>}
  </div>;
}

function NameDialog({ title, initial, action, onSubmit, onClose }: {
  title: string; initial: string; action: string; onSubmit: (name: string) => Promise<void>; onClose: () => void;
}) {
  const [name, setName] = useState(initial);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try { await onSubmit(name); onClose(); }
    catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <Dialog title={title} onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <RequiredLegend />
        <label><span>Nome<Required /></span><input value={name} onChange={event => setName(event.target.value)} required maxLength={100} autoFocus /></label>
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>{action}</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

/**
 * Colonne della vista come elenco ordinabile: si trascina la maniglia ⋮⋮ (mouse, tocco o penna), oppure da
 * tastiera si usano le frecce, Home e Fine sulla maniglia.
 */
function ColumnsDialog({ columns, view, onChange, onClose }: {
  columns: TableColumn[]; view: TableView; onChange: (settings: Partial<ViewSettings>) => void; onClose: () => void;
}) {
  const byId = new Map(columns.map(column => [column.id, column]));
  const order = view.columnOrder.filter(id => byId.has(id));
  const listRef = useRef<HTMLUListElement>(null);
  // Trascinamento in corso: colonna presa e posizione di arrivo (indice prima del quale inserirla).
  const [drag, setDrag] = useState<{ id: string; target: number } | null>(null);
  const move = (id: string, target: number) => {
    const next = order.filter(item => item !== id);
    const from = order.indexOf(id);
    next.splice(target > from ? target - 1 : target, 0, id);
    if (next.some((item, index) => item !== order[index])) onChange({ columnOrder: next });
    // Dopo lo spostamento da tastiera la maniglia resta sotto il focus.
    setTimeout(() => listRef.current?.querySelector<HTMLElement>(`[data-handle="${id}"]`)?.focus());
  };
  const targetAt = (y: number) => {
    const items = [...(listRef.current?.querySelectorAll<HTMLElement>('li') ?? [])];
    const index = items.findIndex(item => { const box = item.getBoundingClientRect(); return y < box.top + box.height / 2; });
    return index === -1 ? items.length : index;
  };
  const toggle = (id: string) => onChange({ hiddenColumns: view.hiddenColumns.includes(id) ? view.hiddenColumns.filter(item => item !== id) : [...view.hiddenColumns, id] });
  const onKey = (event: ReactKeyboardEvent, id: string, index: number) => {
    const target = { ArrowUp: index - 1, ArrowDown: index + 2, Home: 0, End: order.length }[event.key];
    if (target === undefined) return;
    event.preventDefault();
    if (target >= 0 && target <= order.length) move(id, target);
  };
  return <Dialog title="Colonne della vista" onClose={onClose}>
    <p>Visibilità e ordine valgono solo per la vista «{view.name}». Trascina ⋮⋮ per spostare una colonna.</p>
    <ul ref={listRef} className={`column-list sortable${drag ? ' dragging' : ''}`}>{order.map((id, index) => {
      const column = byId.get(id)!;
      const classes = [drag?.id === id && 'picked', drag && drag.target === index && 'drop-before', drag && index === order.length - 1 && drag.target === order.length && 'drop-after'].filter(Boolean).join(' ');
      return <li key={id} className={classes || undefined}>
        <span className="drag-handle" data-handle={id} role="button" tabIndex={0} aria-label={`Sposta ${column.name}: frecce, Home o Fine`} title="Trascina per spostare"
          onKeyDown={event => onKey(event, id, index)}
          onPointerDown={event => { event.preventDefault(); event.currentTarget.setPointerCapture(event.pointerId); setDrag({ id, target: index }); }}
          onPointerMove={event => { if (drag?.id === id) setDrag({ id, target: targetAt(event.clientY) }); }}
          onPointerUp={() => { if (drag?.id === id) { move(id, drag.target); setDrag(null); } }}
          onPointerCancel={() => setDrag(null)}>⋮⋮</span>
        <label className="check"><input type="checkbox" checked={!view.hiddenColumns.includes(id)} onChange={() => toggle(id)} /> {column.name} <small>{KIND_LABELS[column.kind]}</small></label>
      </li>;
    })}</ul>
    <div className="dialog-actions"><button type="button" onClick={onClose}>Fatto</button></div>
  </Dialog>;
}

/* Imposta lo stesso valore in una colonna su tutte le righe selezionate. */
function FillDialog({ columns, count, onSubmit, onClose }: {
  columns: TableColumn[]; count: number; onSubmit: (column: TableColumn, value: string) => Promise<void>; onClose: () => void;
}) {
  const choices = columns.filter(column => column.kind !== 'MATRICOLA' && column.access === 'WRITE');
  const [columnId, setColumnId] = useState(choices.find(column => !isBuiltin(column))?.id ?? choices[0]?.id ?? '');
  const [value, setValue] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const column = choices.find(item => item.id === columnId);
  const flag = column && ['FLAG', 'DSA', 'DIS'].includes(column.kind);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!column) return;
    if (!value.trim() && !window.confirm(`Svuotare «${column.name}» per ${count === 1 ? 'lo studente selezionato' : `i ${count} studenti selezionati`}?`)) return;
    setPending(true); setError('');
    try { await onSubmit(column, value); onClose(); }
    catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <Dialog title={count === 1 ? 'Imposta valore per 1 studente' : `Imposta valore per ${count} studenti`} onClose={() => { if (!pending) onClose(); }}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <label>Colonna
          <select value={columnId} onChange={event => { setColumnId(event.target.value); setValue(''); }} required>
            {choices.map(item => <option key={item.id} value={item.id}>{isBuiltin(item) ? item.name : `${item.name} (${KIND_LABELS[item.kind]})`}</option>)}
          </select>
        </label>
        {flag
          ? <label>Valore<select value={value} onChange={event => setValue(event.target.value)}>
              <option value="">{column.kind === 'FLAG' ? 'vuoto' : 'no (vuoto)'}</option><option value="sì">sì</option>{column.kind === 'FLAG' && <option value="no">no</option>}
            </select></label>
          : <label>Valore<input value={value} onChange={event => setValue(event.target.value)} autoFocus placeholder="Vuoto per svuotare le celle" /></label>}
        <p className="hint">Il valore sostituisce quello attuale in tutte le righe selezionate. Tutto o niente: se un valore non è valido non si modifica nulla.</p>
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>{pending ? 'Salvataggio…' : 'Imposta'}</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

type TableMeta = { course: Course; table: CourseTable; shared: boolean };

/** Corso e tabella: dai corsi dell'utente se è docente (courseId), altrimenti dalle tabelle condivise con lui. */
function useTableMeta(courseId: string | null, tableId: string, revision: number) {
  const [state, setState] = useState<{ meta: TableMeta | null; loading: boolean; error: string }>({ meta: null, loading: true, error: '' });
  useEffect(() => {
    let active = true;
    setState({ meta: null, loading: true, error: '' });
    const load: Promise<TableMeta | null> = courseId
      ? Promise.all([
          graphql<{ courses: Course[] }>(operations.courses),
          graphql<{ courseTables: CourseTable[] }>(operations.tables, { courseId }),
        ]).then(([{ courses }, { courseTables }]) => {
          const course = courses.find(item => item.id === courseId);
          const table = courseTables.find(item => item.id === tableId);
          return course && table ? { course, table, shared: false } : null;
        })
      : graphql<{ sharedTables: SharedTable[] }>(operations.sharedTables).then(({ sharedTables }) => {
          const item = sharedTables.find(entry => entry.table.id === tableId);
          return item ? { ...item, shared: true } : null;
        });
    load.then(
      meta => { if (active) setState({ meta, loading: false, error: '' }); },
      failure => { if (active) setState({ meta: null, loading: false, error: message(failure, 'Caricamento non riuscito.') }); },
    );
    return () => { active = false; };
  }, [courseId, tableId, revision]);
  return state;
}

/**
 * Pagina della tabella. Con courseId la apre un docente del corso; senza, è una tabella condivisa con
 * l'utente, che vede soltanto le colonne condivise e ne modifica soltanto le celle in scrittura.
 */
export default function TablePage({ courseId, tableId }: { courseId: string | null; tableId: string }) {
  const [revision, setRevision] = useState(0);
  const meta = useTableMeta(courseId, tableId, revision);
  const [data, setData] = useState<TableData | null>(null);
  const [loadError, setLoadError] = useState('');
  const [rowOrder, setRowOrder] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [dialog, setDialog] = useState<null | { type: 'add-column' } | { type: 'edit-column'; column: TableColumn } | { type: 'columns' } | { type: 'new-view' } | { type: 'rename-view' } | { type: 'csv' } | { type: 'fill' } | { type: 'filter' } | { type: 'export' } | { type: 'distribution' } | { type: 'shares' }>(null);
  const [importing, setImporting] = useState(false);
  const [notice, setNotice] = useState('');
  const saveQueue = useRef<Promise<unknown>>(Promise.resolve());
  const viewIdRef = useRef<string | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  // La riga di inserimento di uno studente compare soltanto con «+ Studente».
  const [adding, setAdding] = useState(false);
  // Selezione temporanea delle righe: non viene salvata e non fa parte della vista.
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    let active = true;
    setData(null); setLoadError(''); setSelected(new Set());
    graphql<TableData>(operations.tableData, { tableId }).then(
      result => { if (!active) return; setData(result); },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [tableId, revision]);

  // Modifiche di altri utenti (colleghi, condivisioni): si rileggono colonne e righe.
  const refreshLive = useCallback(() => {
    stableRead(() => graphql<Pick<TableData, 'tableColumns' | 'studentRows'>>(operations.tableLive, { tableId })).then(
      fresh => { if (fresh) setData(current => current && current.studentRows.every(row => row.tableId === tableId) ? mergeLive(current, fresh) : current); },
      failure => setError(message(failure, 'Aggiornamento della tabella non riuscito: ricaricare la pagina.')));
  }, [tableId]);
  useLiveUpdates(data ? `/events/tables/${tableId}` : null, refreshLive);

  const view = data?.tableViews.find(item => item.active) ?? data?.tableViews[0];
  viewIdRef.current = view?.id ?? null;
  const sortKey = JSON.stringify(view?.rowSort ?? []);

  // L'ordine delle righe si ricalcola al caricamento e quando cambia l'ordinamento,
  // non a ogni modifica: la riga che si sta compilando non deve spostarsi.
  useEffect(() => {
    if (data && view) setRowOrder(sortRows(data.studentRows, view.rowSort, data.tableColumns));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data === null, tableId, sortKey, view?.id]);

  const visibleColumns = useMemo(() => {
    if (!data || !view) return [];
    const byId = new Map(data.tableColumns.map(column => [column.id, column]));
    return view.columnOrder.filter(id => !view.hiddenColumns.includes(id)).map(id => byId.get(id)).filter(Boolean) as TableColumn[];
  }, [data, view]);
  // Tutte le colonne leggibili nell'ordine della vista, anche quelle nascoste.
  const orderedColumns = useMemo(() => {
    if (!data || !view) return [];
    const byId = new Map(data.tableColumns.map(column => [column.id, column]));
    return view.columnOrder.map(id => byId.get(id)).filter(Boolean) as TableColumn[];
  }, [data, view]);
  const orderedRows = useMemo(() => {
    if (!data) return [];
    const byId = new Map(data.studentRows.map(row => [row.id, row]));
    const ordered = rowOrder.map(id => byId.get(id)).filter(Boolean) as StudentRow[];
    const missing = data.studentRows.filter(row => !rowOrder.includes(row.id));
    return [...ordered, ...missing];
  }, [data, rowOrder]);
  // Il filtro si valuta sul server: le righe che lo soddisfano arrivano con la vista. Una riga modificata
  // resta visibile finché il filtro non si riapplica, e le righe aggiunte qui restano visibili.
  const [addedRows, setAddedRows] = useState<Set<string>>(new Set());
  const matching = useMemo(() => view?.matchingRows ? new Set(view.matchingRows) : null, [view?.matchingRows]);
  useEffect(() => setAddedRows(new Set()), [matching]);
  const shownRows = useMemo(() => matching ? orderedRows.filter(row => matching.has(row.id) || addedRows.has(row.id)) : orderedRows,
    [orderedRows, matching, addedRows]);
  // La selezione comprende soltanto righe visibili.
  useEffect(() => {
    if (!matching) return;
    setSelected(current => {
      const visible = new Set(shownRows.map(row => row.id));
      return [...current].every(id => visible.has(id)) ? current : new Set([...current].filter(id => visible.has(id)));
    });
  }, [shownRows, matching]);

  function replaceViews(views: TableView[]) {
    setData(current => current && { ...current, tableViews: views });
  }

  function setActiveView(saved: TableView) {
    setData(current => {
      if (!current) return current;
      const others = current.tableViews.filter(item => item.id !== saved.id && item.id !== null).map(item => ({ ...item, active: false }));
      return { ...current, tableViews: [...others, saved].sort((a, b) => a.name.localeCompare(b.name, 'it')) };
    });
  }

  /** Le modifiche alla vista si salvano subito, una richiesta alla volta. */
  function updateView(settings: Partial<ViewSettings>) {
    if (!view) return;
    const next = { ...view, ...settings };
    setData(current => current && { ...current, tableViews: current.tableViews.map(item => item === view ? next : item) });
    saveQueue.current = saveQueue.current.then(async () => {
      try {
        const result = await graphql<{ saveTableView: MutationResult<{ view: TableView | null }> }>(operations.saveTableView, { input: {
          tableId, viewId: viewIdRef.current, name: next.name, ...viewInput(next),
        } });
        const saved = requireSuccess(result.saveTableView).view;
        if (saved) { viewIdRef.current = saved.id; setActiveView(saved); }
      } catch (failure) { setError(message(failure, 'Impossibile salvare la vista.')); }
    });
  }

  async function createView(name: string) {
    if (!view) return;
    const result = await graphql<{ saveTableView: MutationResult<{ view: TableView | null }> }>(operations.saveTableView, { input: {
      tableId, viewId: null, name, ...viewInput(view),
    } });
    const saved = requireSuccess(result.saveTableView).view;
    if (saved) setActiveView(saved);
  }

  async function renameView(name: string) {
    if (!view) return;
    const result = await graphql<{ saveTableView: MutationResult<{ view: TableView | null }> }>(operations.saveTableView, { input: {
      tableId, viewId: view.id, name, ...viewInput(view),
    } });
    const saved = requireSuccess(result.saveTableView).view;
    if (saved) {
      setData(current => current && { ...current, tableViews: [...current.tableViews.filter(item => item !== view && item.id !== saved.id).map(item => ({ ...item, active: false })), saved].sort((a, b) => a.name.localeCompare(b.name, 'it')) });
    }
  }

  async function selectView(id: string) {
    setError('');
    try {
      const result = await graphql<{ selectTableView: MutationResult<{ view: TableView | null }> }>(operations.selectTableView, { viewId: id });
      const saved = requireSuccess(result.selectTableView).view;
      if (saved) setActiveView(saved);
    } catch (failure) { setError(message(failure, 'Impossibile aprire la vista.')); }
  }

  async function deleteView() {
    if (!view?.id || !window.confirm(`Eliminare la vista «${view.name}»? I dati della tabella non vengono modificati.`)) return;
    setError('');
    try {
      const result = await graphql<{ deleteTableView: MutationResult<{ views: TableView[] | null }> }>(operations.deleteTableView, { viewId: view.id });
      const views = requireSuccess(result.deleteTableView).views;
      if (views) replaceViews(views);
    } catch (failure) { setError(message(failure, 'Impossibile eliminare la vista.')); }
  }

  function sortBy(column: TableColumn) {
    const first = view?.rowSort[0];
    const descending = first?.columnId === column.id && !first.descending;
    const sort: RowSort[] = [{ columnId: column.id, descending }];
    updateView({ rowSort: sort });
  }

  function moveColumn(column: TableColumn, delta: number) {
    if (!view) return;
    // Lo spostamento avviene tra le colonne visibili, lasciando al loro posto quelle nascoste.
    const visibleIds = visibleColumns.map(item => item.id);
    const index = visibleIds.indexOf(column.id);
    const target = visibleIds[index + delta];
    if (!target) return;
    const order = [...view.columnOrder];
    const from = order.indexOf(column.id);
    const to = order.indexOf(target);
    [order[from], order[to]] = [order[to], order[from]];
    updateView({ columnOrder: order });
  }

  async function deleteColumn(column: TableColumn) {
    if (!window.confirm(`Eliminare la colonna «${column.name}» e tutti i suoi valori? L'operazione non può essere annullata.`)) return;
    setError('');
    try {
      const result = await graphql<{ deleteColumn: MutationResult<{ column: { id: string } | null }> }>(operations.deleteColumn, { columnId: column.id });
      requireSuccess(result.deleteColumn);
      setData(current => current && {
        ...current,
        tableColumns: current.tableColumns.filter(item => item.id !== column.id),
        studentRows: current.studentRows.map(row => ({ ...row, cells: row.cells.filter(cell => cell.columnId !== column.id) })),
        tableViews: current.tableViews.map(item => ({ ...item, columnOrder: item.columnOrder.filter(id => id !== column.id), hiddenColumns: item.hiddenColumns.filter(id => id !== column.id), uncoloredColumns: item.uncoloredColumns.filter(id => id !== column.id), rowSort: item.rowSort.filter(sort => sort.columnId !== column.id) })),
      });
    } catch (failure) { setError(message(failure, 'Impossibile eliminare la colonna.')); }
  }

  async function deleteSelected() {
    if (!data) return;
    const rows = data.studentRows.filter(row => selected.has(row.id));
    if (!rows.length) return;
    const names = rows.slice(0, 5).map(row => `• ${studentName(row) || 'senza nome'}${row.matricola ? ` (${row.matricola})` : ''}`);
    if (rows.length > 5) names.push(`… e altri ${rows.length - 5}`);
    const subject = rows.length === 1 ? 'lo studente selezionato' : `i ${rows.length} studenti selezionati`;
    if (!window.confirm(`Rimuovere da questa tabella ${subject}, con tutti i loro valori?\n\n${names.join('\n')}\n\nLe altre tabelle del corso non vengono modificate. L'operazione non può essere annullata.`)) return;
    setError(''); setDeleting(true);
    try {
      const result = await graphql<{ deleteStudents: MutationResult<{ deletedIds: string[] | null }> }>(operations.deleteStudents, { input: { tableId, rowIds: rows.map(row => row.id) } });
      const removed = new Set(requireSuccess(result.deleteStudents).deletedIds ?? []);
      setData(current => current && { ...current, studentRows: current.studentRows.filter(row => !removed.has(row.id)) });
      setRowOrder(order => order.filter(id => !removed.has(id)));
      setSelected(current => new Set([...current].filter(id => !removed.has(id))));
    } catch (failure) { setError(message(failure, 'Impossibile rimuovere gli studenti.')); }
    finally { setDeleting(false); }
  }

  async function fillSelected(column: TableColumn, value: string) {
    const rowIds = data ? data.studentRows.filter(row => selected.has(row.id)).map(row => row.id) : [];
    if (!rowIds.length) return;
    const result = await graphql<{ setCells: MutationResult<{ rows: StudentRow[] | null }> }>(operations.setCells, { input: { tableId, columnId: column.id, rowIds, value } });
    const updated = new Map((requireSuccess(result.setCells).rows ?? []).map(row => [row.id, row]));
    setData(current => current && { ...current, studentRows: current.studentRows.map(row => updated.get(row.id) ?? row) });
  }

  async function deleteTable(table: CourseTable) {
    const count = data ? ` e i suoi ${data.studentRows.length} studenti` : '';
    if (!window.confirm(`Eliminare la tabella «${table.name}»${count}, con colonne, valori e viste? Le altre tabelle e i compiti del corso non vengono modificati. L'operazione non può essere annullata.`)) return;
    setError(''); setDeleting(true);
    try {
      requireSuccess((await graphql<{ deleteTable: MutationResult<object> }>(operations.deleteTable, { id: table.id })).deleteTable);
      window.location.hash = courseHref(table.courseId);
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); }
    finally { setDeleting(false); }
  }

  async function leaveTable(table: CourseTable) {
    if (!window.confirm(`Uscire dalla tabella «${table.name}»? Non potrai più vederla né modificarla, a meno di un nuovo invito da un docente del corso. Le tue viste di questa tabella vengono eliminate.`)) return;
    setError(''); setDeleting(true);
    try {
      requireSuccess((await graphql<{ leaveSharedTable: MutationResult<object> }>(operations.leaveSharedTable, { tableId: table.id })).leaveSharedTable);
      window.location.hash = '#/';
    } catch (failure) { setError(message(failure, 'Uscita non riuscita.')); setDeleting(false); }
  }

  function columnSaved(column: TableColumn) {
    setData(current => {
      if (!current) return current;
      const exists = current.tableColumns.some(item => item.id === column.id);
      return {
        ...current,
        tableColumns: exists ? current.tableColumns.map(item => item.id === column.id ? column : item) : [...current.tableColumns, column],
        // Le nuove colonne compaiono in fondo a tutte le viste, come sul server.
        tableViews: exists ? current.tableViews : current.tableViews.map(item => ({ ...item, columnOrder: [...item.columnOrder, column.id] })),
      };
    });
    setDialog(null);
    // I valori calcolati arrivano con le righe: si ricaricano quando la formula è nuova o cambiata.
    if (column.formula) {
      graphql<{ studentRows: StudentRow[] }>(operations.tableRows, { tableId }).then(
        result => setData(current => current && { ...current, studentRows: result.studentRows }),
        failure => setError(message(failure, 'Impossibile aggiornare i valori calcolati.')));
    }
  }

  async function commitCell(row: StudentRow, column: TableColumn, value: string): Promise<string | null> {
    try {
      const result = await graphql<{ setCell: MutationResult<{ row: StudentRow | null }> }>(operations.setCell, { input: { rowId: row.id, columnId: column.id, value } });
      const updated = requireSuccess(result.setCell).row;
      if (updated) setData(current => current && { ...current, studentRows: current.studentRows.map(item => item.id === updated.id ? updated : item) });
      return null;
    } catch (failure) { return message(failure, 'Salvataggio non riuscito.'); }
  }

  const loaded = meta.meta;
  // Chi riceve una condivisione non apre la pagina del corso: il corso è un segmento non cliccabile.
  useBreadcrumbs(loaded
    ? [{ label: courseLabel(loaded.course), href: loaded.shared ? undefined : courseHref(loaded.course.id) },
      // La pagina della tabella non ha una riga di intestazione: i dettagli stanno nella barra.
      { label: loaded.table.name, detail: [tableDetails(loaded.table), loaded.shared && 'condivisa', data && `${data.studentRows.length} studenti`].filter(Boolean).join(' · ') }]
    : [{ label: LOADING }, { label: LOADING }]);
  if (loadError || meta.error) return <LoadError text={loadError || meta.error} onRetry={() => setRevision(value => value + 1)} />;
  if (meta.loading) return <p role="status">Caricamento…</p>;
  if (!meta.meta) return <NotFound text="Tabella non trovata." />;
  const { course, table, shared } = meta.meta;
  const sort = view?.rowSort[0];
  const writable = data?.tableColumns.some(column => column.access === 'WRITE' && column.kind !== 'MATRICOLA') ?? false;

  return <>
    {shared && data && <p className="hint">Tabella condivisa da un docente del corso: vedi soltanto le colonne condivise con te{writable
      ? ' e puoi modificare le celle di quelle in scrittura' : ', in sola lettura'}. Per aggiungere studenti o colonne rivolgiti ai docenti.</p>}
    {notice && <div role="status" className="notice">{notice} <button type="button" onClick={() => setNotice('')}>Chiudi</button></div>}
    {error && <div role="alert" className="error">{error} <button type="button" onClick={() => setError('')}>Chiudi</button></div>}
    {!data || !view ? <p role="status">Caricamento…</p> : <>
      <div className="toolbar">
        {/* Vista, colonne e filtro in un gruppo: colonne e filtro appartengono alla vista. */}
        <div className="button-group" role="group" aria-label="Vista">
        {/* Un solo menu per la vista: le viste da scegliere, poi i comandi per gestirle. */}
        <Menu label={<>Vista: <strong>{view.name}</strong> ▾</>} title="Scegli o gestisci le viste">{close => <>
          {data.tableViews.map(item => <button key={item.id ?? 'default'} type="button" role="menuitemradio" aria-checked={item.id === view.id}
            onClick={() => { close(); if (item.id && item.id !== view.id) void selectView(item.id); }}>
            <span className="menu-check" aria-hidden="true">{item.id === view.id ? '✓' : ''}</span>{item.name}</button>)}
          <hr className="menu-separator" />
          <button type="button" role="menuitem" onClick={() => { close(); setDialog({ type: 'new-view' }); }}>Clona vista</button>
          <button type="button" role="menuitem" onClick={() => { close(); setDialog({ type: 'rename-view' }); }}>Rinomina vista</button>
          <button type="button" role="menuitem" disabled={!view.id} onClick={() => { close(); void deleteView(); }}>Elimina vista</button>
        </>}</Menu>
        <button type="button" className="secondary" onClick={() => setDialog({ type: 'columns' })}>Colonne{view.hiddenColumns.length ? ` (${view.hiddenColumns.length} nascoste)` : ''}</button>
        <button type="button" className="secondary" onClick={() => setDialog({ type: 'filter' })}>{view.filter ? 'Modifica filtro' : 'Filtro'}</button>
        </div>
        <span className="spacer" />
        <button type="button" className="secondary" disabled={!data.tableColumns.some(hasDistribution)} title="Grafico della distribuzione di una colonna voto o numero sulle righe mostrate"
          onClick={() => setDialog({ type: 'distribution' })}>Distribuzione…</button>
        <Menu label="Tabella ▾" title="Comandi della tabella">{close => <>
          {!shared && <button type="button" role="menuitem" onClick={() => { close(); setNotice(''); setDialog({ type: 'csv' }); }}>Carica CSV…</button>}
          <button type="button" role="menuitem" disabled={!visibleColumns.length} title="Scarica le righe e le colonne visibili della vista, nell'ordine mostrato"
            onClick={() => { close(); setDialog({ type: 'export' }); }}>Esporta CSV…</button>
          {!shared && <button type="button" role="menuitem" title="Condividi la tabella, o alcune colonne, con chi non è docente del corso"
            onClick={() => { close(); setDialog({ type: 'shares' }); }}>Condivisioni…</button>}
          {shared
            ? <button type="button" role="menuitem" className="danger" disabled={deleting} onClick={() => { close(); void leaveTable(table); }}>Esci dalla tabella…</button>
            : <button type="button" role="menuitem" className="danger" disabled={deleting} onClick={() => { close(); void deleteTable(table); }}>Elimina tabella…</button>}
        </>}</Menu>
        {!shared && <button type="button" className={adding ? 'secondary' : undefined} aria-pressed={adding}
          disabled={!visibleColumns.some(column => ['MATRICOLA', 'LAST_NAME', 'FIRST_NAME'].includes(column.kind))}
          title="Aggiunge una riga in fondo alla tabella; servono le colonne matricola, cognome o nome visibili"
          onClick={() => { setAdding(value => !value); if (!adding) setTimeout(() => document.querySelector<HTMLInputElement>('[data-new-student]')?.focus()); }}>+ Studente</button>}
        {!shared && <button type="button" onClick={() => setDialog({ type: 'add-column' })}>+ Colonna</button>}
      </div>
      {view.filter && <div className="filter-bar" role="region" aria-label="Filtro delle righe">
        <span><span className="muted">Filtro:</span> <FilterText filter={view.filter} columns={data.tableColumns} /></span>
        <strong>{shownRows.length} di {data.studentRows.length} studenti</strong>
        <span className="spacer" />
        <button type="button" className="secondary small" disabled={!view.id} title="Ricalcola le righe che soddisfano il filtro dopo le modifiche"
          onClick={() => { if (view.id) void selectView(view.id); }}>Riapplica</button>
        <button type="button" className="icon-button" aria-label="Togli il filtro" title="Togli il filtro" onClick={() => updateView({ filter: null, matchingRows: null })}>✕</button>
      </div>}
      {selected.size > 0 && <div className="selection-bar" role="region" aria-label="Righe selezionate">
        <strong>{selected.size === 1 ? '1 studente selezionato' : `${selected.size} studenti selezionati`}</strong>
        <button type="button" className="secondary small" onClick={() => setSelected(new Set())}>Deseleziona</button>
        <span className="spacer" />
        {writable && <button type="button" className="secondary small" onClick={() => setDialog({ type: 'fill' })}>Imposta valore…</button>}
        {!shared && <button type="button" className="secondary small danger" disabled={deleting} onClick={() => void deleteSelected()}>{deleting ? 'Rimozione…' : 'Rimuovi dalla tabella…'}</button>}
      </div>}
      {visibleColumns.length
        ? <Grid columns={visibleColumns} rows={shownRows} onCommit={commitCell} selected={selected} onSelect={setSelected} uncolored={view.uncoloredColumns}
            header={(column, label) => <div className="column-header">
              <button type="button" className="sort-button" onClick={() => sortBy(column)} title={`Ordina per «${column.name}»`}>
                {label}{sort?.columnId === column.id ? (sort.descending ? ' ▼' : ' ▲') : ''}
              </button>
              <Menu label="⋮" title={`Opzioni della colonna ${column.name}`}>{close => <>
                {!shared && <button type="button" role="menuitem" onClick={() => { close(); setDialog({ type: 'edit-column', column }); }}>{isNumberKind(column.kind) || isTextKind(column.kind) || column.formula ? 'Rinomina e configura…' : 'Rinomina…'}</button>}
                <button type="button" role="menuitem" onClick={() => { close(); moveColumn(column, -1); }}>Sposta a sinistra</button>
                <button type="button" role="menuitem" onClick={() => { close(); moveColumn(column, 1); }}>Sposta a destra</button>
                <button type="button" role="menuitem" onClick={() => { close(); updateView({ hiddenColumns: [...view.hiddenColumns, column.id] }); }}>Nascondi</button>
                {column.kind === 'GRADE' && <button type="button" role="menuitem" title={column.grade?.passThreshold ? undefined : 'I colori richiedono la sufficienza della colonna'}
                  onClick={() => { close(); updateView({ uncoloredColumns: view.uncoloredColumns.includes(column.id) ? view.uncoloredColumns.filter(id => id !== column.id) : [...view.uncoloredColumns, column.id] }); }}>
                  {view.uncoloredColumns.includes(column.id) ? 'Mostra i colori' : 'Nascondi i colori'}</button>}
                {!shared && !isBuiltin(column) && <button type="button" role="menuitem" className="danger" onClick={() => { close(); void deleteColumn(column); }}>Elimina colonna…</button>}
              </>}</Menu>
            </div>}
            footer={shared || !adding ? undefined : column => <NewStudentField column={column} draft={draft} onChange={setDraft} />} />
        : <div className="empty-state"><p>Tutte le colonne sono nascoste in questa vista.</p><button type="button" onClick={() => setDialog({ type: 'columns' })}>Mostra colonne</button></div>}
      {!shared && adding && <NewStudent tableId={tableId} draft={draft} onDraft={setDraft} onClose={() => { setAdding(false); setDraft(EMPTY_DRAFT); }} onAdded={row => {
        setData(current => current && { ...current, studentRows: [...current.studentRows, row] });
        setRowOrder(order => [...order, row.id]);
        setAddedRows(current => new Set([...current, row.id]));
      }} />}
      <p className="hint">Frecce per spostarsi · Invio o digitazione per modificare · Invio/Tab per confermare · Esc per annullare · Canc per svuotare · Maiusc+Spazio o casella per selezionare la riga, Maiusc+frecce o Maiusc+clic per un intervallo, Ctrl+A per tutte</p>
    </>}
    {dialog?.type === 'distribution' && data && view && <DistributionDialog columns={orderedColumns} hidden={view.hiddenColumns}
      sortColumnId={view.rowSort[0]?.columnId ?? null} rows={shownRows} selected={selected} onClose={() => setDialog(null)} />}
    {dialog?.type === 'export' && view && <ExportDialog fileName={`${table.date ? `${table.date}-` : ''}${table.name} - ${view.name}`} columns={visibleColumns} rows={shownRows} selected={selected} onClose={() => setDialog(null)} />}
    {dialog?.type === 'add-column' && <ColumnDialog tableId={tableId} columns={data?.tableColumns ?? []} rows={orderedRows} onSaved={columnSaved} onClose={() => setDialog(null)} />}
    {dialog?.type === 'edit-column' && <ColumnDialog tableId={tableId} column={dialog.column} columns={data?.tableColumns ?? []} rows={orderedRows} onSaved={columnSaved} onClose={() => setDialog(null)} />}
    {dialog?.type === 'columns' && data && view && <ColumnsDialog columns={data.tableColumns} view={view} onChange={updateView} onClose={() => setDialog(null)} />}
    {dialog?.type === 'new-view' && view && <NameDialog title="Clona vista" initial={`${view.name} (copia)`} action="Clona" onSubmit={createView} onClose={() => setDialog(null)} />}
    {dialog?.type === 'csv' && <Dialog title={`Carica CSV in «${table.name}»`} wide onClose={() => { if (!importing) setDialog(null); }}>
      <CsvImport courseId={course.id} tableId={tableId} disabled={false} onBusy={setImporting} onImported={merge => {
        setDialog(null);
        setNotice(`Importazione completata: ${merge.addedCount} studenti aggiunti, ${merge.updatedCount} aggiornati.`);
        setRevision(value => value + 1);
      }} />
    </Dialog>}
    {dialog?.type === 'filter' && data && view && <FilterDialog tableId={tableId} columns={data.tableColumns} rows={orderedRows} filter={view.filter}
      onApply={filter => { setDialog(null); updateView({ filter, matchingRows: null }); }} onClose={() => setDialog(null)} />}
    {dialog?.type === 'fill' && data && view && <FillDialog count={selected.size}
      columns={view.columnOrder.map(id => data.tableColumns.find(column => column.id === id)).filter(Boolean) as TableColumn[]}
      onSubmit={fillSelected} onClose={() => setDialog(null)} />}
    {dialog?.type === 'shares' && data && <SharesDialog table={table} columns={data.tableColumns} onClose={() => setDialog(null)} />}
    {dialog?.type === 'rename-view' && view && <NameDialog title="Rinomina vista" initial={view.name} action="Rinomina" onSubmit={renameView} onClose={() => setDialog(null)} />}
  </>;
}

/* Riga per aggiungere studenti: i campi compaiono sotto le colonne anagrafiche visibili. */

type Draft = { matricola: string; lastName: string; firstName: string };
const EMPTY_DRAFT: Draft = { matricola: '', lastName: '', firstName: '' };
const FIELDS: Partial<Record<TableColumn['kind'], [keyof Draft, string]>> = {
  MATRICOLA: ['matricola', '+ Matricola'], LAST_NAME: ['lastName', 'Cognome'], FIRST_NAME: ['firstName', 'Nome'],
};

function NewStudentField({ column, draft, onChange }: { column: TableColumn; draft: Draft; onChange: (draft: Draft) => void }) {
  const field = FIELDS[column.kind];
  if (!field) return null;
  const [name, placeholder] = field;
  return <input form="new-student" data-new-student={name} aria-label={`${column.name} del nuovo studente`} placeholder={placeholder}
    value={draft[name]} onChange={event => onChange({ ...draft, [name]: event.target.value })} maxLength={name === 'matricola' ? 64 : 200} autoComplete="off" />;
}

function NewStudent({ tableId, draft, onDraft, onAdded, onClose }: {
  tableId: string; draft: Draft; onDraft: (draft: Draft) => void; onAdded: (row: StudentRow) => void; onClose: () => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!draft.matricola.trim() && !draft.lastName.trim() && !draft.firstName.trim()) return;
    setPending(true); setError('');
    try {
      const result = await graphql<{ addStudent: MutationResult<{ row: StudentRow | null }> }>(operations.addStudent, { input: { tableId, matricola: draft.matricola || null, lastName: draft.lastName, firstName: draft.firstName } });
      const row = requireSuccess(result.addStudent).row;
      if (row) onAdded(row);
      onDraft(EMPTY_DRAFT);
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally {
      setPending(false);
      setTimeout(() => document.querySelector<HTMLInputElement>('[data-new-student]')?.focus());
    }
  }
  return <form id="new-student" className="new-student" onSubmit={submit}>
    {error && <p role="alert" className="error">{error}</p>}
    <button className="small" disabled={pending}>Aggiungi studente</button>
    <button type="button" className="secondary small" onClick={onClose}>Chiudi</button>
  </form>;
}
