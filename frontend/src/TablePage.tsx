import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseTable, ExamSummary, Formula, MutationResult, RowSort, SharedTable, StudentRow, TableColumn, TableView } from './api';
import ColumnDialog from './ColumnDialog';
import FormulaEditor, { formulaInput, formulaText, isComplete, treeFromFormula, useFormulaFunctions, useLinkableTables } from './FormulaEditor';
import type { FormulaTree } from './FormulaEditor';
import CsvImport from './CsvImport';
import { KIND_LABELS, isBuiltin, isNumberKind, isTextKind, sortRows, studentName } from './columns';
import { LoadError, NotFound, courseDetails, courseHref, courseCrumb, examHref, message, tableDetails, useList, viewSegment, Required, RequiredLegend } from './common';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import Dialog from './Dialog';
import { ExamForm, TableForm } from './Tables';
import { TablePublication } from './Publication';
import DistributionDialog from './Distribution';
import Grid from './Grid';
import { stableRead, useLiveUpdates } from './live';
import SharesDialog from './Shares';
import SortCriteria, { SortMark, sortText } from './SortCriteria';
import { CopyDialog, CsvDialog, PdfDialog } from './ViewExport';

/** tableViews: la vista predefinita e quelle salvate, come sul server; view: la vista mostrata, che ha
 *  l'identificativo di una vista salvata soltanto finché è uguale a essa. */
type TableData = { tableColumns: TableColumn[]; studentRows: StudentRow[]; tableViews: TableView[]; view: TableView };
type FreshData = Omit<TableData, 'view'>;
type ViewSettings = Pick<TableView, 'columnOrder' | 'hiddenColumns' | 'uncoloredColumns' | 'rowSort' | 'filter' | 'matchingRows'>;

/** Vista con le sole colonne esistenti: le nuove in fondo, come sul server; un filtro su una colonna che non c'è più si toglie. */
function fitView(view: TableView, columns: TableColumn[]): TableView {
  const ids = columns.map(column => column.id);
  const known = new Set(ids);
  const order = view.columnOrder.filter(id => known.has(id));
  const present = new Set(order);
  const broken = view.filter?.nodes.some(node => node.column && !known.has(node.column));
  return { ...view, columnOrder: [...order, ...ids.filter(id => !present.has(id))], hiddenColumns: view.hiddenColumns.filter(id => known.has(id)),
    uncoloredColumns: view.uncoloredColumns.filter(id => known.has(id)), rowSort: view.rowSort.filter(item => known.has(item.columnId)),
    ...(broken ? { filter: null, matchingRows: null } : {}) };
}

/** Campi della vista per saveTableView. */
function viewInput(view: TableView) {
  return { columnOrder: view.columnOrder, hiddenColumns: view.hiddenColumns, uncoloredColumns: view.uncoloredColumns, rowSort: view.rowSort, filter: view.filter };
}

/** Le due viste mostrano le stesse cose, a parte il nome e le righe calcolate per il filtro. */
function sameSettings(a: TableView, b: TableView): boolean {
  const key = (view: TableView) => JSON.stringify([view.columnOrder, [...view.hiddenColumns].sort(), [...view.uncoloredColumns].sort(),
    view.rowSort.map(item => [item.columnId, item.descending]),
    view.filter && [view.filter.root, view.filter.nodes.map(node => [node.column ?? null, node.number ?? null, node.boolean ?? null, node.text ?? null, node.function ?? null, node.args])]]);
  return key(a) === key(b);
}

/** Le viste salvate e quella mostrata adattate alle nuove colonne della tabella. */
const fitViews = (data: TableData, columns: TableColumn[]) => ({ tableViews: data.tableViews.map(item => fitView(item, columns)), view: fitView(data.view, columns) });
const unnamed = (view: TableView): TableView => ({ ...view, id: null, name: '' });
const sameName = (a: string, b: string) => a.trim().localeCompare(b.trim(), 'it', { sensitivity: 'base' }) === 0;

/** Colonne, righe e viste rilette. La vista mostrata resta quella della pagina (ordine delle righe e filtro
 *  non cambiano finché non si riapplicano); se quella salvata è cambiata o non c'è più, diventa la predefinita. */
function mergeFresh(shown: TableView, fresh: FreshData): TableData {
  const view = fitView(shown, fresh.tableColumns);
  const saved = view.id === null ? undefined : fresh.tableViews.find(item => item.id === view.id);
  return { ...fresh, view: saved && sameSettings(saved, view) ? { ...view, name: saved.name } : unnamed(view) };
}

