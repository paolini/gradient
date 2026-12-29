import type { StudentRow, TableColumn } from './api';
import { findCell, gradeState, isBuiltin, isNumberKind, voidGrade } from './columns';

/** Classe dell'istogramma: valori interi da low a high compresi, oppure lode di un voto base. */
export type Bin = { label: string; low: number; high: number; lode: boolean; count: number };

export type Distribution = {
  bins: Bin[];
  /** Valori presenti e righe senza valore (contate a parte, non come zero). */
  count: number;
  missing: number;
  /** Righe senza valore per stato della colonna voto (ritirato, respinto…), nell'ordine della colonna, e voti rifiutati o congelati. */
  states: { word: string; count: number }[];
  mean: number | null;
  median: number | null;
  minimum: number | null;
  maximum: number | null;
  /** Valori sufficienti, soltanto se la colonna ha la sufficienza. */
  passed: number | null;
};

/** Valore dei modificatori nei calcoli, come nelle formule: + e - valgono 1/3, la lode 0. */
const MODIFIER_VALUE: Record<string, number> = { '+': 1 / 3, '-': -1 / 3, L: 0 };

/** Ampiezze delle classi, in interi, quando i valori sono troppo distanti per una barra ciascuno. */
const WIDTHS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
const MAX_BINS = 40;

const parse = (text: string | null | undefined) => text === null || text === undefined ? null : Number(text.replace(',', '.'));

/** Arrotondamento all'intero, a metà per eccesso: 18- (17,67) e 18+ (18,33) vanno nel 18. */
export const roundHalfUp = (value: number) => Math.floor(value + 0.5 + 1e-9);

/** Colonne con valori numerici: istogramma per interi e classifica; le altre si contano per valore. */
export const isNumeric = (column: TableColumn) => isNumberKind(column.kind);

/** Colonna proposta: quella dell'ordinamento, se non è anagrafica, poi la prima visibile numerica, poi le altre. */
export function proposedColumn(columns: TableColumn[], hidden: string[], sortColumnId: string | null): TableColumn | undefined {
  const own = columns.filter(column => !isBuiltin(column));
  const visible = own.filter(column => !hidden.includes(column.id));
  return own.find(column => column.id === sortColumnId) ?? visible.find(isNumeric) ?? visible[0] ?? own.find(isNumeric) ?? own[0] ?? columns[0];
}

export type Category = { label: string; count: number };
export type Categories = {
  /** Valori mostrati, al massimo MAX_CATEGORIES, i più frequenti. */
  shown: Category[];
  /** Valori distinti e righe che non entrano nel grafico. */
  others: { values: number; rows: number };
  distinct: number;
  count: number;
  missing: number;
};
export type CategoryOrder = 'count' | 'label';
const MAX_CATEGORIES = 40;

const yesNo = (value: boolean | null | undefined) => value === null || value === undefined ? '' : value ? 'sì' : 'no';

/** Valore di una colonna non numerica; vuoto se manca. In DSA e DIS la cella vuota significa no. */
function categoryValue(row: StudentRow, column: TableColumn): string {
  switch (column.kind) {
    case 'MATRICOLA': return row.matricola ?? '';
    case 'LAST_NAME': return row.lastName ?? '';
    case 'FIRST_NAME': return row.firstName ?? '';
    case 'EMAIL': return row.email ?? '';
    case 'DSA': return yesNo(row.dsa ?? false);
    case 'DIS': return yesNo(row.dis ?? false);
    case 'DATE': return findCell(row, column)?.display ?? '';
    case 'FLAG': return yesNo(findCell(row, column)?.flag);
    default: return findCell(row, column)?.text ?? '';
  }
}

/**
 * Righe per valore di una colonna non numerica. I testi si confrontano come in «Testo uguale», senza
 * distinguere maiuscole e minuscole né spazi ai bordi; l'etichetta è la grafia più frequente. Sì e no
 * restano sempre in quest'ordine, anche se uno dei due manca.
 */
