import type { Cell, ColumnKind, RowSort, StudentRow, TableColumn } from './api';

export const KIND_LABELS: Record<ColumnKind, string> = {
  MATRICOLA: 'Matricola', LAST_NAME: 'Cognome', FIRST_NAME: 'Nome', EMAIL: 'Email', DSA: 'DSA', DIS: 'DIS',
  FLAG: 'Flag', GRADE: 'Voto', NUMBER: 'Numero', TEXT: 'Testo', CODE: 'Codice',
};

export const isBuiltin = (column: TableColumn) => !['FLAG', 'GRADE', 'NUMBER', 'TEXT', 'CODE'].includes(column.kind);

/** Tipi con celle di testo, fra i quali una colonna può cambiare tipo. */
export const isTextKind = (kind: ColumnKind) => kind === 'TEXT' || kind === 'CODE';

/** Tipi con celle numeriche, fra i quali una colonna può cambiare tipo. */
export const isNumberKind = (kind: ColumnKind) => kind === 'GRADE' || kind === 'NUMBER';

export function findCell(row: StudentRow, column: TableColumn): Cell | undefined {
  return row.cells.find(cell => cell.columnId === column.id);
}

/** Testo proposto quando si inizia a modificare una cella. */
export function editText(row: StudentRow, column: TableColumn): string {
  switch (column.kind) {
    case 'MATRICOLA': return row.matricola ?? '';
    case 'LAST_NAME': return row.lastName;
    case 'FIRST_NAME': return row.firstName;
    case 'EMAIL': return row.email ?? '';
    case 'DSA': return row.dsa ? 'sì' : '';
    case 'DIS': return row.dis ? 'sì' : '';
    default: return findCell(row, column)?.display ?? '';
  }
}

type SortKey = { missing: true } | { missing: false; text?: string; exact?: boolean; number?: number; rank?: number };

const MODIFIER_RANK: Record<string, number> = { '-': 0, '': 1, '+': 2, L: 3 };

function sortKey(row: StudentRow, column: TableColumn): SortKey {
  const textKey = (value: string | null) => value && value.trim() ? { missing: false as const, text: value } : { missing: true as const };
  switch (column.kind) {
    case 'MATRICOLA': return textKey(row.matricola);
    case 'LAST_NAME': return textKey(row.lastName);
    case 'FIRST_NAME': return textKey(row.firstName);
    case 'EMAIL': return textKey(row.email);
    case 'DSA': return { missing: false, number: row.dsa ? 1 : 0 };
    case 'DIS': return { missing: false, number: row.dis ? 1 : 0 };
  }
  const cell = findCell(row, column);
  if (!cell) return { missing: true };
  if (column.kind === 'FLAG') return { missing: false, number: cell.flag ? 1 : 0 };
  if (column.kind === 'GRADE') return { missing: false, number: Number(cell.gradeBase), rank: MODIFIER_RANK[cell.gradeModifier] ?? 1 };
  if (column.kind === 'NUMBER') return { missing: false, number: Number(cell.gradeBase) };
  if (column.kind === 'CODE') return cell.text ? { missing: false, text: cell.text, exact: true } : { missing: true };
  return textKey(cell.text);
}

const collator = new Intl.Collator('it', { numeric: true, sensitivity: 'base' });

function compareKeys(a: SortKey, b: SortKey): number {
  if (a.missing || b.missing) return 0;
  // I codici si confrontano carattere per carattere, senza le regole della lingua.
  if (a.exact && b.exact) return a.text! < b.text! ? -1 : a.text! > b.text! ? 1 : 0;
  if (a.text !== undefined && b.text !== undefined) return collator.compare(a.text, b.text);
  return (a.number ?? 0) - (b.number ?? 0) || (a.rank ?? 0) - (b.rank ?? 0);
}

/** Ordina le righe secondo la vista; i valori mancanti restano sempre in fondo. */
export function sortRows(rows: StudentRow[], sort: RowSort[], columns: TableColumn[]): string[] {
  const byId = new Map(columns.map(column => [column.id, column]));
  const criteria = sort.map(item => ({ column: byId.get(item.columnId), descending: item.descending })).filter(item => item.column) as { column: TableColumn; descending: boolean }[];
  return [...rows].sort((a, b) => {
    for (const { column, descending } of criteria) {
      const left = sortKey(a, column);
      const right = sortKey(b, column);
      if (left.missing !== right.missing) return left.missing ? 1 : -1;
      const result = compareKeys(left, right);
      if (result) return descending ? -result : result;
    }
    return 0;
  }).map(row => row.id);
}

