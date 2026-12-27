import { useEffect, useState } from 'react';
import App from './App';
import TopBar from './TopBar';
import './style.css';
import { useBreadcrumbs } from './breadcrumbs';
import Portal, { PublishedCourses, portalRoute } from './Portal';

/** Segmento della pagina di accesso nella barra. */
function LoginPage() {
  useBreadcrumbs([{ label: 'Accesso' }]);
  return null;
}

// Il link di invito si apre anche prima del login: l'indirizzo si conserva e si riapre dopo
// l'accesso, che torna alla pagina iniziale.
const RETURN_KEY = 'gradient-return-hash';
const invitation = () => /^#\/(invito|condivisione)\//.test(window.location.hash);

type Session = { user: { id: string; name: string; email: string; provider: string } | null; providers: string[] };

export default function Auth() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  useEffect(() => {
    let active = true;
    const load = () => {
      setSession(null);
      fetch('/auth/session').then(async response => {
        if (!response.ok) throw new Error('Impossibile verificare la sessione.');
        const data: Session = await response.json();
        if (active) setSession(data);
      }).catch(() => { if (active) setError('Impossibile verificare la sessione. Controlla il backend e ricarica la pagina.'); });
    };
    load();
    window.addEventListener('gradient-session-expired', load);
    return () => { active = false; window.removeEventListener('gradient-session-expired', load); };
  }, []);
  useEffect(() => {
    if (!session) return;
    if (!session.user) {
      if (invitation()) sessionStorage.setItem(RETURN_KEY, window.location.hash);
      return;
    }
    const back = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    if (back && window.location.hash !== back) window.location.hash = back;
  }, [session]);
  async function logout() {
    setPending(true);
    setError('');
    try {
      const response = await fetch('/auth/logout', { method: 'POST', headers: { 'X-Gradient-Request': '1' } });
      if (!response.ok) throw new Error();
      setSession(current => current ? { ...current, user: null } : null);
    } catch { setError('Uscita non riuscita. Riprova.'); }
    finally { setPending(false); }
  }
  // Il portale non aspetta la sessione: serve soltanto per il menu utente.
  const portal = portalRoute(window.location.pathname);
  if (portal) return <><TopBar user={session?.user ?? null} pending={pending} onLogout={logout} />
    <Portal courseId={portal.courseId} signedIn={session && !!session.user} /></>;
  if (!session) return <><TopBar user={null} /><main className="app"><p role="status">{error || 'Verifica della sessione…'}</p></main></>;
  if (!session.user) return <><TopBar user={null} /><LoginPage /><main className="app login"><p>{window.location.hash.startsWith('#/invito/') ? 'Accedi con l\'account che vuoi usare per accettare l\'invito al corso.'
      : invitation() ? 'Accedi con l\'account che vuoi usare per accettare l\'invito alla tabella condivisa.' : 'Accedi per gestire i tuoi corsi e le valutazioni.'}</p>
    {new URLSearchParams(window.location.search).has('auth_error') && <p role="alert">Accesso non riuscito o annullato. Riprova.</p>}
    {session.providers.length > 0 && <div className="login-buttons">{session.providers.map(provider =>
      <a key={provider} className="button" href={`/auth/login/${provider}`}>Accedi con {provider === 'google' ? 'Google' : 'UniPi'}</a>)}</div>}
    {!session.providers.length && <p>Nessun metodo di accesso configurato. Contatta chi gestisce il servizio.</p>}
    {!invitation() && <PublishedCourses />}
  </main></>;
  return <><TopBar user={session.user} pending={pending} onLogout={logout} />
    {error && <p role="alert" className="error topbar-error">{error}</p>}<App key={session.user.id} /></>;
}