export function categories(column: TableColumn, rows: StudentRow[], order: CategoryOrder): Categories {
  const flag = isFlagLike(column);
  const groups = new Map<string, Map<string, number>>(flag ? [['sì', new Map()], ['no', new Map()]] : []);
  let missing = 0;
  for (const row of rows) {
    const text = categoryValue(row, column).trim();
    if (!text) { missing += 1; continue; }
    const key = text.toLowerCase();
    const spellings = groups.get(key) ?? new Map<string, number>();
    spellings.set(text, (spellings.get(text) ?? 0) + 1);
    groups.set(key, spellings);
  }
  const all = [...groups].map(([key, spellings]) => ({
    label: [...spellings].sort((a, b) => b[1] - a[1])[0]?.[0] ?? key,
    count: [...spellings.values()].reduce((sum, value) => sum + value, 0),
  }));
  // 16.7.2026 → 20260716, per l'ordine cronologico.
  const day = (label: string) => label.split('.').reverse().map(part => part.padStart(2, '0')).join('');
  const byLabel = (a: Category, b: Category) => column.kind === 'DATE' ? day(a.label).localeCompare(day(b.label)) : a.label.localeCompare(b.label, 'it', { numeric: true });
  if (!flag) all.sort((a, b) => b.count - a.count || byLabel(a, b));
  const shown = all.slice(0, MAX_CATEGORIES);
  const rest = all.slice(MAX_CATEGORIES);
  if (!flag && order === 'label') shown.sort(byLabel);
  return { shown, others: { values: rest.length, rows: rest.reduce((sum, item) => sum + item.count, 0) },
    distinct: all.filter(item => item.count).length, count: rows.length - missing, missing };
}

/** Colonne sì/no, con le barre in ordine fisso. */
export const isFlagLike = (column: TableColumn) => ['FLAG', 'DSA', 'DIS'].includes(column.kind);

/**
 * Distribuzione dei valori di una colonna voto o numero: una barra per ogni intero, con i valori
 * arrotondati, o per classi di interi se sono troppo distanti; le lodi in barre a parte, dopo le
 * altre. Le barre vanno dal valore più basso al più alto, fino al massimo della scala se c'è.
 */
export function distribution(column: TableColumn, rows: StudentRow[]): Distribution {
  const values: number[] = [];
  // Valori arrotondati delle barre ordinarie; le lodi hanno barre proprie, contate per voto base.
  const numeric: number[] = [];
  const lodes = new Map<number, number>();
  let missing = 0;
  let passed = 0;
  const states = new Map<string, number>((column.grade?.states ?? []).map(state => [state.word, 0]));
  const threshold = parse(column.grade?.passThreshold);
  for (const row of rows) {
    const cell = findCell(row, column);
    const base = parse(cell?.gradeBase);
    const excluded = voidGrade(cell, column);
    const word = gradeState(cell, column)?.word ?? excluded;
    if (word) states.set(word, (states.get(word) ?? 0) + 1);
    if (!cell || excluded || base === null || Number.isNaN(base)) { missing += 1; continue; }
    const modifier = column.kind === 'GRADE' ? cell.gradeModifier : '';
    values.push(base + (MODIFIER_VALUE[modifier] ?? 0));
    // La sufficienza guarda il voto base, come i colori della griglia.
    if (threshold !== null && base >= threshold) passed += 1;
    if (modifier === 'L') lodes.set(base, (lodes.get(base) ?? 0) + 1);
    else numeric.push(roundHalfUp(values[values.length - 1]));
  }
  const sorted = [...values].sort((a, b) => a - b);
  const count = sorted.length;
  const middle = Math.floor(count / 2);
  const result: Distribution = {
    bins: [], count, missing, states: [...states].filter(([, count]) => count).map(([word, count]) => ({ word, count })),
    mean: count ? sorted.reduce((sum, value) => sum + value, 0) / count : null,
    median: count ? (count % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2) : null,
    minimum: count ? sorted[0] : null,
    maximum: count ? sorted[count - 1] : null,
    passed: threshold === null ? null : passed,
  };
  if (!count) return result;

  const scaleMaximum = parse(column.grade?.maximum);
  const all = [...numeric, ...[...lodes.keys()].map(roundHalfUp)];
  const low = Math.min(...all);
  let high = Math.max(...all);
  if (scaleMaximum !== null && !Number.isNaN(scaleMaximum) && scaleMaximum > high) high = roundHalfUp(scaleMaximum);
  const width = WIDTHS.find(item => Math.floor(high / item) - Math.floor(low / item) + 1 <= MAX_BINS) ?? WIDTHS[WIDTHS.length - 1];
  const start = Math.floor(low / width) * width;
  for (let at = start; at <= high; at += width) {
    const top = at + width - 1;
    result.bins.push({ label: width === 1 ? String(at) : `${at}–${top}`, low: at, high: top, lode: false, count: 0 });
  }
  for (const value of numeric) result.bins[Math.floor((value - start) / width)].count += 1;
  for (const [base, total] of [...lodes].sort((a, b) => a[0] - b[0])) {
    const value = roundHalfUp(base);
    result.bins.push({ label: `${value}L`, low: value, high: value, lode: true, count: total });
  }
  return result;
}