export function belowThreshold(cell: Cell | undefined, column: TableColumn): boolean {
  const threshold = column.grade?.passThreshold;
  if (!cell || cell.gradeBase === null || !threshold) return false;
  return Number(cell.gradeBase) < Number(threshold.replace(',', '.'));
}

/** Separatore dei livelli dell'intestazione nel nome di una colonna, per esempio «Voto|1». */
export const NAME_SEPARATOR = '|';

/** Pezzi del nome separati da «|», senza spazi ai bordi e senza pezzi vuoti. */
export function nameParts(name: string): string[] {
  const parts = name.split(NAME_SEPARATOR).map(part => part.trim()).filter(Boolean);
  return parts.length ? parts : [name];
}

export type HeaderCell =
  | { kind: 'group'; label: string; title: string; colSpan: number; key: string; start: number }
  | { kind: 'leaf'; label: string; rowSpan: number; column: TableColumn; index: number };

/**
 * Righe dell'intestazione: tante quanti i livelli della colonna più profonda. Si uniscono
 * soltanto colonne consecutive con lo stesso prefisso completo; l'ultimo pezzo di ogni nome
 * scende fino all'ultima riga.
 */
export function headerRows(columns: TableColumn[]): HeaderCell[][] {
  const parts = columns.map(column => nameParts(column.name));
  const depth = Math.max(1, ...parts.map(item => item.length));
  const rows: HeaderCell[][] = Array.from({ length: depth }, () => []);
  columns.forEach((column, index) => {
    const own = parts[index];
    const previous = index > 0 ? parts[index - 1] : [];
    own.forEach((label, level) => {
      if (level === own.length - 1) {
        rows[level].push({ kind: 'leaf', label, rowSpan: depth - level, column, index });
        return;
      }
      const prefix = own.slice(0, level + 1);
      const continues = previous.length - 1 > level && prefix.every((part, at) => previous[at] === part);
      const last = rows[level][rows[level].length - 1];
      if (continues && last?.kind === 'group') last.colSpan += 1;
      else rows[level].push({ kind: 'group', label, title: prefix.join(` ${NAME_SEPARATOR} `), colSpan: 1, key: `${index}:${level}`, start: index });
    });
  });
  return rows;
}

const clamp = (value: number) => Math.min(1, Math.max(0, value));

/**
 * Sfondo di un voto secondo la configurazione della colonna: verde dalla sufficienza (tenue) al
 * massimo (pieno), giallo appena sotto la sufficienza fino al rosso a zero. Senza sufficienza
 * nessun colore; senza massimo i voti sufficienti hanno un verde intermedio.
 */
export function gradeColor(cell: Cell | undefined, column: TableColumn): string | undefined {
  const scale = column.grade;
  if (!cell || cell.gradeBase === null || !scale?.passThreshold) return undefined;
  const value = Number(cell.gradeBase);
  const threshold = Number(scale.passThreshold.replace(',', '.'));
  const maximum = scale.maximum === null ? null : Number(scale.maximum.replace(',', '.'));
  if (value >= threshold) {
    const ratio = maximum !== null && maximum > threshold ? clamp((value - threshold) / (maximum - threshold)) : 0.5;
    return `hsl(135 55% ${91 - 21 * ratio}%)`;
  }
  const ratio = threshold > 0 ? clamp(value / threshold) : 0;
  return `hsl(${52 * ratio} 90% ${83 + 3 * ratio}%)`;
}

/**
 * Bordi dei gruppi, per le linee verticali che proseguono le loro cornici: classi di una cella che copre le
 * colonne [start, start + span), considerando i gruppi dei livelli inferiori a levels. Nell'intestazione una
 * cella del livello L prosegue le cornici di tutti i gruppi sopra di lei; nelle righe si usa levels = 1,
 * cioè soltanto i gruppi di primo livello.
 */
export function groupEdges(rows: HeaderCell[][]): (start: number, span: number, levels: number) => string {
  const starts: Set<number>[] = [];
  const ends: Set<number>[] = [];
  rows.forEach((cells, level) => {
    starts[level] = new Set(); ends[level] = new Set();
    for (const cell of cells) {
      if (cell.kind !== 'group') continue;
      starts[level].add(cell.start);
      ends[level].add(cell.start + cell.colSpan - 1);
    }
  });
  return (start, span, levels) => {
    const above = (sets: Set<number>[], index: number) => sets.slice(0, levels).some(set => set.has(index));
    return [above(starts, start) && 'group-start', above(ends, start + span - 1) && 'group-end'].filter(Boolean).join(' ');
  };
}
