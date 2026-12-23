import type { RowSort, TableColumn } from './api';

/** Verso dell'ordinamento: triangolo con dentro la posizione del criterio, se i criteri sono più d'uno. */
export function SortMark({ descending, position }: { descending: boolean; position?: number }) {
  const label = `${descending ? 'decrescente' : 'crescente'}${position ? `, criterio ${position}` : ''}`;
  if (!position) return <svg className="sort-mark" width="9" height="8" viewBox="0 0 9 8" role="img" aria-label={label}>
    <path d={descending ? 'M0 0h9L4.5 8z' : 'M0 8h9L4.5 0z'} /></svg>;
  // La cifra sta verso la base del triangolo, dove c'è più spazio.
  return <svg className="sort-mark" width="18" height="16" viewBox="0 0 18 16" role="img" aria-label={label}>
    <path d={descending ? 'M0 0h18L9 16z' : 'M0 16h18L9 0z'} />
    <text x="9" y={descending ? 8.5 : 14.5} textAnchor="middle">{position}</text></svg>;
}

/** Criteri di ordinamento della vista, dal più importante: «Gruppo › Cognome › Nome». Cambiare o togliere
 *  una colonna toglie anche i criteri successivi; invertire il verso li conserva. */
export default function SortBar({ sort, columns, onChange }: { sort: RowSort[]; columns: TableColumn[]; onChange: (sort: RowSort[]) => void }) {
  function options(index: number) {
    const used = new Set(sort.slice(0, index).map(item => item.columnId));
    return columns.filter(column => !used.has(column.id)).map(column => <option key={column.id} value={column.id}>{column.name}</option>);
  }
  const choose = (index: number, columnId: string) =>
    onChange([...sort.slice(0, index), ...(columnId ? [{ columnId, descending: false }] : [])]);
  return <div className="sort-bar" role="group" aria-label="Ordinamento delle righe">
    <span className="muted">Ordina:</span>
    {sort.map((item, index) => {
      const name = columns.find(column => column.id === item.columnId)?.name ?? '';
      return <span key={index} className="sort-segment">
        {index > 0 && <span className="muted" aria-hidden="true">›</span>}
        <select aria-label={`Criterio di ordinamento ${index + 1}`} title={name} value={item.columnId} onChange={event => choose(index, event.target.value)}>
          <option value="">— togli —</option>
          {options(index)}
        </select>
        <button type="button" className="sort-direction" title={`${name}: ordine ${item.descending ? 'decrescente' : 'crescente'}; clic per invertirlo`}
          onClick={() => onChange(sort.map((other, position) => position === index ? { ...other, descending: !other.descending } : other))}>
          <SortMark descending={item.descending} />
        </button>
      </span>;
    })}
    {sort.length < columns.length && <span className="sort-segment">
      {sort.length > 0 && <span className="muted" aria-hidden="true">›</span>}
      <select className="sort-add" aria-label="Aggiungi un criterio di ordinamento" title="Aggiungi un criterio di ordinamento" value="" onChange={event => choose(sort.length, event.target.value)}>
        <option value="" hidden>+</option>
        {options(sort.length)}
      </select>
    </span>}
  </div>;
}
