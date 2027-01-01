import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { ApiToken, MutationResult } from './api';
import Dialog from './Dialog';
import { useBreadcrumbs } from './breadcrumbs';
import { LoadError, formatDateTime, message, Required, RequiredLegend, SOURCE_URL } from './common';

// Durate in ore; null per nessuna scadenza.
const DURATIONS = [
  { label: '1 ora', hours: 1 }, { label: '8 ore', hours: 8 }, { label: '1 giorno', hours: 24 }, { label: '7 giorni', hours: 7 * 24 },
  { label: '30 giorni', hours: 30 * 24 }, { label: '90 giorni', hours: 90 * 24 }, { label: '1 anno', hours: 365 * 24 }, { label: 'Nessuna scadenza', hours: null },
];

/** Frase da incollare a un agente: indirizzo, token con permessi e scadenza, codice sorgente. */
function agentPrompt(token: ApiToken, secret: string) {
  const origin = window.location.origin;
  return `Puoi accedere a Gradient (${origin}) per mio conto con l'API GraphQL ${origin}/graphql, usando l'intestazione «Authorization: Bearer ${secret}». `
    + `Il token è ${token.readOnly ? 'in sola lettura' : 'in lettura e modifica'} e ${token.expiresAt ? `scade il ${formatDateTime(token.expiresAt)}` : 'non ha scadenza'}. `
    + `Il codice sorgente, con lo schema dell'API (schema.graphql) e la documentazione (DOCUMENTATION.md), è in ${SOURCE_URL}.`;
}

const utc = (value: string) => new Date(value.endsWith('Z') ? value : `${value}Z`);

function Expiry({ value }: { value: string | null }) {
  if (!value) return <>Mai</>;
  return utc(value) <= new Date() ? <span className="token-expired">Scaduto il {formatDateTime(value)}</span> : <>{formatDateTime(value)}</>;
}

function TokenForm({ onCreated }: { onCreated: (token: ApiToken, secret: string) => void }) {
  // Nome proposto, da cambiare se serve: data e ora distinguono i token creati per usi diversi.
  const [name, setName] = useState(() => `Agente ${formatDateTime(new Date().toISOString())}`);
  const [readOnly, setReadOnly] = useState(false);
  const [duration, setDuration] = useState('1');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError('');
    try {
      const data = await graphql<{ createApiToken: MutationResult<{ token: ApiToken | null; secret: string | null }> }>(operations.createApiToken, {
        input: { name, readOnly, expiresInHours: duration ? Number(duration) : null },
      });
      const result = requireSuccess(data.createApiToken);
      if (!result.token || !result.secret) throw new Error('Token non restituito dal server.');
      onCreated(result.token, result.secret);
    } catch (failure) { setError(message(failure, 'Creazione non riuscita.')); }
    finally { setPending(false); }
  }
  return <form className="token-form" onSubmit={submit}>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={pending}>
      <RequiredLegend />
      <label><span>Nome<Required /></span><input value={name} onChange={event => setName(event.target.value)} maxLength={100} required autoFocus onFocus={event => event.target.select()} /></label>
      <p className="hint">Serve soltanto a te, per riconoscere il token nell'elenco e revocare quello giusto.</p>
      <label>Permessi<select value={readOnly ? 'read' : 'full'} onChange={event => setReadOnly(event.target.value === 'read')}>
        <option value="full">Accesso completo (lettura e modifica)</option>
        <option value="read">Sola lettura</option>
      </select></label>
      <p className="hint">{readOnly ? 'Può leggere tutto ciò che vedi tu, compresi i dati degli studenti, ma non modificare nulla.'
        : 'Può leggere, modificare ed eliminare tutto ciò che puoi tu, nei tuoi corsi e nei tuoi esercizi. Se basta consultare i dati, scegli la sola lettura.'}</p>
      <label>Scadenza<select value={duration} onChange={event => setDuration(event.target.value)}>
        {DURATIONS.map(item => <option key={item.label} value={item.hours ?? ''}>{item.label}</option>)}
      </select></label>
      <p className="hint">{duration ? 'Alla scadenza il token smette di funzionare da solo. Scegli la durata più breve che basta al lavoro da fare.'
        : 'Il token resta valido finché non lo revochi: sceglilo soltanto per programmi che lo conservano in modo sicuro.'}</p>
      <div className="dialog-actions"><button>Crea token</button></div>
    </fieldset>
  </form>;
}

function CreatedToken({ token, secret, onClose }: { token: ApiToken; secret: string; onClose: () => void }) {
  const [copied, setCopied] = useState<'token' | 'prompt' | ''>('');
  const prompt = agentPrompt(token, secret);
  const example = `curl ${window.location.origin}/graphql \\\n  -H 'Authorization: Bearer ${secret}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"query": "{ courses { id name academicYear } }"}'`;
  async function copy(what: 'token' | 'prompt') {
    try { await navigator.clipboard.writeText(what === 'token' ? secret : prompt); setCopied(what); } catch { setCopied(''); }
  }
  return <>
    <p>Copia ora il token «{token.name}»: per sicurezza non verrà più mostrato. Chi lo possiede accede ai tuoi dati{token.readOnly ? ' in sola lettura' : ''}.</p>
    <div className="token-secret">
      <input readOnly value={secret} aria-label="Token" onFocus={event => event.target.select()} />
      <button type="button" className="secondary" onClick={() => copy('token')}>{copied === 'token' ? 'Copiato' : 'Copia'}</button>
    </div>
    <p>Per farlo usare a un agente, incolla questa frase nella conversazione. Contiene il token: conviene una scadenza breve.</p>
    <div className="token-secret">
      <textarea readOnly rows={6} value={prompt} aria-label="Frase per un agente" onFocus={event => event.target.select()} />
      <button type="button" className="secondary" onClick={() => copy('prompt')}>{copied === 'prompt' ? 'Copiata' : 'Copia frase'}</button>
    </div>
    <p>Esempio di utilizzo:</p>
    <pre className="token-example">{example}</pre>
    <div className="dialog-actions"><button type="button" onClick={onClose}>Fatto</button></div>
  </>;
}

