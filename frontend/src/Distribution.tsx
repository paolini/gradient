import { useState } from 'react';
import type { StudentRow, TableColumn } from './api';
import { scaleColor } from './columns';
import Dialog from './Dialog';
import { distribution, hasDistribution } from './distribution';
import type { Bin } from './distribution';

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

/**
 * Distribuzione di una colonna voto o numero sulle righe mostrate dalla vista, o soltanto sulle
 * selezionate. Proposta la colonna del primo criterio di ordinamento, se è un voto o un numero.
 */
export default function DistributionDialog({ columns, hidden, sortColumnId, rows, selected, onClose }: {
  columns: TableColumn[]; hidden: string[]; sortColumnId: string | null; rows: StudentRow[]; selected: Set<string>; onClose: () => void;
}) {
  const choices = columns.filter(hasDistribution);
  const [columnId, setColumnId] = useState(() => choices.find(column => column.id === sortColumnId)?.id
    ?? choices.find(column => !hidden.includes(column.id))?.id ?? choices[0]?.id ?? '');
  const chosen = rows.filter(row => selected.has(row.id));
  const [onlySelected, setOnlySelected] = useState(chosen.length > 0);
  const column = choices.find(item => item.id === columnId);
  const used = onlySelected ? chosen : rows;
  const result = column ? distribution(column, used) : null;
  return <Dialog title="Distribuzione" wide onClose={onClose} closeOnBackdrop>
    <div className="field-row">
      <label>Colonna
        <select value={columnId} onChange={event => setColumnId(event.target.value)}>
          {choices.map(item => <option key={item.id} value={item.id}>{item.name}{hidden.includes(item.id) ? ' (nascosta)' : ''}</option>)}
        </select></label>
      {chosen.length > 0 ? <label>Righe
        <select value={onlySelected ? 'selected' : 'all'} onChange={event => setOnlySelected(event.target.value === 'selected')}>
          <option value="selected">Soltanto le selezionate ({students(chosen.length)})</option>
          <option value="all">Tutte quelle mostrate ({students(rows.length)})</option>
        </select></label> : <span />}
    </div>
    {result && column && (result.count
      ? <>
        <Histogram bins={result.bins} column={column} />
        <p className="distribution-summary">
          <span><strong>{students(result.count)}</strong>{result.missing ? `, ${result.missing} senza valore` : ''}</span>
          <span>Media <strong>{formatNumber(result.mean!)}</strong></span>
          <span>Mediana <strong>{formatNumber(result.median!)}</strong></span>
          <span>Minimo <strong>{formatNumber(result.minimum!)}</strong> · massimo <strong>{formatNumber(result.maximum!)}</strong></span>
          {result.passed !== null && <span>Sufficienti <strong>{result.passed}</strong> ({formatNumber(Math.round(1000 * result.passed / result.count) / 10)}%)</span>}
        </p>
        <p className="hint">Valori arrotondati all'intero, a metà per eccesso{column.kind === 'GRADE' && (column.grade?.modifiers.length ?? 0) > 0
          ? ': 18− e 18+ stanno nel 18, le lodi hanno barre a parte; in media e mediana + e − valgono 1/3, la lode 0' : ''}.
          Le righe senza valore non sono contate come zero.</p>
      </>
      : <p className="hint">Nessun valore nella colonna «{column.name}» per {used.length === 1 ? 'la riga mostrata' : 'le righe mostrate'}.</p>)}
  </Dialog>;
}
