import type { StudentRow, TableColumn } from './api';
import { DEFAULT_CSV_OPTIONS, exportValues, findCell, gradeColor, headerRows, isNumberKind, nameParts } from './columns';
import type { CsvOptions } from './columns';

/* Contenuto di una vista per la stampa in PDF e per gli appunti: gli stessi valori dell'esportazione CSV,
 * con i voti come nella griglia, più allineamento e colori. */

export type ViewCell = { text: string; color: string | null };
export type ViewContent = { columns: TableColumn[]; rows: ViewCell[][] };
export type Align = 'left' | 'center';

/** Colore hsl() con angolo, saturazione e luminosità in percentuale, come quelli di scaleColor, in #rrggbb:
 *  Word, le email e Typst non leggono tutti la forma hsl. */
export function hexColor(hsl: string): string {
  const [hue, saturation, lightness] = (hsl.match(/[\d.]+/g) ?? []).map(Number);
  const s = saturation / 100, l = lightness / 100;
  const channel = (n: number) => {
    const k = (n + hue / 30) % 12;
    const value = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return Math.round(value * 255).toString(16).padStart(2, '0');
  };
  return `#${channel(0)}${channel(8)}${channel(4)}`;
}

/** Colore di una cella nella griglia, se la vista non lo nasconde per la colonna. */
function cellColor(row: StudentRow, column: TableColumn, uncolored: string[]): string | null {
  if (column.kind !== 'GRADE' || uncolored.includes(column.id)) return null;
  const color = gradeColor(findCell(row, column), column);
  return color ? hexColor(color) : null;
}

export const hasColors = (columns: TableColumn[], uncolored: string[]) =>
  columns.some(column => column.kind === 'GRADE' && column.grade?.passThreshold && !uncolored.includes(column.id));

export function viewContent(columns: TableColumn[], rows: StudentRow[], options: { decimal: CsvOptions['decimal']; colors: boolean; uncolored: string[] }): ViewContent {
  const values = { ...DEFAULT_CSV_OPTIONS, decimal: options.decimal };
  return {
    columns,
    rows: rows.map(row => columns.map(column => ({
      text: exportValues(row, column, values)[0],
      color: options.colors ? cellColor(row, column, options.uncolored) : null,
    }))),
  };
}

/** Allineamento e carattere delle colonne nella griglia (.grid td.kind-… in style.css): a sinistra soltanto i testi liberi. */
export function alignment(column: TableColumn): Align {
  return ['LAST_NAME', 'FIRST_NAME', 'EMAIL', 'TEXT'].includes(column.kind) ? 'left' : 'center';
}
const isMono = (column: TableColumn) => column.kind === 'CODE' || column.kind === 'MATRICOLA';

/** Dati per POST /tables/{id}/pdf, con l'intestazione a più livelli della griglia. */
export function pdfInput(content: ViewContent) {
  return {
    columns: content.columns.map(column => ({ align: alignment(column), mono: isMono(column) })),
    header: headerRows(content.columns).map(level => level.map(item => item.kind === 'group'
      ? { text: item.label, colspan: item.colSpan, rowspan: 1 } : { text: item.label, colspan: 1, rowspan: item.rowSpan })),
    rows: content.rows,
  };
}

const escapeHtml = (text: string) => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');

/** Tabella HTML con gli stili nelle celle, perché email e programmi d'ufficio ignorano i fogli di stile. */
export function htmlTable(content: ViewContent): string {
  const border = 'border:1px solid #999;padding:3px 8px;';
  const header = headerRows(content.columns).map(level => `<tr>${level.map(item => {
    const span = item.kind === 'group' ? `colspan="${item.colSpan}"` : `rowspan="${item.rowSpan}"`;
    return `<th ${span} style="${border}text-align:${item.kind === 'group' ? 'center' : alignment(item.column)}">${escapeHtml(item.label)}</th>`;
  }).join('')}</tr>`).join('');
  const styles = content.columns.map(column => `${border}text-align:${alignment(column)};${isMono(column) ? 'font-family:monospace;' : ''}`
    // Excel conserva così gli zeri iniziali delle matricole e non converte i codici in numeri.
    + (isNumberKind(column.kind) ? '' : "mso-number-format:'\\@';"));
  const body = content.rows.map(row => `<tr>${row.map((cell, index) =>
    `<td style="${styles[index]}${cell.color ? `background-color:${cell.color};` : ''}">${escapeHtml(cell.text).replace(/\r?\n/g, '<br>')}</td>`).join('')}</tr>`).join('');
  return `<table style="border-collapse:collapse"><thead>${header}</thead><tbody>${body}</tbody></table>`;
}

const oneLine = (text: string) => text.replace(/\s+/g, ' ').trim();

/** Testo separato da tabulazioni, che i fogli di calcolo e i campi di solo testo ricevono al posto dell'HTML. */
export function tabText(content: ViewContent): string {
  return [content.columns.map(column => column.name), ...content.rows.map(row => row.map(cell => cell.text))]
    .map(line => line.map(oneLine).join('\t')).join('\n');
}

/** Intestazioni su una riga sola: i livelli del nome separati da uno spazio («Esercizi|1» diventa «Esercizi 1»). */
const flatHeaders = (content: ViewContent) => content.columns.map(column => oneLine(nameParts(column.name).join(' ')));

const length = (text: string) => [...text].length;

function padded(text: string, width: number, align: Align): string {
  const space = width - length(text);
  const before = align === 'center' ? Math.floor(space / 2) : 0;
  return ' '.repeat(before) + text + ' '.repeat(space - before);
}

/** Righe con le colonne allineate da spazi. */
function alignedLines(content: ViewContent, minimum: number, escape: (text: string) => string = text => text) {
  const lines = [flatHeaders(content), ...content.rows.map(row => row.map(cell => oneLine(cell.text)))].map(line => line.map(escape));
  const widths = content.columns.map((_, index) => lines.reduce((width, line) => Math.max(width, length(line[index])), minimum));
  return { widths, lines: lines.map(line => line.map((text, index) => padded(text, widths[index], alignment(content.columns[index])))) };
}

/** Colonne allineate da spazi, fra ``` perché WhatsApp, Telegram, Slack e simili usino la spaziatura fissa. */
export function chatText(content: ViewContent): string {
  const { widths, lines: [header, ...rows] } = alignedLines(content, 0, text => text.replaceAll('```', "'''"));
  const lines = [header, widths.map(width => '-'.repeat(width)), ...rows].map(line => line.join('  ').trimEnd());
  return ['```', ...lines, '```'].join('\n');
}

export function markdownTable(content: ViewContent): string {
  // I caratteri con un significato in Markdown (codici come *, _ e `) restano testo.
  const { widths, lines: [header, ...rows] } = alignedLines(content, 3, text => text.replace(/[\\`*_[\]<>|~]/g, '\\$&'));
  const rule = content.columns.map((column, index) => {
    const align = alignment(column);
    return (align === 'center' ? ':' : '-') + '-'.repeat(widths[index] - 2) + (align === 'left' ? '-' : ':');
  });
  return [header, rule, ...rows].map(line => `| ${line.join(' | ')} |`).join('\n');
}