export default function ApiTokensPage() {
  const [state, setState] = useState<{ items: ApiToken[]; loading: boolean; error: string }>({ items: [], loading: true, error: '' });
  const [revision, setRevision] = useState(0);
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<{ token: ApiToken; secret: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    let active = true;
    graphql<{ apiTokens: ApiToken[] }>(operations.apiTokens).then(
      data => { if (active) setState({ items: data.apiTokens, loading: false, error: '' }); },
      failure => { if (active) setState({ items: [], loading: false, error: message(failure, 'Caricamento non riuscito.') }); },
    );
    return () => { active = false; };
  }, [revision]);

  async function revoke(token: ApiToken) {
    if (!window.confirm(`Revocare il token «${token.name}»? Gli script che lo usano smetteranno di funzionare.`)) return;
    setBusy(token.id); setActionError('');
    try {
      const data = await graphql<{ revokeApiToken: MutationResult<object> }>(operations.revokeApiToken, { id: token.id });
      requireSuccess(data.revokeApiToken);
      setState(current => ({ ...current, items: current.items.filter(item => item.id !== token.id) }));
    } catch (failure) { setActionError(message(failure, 'Revoca non riuscita.')); }
    finally { setBusy(''); }
  }

  const closeDialog = () => { setCreating(false); setCreated(null); };
  useBreadcrumbs([{ label: 'Token API' }]);
  return <>
    <div className="page-heading"><div>
      <p>Per accedere a GraphQL da script, programmi e agenti, con l'intestazione <code>Authorization: Bearer …</code>.</p></div>
      <button type="button" onClick={() => setCreating(true)}>+ Nuovo token</button></div>
    <section className="token-help" aria-labelledby="token-help-title">
      <h2 id="token-help-title">Come si usa</h2>
      <p>Un token permette a un programma o a un agente (per esempio un assistente basato su intelligenza artificiale) di lavorare su Gradient per tuo conto, senza conoscere la tua password: vede i tuoi corsi, compresi i dati degli studenti, e i tuoi esercizi.</p>
      <ol>
        <li>Premi «+ Nuovo token» e scegli permessi e scadenza. Per un lavoro con un agente di solito basta un'ora.</li>
        <li>Copia la frase proposta e incollala nella conversazione con l'agente, aggiungendo la tua richiesta: contiene l'indirizzo di Gradient, il token e l'indirizzo del codice sorgente. Per uno script copia soltanto il token.</li>
        <li>Fallo subito: il token si vede soltanto alla creazione. Se lo perdi, revocalo e creane un altro.</li>
        <li>A lavoro finito premi «Revoca»: il token smette subito di funzionare. Uscire da Gradient non lo revoca.</li>
      </ol>
      <p>Chi ha il token può agire al posto tuo: non pubblicarlo e non inviarlo a persone o servizi di cui non ti fidi. Ciò che un agente legge passa anche dal servizio che lo gestisce. Con un token non si possono gestire altri token, docenti, inviti e condivisioni, né eliminare un corso.</p>
    </section>
    {state.error && <LoadError text={state.error} onRetry={() => { setState(current => ({ ...current, loading: true, error: '' })); setRevision(value => value + 1); }} />}
    {actionError && <p role="alert" className="error">{actionError}</p>}
    {state.loading ? <p role="status">Caricamento…</p> : !state.items.length && !state.error
      ? <div className="empty-state"><p>Nessun token. Creane uno per usare Gradient da uno script o con un agente.</p></div>
      : state.items.length > 0 && <div className="sheet table-scroll"><table>
          <thead><tr><th>Nome</th><th>Permessi</th><th>Creato</th><th>Scadenza</th><th>Ultimo utilizzo</th><th aria-label="Azioni"></th></tr></thead>
          <tbody>{state.items.map(token => <tr key={token.id}>
            <td>{token.name}</td>
            <td>{token.readOnly ? 'Sola lettura' : 'Completo'}</td>
            <td>{formatDateTime(token.createdAt)}</td>
            <td><Expiry value={token.expiresAt} /></td>
            <td>{token.lastUsedAt ? formatDateTime(token.lastUsedAt) : <span className="muted">Mai</span>}</td>
            <td className="token-actions"><button type="button" className="secondary small" disabled={busy === token.id} onClick={() => revoke(token)}>Revoca</button></td>
          </tr>)}</tbody>
        </table></div>}
    {creating && <Dialog title={created ? 'Token creato' : 'Nuovo token API'} wide={!!created} onClose={closeDialog}>
      {created ? <CreatedToken {...created} onClose={closeDialog} />
        : <TokenForm onCreated={(token, secret) => { setCreated({ token, secret }); setState(current => ({ ...current, items: [token, ...current.items] })); }} />}
    </Dialog>}
  </>;
}
