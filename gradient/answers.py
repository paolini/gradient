"""Pagina pubblica, senza login, con le risposte giuste di un codice compito.

Il docente la attiva dalla pagina del compito: /r/{codice del link}?codice={codice compito}.
Mostra soltanto le lettere corrette nell'ordine del foglio, senza testi e senza dati degli studenti."""
import logging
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
main { max-width: 640px; margin: 0 auto; padding: 24px 16px; }
h1 { font-size: 1.5rem; margin: 0 0 4px; }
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


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = (f'<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>'
            f'<style>{STYLE}</style></head><body><main>{body}</main></body></html>')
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
    details = f"{data.course} · {data.academic_year}" + (f" · {format_date(data.date)}" if data.date else "")
    value = escape(raw_code, quote=True)
    body = (f"<h1>{escape(data.title)}</h1><p class=\"details\">{escape(details)}</p>"
            f'<form method="get"><label for="codice">Codice compito</label>'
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
    return page(f"Risposte · {data.title}", body)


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
        return page("Risposte non disponibili", '<p class="message">Servizio momentaneamente non disponibile. Riprovare più tardi.</p>', 503)
    if data is None:
        return page("Link non attivo", "<h1>Link non attivo</h1>"
                    '<p class="message">Il link non esiste oppure il docente lo ha disattivato. Controllare di averlo trascritto correttamente.</p>', 404)
    return answers_page(data, raw_code, invalid)
