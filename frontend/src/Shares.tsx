import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { CourseInvitation, CourseTable, MutationResult, SharedTable, TableColumn, TableShare } from './api';
import { isBuiltin } from './columns';
import { LoadError, courseDetails, formatDateTime, message, sharedTableHref } from './common';
import Dialog from './Dialog';
import { CreatedInvitation } from './Teachers';

export const shareInvitationHref = (token: string) => `#/condivisione/${encodeURIComponent(token)}`;

type Level = 'none' | 'read' | 'write';

/** Dati sensibili, non preselezionati in una nuova condivisione. */
const SENSITIVE = ['EMAIL', 'DSA', 'DIS'];

/** Le colonne anagrafiche e calcolate si condividono soltanto in lettura. */
const readOnly = (column: TableColumn) => isBuiltin(column) || column.computed;

function initialLevels(columns: TableColumn[], share: TableShare | null): Record<string, Level> {
  return Object.fromEntries(columns.map(column => [column.id,
    share ? share.writeColumns.includes(column.id) ? 'write' : share.readColumns.includes(column.id) ? 'read' : 'none'
      : SENSITIVE.includes(column.kind) ? 'none' : 'read']));
}

/** Nome e colonne di una condivisione, nuova (share null) o esistente. */
function ShareForm({ table, columns, share, onSaved, onCancel }: {
  table: CourseTable; columns: TableColumn[]; share: TableShare | null; onSaved: () => void; onCancel: () => void;
}) {
  const [name, setName] = useState(share?.name ?? '');
  const [levels, setLevels] = useState(() => initialLevels(columns, share));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const set = (id: string, level: Level) => setLevels(current => ({ ...current, [id]: level }));
  const setAll = (level: Level) => setLevels(Object.fromEntries(columns.map(column => [column.id, level === 'write' && readOnly(column) ? 'read' : level])));

  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    const input = {
      name: name.trim() || null,
      readColumns: columns.filter(column => levels[column.id] === 'read').map(column => column.id),
      writeColumns: columns.filter(column => levels[column.id] === 'write').map(column => column.id),
    };
    try {
      if (share) requireSuccess((await graphql<{ updateTableShare: MutationResult<object> }>(operations.updateTableShare, { id: share.id, input })).updateTableShare);
      else requireSuccess((await graphql<{ createTableShare: MutationResult<object> }>(operations.createTableShare, { tableId: table.id, input })).createTableShare);
      onSaved();
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); setPending(false); }
  }

  return <form onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <label>Nome<input value={name} onChange={event => setName(event.target.value)} maxLength={100} placeholder={share ? share.name : 'Facoltativo, per esempio «Tutor»'} autoFocus /></label>
      <p className="hint">Chi riceve la condivisione vede tutte le righe ma soltanto le colonne in lettura o in scrittura, e modifica soltanto le celle di quelle in scrittura. Non aggiunge né elimina studenti o colonne. Le colonne create in seguito restano nascoste finché non le aggiungi.</p>
      <div className="share-levels-actions">Tutte:
        <button type="button" className="secondary small" onClick={() => setAll('none')}>nascoste</button>
        <button type="button" className="secondary small" onClick={() => setAll('read')}>in lettura</button>
      </div>
      <table className="share-levels">
        <thead><tr><th>Colonna</th><th>Nascosta</th><th>Lettura</th><th>Scrittura</th></tr></thead>
        <tbody>{columns.map(column => <tr key={column.id}>
          <td>{column.name}{SENSITIVE.includes(column.kind) && <small> · dato sensibile</small>}{column.computed && <small> · calcolata</small>}</td>
          {(['none', 'read', 'write'] as Level[]).map(level => <td key={level}>
            <input type="radio" name={`level-${column.id}`} checked={levels[column.id] === level} disabled={level === 'write' && readOnly(column)}
              aria-label={`${column.name}: ${level === 'none' ? 'nascosta' : level === 'read' ? 'lettura' : 'scrittura'}`} onChange={() => set(column.id, level)} />
          </td>)}
        </tr>)}</tbody>
      </table>
      <p className="hint">Le colonne anagrafiche e quelle calcolate si condividono soltanto in lettura. Una colonna calcolata può mostrare valori ricavati da colonne nascoste.</p>
      <div className="dialog-actions"><button type="button" className="secondary" onClick={onCancel}>Annulla</button><button>{share ? 'Salva' : 'Crea condivisione'}</button></div>
    </fieldset>
  </form>;
}