/** Valore di una cella voto o numero, con + e - che valgono 1/3 e la lode 0; null se vuota, o se il voto è rifiutato o congelato. */
export function numericValue(row: StudentRow, column: TableColumn): number | null {
  const cell = findCell(row, column);
  const base = parse(cell?.gradeBase);
  if (!cell || voidGrade(cell, column) || base === null || Number.isNaN(base)) return null;
  return base + (column.kind === 'GRADE' ? MODIFIER_VALUE[cell.gradeModifier] ?? 0 : 0);
}

/** Addendo di una somma: una colonna voto o numero oppure una costante. */
export type Part = { column: TableColumn; constant?: undefined } | { column?: undefined; constant: number };

/**
 * Addendi di una colonna calcolata la cui formula è una somma di colonne e costanti, al primo livello;
 * null per ogni altra formula (per esempio una somma riscalata), che si mostra senza scomposizione,
 * e quando un addendo non è fra le colonne leggibili.
 */
export function sumParts(column: TableColumn, columns: TableColumn[]): Part[] | null {
  const formula = column.formula;
  if (!column.computed || !formula) return null;
  const root = formula.nodes[formula.root];
  if (root?.function !== 'sum') return null;
  const byId = new Map(columns.map(item => [item.id, item]));
  const parts: Part[] = [];
  for (const index of root.args) {
    const node = formula.nodes[index];
    if (node?.column) {
      const part = byId.get(node.column);
      if (!part || !isNumeric(part)) return null;
      parts.push({ column: part });
    } else if (node?.number !== null && node?.number !== undefined) {
      parts.push({ constant: Number(node.number.replace(',', '.')) });
    } else return null;
  }
  return parts.length > 1 ? parts : null;
}

export type Ranked = { row: StudentRow; total: number; segments: (number | null)[] };

/**
 * Righe con un valore nella colonna, dal valore più alto al più basso e a parità per cognome e nome;
 * con gli addendi, il valore di ciascuno (null se vuoto). Le righe senza valore restano fuori.
 */
export function ranking(column: TableColumn, rows: StudentRow[], parts: Part[] | null): Ranked[] {
  const name = (row: StudentRow) => `${row.lastName ?? ''} ${row.firstName ?? ''}`;
  return rows.flatMap(row => {
    const total = numericValue(row, column);
    if (total === null) return [];
    const segments = (parts ?? []).map(part => part.column ? numericValue(row, part.column) : part.constant);
    return [{ row, total, segments }];
  }).sort((a, b) => b.total - a.total || name(a.row).localeCompare(name(b.row), 'it'));
}
