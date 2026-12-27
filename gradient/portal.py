"""Documenti del portale pubblico, senza login: testo e soluzioni, in PDF e in HTML, dei compiti che i docenti hanno pubblicato.

Le pagine del portale sono nel frontend (Portal.tsx), con i dati del campo GraphQL public.
Si mostra soltanto ciò che Store.portal_* restituisce; ciò che non è pubblicato risponde come inesistente."""
import asyncio
import hashlib
import logging
from collections import OrderedDict
from html import escape
from typing import Literal

from anyio import to_thread
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError

from gradient.answers import HEADERS, Crumb, page
from gradient.database import database_error_details
from gradient.printing import file_stem, inline_pdf, solutions_of
from gradient.services import Store
from gradient.typst_render import HTML_POLICY, SOLUTIONS_TEMPLATE, TypstRenderError, render_exam_pdf, render_solutions_html

logger = logging.getLogger(__name__)
router = APIRouter(include_in_schema=False)
MAX_CACHED = 64
# Documenti già compilati, per impronta del contenuto: chiunque può aprirli e compilarli ogni volta costerebbe.
cache: OrderedDict[str, bytes] = OrderedDict()
cache_lock = asyncio.Lock()


COURSES = Crumb("Informazioni pubbliche sui corsi", "/corsi")


def missing(text: str = "La pagina non esiste oppure il docente non l'ha pubblicata.") -> HTMLResponse:
    return page([COURSES, Crumb("Pagina non trovata")], f'<p class="message">{escape(text)}</p>', 404)


async def load(operation) -> tuple[object, HTMLResponse | None]:
    try:
        return await operation, None
    except SQLAlchemyError as error:
        reason, message = database_error_details(error)
        logger.error("%s [%s]", message, reason, exc_info=reason == "DATABASE_ERROR")
        return None, page([Crumb("Portale non disponibile")], '<p class="message">Servizio momentaneamente non disponibile. Riprovare più tardi.</p>', 503)


def store(request: Request) -> Store:
    return Store(request.app.state.store.database)


async def cached(kind: str, render, document: str, files: dict[str, str]) -> bytes:
    digest = hashlib.sha256(repr((kind, document, sorted(files.items()))).encode()).hexdigest()
    # Una compilazione alla volta: richieste contemporanee dello stesso documento aspettano la prima.
    async with cache_lock:
        if digest in cache:
            cache.move_to_end(digest)
            return cache[digest]
        result = await to_thread.run_sync(render, document, files)
        cache[digest] = result
        while len(cache) > MAX_CACHED:
            cache.popitem(last=False)
        return result


def render_pdf(document: str, files: dict[str, str]) -> bytes:
    return render_exam_pdf(document, files, SOLUTIONS_TEMPLATE)[0]


def render_html(document: str, files: dict[str, str]) -> bytes:
    return render_solutions_html(document, files).encode()


async def exam_document(exam_id: str, request: Request, solutions: bool, kind: str):
    data, problem = await load(store(request).portal_exam(exam_id, solutions))
    if problem:
        return problem
    if data is None or not data.exercises:
        return missing()
    document, files, _ = solutions_of(data.course, data.table, data.exam, data.exercises, practice=not solutions)
    try:
        content = await cached(kind, render_pdf if kind == "pdf" else render_html, document, files)
    except TypstRenderError:
        # I dettagli dell'errore citano titoli e testi interni: si mostrano soltanto al docente, dalla pagina del compito.
        logger.warning("Portale: documento %s del compito %s non compilabile.", kind, exam_id)
        return page([COURSES, Crumb("Documento non disponibile")], '<p class="message">Il documento non si può generare: avvisare il docente.</p>', 503)
    if kind == "html":
        # Lo mostra Portal.tsx in un riquadro isolato; sandbox protegge anche chi apre direttamente l'indirizzo.
        return HTMLResponse(content, headers={**HEADERS, "Content-Security-Policy": f"{HTML_POLICY}; frame-ancestors 'none'; sandbox"})
    response = inline_pdf(content, file_stem(data.exam.title + (" soluzioni" if solutions else " testo"), data.table.date) + ".pdf")
    for name in ("X-Robots-Tag", "Referrer-Policy"):
        response.headers[name] = HEADERS[name]
    return response


@router.get("/compiti/{exam_id}/testo.{kind}")
async def portal_text(exam_id: str, kind: Literal["pdf", "html"], request: Request):
    return await exam_document(exam_id, request, False, kind)


@router.get("/compiti/{exam_id}/soluzioni.{kind}")
async def portal_solutions(exam_id: str, kind: Literal["pdf", "html"], request: Request):
    return await exam_document(exam_id, request, True, kind)
