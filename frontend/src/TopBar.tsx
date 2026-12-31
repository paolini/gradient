import { useEffect, useRef, useState } from 'react';
import type { MouseEvent } from 'react';
import { mayLeave, useCurrentBreadcrumbs } from './breadcrumbs';
import { SOURCE_URL } from './common';

type User = { name: string; email: string; provider: string };

function initials(name: string) {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : (parts[0] ?? '?').slice(0, 2)).toUpperCase();
}

/** Barra in alto; senza utente (pagina di accesso) soltanto il marchio e le breadcrumbs, senza menu. */
export default function TopBar({ user, pending = false, onLogout }: { user: User | null; pending?: boolean; onLogout?: () => void }) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const firstItemRef = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    if (!open) return;
    firstItemRef.current?.focus();
    const onPointer = (event: PointerEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setOpen(false); buttonRef.current?.focus(); }
    };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey); };
  }, [open]);

  const crumbs = useCurrentBreadcrumbs();
  const guarded = (event: MouseEvent) => { if (!mayLeave()) event.preventDefault(); };
  const provider = user?.provider === 'google' ? 'Google' : 'UniPi';
  return <header className="topbar">
    <div className="topbar-inner">
      <nav className="breadcrumbs" aria-label="Percorso">
        <ol>
          <li><a className="topbar-brand" href="/#/" onClick={guarded} aria-current={crumbs.length ? undefined : 'page'}><svg className="topbar-logo" viewBox="0 0 20 18" aria-hidden="true"><path d="M2 2h16L10 16z" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round" /></svg><span className="topbar-name">gradient</span><span className="topbar-version">v{__APP_VERSION__}</span></a></li>
          {crumbs.map((crumb, index) => {
            const last = index === crumbs.length - 1;
            const title = crumb.detail ? `${crumb.label} · ${crumb.detail}` : crumb.label;
            const text = <>{crumb.label}{crumb.detail && <small className="crumb-detail"> · {crumb.detail}</small>}</>;
            return <li key={index} className={last ? 'crumb-last' : crumb.detail ? 'crumb-detailed' : undefined}>
              {crumb.href && !last
                ? <a href={crumb.href} title={title} onClick={guarded}>{text}</a>
                : <span title={title} aria-current={last ? 'page' : undefined}>{text}</span>}
            </li>;
          })}
        </ol>
      </nav>
      {user && <div className="user-menu" ref={containerRef}>
        <button ref={buttonRef} type="button" className="user-button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(value => !value)}>
          <span className="avatar" aria-hidden="true">{initials(user.name)}</span>
          <span className="user-name">{user.name}</span>
          <span className="caret" aria-hidden="true">▾</span>
        </button>
        {open && <div className="user-dropdown" role="menu" aria-label="Account">
          <div className="user-info"><strong>{user.name}</strong><span>{user.email}</span><span>Accesso con {provider}</span></div>
          <a ref={firstItemRef} role="menuitem" href="/#/esercizi" onClick={event => { setOpen(false); guarded(event); }}>Esercizi personali</a>
          <a role="menuitem" href="/#/token" onClick={event => { setOpen(false); guarded(event); }}>Token API</a>
          <a role="menuitem" href={SOURCE_URL} target="_blank" rel="noopener noreferrer" onClick={() => setOpen(false)}>Codice sorgente (AGPL)</a>
          <button type="button" role="menuitem" disabled={pending} onClick={() => { setOpen(false); onLogout?.(); }}>Esci</button>
        </div>}
      </div>}
    </div>
  </header>;
}