/** Identificativo della vista nell'indirizzo della pagina. */
function viewInHash(): string | null {
  const match = /\/vista\/([^/]+)$/.exec(window.location.hash);
  return match ? decodeURIComponent(match[1]) : null;
}

/** Vista nell'indirizzo, senza aggiungere voci alla cronologia: ricaricando la pagina si ritrova. */
function showInHash(viewId: string | null) {
  if (viewInHash() === viewId) return;
  const base = window.location.hash.replace(/\/vista\/[^/]*$/, '');
  window.history.replaceState(window.history.state, '', `${base}${viewId ? viewSegment(viewId) : ''}`);
}

/** Filtro delle righe della vista: una formula sì/no, scelta con lo stesso editor delle colonne calcolate. */
function FilterDialog({ tableId, columns, rows, filter, shared, onApply, onClose }: {
  tableId: string; columns: TableColumn[]; rows: StudentRow[]; filter: Formula | null; shared: boolean; onApply: (filter: Formula | null) => void; onClose: () => void;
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
      <p className="hint">Mostra soltanto gli studenti che soddisfano la condizione, per esempio «Voto maggiore o uguale a 18» o «Gruppo uguale a B». I dati non cambiano.</p>
      <FormulaEditor tableId={tableId} columns={columns} rows={rows} tree={tree} type="BOOLEAN" filter shared={shared} onChange={setTree} />
      <div className="dialog-actions">
        {filter && <button type="button" className="secondary danger" onClick={() => onApply(null)}>Togli il filtro</button>}
        <span className="spacer" />
        <button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Applica filtro</button>
      </div>
    </form>
  </Dialog>;
}

/** Menu a discesa. Con floating l'elenco sta sopra tutta la pagina (popover), per i menu dentro contenitori
 *  con scorrimento che lo ritaglierebbero: si apre sotto il pulsante, o sopra se sotto non c'è posto, e si
 *  chiude quando la pagina o il contenitore scorrono. */
function Menu({ label, title, className = '', role = 'menu', floating = false, children }: { label: ReactNode; title: string; className?: string; role?: 'menu' | 'dialog'; floating?: boolean; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const list = listRef.current;
    if (!open || !floating || !list || !ref.current) return;
    list.showPopover();
    const button = ref.current.getBoundingClientRect();
    const { width, height } = list.getBoundingClientRect();
    const below = button.bottom + 4;
    const top = below + height <= window.innerHeight - 8 ? below : Math.max(8, button.top - 4 - height);
    list.style.top = `${top}px`;
    list.style.left = `${Math.max(8, Math.min(button.right, window.innerWidth - 8) - width)}px`;
    const onMove = (event: Event) => { if (!list.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('scroll', onMove, true);
    window.addEventListener('resize', onMove);
    return () => { document.removeEventListener('scroll', onMove, true); window.removeEventListener('resize', onMove); };
  }, [open, floating]);
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey); };
  }, [open]);
  return <div className={`menu ${className}`.trim()} ref={ref}>
    <button type="button" className="menu-button" aria-haspopup={role} aria-expanded={open} aria-label={title} title={title} onClick={() => setOpen(value => !value)}>{label}</button>
    {open && <div ref={listRef} popover={floating ? 'manual' : undefined} className={floating ? 'menu-list floating' : 'menu-list'} role={role} aria-label={role === 'dialog' ? title : undefined}>{children(() => setOpen(false))}</div>}
  </div>;
}

/** Pulsante della vista con un filtro attivo: conteggio delle righe, formula e comandi del filtro nel menu. */
function FilterMenu({ tableId, shared, filter, columns, shown, total, onEdit, onReapply, onRemove }: {
  tableId: string; shared: boolean; filter: Formula; columns: TableColumn[]; shown: number; total: number; onEdit: () => void; onReapply: () => void; onRemove: () => void;
}) {
  const { functions } = useFormulaFunctions();
  // Le colonne delle altre prove si leggono soltanto se il filtro ne usa.
  const known = new Set(columns.map(column => column.id));
  const { tables } = useLinkableTables(tableId, !shared && filter.nodes.some(node => node.column && !known.has(node.column)));
  const formula = functions.length ? formulaText(treeFromFormula(filter), functions, columns, tables) : '…';
  return <Menu className="filter-menu" label={`Filtro: ${shown} di ${total} ▾`} title={`Filtro: ${formula} (${shown} di ${total} studenti)`}>{close => <>
    <p className="filter-text">{formula}</p>
    <hr className="menu-separator" />
    <button type="button" role="menuitem" onClick={() => { close(); onEdit(); }}>Modifica filtro…</button>
    <button type="button" role="menuitem" title="Ricalcola le righe che soddisfano il filtro dopo le modifiche"
      onClick={() => { close(); onReapply(); }}>Riapplica</button>
    <button type="button" role="menuitem" onClick={() => { close(); onRemove(); }}>Togli il filtro</button>
  </>}</Menu>;
}

