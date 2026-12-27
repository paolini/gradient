"""PDF del portale pubblico, senza login: testo e soluzioni dei compiti che i docenti hanno pubblicato.

Le pagine del portale sono nel frontend (Portal.tsx), con i dati del campo GraphQL public.
Si mostra soltanto ciò che Store.portal_* restituisce; ciò che non è pubblicato risponde come inesistente."""
import asyncio
import hashlib
import logging
from collections import OrderedDict
from html import escape

from anyio import to_thread
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError

from gradient.answers import HEADERS, Crumb, page
from gradient.database import database_error_details
from gradient.printing import file_stem, inline_pdf, solutions_of
from gradient.services import Store
from gradient.typst_render import SOLUTIONS_TEMPLATE, TypstRenderError, render_exam_pdf

logger = logging.getLogger(__name__)
router = APIRouter(include_in_schema=False)
MAX_CACHED_PDFS = 32
# PDF già compilati, per impronta del contenuto: chiunque può aprirli e compilarli ogni volta costerebbe.
pdf_cache: OrderedDict[str, bytes] = OrderedDict()
pdf_lock = asyncio.Lock()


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


async def cached_pdf(document: str, files: dict[str, str]) -> bytes:
    digest = hashlib.sha256(repr((document, sorted(files.items()))).encode()).hexdigest()
    # Una compilazione alla volta: richieste contemporanee dello stesso PDF aspettano la prima.
    async with pdf_lock:
        if digest in pdf_cache:
            pdf_cache.move_to_end(digest)
            return pdf_cache[digest]
        pdf, _, _ = await to_thread.run_sync(lambda: render_exam_pdf(document, files, SOLUTIONS_TEMPLATE))
        pdf_cache[digest] = pdf
        while len(pdf_cache) > MAX_CACHED_PDFS:
            pdf_cache.popitem(last=False)
        return pdf


async def exam_pdf(exam_id: str, request: Request, solutions: bool):
    data, problem = await load(store(request).portal_exam(exam_id, solutions))
    if problem:
        return problem
    if data is None or not data.exercises:
        return missing()
    document, files, _ = solutions_of(data.course, data.table, data.exam, data.exercises, practice=not solutions)
    try:
        pdf = await cached_pdf(document, files)
    except TypstRenderError:
        # I dettagli dell'errore citano titoli e testi interni: si mostrano soltanto al docente, dalla pagina del compito.
        logger.warning("Portale: PDF del compito %s non compilabile.", exam_id)
        return page([COURSES, Crumb("Documento non disponibile")], '<p class="message">Il documento non si può generare: avvisare il docente.</p>', 503)
    response = inline_pdf(pdf, file_stem(data.exam.title + (" soluzioni" if solutions else " testo"), data.table.date) + ".pdf")
    for name in ("X-Robots-Tag", "Referrer-Policy"):
        response.headers[name] = HEADERS[name]
    return response


@router.get("/compiti/{exam_id}/testo.pdf")
async def portal_text(exam_id: str, request: Request):
    return await exam_pdf(exam_id, request, solutions=False)


@router.get("/compiti/{exam_id}/soluzioni.pdf")
async def portal_solutions(exam_id: str, request: Request):
    return await exam_pdf(exam_id, request, solutions=True)
