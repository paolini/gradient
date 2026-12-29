import { useState } from 'react';
import type { StudentRow, TableColumn } from './api';
import { scaleColor, studentName } from './columns';
import Dialog from './Dialog';
import { categories, distribution, isFlagLike, isNumeric, proposedColumn, ranking, sumParts } from './distribution';
import type { Bin, Category, CategoryOrder, Part, Ranked } from './distribution';

const WIDTH = 720;
const HEIGHT = 300;
const MARGIN = { top: 22, right: 12, bottom: 34, left: 40 };
/** Spazio fra le barre ordinarie e quelle delle lodi. */
const LODE_GAP = 14;
const NEUTRAL = '#a9c4bb';

const formatNumber = (value: number) => value.toLocaleString('it-IT', { maximumFractionDigits: 2 });
const students = (n: number) => n === 1 ? '1 studente' : `${n} studenti`;

/** Passo delle tacche dell'asse dei conteggi: 1, 2, 5, 10, 20, … con al più sei tacche. */
function tickStep(maximum: number): number {
  for (let power = 1; ; power *= 10) {
    for (const step of [1, 2, 5]) if (maximum / (step * power) <= 6) return step * power;
  }
}

/** Colori degli addendi, in ordine fisso (tavolozza categoriale validata per barre impilate); le costanti in grigio. */
const PART_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];
const CONSTANT_COLOR = '#9aa5a8';
/** Oltre otto colonne gli addendi non si distinguono più: la classifica resta di un colore solo. */
const MAX_PARTS = PART_COLORS.length;

export const partColor = (parts: Part[], index: number) => {
  const part = parts[index];
  if (!part.column) return CONSTANT_COLOR;
  return PART_COLORS[parts.slice(0, index).filter(item => item.column).length];
};
const partName = (part: Part) => part.column ? part.column.name : `costante ${formatNumber(part.constant)}`;

/** Passo «tondo» per l'asse dei valori: 1, 2, 5, 10, … (anche 0,5, 0,2, … per valori piccoli) con al più sei tacche. */
function valueStep(range: number): number {
  for (let power = 0.01; ; power *= 10) {
    for (const step of [1, 2, 5]) if (range / (step * power) <= 6) return step * power;
  }
}

/**
 * Classifica in SVG: una barra per studente, dal valore più alto a sinistra; con gli addendi la barra è
 * divisa in strati (positivi sopra lo zero, negativi sotto), altrimenti ha il colore della sufficienza.
 */