/** onSubmit restituisce false se l'utente ha rinunciato: la finestra resta aperta. */
function NameDialog({ title, hint, initial, suggestions = [], action, onSubmit, onClose }: {
  title: string; hint?: string; initial: string; suggestions?: string[]; action: string; onSubmit: (name: string) => Promise<boolean>; onClose: () => void;
}) {
  const [name, setName] = useState(initial);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try { if (await onSubmit(name)) onClose(); }
    catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }
  return <Dialog title={title} onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        {hint && <p className="hint">{hint}</p>}
        <RequiredLegend />
        <label><span>Nome<Required /></span><input value={name} onChange={event => setName(event.target.value)} required maxLength={100} autoFocus
          list={suggestions.length ? 'name-suggestions' : undefined} /></label>
        {suggestions.length > 0 && <datalist id="name-suggestions">{suggestions.map(item => <option key={item} value={item} />)}</datalist>}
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
    <p>Visibilità e ordine cambiano soltanto ciò che vedi, non le viste salvate. Trascina ⋮⋮ per spostare una colonna.</p>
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

/** Compiti della prova, riletti a ogni apertura del menu. */
function ExamsMenu({ table, onCreate }: { table: CourseTable; onCreate: () => void }) {
  const exams = useList<ExamSummary>(operations.exams, 'exams', table.courseId, 0);
  const items = exams.items.filter(exam => exam.tableId === table.id);
  return <>
    {exams.loading ? <p role="status">Caricamento…</p> : exams.error ? <p role="alert">{exams.error}</p> : !items.length ? <p>Nessun compito</p>
      : items.map(exam => <a key={exam.id} role="menuitem" href={examHref(table.courseId, exam.id)}>{exam.title}</a>)}
    <hr className="menu-separator" />
    <button type="button" role="menuitem" onClick={onCreate}>Nuovo compito…</button>
  </>;
}

/**
 * Pagina della tabella di una prova. Con courseId la apre un docente del corso; senza, è una tabella condivisa con
 * l'utente, che vede soltanto le colonne condivise e ne modifica soltanto le celle in scrittura.
 */
