import type { StudentRow, TableColumn } from './api';
import { findCell, isNumberKind } from './columns';

/** Classe dell'istogramma: valori interi da low a high compresi, oppure lode di un voto base. */
export type Bin = { label: string; low: number; high: number; lode: boolean; count: number };

export type Distribution = {
  bins: Bin[];
  /** Valori presenti e righe senza valore (contate a parte, non come zero). */
  count: number;
  missing: number;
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

/** Colonne di cui si mostra la distribuzione. */
export const hasDistribution = (column: TableColumn) => isNumberKind(column.kind);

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
  const threshold = parse(column.grade?.passThreshold);
  for (const row of rows) {
    const cell = findCell(row, column);
    const base = parse(cell?.gradeBase);
    if (!cell || base === null || Number.isNaN(base)) { missing += 1; continue; }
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
    bins: [], count, missing,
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
