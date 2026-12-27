"""Pagina pubblica, senza login, con le risposte giuste di un codice compito.

Il docente la attiva dalla pagina del compito: /r/{codice del link}?codice={codice compito}.
Mostra soltanto le lettere corrette nell'ordine del foglio, senza testi e senza dati degli studenti."""
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError

from gradient.cells import format_date
from gradient.database import database_error_details
from gradient.services import PublicAnswers, Store

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_CODE_DIGITS = 9

STYLE = """
body { font-family: system-ui, sans-serif; color: #172c35; background: #f2f5f4; margin: 0; }
main { max-width: 1160px; box-sizing: border-box; margin: 0 auto; padding: 28px 32px 48px; }
a { color: #21634f; }
/* Come la barra dell'app (TopBar.tsx), ma il percorso va a capo: qui l'ultimo segmento è l'unico titolo. */
.topbar { background: #172c35; color: white; }
.topbar ol { list-style: none; max-width: 1160px; box-sizing: border-box; margin: 0 auto; padding: 14px 32px; display: flex; flex-wrap: wrap; align-items: center; row-gap: 4px; line-height: 1.3; }
.topbar li { display: flex; align-items: center; min-width: 0; overflow-wrap: anywhere; }
.topbar li + li::before { content: "›"; font-size: 20px; line-height: 1; padding: 0 10px; color: rgba(255,255,255,.4); }
.topbar a { color: rgba(255,255,255,.7); font-weight: 500; text-decoration: none; }
.topbar a:hover { color: white; text-decoration: underline; }
.topbar .brand { display: inline-flex; align-items: center; gap: 6px; color: white; font-size: 20px; letter-spacing: -.5px; }
.topbar .brand:hover { text-decoration: none; }
.topbar svg { width: 19px; height: 17px; color: #4fc29b; }
.topbar [aria-current] { font-weight: 700; }
.topbar small { font-size: 13px; font-weight: 400; color: rgba(255,255,255,.6); }
@media (max-width: 780px) { main { padding: 18px; } .topbar ol { padding: 12px 18px; } }
.details { color: #5b6b67; margin: 0 0 24px; }
form { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 24px; }
input { font-size: 1.2rem; width: 8em; padding: 6px 8px; border: 1px solid #b8c5c1; border-radius: 6px; }
button { font-size: 1rem; padding: 8px 16px; border: 0; border-radius: 6px; background: #1d6b5c; color: white; cursor: pointer; }
.message { padding: 12px; border-radius: 6px; background: #fff4e5; }
table { border-collapse: collapse; background: white; }
th, td { border: 1px solid #d3dcd9; padding: 6px 10px; text-align: center; }
th { font-weight: 400; color: #5b6b67; }
td { font-family: "DejaVu Sans Mono", ui-monospace, monospace; font-size: 1.2rem; font-weight: 700; }
.key { display: flex; flex-wrap: wrap; gap: 12px; }
"""
HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


LOGO = ('<svg viewBox="0 0 20 18" aria-hidden="true"><path d="M2 2h16L10 16z" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linejoin="round"/></svg>')


@dataclass(frozen=True)
class Crumb:
    """Segmento del percorso nella barra: l'ultimo è il titolo della pagina, con eventuali dettagli."""
    label: str
    href: str | None = None
    detail: str = ""


def topbar(crumbs: Sequence[Crumb]) -> str:
    items = [f'<li><a class="brand" href="/">{LOGO}<span>gradient</span></a></li>']
    for index, crumb in enumerate(crumbs):
        label = escape(crumb.label)
        if index == len(crumbs) - 1:
            detail = f" <small>· {escape(crumb.detail)}</small>" if crumb.detail else ""
            items.append(f'<li><span aria-current="page">{label}{detail}</span></li>')
        else:
            items.append(f'<li><a href="{escape(crumb.href, quote=True)}">{label}</a></li>' if crumb.href else f"<li><span>{label}</span></li>")
    return f'<header class="topbar"><nav aria-label="Percorso"><ol>{"".join(items)}</ol></nav></header>'


def page(crumbs: Sequence[Crumb], body: str, status: int = 200) -> HTMLResponse:
    title = f"{crumbs[-1].label} · gradient"
    html = (f'<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>'
            f'<style>{STYLE}</style></head><body>{topbar(crumbs)}<main>{body}</main></body></html>')
    return HTMLResponse(html, status_code=status, headers=HEADERS)


def key_table(key: str) -> str:
    """Una tabella per ogni gruppo di dieci domande, numerate come sul foglio."""
    tables = []
    for start in range(0, len(key), 10):
        chunk = key[start:start + 10]
        numbers = "".join(f"<th>{start + index + 1}</th>" for index in range(len(chunk)))
        letters = "".join(f"<td>{letter}</td>" for letter in chunk)
        tables.append(f"<table><tr>{numbers}</tr><tr>{letters}</tr></table>")
    return '<div class="key">' + "".join(tables) + "</div>"


def answers_page(data: PublicAnswers, raw_code: str, invalid: bool) -> HTMLResponse:
    details = data.academic_year + (f" · {format_date(data.date)}" if data.date else "")
    value = escape(raw_code, quote=True)
    body = (f'<form method="get"><label for="codice">Codice compito</label>'
            f'<input id="codice" name="codice" inputmode="numeric" autocomplete="off" value="{value}" required>'
            f"<button>Mostra le risposte</button></form>")
    if invalid:
        body += '<p class="message">Il codice compito è un numero, per esempio 101.</p>'
    elif data.code is not None and data.key is None:
        body += f'<p class="message">Il codice {data.code} non esiste in questo compito.</p>'
    elif data.key == "":
        body += '<p class="message">Il compito non ha domande a risposta multipla.</p>'
    elif data.key:
        body += f"<h2>Risposte giuste del codice {data.code}</h2>{key_table(data.key)}"
    # Il corso resta senza link: potrebbe non essere pubblicato nel portale.
    return page([Crumb(data.course), Crumb(data.title), Crumb("Risposte giuste", detail=details)], body)


@router.get("/r/{token}", include_in_schema=False)
async def public_answers(token: str, request: Request, codice: str = ""):
    raw_code = codice.strip()
    invalid = bool(raw_code) and not (raw_code.isascii() and raw_code.isdigit() and len(raw_code) <= MAX_CODE_DIGITS)
    code = int(raw_code) if raw_code and not invalid else None
    try:
        data = await Store(request.app.state.store.database).public_answers(token, code)
    except SQLAlchemyError as error:
        reason, message = database_error_details(error)
        logger.error("%s [%s]", message, reason, exc_info=reason == "DATABASE_ERROR")
        return page([Crumb("Risposte non disponibili")], '<p class="message">Servizio momentaneamente non disponibile. Riprovare più tardi.</p>', 503)
    if data is None:
        return page([Crumb("Link non attivo")],
                    '<p class="message">Il link non esiste oppure il docente lo ha disattivato. Controllare di averlo trascritto correttamente.</p>', 404)
    return answers_page(data, raw_code, invalid)
