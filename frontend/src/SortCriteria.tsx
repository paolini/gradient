import type { RowSort, TableColumn } from './api';

/** Verso dell'ordinamento: trapezio con il lato corto in alto (crescente) o in basso (decrescente), con dentro la posizione del criterio, se i criteri sono più d'uno. */
export function SortMark({ descending, position }: { descending: boolean; position?: number }) {
  const label = `${descending ? 'decrescente' : 'crescente'}${position ? `, criterio ${position}` : ''}`;
  if (!position) return <svg className="sort-mark" width="9" height="8" viewBox="0 0 9 8" role="img" aria-label={label}>
    <path d={descending ? 'M0 0h9L6.5 8h-4z' : 'M0 8h9L6.5 0h-4z'} /></svg>;
  return <svg className="sort-mark" width="18" height="16" viewBox="0 0 18 16" role="img" aria-label={label}>
    <path d={descending ? 'M0 0h18L13.5 16h-9z' : 'M0 16h18L13.5 0h-9z'} />
    <text x="9" y={descending ? 11 : 12.5} textAnchor="middle">{position}</text></svg>;
}

/** Nomi dei criteri, dal più importante: «Gruppo › Cognome › Nome»; con i versi per la descrizione estesa. */
export function sortText(sort: RowSort[], columns: TableColumn[], directions = false) {
  const names = new Map(columns.map(column => [column.id, column.name]));
  return sort.map(item => `${names.get(item.columnId) ?? ''}${directions ? ` (${item.descending ? 'decrescente' : 'crescente'})` : ''}`).join(' › ');
}

/** Criteri di ordinamento della vista, uno per riga dal più importante, nel menu «Ordina». Cambiare o togliere
 *  una colonna toglie anche i criteri successivi; invertire il verso li conserva. */
export default function SortCriteria({ sort, columns, onChange }: { sort: RowSort[]; columns: TableColumn[]; onChange: (sort: RowSort[]) => void }) {
  function options(index: number) {
    const used = new Set(sort.slice(0, index).map(item => item.columnId));
    return columns.filter(column => !used.has(column.id)).map(column => <option key={column.id} value={column.id}>{column.name}</option>);
  }
  const choose = (index: number, columnId: string) =>
    onChange([...sort.slice(0, index), ...(columnId ? [{ columnId, descending: false }] : [])]);
  const prefix = (index: number) => <span className="muted">{index ? 'poi per' : 'Ordina per'}</span>;
  return <div className="sort-criteria">
    {sort.map((item, index) => {
      const name = columns.find(column => column.id === item.columnId)?.name ?? '';
      return <div key={index} className="sort-segment">
        {prefix(index)}
        <select aria-label={`Criterio di ordinamento ${index + 1}`} title={name} value={item.columnId} onChange={event => choose(index, event.target.value)}>
          <option value="">— togli —</option>
          {options(index)}
        </select>
        <button type="button" className="sort-direction" title={`${name}: ordine ${item.descending ? 'decrescente' : 'crescente'}; clic per invertirlo`}
          onClick={() => onChange(sort.map((other, position) => position === index ? { ...other, descending: !other.descending } : other))}>
          <SortMark descending={item.descending} />
        </button>
      </div>;
    })}
    {sort.length < columns.length && <div className="sort-segment">
      {prefix(sort.length)}
      <select className="sort-add" aria-label="Aggiungi un criterio di ordinamento" value="" onChange={event => choose(sort.length, event.target.value)}>
        <option value="" hidden>+ aggiungi…</option>
        {options(sort.length)}
      </select>
    </div>}
  </div>;
}