export function RankingChart({ entries, column, parts }: { entries: Ranked[]; column: TableColumn; parts: Part[] | null }) {
  const plotWidth = WIDTH - MARGIN.left - MARGIN.right;
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const stacks = entries.map(entry => {
    let up = 0, down = 0;
    const pieces = entry.segments.map(value => {
      if (value === null || value === 0) return null;
      const from = value > 0 ? up : down;
      if (value > 0) up += value; else down += value;
      return { from, to: from + value };
    });
    return { up: parts ? up : Math.max(0, entry.total), down: parts ? down : Math.min(0, entry.total), pieces };
  });
  const top = Math.max(0, ...stacks.map(stack => stack.up));
  const bottom = Math.min(0, ...stacks.map(stack => stack.down));
  const threshold = column.grade?.passThreshold ? Number(column.grade.passThreshold.replace(',', '.')) : null;
  const step = valueStep(Math.max(top - bottom, threshold ?? 0, 1e-9));
  const high = Math.max(Math.ceil(top / step) * step, threshold ?? 0, step);
  const low = Math.floor(bottom / step) * step;
  const y = (value: number) => MARGIN.top + plotHeight * (high - value) / (high - low);
  const slot = plotWidth / Math.max(1, entries.length);
  const barWidth = Math.max(1, slot - (slot > 6 ? 2 : slot > 3 ? 1 : 0));
  const ticks = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, index) => low + index * step);
  // Posizioni sull'asse: la prima e poi ogni 5, 10, 20, 50 secondo quante sono.
  const every = [1, 2, 5, 10, 20, 50, 100].find(item => entries.length / item <= 12) ?? 200;
  const positions = [...new Set([1, ...Array.from({ length: Math.floor(entries.length / every) }, (_, index) => (index + 1) * every)])];
  return <svg className="histogram" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`Classifica per ${column.name}`}>
    {ticks.map(tick => <g key={tick}>
      <line x1={MARGIN.left} x2={WIDTH - MARGIN.right} y1={y(tick)} y2={y(tick)} className={Math.abs(tick) < 1e-9 ? 'axis-line' : 'grid-line'} />
      <text x={MARGIN.left - 6} y={y(tick)} dy="0.32em" textAnchor="end">{formatNumber(tick)}</text>
    </g>)}
    {entries.map((entry, index) => {
      const left = MARGIN.left + index * slot + (slot - barWidth) / 2;
      const stack = stacks[index];
      const detail = [`${index + 1}. ${studentName(entry.row) || 'senza nome'}: ${formatNumber(entry.total)}`,
        ...(parts ?? []).map((part, at) => `${partName(part)}: ${entry.segments[at] === null ? 'vuoto' : formatNumber(entry.segments[at]!)}`)].join('\n');
      return <g key={entry.row.id} className="ranked">
        <title>{detail}</title>
        {/* Area di puntamento più grande della barra, per il suggerimento. */}
        <rect x={MARGIN.left + index * slot} y={MARGIN.top} width={slot} height={plotHeight} fill="transparent" />
        {parts
          ? stack.pieces.map((piece, at) => piece && <rect key={at} x={left} width={barWidth} y={y(Math.max(piece.from, piece.to))}
              height={Math.abs(y(piece.from) - y(piece.to))} fill={partColor(parts, at)} className="segment stacked" />)
          : <rect x={left} width={barWidth} y={y(Math.max(0, entry.total))} height={Math.abs(y(0) - y(entry.total))}
              fill={scaleColor(entry.total, column) ?? NEUTRAL} className="segment" />}
      </g>;
    })}
    {threshold !== null && <line x1={MARGIN.left} x2={WIDTH - MARGIN.right} y1={y(threshold)} y2={y(threshold)} className="threshold-line" />}
    {positions.map(position => <text key={position} x={MARGIN.left + (position - 0.5) * slot} y={HEIGHT - MARGIN.bottom + 16} textAnchor="middle">{position}</text>)}
  </svg>;
}

/** Istogramma in SVG: una barra per classe, con il conteggio sopra e l'etichetta sotto. */
export function Histogram({ bins, column }: { bins: Bin[]; column: TableColumn }) {
  const plotWidth = WIDTH - MARGIN.left - MARGIN.right;
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const lodeStart = bins.findIndex(bin => bin.lode);
  const gap = lodeStart > 0 ? LODE_GAP : 0;
  const slot = (plotWidth - gap) / Math.max(1, bins.length);
  const barWidth = Math.max(2, slot * 0.82);
  const top = Math.max(1, ...bins.map(bin => bin.count));
  const step = tickStep(top);
  const ceiling = Math.ceil(top / step) * step;
  const y = (count: number) => MARGIN.top + plotHeight * (1 - count / ceiling);
  const x = (index: number) => MARGIN.left + index * slot + (lodeStart > 0 && index >= lodeStart ? gap : 0);
  // Etichette diradate quando non ci stanno tutte, contando circa 7 pixel per carattere.
  const longest = Math.max(...bins.map(bin => bin.label.length));
  const every = Math.max(1, Math.ceil((longest * 7 + 6) / slot));
  const ticks = Array.from({ length: ceiling / step + 1 }, (_, index) => index * step);
  return <svg className="histogram" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`Distribuzione di ${column.name}`}>
    {ticks.map(tick => <g key={tick}>
      <line x1={MARGIN.left} x2={WIDTH - MARGIN.right} y1={y(tick)} y2={y(tick)} className={tick ? 'grid-line' : 'axis-line'} />
      <text x={MARGIN.left - 6} y={y(tick)} dy="0.32em" textAnchor="end">{tick}</text>
    </g>)}
    {bins.map((bin, index) => {
      const left = x(index) + (slot - barWidth) / 2;
      const center = left + barWidth / 2;
      const color = scaleColor(bin.lode ? bin.high : (bin.low + bin.high) / 2, column) ?? NEUTRAL;
      const showLabel = bin.lode || index % every === 0;
      return <g key={bin.label}>
        {bin.count > 0 && <rect x={left} y={y(bin.count)} width={barWidth} height={y(0) - y(bin.count)} fill={color} className="bar">
          <title>{`${bin.label}: ${students(bin.count)}`}</title></rect>}
        {bin.count > 0 && <text x={center} y={y(bin.count) - 5} textAnchor="middle" className="bar-count">{bin.count}</text>}
        {showLabel && <text x={center} y={HEIGHT - MARGIN.bottom + 16} textAnchor="middle">{bin.label}</text>}
      </g>;
    })}
  </svg>;
}

