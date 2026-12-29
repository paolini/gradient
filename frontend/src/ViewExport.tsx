import { useState } from 'react';
import type { FormEvent } from 'react';
import type { StudentRow, TableColumn } from './api';
import { DEFAULT_CSV_OPTIONS, csvContent, isNumberKind } from './columns';
import type { CsvOptions } from './columns';
import { Required, downloadFile, message, saveBlob } from './common';
import Dialog from './Dialog';
import { chatText, hasColors, htmlTable, markdownTable, pdfInput, tabText, viewContent } from './viewContent';

/* Finestre per esportare la vista (CSV, PDF) o copiarla negli appunti: righe mostrate, o soltanto le
 * selezionate, e colonne visibili nell'ordine della vista. */

type ExportedView = {
  /** Nome del file senza estensione. */
  fileName: string; columns: TableColumn[]; rows: StudentRow[]; selected: Set<string>;
  /** Colonne voto senza colori nella vista. */
  uncolored: string[]; onClose: () => void;
};

const safeName = (name: string) => name.replace(/[\\/:*?"<>|]+/g, '_').trim() || 'tabella';
const studentCount = (n: number) => n === 1 ? '1 studente' : `${n} studenti`;

/** Scelta fra righe selezionate e tutte quelle mostrate, se c'è una selezione. */
function useRowChoice(rows: StudentRow[], selected: Set<string>) {
  const chosen = rows.filter(row => selected.has(row.id));
  const [onlySelected, setOnlySelected] = useState(chosen.length > 0);
  return {
    rows: onlySelected && chosen.length ? chosen : rows,
    field: chosen.length > 0 && <label>Righe
      <select value={onlySelected ? 'selected' : 'all'} onChange={event => setOnlySelected(event.target.value === 'selected')}>
        <option value="selected">Soltanto le selezionate ({studentCount(chosen.length)})</option>
        <option value="all">Tutte quelle mostrate ({studentCount(rows.length)})</option>
      </select></label>,
  };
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
export function CsvDialog({ fileName, columns, rows, selected, onClose }: ExportedView) {
  const [options, setOptions] = useState(savedCsvOptions);
  const choice = useRowChoice(rows, selected);
  const modifiers = columns.some(column => column.kind === 'GRADE' && !column.computed && (column.grade?.modifiers.length ?? 0) > 0);
  const set = (change: Partial<CsvOptions>) => setOptions(current => ({ ...current, ...change }));
  function submit(event: FormEvent) {
    event.preventDefault();
    localStorage.setItem(CSV_OPTIONS_KEY, JSON.stringify(options));
    saveBlob(new Blob([csvContent(columns, choice.rows, options)], { type: 'text/csv;charset=utf-8' }), `${safeName(fileName)}.csv`);
    onClose();
  }
  return <Dialog title="Esporta CSV" onClose={onClose}>
    <form onSubmit={submit}>
      <p className="hint">Si esportano le colonne visibili della vista, nell'ordine mostrato, con i valori come nella griglia.</p>
      {choice.field}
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
          <option value="number">Numero: + e − valgono 1/3, la lode 0, rifiutati e congelati vuoti (27+ → {options.decimal === '.' ? '27.33' : '27,33'})</option>
          <option value="split">Voto e modificatore in due colonne (27 | +)</option>
        </select></label>}
      {options.delimiter === options.decimal && <p className="hint">I valori con la virgola decimale saranno racchiusi tra virgolette.</p>}
      <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Scarica</button></div>
    </form>
  </Dialog>;
}

type LayoutOptions = { orientation: 'auto' | 'portrait' | 'landscape'; format: 'table' | 'chat' | 'markdown'; decimal: CsvOptions['decimal']; colors: boolean };

const LAYOUT_OPTIONS_KEY = 'gradient-view-export';

/** Opzioni di PDF e copia, ricordate insieme nel browser. */
function savedLayoutOptions(): LayoutOptions {
  let saved: Partial<LayoutOptions> = {};
  try { saved = JSON.parse(localStorage.getItem(LAYOUT_OPTIONS_KEY) ?? '{}') as Partial<LayoutOptions>; } catch { /* valori predefiniti */ }
  return {
    orientation: saved.orientation === 'portrait' || saved.orientation === 'landscape' ? saved.orientation : 'auto',
    format: saved.format === 'chat' || saved.format === 'markdown' ? saved.format : 'table',
    decimal: saved.decimal === ',' ? ',' : '.',
    colors: saved.colors !== false,
  };
}

function useLayoutOptions() {
  const [options, setOptions] = useState(savedLayoutOptions);
  return {
    options,
    set: (change: Partial<LayoutOptions>) => setOptions(current => ({ ...current, ...change })),
    remember: () => localStorage.setItem(LAYOUT_OPTIONS_KEY, JSON.stringify(options)),
  };
}

function DecimalField({ value, onChange }: { value: LayoutOptions['decimal']; onChange: (value: LayoutOptions['decimal']) => void }) {
  return <label>Separatore decimale
    <select value={value} onChange={event => onChange(event.target.value as LayoutOptions['decimal'])}>
      <option value=".">Punto (7.5)</option><option value=",">Virgola (7,5)</option>
    </select></label>;
}

function ColorsField({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  return <label className="check"><input type="checkbox" checked={checked} onChange={event => onChange(event.target.checked)} /> Colora i voti come nella griglia</label>;
}

/** PDF A4 della vista, impaginato dal backend. */
export function PdfDialog({ fileName, columns, rows, selected, uncolored, tableId, title: initialTitle, heading, details, onClose }: ExportedView & {
  tableId: string; title: string; heading: string; details: string;
}) {
  const { options, set, remember } = useLayoutOptions();
  const choice = useRowChoice(rows, selected);
  const [title, setTitle] = useState(initialTitle);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    remember();
    setPending(true); setError('');
    try {
      await downloadFile(`/tables/${encodeURIComponent(tableId)}/pdf`, `${safeName(fileName)}.pdf`, {
        heading, title, details: [details, studentCount(choice.rows.length)].filter(Boolean).join(' · '),
        orientation: options.orientation, ...pdfInput(viewContent(columns, choice.rows, { ...options, uncolored })),
      });
      onClose();
    } catch (failure) { setError(message(failure, 'Esportazione non riuscita.')); setPending(false); }
  }
  return <Dialog title="Esporta PDF" onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <p className="hint">Si stampano le colonne visibili della vista, nell'ordine mostrato, su fogli A4; una tabella larga si rimpicciolisce per stare nella pagina.</p>
        {choice.field}
        <label><span>Titolo<Required /></span><input value={title} onChange={event => setTitle(event.target.value)} required maxLength={300} /></label>
        <div className="field-row">
          <label>Orientamento
            <select value={options.orientation} onChange={event => set({ orientation: event.target.value as LayoutOptions['orientation'] })}>
              <option value="auto">Automatico</option><option value="portrait">Verticale</option><option value="landscape">Orizzontale</option>
            </select></label>
          {columns.some(column => isNumberKind(column.kind)) && <DecimalField value={options.decimal} onChange={decimal => set({ decimal })} />}
        </div>
        {hasColors(columns, uncolored) && <ColorsField checked={options.colors} onChange={colors => set({ colors })} />}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>{pending ? 'Preparazione…' : 'Scarica'}</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

/** Copia della vista negli appunti. */
export function CopyDialog({ columns, rows, selected, uncolored, onCopied, onClose }: ExportedView & { onCopied: (notice: string) => void }) {
  const { options, set, remember } = useLayoutOptions();
  const choice = useRowChoice(rows, selected);
  const [error, setError] = useState('');
  const table = options.format === 'table';
  async function submit(event: FormEvent) {
    event.preventDefault();
    remember();
    setError('');
    const content = viewContent(columns, choice.rows, { ...options, uncolored });
    try {
      // Due formati insieme: chi riceve prende la tabella formattata o, se non la conosce, il testo.
      if (table) await navigator.clipboard.write([new ClipboardItem({
        'text/html': new Blob([htmlTable(content)], { type: 'text/html' }),
        'text/plain': new Blob([tabText(content)], { type: 'text/plain' }),
      })]);
      else await navigator.clipboard.writeText(options.format === 'chat' ? chatText(content) : markdownTable(content));
    } catch { setError('Copia non riuscita: il browser non consente di scrivere negli appunti.'); return; }
    onCopied(`Vista copiata negli appunti: ${studentCount(choice.rows.length)}.`);
    onClose();
  }
  return <Dialog title="Copia negli appunti" onClose={onClose}>
    <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
      <p className="hint">Si copiano le colonne visibili della vista, nell'ordine mostrato, con l'intestazione.</p>
      {choice.field}
      <label>Formato
        <select value={options.format} onChange={event => set({ format: event.target.value as LayoutOptions['format'] })}>
          <option value="table">Tabella: email, Word, fogli di calcolo</option>
          <option value="chat">Testo allineato: WhatsApp, Telegram, Slack</option>
          <option value="markdown">Markdown</option>
        </select></label>
      {columns.some(column => isNumberKind(column.kind)) && <DecimalField value={options.decimal} onChange={decimal => set({ decimal })} />}
      {table && hasColors(columns, uncolored) && <ColorsField checked={options.colors} onChange={colors => set({ colors })} />}
      <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Copia</button></div>
    </form>
  </Dialog>;
}