const INVITATION_TEXT = "Manda questo link alla persona con cui condividi la tabella: aprendolo dopo aver fatto l'accesso con Google o UniPi, vedrà la tabella con le colonne della condivisione.";

/** Condivisioni della tabella, gestite dai docenti del corso: colonne, utenti e inviti. */
export default function SharesDialog({ table, columns, onClose }: { table: CourseTable; columns: TableColumn[]; onClose: () => void }) {
  const [shares, setShares] = useState<TableShare[] | null>(null);
  const [loadError, setLoadError] = useState('');
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState<TableShare | 'new' | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState<string | null>(null);
  const names = new Map(columns.map(column => [column.id, column.name]));

  useEffect(() => {
    let active = true;
    graphql<{ tableShares: TableShare[] }>(operations.tableShares, { tableId: table.id }).then(
      result => { if (active) { setShares(result.tableShares); setLoadError(''); } },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [table.id, revision]);

  async function run(action: () => Promise<void>, fallback: string) {
    setPending(true); setError('');
    try { await action(); setRevision(value => value + 1); } catch (failure) { setError(message(failure, fallback)); } finally { setPending(false); }
  }

  const invite = (share: TableShare) => run(async () => {
    const result = await graphql<{ createShareInvitation: MutationResult<{ token: string | null }> }>(operations.createShareInvitation, { shareId: share.id });
    const { token } = requireSuccess(result.createShareInvitation);
    if (!token) throw new Error('Invito non restituito dal server.');
    setCreated(`${window.location.origin}${window.location.pathname}${shareInvitationHref(token)}`);
  }, 'Creazione dell\'invito non riuscita.');

  const revoke = (invitation: CourseInvitation) => run(async () => {
    if (!window.confirm('Revocare l\'invito? Il link non funzionerà più.')) return;
    requireSuccess((await graphql<{ revokeShareInvitation: MutationResult<object> }>(operations.revokeShareInvitation, { id: invitation.id })).revokeShareInvitation);
  }, 'Revoca non riuscita.');

  const remove = (share: TableShare, userId: string, name: string) => run(async () => {
    if (!window.confirm(`Togliere ${name} dalla condivisione «${share.name}»? Se non è in altre condivisioni della tabella non potrà più vederla.`)) return;
    requireSuccess((await graphql<{ removeShareMember: MutationResult<object> }>(operations.removeShareMember, { shareId: share.id, userId })).removeShareMember);
  }, 'Rimozione non riuscita.');

  const destroy = (share: TableShare) => run(async () => {
    if (!window.confirm(`Eliminare la condivisione «${share.name}»? Le persone che la usano perdono l'accesso alla tabella, salvo altre condivisioni; i dati della tabella non cambiano.`)) return;
    requireSuccess((await graphql<{ deleteTableShare: MutationResult<object> }>(operations.deleteTableShare, { id: share.id })).deleteTableShare);
  }, 'Eliminazione non riuscita.');

  const list = (ids: string[]) => ids.map(id => names.get(id) ?? '?').join(', ') || 'nessuna';

  return <Dialog title={`Condivisioni di «${table.name}»`} wide onClose={() => { if (!pending) onClose(); }}>
    {created ? <CreatedInvitation link={created} text={INVITATION_TEXT} onClose={() => setCreated(null)} />
      : editing ? <ShareForm table={table} columns={columns} share={editing === 'new' ? null : editing}
          onSaved={() => { setEditing(null); setRevision(value => value + 1); }} onCancel={() => setEditing(null)} />
      : <>
        <p className="hint">Condividi la tabella con chi non è docente del corso, per esempio i tutor che correggono il compito: vedrà soltanto questa tabella e le colonne scelte. Chi è in più condivisioni della stessa tabella ha l'unione dei loro permessi.</p>
        {error && <p role="alert" className="error">{error}</p>}
        {loadError ? <LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} />
          : !shares ? <p role="status">Caricamento…</p>
          : !shares.length ? <p className="muted-text">Nessuna condivisione.</p>
          : shares.map(share => <section key={share.id} className="share-card">
            <div className="section-heading"><h3>{share.name}</h3>
              <div className="actions">
                <button type="button" className="secondary small" disabled={pending} onClick={() => void invite(share)}>Invita…</button>
                <button type="button" className="secondary small" disabled={pending} onClick={() => setEditing(share)}>Modifica</button>
                <button type="button" className="secondary small danger" disabled={pending} onClick={() => void destroy(share)}>Elimina</button>
              </div></div>
            <p><span className="muted">In scrittura:</span> {list(share.writeColumns)}<br /><span className="muted">Soltanto in lettura:</span> {list(share.readColumns)}</p>
            {share.members.length
              ? <ul className="plain-list">{share.members.map(member => <li key={member.userId}>
                  <strong>{member.name}</strong> <small>{member.email} · dal {formatDateTime(member.since)}</small>
                  {' '}<button type="button" className="secondary small" disabled={pending} onClick={() => void remove(share, member.userId, member.name)}>Togli</button>
                </li>)}</ul>
              : <p className="muted-text">Nessuno ha ancora accettato un invito.</p>}
            {share.invitations.length > 0 && <ul className="plain-list">{share.invitations.map(invitation => <li key={invitation.id}>
              <span>Invito creato il {formatDateTime(invitation.createdAt)}{invitation.createdBy ? ` da ${invitation.createdBy}` : ''}, scade il {formatDateTime(invitation.expiresAt)}</span>
              {' '}<button type="button" className="secondary small" disabled={pending} onClick={() => void revoke(invitation)}>Revoca</button>
            </li>)}</ul>}
          </section>)}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Chiudi</button>
          <button type="button" disabled={pending || !shares} onClick={() => setEditing('new')}>+ Nuova condivisione</button></div>
      </>}
  </Dialog>;
}

/** Pagina aperta dal link di invito a una condivisione: mostra la tabella e chiede conferma. */
export function ShareInvitationPage({ token }: { token: string }) {
  const [preview, setPreview] = useState<{ table: SharedTable; alreadyMember: boolean; teacher: boolean } | null>(null);
  const [loadError, setLoadError] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ shareInvitationPreview: { table: SharedTable; alreadyMember: boolean; teacher: boolean } }>(operations.shareInvitationPreview, { token }).then(
      data => { if (active) setPreview(data.shareInvitationPreview); },
      failure => { if (active) setLoadError(message(failure, 'Invito non disponibile.')); },
    );
    return () => { active = false; };
  }, [token]);

  async function accept() {
    setPending(true); setError('');
    try {
      const data = await graphql<{ acceptShareInvitation: MutationResult<{ table: SharedTable | null }> }>(operations.acceptShareInvitation, { token });
      const result = requireSuccess(data.acceptShareInvitation);
      if (!result.table) throw new Error('Tabella non restituita dal server.');
      window.location.hash = sharedTableHref(result.table.table.id);
    } catch (failure) { setError(message(failure, 'Accettazione non riuscita.')); setPending(false); }
  }

  if (loadError) return <><a className="back" href="#/">‹ Corsi</a><h1>Invito</h1><p role="alert" className="error">{loadError}</p></>;
  if (!preview) return <p role="status">Caricamento…</p>;
  const { table, course } = preview.table;
  return <>
    <a className="back" href="#/">‹ Corsi</a>
    <h1>Invito a una tabella condivisa</h1>
    <p>Hai ricevuto un invito alla tabella <strong>{table.name}</strong> del corso <strong>{course.name}</strong> ({courseDetails(course)}).</p>
    {preview.teacher
      ? <p>Sei docente di questo corso e vedi già tutta la tabella.</p>
      : preview.alreadyMember
        ? <p>Hai già accesso a questa tabella. <a href={sharedTableHref(table.id)}>Apri la tabella ›</a></p>
        : <>
          <p className="hint">Accettando potrai vedere questa tabella, con le colonne che i docenti hanno condiviso, e modificare le celle di quelle in scrittura. Se vuoi usare un altro account, esci e accedi con quello prima di accettare.</p>
          {error && <p role="alert" className="error">{error}</p>}
          <div className="actions"><button type="button" disabled={pending} onClick={() => void accept()}>Accetta l'invito</button></div>
        </>}
  </>;
}