/** Colonna voto o numero: istogramma o classifica, con il riepilogo. */
function NumericDistribution({ column, columns, used }: { column: TableColumn; columns: TableColumn[]; used: StudentRow[] }) {
  const result = distribution(column, used);
  const blank = result.missing - result.states.reduce((sum, state) => sum + state.count, 0);
  const [view, setView] = useState<'histogram' | 'ranking'>('histogram');
  const parts = sumParts(column, columns);
  const stacked = parts && parts.filter(part => part.column).length <= MAX_PARTS ? parts : null;
  return <>
    {(result.count
      ? <>
        <div className="segmented" role="group" aria-label="Tipo di grafico">
          <button type="button" className={view === 'histogram' ? 'small' : 'secondary small'} aria-pressed={view === 'histogram'} onClick={() => setView('histogram')}>Istogramma</button>
          <button type="button" className={view === 'ranking' ? 'small' : 'secondary small'} aria-pressed={view === 'ranking'} onClick={() => setView('ranking')}>Classifica</button>
        </div>
        {view === 'histogram'
          ? <Histogram bins={result.bins} column={column} />
          : <>
            <RankingChart entries={ranking(column, used, stacked)} column={column} parts={stacked} />
            {stacked && <ul className="chart-legend">{stacked.map((part, index) => <li key={index}>
              <span className="swatch" style={{ background: partColor(stacked, index) }} />{partName(part)}</li>)}</ul>}
          </>}
        <p className="distribution-summary">
          <span><strong>{students(result.count)}</strong>{result.missing ? `, ${result.missing} senza valore` : ''}{result.states.length
            ? ` (${[...result.states.map(state => `${state.word} ${state.count}`), ...(blank ? [`vuote ${blank}`] : [])].join(', ')})` : ''}</span>
          <span>Media <strong>{formatNumber(result.mean!)}</strong></span>
          <span>Mediana <strong>{formatNumber(result.median!)}</strong></span>
          <span>Minimo <strong>{formatNumber(result.minimum!)}</strong> · massimo <strong>{formatNumber(result.maximum!)}</strong></span>
          {result.passed !== null && <span>Sufficienti <strong>{result.passed}</strong> ({formatNumber(Math.round(1000 * result.passed / result.count) / 10)}%)</span>}
        </p>
        {view === 'ranking' ? <p className="hint">Una barra per studente, dal valore più alto a sinistra; sotto l'asse la posizione in classifica. {stacked
          ? 'La colonna è una somma: ogni barra è divisa negli addendi del primo livello.'
          : 'Le barre sono divise negli addendi soltanto quando la colonna è calcolata come somma di colonne.'} Passa sopra una barra per vedere studente e valori; la linea tratteggiata è la sufficienza.</p>
        : <p className="hint">Valori arrotondati all'intero, a metà per eccesso{column.kind === 'GRADE' && (column.grade?.modifiers.length ?? 0) > 0
          ? ': 18− e 18+ stanno nel 18, le lodi hanno barre a parte; in media e mediana + e − valgono 1/3, la lode 0; i voti rifiutati (R) e congelati (C) non contano' : ''}.
          Le righe senza valore non sono contate come zero.</p>}
      </>
      : <NoValues column={column} used={used} />)}
  </>;
}

const CATEGORY = { row: 26, bar: 18, label: 210, right: 90, characters: 30 };

/** Barre orizzontali, una per valore, con numero di studenti e percentuale sui valori presenti. */
export function CategoryChart({ items, total, column }: { items: Category[]; total: number; column: TableColumn }) {
  const height = items.length * CATEGORY.row + 8;
  const top = Math.max(1, ...items.map(item => item.count));
  const plotWidth = WIDTH - CATEGORY.label - CATEGORY.right;
  return <svg className="histogram" viewBox={`0 0 ${WIDTH} ${height}`} role="img" aria-label={`Distribuzione di ${column.name}`}>
    <line x1={CATEGORY.label} x2={CATEGORY.label} y1={0} y2={height} className="axis-line" />
    {items.map((item, index) => {
      const middle = 4 + (index + 0.5) * CATEGORY.row;
      const width = plotWidth * item.count / top;
      const short = item.label.length > CATEGORY.characters ? `${item.label.slice(0, CATEGORY.characters - 1)}…` : item.label;
      const percent = total ? formatNumber(Math.round(1000 * item.count / total) / 10) : '0';
      return <g key={item.label}>
        <title>{`${item.label}: ${students(item.count)} (${percent}%)`}</title>
        <text x={CATEGORY.label - 8} y={middle} dy="0.32em" textAnchor="end">{short}</text>
        {item.count > 0 && <rect x={CATEGORY.label} y={middle - CATEGORY.bar / 2} width={width} height={CATEGORY.bar} fill={NEUTRAL} className="bar" />}
        <text x={CATEGORY.label + width + 6} y={middle} dy="0.32em"><tspan className="bar-count">{item.count}</tspan> ({percent}%)</text>
      </g>;
    })}
  </svg>;
}