export default function TablePage({ courseId, tableId }: { courseId: string | null; tableId: string }) {
  const [revision, setRevision] = useState(0);
  const meta = useTableMeta(courseId, tableId, revision);
  const [data, setData] = useState<TableData | null>(null);
  const [loadError, setLoadError] = useState('');
  const [rowOrder, setRowOrder] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [dialog, setDialog] = useState<null | { type: 'add-column' } | { type: 'edit-column'; column: TableColumn } | { type: 'columns' } | { type: 'save-view' } | { type: 'rename-view' } | { type: 'csv' } | { type: 'fill' } | { type: 'filter' } | { type: 'export-csv' } | { type: 'export-pdf' } | { type: 'copy' } | { type: 'distribution' } | { type: 'shares' } | { type: 'edit-table' } | { type: 'publication' } | { type: 'exam' }>(null);
  const [importing, setImporting] = useState(false);
  // Pubblicazione cambiata nella finestra: la prova si rilegge alla chiusura.
  const published = useRef(false);
  const [notice, setNotice] = useState('');
  // Vista salvata da cui si è partiti prima delle modifiche: è il nome proposto per salvare.
  const [origin, setOrigin] = useState('');
  // Conta le viste aperte, per riordinare le righe anche se l'ordinamento è lo stesso.
  const [opened, setOpened] = useState(0);
  // Una risposta superata da una richiesta successiva sulla vista si ignora.
  const viewRequest = useRef(0);
  // Vista mostrata, da conservare quando la tabella si ricarica (per esempio dopo un CSV).
  const shownView = useRef<TableView | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  // La riga di inserimento di uno studente compare soltanto con «+ Studente».
  const [adding, setAdding] = useState(false);
  // Selezione temporanea delle righe: non viene salvata e non fa parte della vista.
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    let active = true;
    setData(null); setLoadError(''); setSelected(new Set());
    const load = async () => {
      const fresh = await graphql<FreshData>(operations.tableData, { tableId });
      const shown = shownView.current;
      if (shown) {
        const merged = mergeFresh(shown, fresh);
        if (!merged.view.filter) return merged;
        // Un filtro che non vale più, per esempio perché una colonna ha cambiato tipo, si toglie.
        const matching = await graphql<{ tableFilterRows: string[] }>(operations.tableFilterRows, { tableId, filter: merged.view.filter }).catch(() => null);
        return { ...merged, view: matching ? { ...merged.view, matchingRows: matching.tableFilterRows } : { ...unnamed(merged.view), filter: null, matchingRows: null } };
      }
      const wanted = viewInHash();
      const found = fresh.tableViews.find(item => item.id === wanted);
      if (!found && active) setError('La vista indicata nel collegamento non esiste più o non è accessibile.');
      return { ...fresh, view: found ?? fresh.tableViews[0] };
    };
    load().then(
      result => { if (active) setData(result); },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [tableId, revision]);

  // Modifiche di altri utenti (colleghi, condivisioni): si rileggono colonne e righe.
  const refreshLive = useCallback(() => {
    stableRead(() => graphql<FreshData>(operations.tableLive, { tableId })).then(
      fresh => { if (fresh) setData(current => current && current.studentRows.every(row => row.tableId === tableId) ? mergeFresh(current.view, fresh) : current); },
      failure => setError(message(failure, 'Aggiornamento della tabella non riuscito: ricaricare la pagina.')));
  }, [tableId]);
  useLiveUpdates(data ? `/events/tables/${tableId}` : null, refreshLive);

  const view = data?.view;
  const shownId = view?.id;
  useEffect(() => { if (view) shownView.current = view; }, [view]);
  useEffect(() => { if (shownId !== undefined) showInHash(shownId); }, [shownId]);
  const sortKey = JSON.stringify(view?.rowSort ?? []);

  // L'ordine delle righe si ricalcola al caricamento e quando cambia l'ordinamento,
  // non a ogni modifica: la riga che si sta compilando non deve spostarsi.
  useEffect(() => {
    if (data && view) setRowOrder(sortRows(data.studentRows, view.rowSort, data.tableColumns));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data === null, tableId, sortKey, opened]);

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

  /** Una modifica passa alla vista predefinita: quella salvata non cambia finché non si salva di nuovo. */
  function updateView(settings: Partial<ViewSettings>) {
    if (view?.id) setOrigin(view.name);
    setData(current => current && { ...current, view: unnamed({ ...current.view, ...settings }) });
  }

  /** Apre una vista salvata, o la predefinita con tutte le colonne (id null), com'è adesso sul server. */
  const openView = useCallback(async (id: string | null) => {
    const request = ++viewRequest.current;
    setError('');
    try {
      const { tableViews } = await graphql<{ tableViews: TableView[] }>(operations.tableViews, { tableId });
      if (request !== viewRequest.current) return;
      const found = tableViews.find(item => item.id === id);
      setData(current => current && { ...current, tableViews, view: fitView(found ?? unnamed(current.view), current.tableColumns) });
      setOrigin('');
      setOpened(value => value + 1);
      if (!found) { showInHash(null); setError('La vista non esiste più.'); }
    } catch (failure) { if (request === viewRequest.current) setError(message(failure, 'Impossibile aprire la vista.')); }
  }, [tableId]);

  // Un collegamento a un'altra vista della stessa tabella cambia soltanto l'indirizzo.
  useEffect(() => {
    const onHash = () => { if (window.location.hash.includes(encodeURIComponent(tableId))) void openView(viewInHash()); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [openView, tableId]);

  /** Righe che soddisfano il filtro, calcolate dal server; con change il filtro è nuovo e la vista cambia. */
  async function applyFilter(filter: Formula, change: boolean) {
    const request = ++viewRequest.current;
    setError('');
    try {
      const { tableFilterRows } = await graphql<{ tableFilterRows: string[] }>(operations.tableFilterRows, { tableId, filter });
      if (request !== viewRequest.current) return;
      if (change) updateView({ filter, matchingRows: tableFilterRows });
      else setData(current => current && { ...current, view: { ...current.view, matchingRows: tableFilterRows } });
    } catch (failure) { if (request === viewRequest.current) setError(message(failure, 'Impossibile applicare il filtro.')); }
  }

  async function storeView(id: string | null, name: string) {
    if (!view) return;
    const result = await graphql<{ saveTableView: MutationResult<{ view: TableView | null }> }>(operations.saveTableView, { input: {
      tableId, viewId: id, name, ...viewInput(view),
    } });
    const saved = requireSuccess(result.saveTableView).view;
    if (!saved) return;
    viewRequest.current++;
    setOrigin('');
    setData(current => {
      if (!current) return current;
      const [standard, ...others] = current.tableViews.filter(item => item.id !== saved.id);
      return { ...current, view: saved, tableViews: [standard, ...[...others, saved].sort((a, b) => a.name.localeCompare(b.name, 'it'))] };
    });
  }

  /** Salva la vista mostrata con un nome nuovo o, dopo conferma, al posto di quella con lo stesso nome. */
  async function saveView(name: string): Promise<boolean> {
    const existing = data?.tableViews.find(item => item.id !== null && sameName(item.name, name));
    if (existing && !window.confirm(`La vista «${existing.name}» esiste già. Sostituirla per tutti i docenti del corso?`)) return false;
    await storeView(existing?.id ?? null, name);
    return true;
  }

  async function renameView(name: string): Promise<boolean> {
    if (view?.id) await storeView(view.id, name);
    return true;
  }

  async function deleteView() {
    if (!view?.id || !window.confirm(`Eliminare la vista «${view.name}» per tutti i docenti del corso? I dati della tabella non vengono modificati.`)) return;
    setError('');
    try {
      const result = await graphql<{ deleteTableView: MutationResult<{ views: TableView[] | null }> }>(operations.deleteTableView, { viewId: view.id });
      const views = requireSuccess(result.deleteTableView).views;
      // Quello che si vede non cambia: resta come vista predefinita.
      if (views) setData(current => current && { ...current, tableViews: views, view: unnamed(current.view) });
    } catch (failure) { setError(message(failure, 'Impossibile eliminare la vista.')); }
  }

  /** Clic sull'intestazione: inverte il primo criterio, conservando gli altri, oppure ordina soltanto per la colonna. */
  function sortBy(column: TableColumn) {
    if (!view) return;
    const [first, ...rest] = view.rowSort;
    const sort: RowSort[] = first?.columnId === column.id
      ? [{ ...first, descending: !first.descending }, ...rest] : [{ columnId: column.id, descending: false }];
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
        ...fitViews(current, current.tableColumns.filter(item => item.id !== column.id)),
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
    if (!window.confirm(`Eliminare la prova «${table.name}»${count}, con colonne, valori e viste? Se ha dei compiti vanno eliminati prima. Le altre prove del corso non vengono modificate. L'operazione non può essere annullata.`)) return;
    setError(''); setDeleting(true);
    try {
      requireSuccess((await graphql<{ deleteTable: MutationResult<object> }>(operations.deleteTable, { id: table.id })).deleteTable);
      window.location.hash = courseHref(table.courseId);
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); }
    finally { setDeleting(false); }
  }

  async function leaveTable(table: CourseTable) {
    if (!window.confirm(`Uscire dalla tabella «${table.name}»? Non potrai più vederla né modificarla, a meno di un nuovo invito da un docente del corso.`)) return;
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
      const tableColumns = exists ? current.tableColumns.map(item => item.id === column.id ? column : item) : [...current.tableColumns, column];
      return { ...current, tableColumns, ...fitViews(current, tableColumns) };
    });
    setDialog(null);
    // I valori calcolati arrivano con le righe: si ricaricano quando la formula è nuova o cambiata. Le
    // colonne calcolate riportano inoltre modificatori e stati delle colonne che copiano.
    if (data?.tableColumns.some(item => item.computed) || column.computed) {
      graphql<FreshData>(operations.tableLive, { tableId }).then(
        fresh => setData(current => current && mergeFresh(current.view, fresh)),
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
    ? [{ ...courseCrumb(loaded.course), href: loaded.shared ? undefined : courseHref(loaded.course.id) },
      // La pagina della tabella non ha una riga di intestazione: i dettagli stanno nella barra.
      { label: loaded.table.name, detail: [tableDetails(loaded.table), loaded.shared && 'condivisa', data && `${data.studentRows.length} studenti`].filter(Boolean).join(' · ') }]
    : [{ label: LOADING }, { label: LOADING }]);
  if (loadError || meta.error) return <LoadError text={loadError || meta.error} onRetry={() => setRevision(value => value + 1)} />;
  if (meta.loading) return <p role="status">Caricamento…</p>;
  if (!meta.meta) return <NotFound text="Prova non trovata." />;
  const { course, table, shared } = meta.meta;
  const exported = { fileName: `${table.date ? `${table.date}-` : ''}${table.name}${view?.name ? ` - ${view.name}` : ''}`,
    columns: visibleColumns, rows: shownRows, selected, uncolored: view?.uncoloredColumns ?? [] };
  const writable = data?.tableColumns.some(column => column.access === 'WRITE' && column.kind !== 'MATRICOLA') ?? false;

  return <>
    {shared && data && <p className="hint">Prova condivisa da un docente del corso: vedi soltanto le colonne condivise con te{writable
      ? ' e puoi modificare le celle di quelle in scrittura' : ', in sola lettura'}. Per aggiungere studenti o colonne rivolgiti ai docenti.</p>}
    {notice && <div role="status" className="notice">{notice} <button type="button" onClick={() => setNotice('')}>Chiudi</button></div>}
    {error && <div role="alert" className="error">{error} <button type="button" onClick={() => setError('')}>Chiudi</button></div>}
    {!data || !view ? <p role="status">Caricamento…</p> : <>
      <div className="toolbar">
        {/* Vista, colonne, filtro e ordinamento in un gruppo: appartengono tutti alla vista. */}
        <div className="button-group" role="group" aria-label="Vista">
        {/* Un solo menu per la vista: la predefinita e quelle salvate, poi i comandi per gestirle. Chi riceve una condivisione ha soltanto la predefinita. */}
        <Menu label={<>Vista{view.name && <>: <strong>{view.name}</strong></>} ▾</>} title="Scegli o gestisci le viste">{close => <>
          {data.tableViews.map(item => {
            const checked = item.id === view.id && (item.id !== null || sameSettings(item, view));
            return <button key={item.id ?? 'default'} type="button" role="menuitemradio" aria-checked={checked} onClick={() => { close(); void openView(item.id); }}>
              <span className="menu-check" aria-hidden="true">{checked ? '✓' : ''}</span>{item.id === null ? 'Tutte le colonne' : item.name}</button>;
          })}
          {!shared && <>
            <hr className="menu-separator" />
            <button type="button" role="menuitem" title="Salva colonne, ordinamento, filtro e colori mostrati, per tutti i docenti del corso"
              onClick={() => { close(); setDialog({ type: 'save-view' }); }}>Salva vista…</button>
            <button type="button" role="menuitem" disabled={!view.id} onClick={() => { close(); setDialog({ type: 'rename-view' }); }}>Rinomina vista…</button>
            <button type="button" role="menuitem" className="danger" disabled={!view.id} onClick={() => { close(); void deleteView(); }}>Elimina vista…</button>
          </>}
        </>}</Menu>
        <button type="button" className="secondary" onClick={() => setDialog({ type: 'columns' })}>Colonne{view.hiddenColumns.length ? ` (${view.hiddenColumns.length} nascoste)` : ''}</button>
        {view.filter
          ? <FilterMenu tableId={tableId} shared={shared} filter={view.filter} columns={data.tableColumns} shown={shownRows.length} total={data.studentRows.length}
              onEdit={() => setDialog({ type: 'filter' })} onReapply={() => { if (view.filter) void applyFilter(view.filter, false); }}
              onRemove={() => updateView({ filter: null, matchingRows: null })} />
          : <button type="button" className="secondary" onClick={() => setDialog({ type: 'filter' })}>Filtro</button>}
        <Menu className="sort-menu" role="dialog" title={view.rowSort.length ? `Ordina per: ${sortText(view.rowSort, orderedColumns, true)}` : 'Ordina le righe'}
          label={view.rowSort.length ? <><span className="sort-names">Ordina: {sortText(view.rowSort, orderedColumns)}</span> ▾</> : 'Ordina ▾'}>
          {() => <SortCriteria sort={view.rowSort} columns={orderedColumns} onChange={rowSort => updateView({ rowSort })} />}</Menu>
        </div>
        <span className="spacer" />
        <button type="button" className="secondary" disabled={!data.tableColumns.length} title="Grafici e statistiche di una colonna sulle righe mostrate"
          onClick={() => setDialog({ type: 'distribution' })}>Grafici…</button>
        {!shared && <Menu label="Compiti ▾" title="Compiti della prova">{close => <ExamsMenu table={table} onCreate={() => { close(); setDialog({ type: 'exam' }); }} />}</Menu>}
        <Menu label="Prova ▾" title="Comandi della prova">{close => <>
          {!shared && <button type="button" role="menuitem" onClick={() => { close(); setDialog({ type: 'edit-table' }); }}>Nome, data e luogo…</button>}
          {!shared && <button type="button" role="menuitem" title="Che cosa della prova si vede nel portale pubblico" onClick={() => { close(); setDialog({ type: 'publication' }); }}>Pubblicazione…</button>}
          {!shared && <button type="button" role="menuitem" onClick={() => { close(); setNotice(''); setDialog({ type: 'csv' }); }}>Carica CSV…</button>}
          <button type="button" role="menuitem" disabled={!visibleColumns.length} title="Scarica le righe e le colonne visibili della vista, nell'ordine mostrato"
            onClick={() => { close(); setDialog({ type: 'export-csv' }); }}>Esporta CSV…</button>
          <button type="button" role="menuitem" disabled={!visibleColumns.length} title="Scarica in PDF, da stampare, le righe e le colonne visibili della vista"
            onClick={() => { close(); setDialog({ type: 'export-pdf' }); }}>Esporta PDF…</button>
          <button type="button" role="menuitem" disabled={!visibleColumns.length} title="Copia le righe e le colonne visibili della vista, da incollare in email, documenti e chat"
            onClick={() => { close(); setNotice(''); setDialog({ type: 'copy' }); }}>Copia…</button>
          {!shared && <button type="button" role="menuitem" title="Condividi la tabella, o alcune colonne, con chi non è docente del corso"
            onClick={() => { close(); setDialog({ type: 'shares' }); }}>Condivisioni…</button>}
          {shared
            ? <button type="button" role="menuitem" className="danger" disabled={deleting} onClick={() => { close(); void leaveTable(table); }}>Esci dalla prova…</button>
            : <button type="button" role="menuitem" className="danger" disabled={deleting} onClick={() => { close(); void deleteTable(table); }}>Elimina prova…</button>}
        </>}</Menu>
        {!shared && <button type="button" className={adding ? 'secondary' : undefined} aria-pressed={adding}
          disabled={!visibleColumns.some(column => ['MATRICOLA', 'LAST_NAME', 'FIRST_NAME'].includes(column.kind))}
          title="Aggiunge una riga in fondo alla tabella; servono le colonne matricola, cognome o nome visibili"
          onClick={() => { setAdding(value => !value); if (!adding) setTimeout(() => document.querySelector<HTMLInputElement>('[data-new-student]')?.focus()); }}>+ Studente</button>}
        {!shared && <button type="button" onClick={() => setDialog({ type: 'add-column' })}>+ Colonna</button>}
      </div>
      {selected.size > 0 && <div className="selection-bar" role="region" aria-label="Righe selezionate">
        <strong>{selected.size === 1 ? '1 studente selezionato' : `${selected.size} studenti selezionati`}</strong>
        <button type="button" className="secondary small" onClick={() => setSelected(new Set())}>Deseleziona</button>
        <span className="spacer" />
        {writable && <button type="button" className="secondary small" onClick={() => setDialog({ type: 'fill' })}>Imposta valore…</button>}
        {!shared && <button type="button" className="secondary small danger" disabled={deleting} onClick={() => void deleteSelected()}>{deleting ? 'Rimozione…' : 'Rimuovi dalla tabella…'}</button>}
      </div>}
      {visibleColumns.length
        ? <Grid columns={visibleColumns} rows={shownRows} onCommit={commitCell} selected={selected} onSelect={setSelected} uncolored={view.uncoloredColumns}
            header={(column, label) => {
              const position = view.rowSort.findIndex(item => item.columnId === column.id);
              return <div className="column-header">
              <button type="button" className="sort-button" onClick={() => sortBy(column)} title={`Ordina per «${column.name}»`}>
                {label}{position >= 0 && <SortMark descending={view.rowSort[position].descending} position={view.rowSort.length > 1 ? position + 1 : undefined} />}
              </button>
              <Menu floating label="⋮" title={`Opzioni della colonna ${column.name}`}>{close => <>
                {!shared && <button type="button" role="menuitem" onClick={() => { close(); setDialog({ type: 'edit-column', column }); }}>{isNumberKind(column.kind) || isTextKind(column.kind) || column.kind === 'DATE' || column.formula ? 'Rinomina e configura…' : 'Rinomina…'}</button>}
                <button type="button" role="menuitem" onClick={() => { close(); moveColumn(column, -1); }}>Sposta a sinistra</button>
                <button type="button" role="menuitem" onClick={() => { close(); moveColumn(column, 1); }}>Sposta a destra</button>
                <button type="button" role="menuitem" onClick={() => { close(); updateView({ hiddenColumns: [...view.hiddenColumns, column.id] }); }}>Nascondi</button>
                {column.kind === 'GRADE' && <button type="button" role="menuitem" title={column.grade?.passThreshold ? undefined : 'I colori richiedono la sufficienza della colonna'}
                  onClick={() => { close(); updateView({ uncoloredColumns: view.uncoloredColumns.includes(column.id) ? view.uncoloredColumns.filter(id => id !== column.id) : [...view.uncoloredColumns, column.id] }); }}>
                  {view.uncoloredColumns.includes(column.id) ? 'Mostra i colori' : 'Nascondi i colori'}</button>}
                {!shared && !isBuiltin(column) && <button type="button" role="menuitem" className="danger" onClick={() => { close(); void deleteColumn(column); }}>Elimina colonna…</button>}
              </>}</Menu>
            </div>;
            }}
            footer={shared || !adding ? undefined : column => <NewStudentField column={column} draft={draft} onChange={setDraft} />} />
        : <div className="empty-state"><p>Tutte le colonne sono nascoste.</p><button type="button" onClick={() => setDialog({ type: 'columns' })}>Mostra colonne</button></div>}
      {!shared && adding && <NewStudent tableId={tableId} draft={draft} onDraft={setDraft} onClose={() => { setAdding(false); setDraft(EMPTY_DRAFT); }} onAdded={row => {
        setData(current => current && { ...current, studentRows: [...current.studentRows, row] });
        setRowOrder(order => [...order, row.id]);
        setAddedRows(current => new Set([...current, row.id]));
      }} />}
      <p className="hint">Frecce per spostarsi · Invio o digitazione per modificare · Invio/Tab per confermare · Esc per annullare · Canc per svuotare · Maiusc+Spazio o casella per selezionare la riga, Maiusc+frecce o Maiusc+clic per un intervallo, Ctrl+A per tutte</p>
    </>}
    {dialog?.type === 'distribution' && data && view && <DistributionDialog columns={orderedColumns} hidden={view.hiddenColumns}
      sortColumnId={view.rowSort[0]?.columnId ?? null} rows={shownRows} selected={selected} onClose={() => setDialog(null)} />}
    {dialog?.type === 'export-csv' && view && <CsvDialog {...exported} onClose={() => setDialog(null)} />}
    {dialog?.type === 'export-pdf' && view && <PdfDialog {...exported} tableId={tableId} title={table.name}
      heading={`${course.name} · ${course.academicYear}`} details={tableDetails(table)} onClose={() => setDialog(null)} />}
    {dialog?.type === 'copy' && view && <CopyDialog {...exported} onCopied={setNotice} onClose={() => setDialog(null)} />}
    {dialog?.type === 'add-column' && <ColumnDialog tableId={tableId} columns={data?.tableColumns ?? []} rows={orderedRows} onSaved={columnSaved} onClose={() => setDialog(null)} />}
    {dialog?.type === 'edit-column' && <ColumnDialog tableId={tableId} column={dialog.column} columns={data?.tableColumns ?? []} rows={orderedRows} onSaved={columnSaved} onClose={() => setDialog(null)} />}
    {dialog?.type === 'columns' && data && view && <ColumnsDialog columns={data.tableColumns} view={view} onChange={updateView} onClose={() => setDialog(null)} />}
    {dialog?.type === 'save-view' && data && view && <NameDialog title="Salva vista" initial={view.name || origin} action="Salva"
      hint="La vista è comune a tutti i docenti del corso. Con il nome di una vista esistente, la sostituisce."
      suggestions={data.tableViews.filter(item => item.id !== null).map(item => item.name)} onSubmit={saveView} onClose={() => setDialog(null)} />}
    {dialog?.type === 'csv' && <Dialog title={`Carica CSV in «${table.name}»`} wide onClose={() => { if (!importing) setDialog(null); }}>
      <CsvImport courseId={course.id} tableId={tableId} disabled={false} onBusy={setImporting} onImported={merge => {
        setDialog(null);
        setNotice(`Importazione completata: ${merge.addedCount} studenti aggiunti, ${merge.updatedCount} aggiornati.`);
        setRevision(value => value + 1);
      }} />
    </Dialog>}
    {dialog?.type === 'filter' && data && view && <FilterDialog tableId={tableId} shared={shared} columns={data.tableColumns} rows={orderedRows} filter={view.filter}
      onApply={filter => { setDialog(null); if (filter) void applyFilter(filter, true); else updateView({ filter: null, matchingRows: null }); }} onClose={() => setDialog(null)} />}
    {dialog?.type === 'fill' && data && view && <FillDialog count={selected.size}
      columns={view.columnOrder.map(id => data.tableColumns.find(column => column.id === id)).filter(Boolean) as TableColumn[]}
      onSubmit={fillSelected} onClose={() => setDialog(null)} />}
    {dialog?.type === 'edit-table' && <Dialog title="Nome, data e luogo" onClose={() => setDialog(null)}>
      <TableForm courseId={table.courseId} table={table} onSaved={() => { setDialog(null); setRevision(value => value + 1); }} />
    </Dialog>}
    {dialog?.type === 'publication' && <Dialog title="Portale pubblico" onClose={() => { setDialog(null); if (published.current) { published.current = false; setRevision(value => value + 1); } }}>
      <TablePublication course={course} table={table} onSaved={() => { published.current = true; }} />
    </Dialog>}
    {dialog?.type === 'exam' && <Dialog title="Nuovo compito" onClose={() => setDialog(null)}>
      <ExamForm table={table} onCreated={exam => { window.location.hash = examHref(table.courseId, exam.id); }} />
    </Dialog>}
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