/** Colonna non numerica: quante righe hanno ciascun valore. */
function CategoryDistribution({ column, used }: { column: TableColumn; used: StudentRow[] }) {
  const [order, setOrder] = useState<CategoryOrder>('count');
  const flag = isFlagLike(column);
  const result = categories(column, used, order);
  if (!result.count) return <NoValues column={column} used={used} />;
  return <>
    {!flag && <div className="segmented" role="group" aria-label="Ordine dei valori">
      <button type="button" className={order === 'count' ? 'small' : 'secondary small'} aria-pressed={order === 'count'} onClick={() => setOrder('count')}>Per frequenza</button>
      <button type="button" className={order === 'label' ? 'small' : 'secondary small'} aria-pressed={order === 'label'} onClick={() => setOrder('label')}>{column.kind === 'DATE' ? 'In ordine di data' : 'In ordine alfabetico'}</button>
    </div>}
    <CategoryChart items={result.shown} total={result.count} column={column} />
    <p className="distribution-summary">
      <span><strong>{students(result.count)}</strong>{result.missing ? `, ${result.missing} senza valore` : ''}</span>
      {!flag && <span>Valori distinti <strong>{result.distinct}</strong></span>}
      {result.others.values > 0 && <span>Non mostrati <strong>{result.others.values}</strong> valori meno frequenti ({students(result.others.rows)})</span>}
    </p>
    <p className="hint">{flag ? '' : 'Maiuscole e minuscole non si distinguono. '}Le percentuali sono sulle righe con un valore{['DSA', 'DIS'].includes(column.kind) ? '; la cella vuota vale no' : ''}.</p>
  </>;
}

function NoValues({ column, used }: { column: TableColumn; used: StudentRow[] }) {
  return <p className="hint">Nessun valore nella colonna «{column.name}» per {used.length === 1 ? 'la riga mostrata' : 'le righe mostrate'}.</p>;
}

/**
 * Distribuzione di una colonna, di qualsiasi tipo, sulle righe mostrate dalla vista o soltanto sulle
 * selezionate.
 */
export default function DistributionDialog({ columns, hidden, sortColumnId, rows, selected, onClose }: {
  columns: TableColumn[]; hidden: string[]; sortColumnId: string | null; rows: StudentRow[]; selected: Set<string>; onClose: () => void;
}) {
  const [columnId, setColumnId] = useState(() => proposedColumn(columns, hidden, sortColumnId)?.id ?? '');
  const chosen = rows.filter(row => selected.has(row.id));
  const [onlySelected, setOnlySelected] = useState(chosen.length > 0);
  const column = columns.find(item => item.id === columnId);
  const used = onlySelected ? chosen : rows;
  return <Dialog title="Grafici" wide onClose={onClose} closeOnBackdrop>
    <div className="field-row">
      <label>Colonna
        <select value={columnId} onChange={event => setColumnId(event.target.value)}>
          {columns.map(item => <option key={item.id} value={item.id}>{item.name}{hidden.includes(item.id) ? ' (nascosta)' : ''}</option>)}
        </select></label>
      {chosen.length > 0 ? <label>Righe
        <select value={onlySelected ? 'selected' : 'all'} onChange={event => setOnlySelected(event.target.value === 'selected')}>
          <option value="selected">Soltanto le selezionate ({students(chosen.length)})</option>
          <option value="all">Tutte quelle mostrate ({students(rows.length)})</option>
        </select></label> : <span />}
    </div>
    {column && (isNumeric(column)
      ? <NumericDistribution column={column} columns={columns} used={used} />
      : <CategoryDistribution column={column} used={used} />)}
  </Dialog>;
}
