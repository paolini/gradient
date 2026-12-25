"""Portale pubblico, senza login: i corsi, le prove e i materiali che i docenti hanno pubblicato.

Pagine HTML generate dal server, come /r/{codice}: GraphQL resta riservato a chi ha fatto l'accesso.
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

from gradient.answers import HEADERS, page
from gradient.cells import format_date
from gradient.database import database_error_details
from gradient.printing import file_stem, inline_pdf, solutions_of
from gradient.services import PortalCourse, Store
from gradient.typst_render import SOLUTIONS_TEMPLATE, TypstRenderError, render_exam_pdf

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/portale", include_in_schema=False)
MAX_CACHED_PDFS = 32
# PDF già compilati, per impronta del contenuto: chiunque può aprirli e compilarli ogni volta costerebbe.
pdf_cache: OrderedDict[str, bytes] = OrderedDict()
pdf_lock = asyncio.Lock()


def missing(text: str = "La pagina non esiste oppure il docente non l'ha pubblicata.") -> HTMLResponse:
    return page("Pagina non trovata", f'<h1>Pagina non trovata</h1><p class="message">{escape(text)}</p><p><a href="/portale">Corsi pubblicati</a></p>', 404)


async def load(operation) -> tuple[object, HTMLResponse | None]:
    try:
        return await operation, None
    except SQLAlchemyError as error:
        reason, message = database_error_details(error)
        logger.error("%s [%s]", message, reason, exc_info=reason == "DATABASE_ERROR")
        return None, page("Portale non disponibile", '<p class="message">Servizio momentaneamente non disponibile. Riprovare più tardi.</p>', 503)


def store(request: Request) -> Store:
    return Store(request.app.state.store.database)


def course_body(data: PortalCourse) -> str:
    course = data.course
    parts = [f'<p><a href="/portale">Corsi pubblicati</a></p><h1>{escape(course.name)}</h1><p class="details">{escape(course.academic_year)}</p>']
    if data.teachers:
        parts.append(f"<p>Docenti: {escape(', '.join(data.teachers))}</p>")
    if not data.tables:
        parts.append("<p>Nessuna prova pubblicata.</p>")
    for table in data.tables:
        details = " · ".join(filter(None, (format_date(table.date) if table.date else "", table.location or "")))
        parts.append(f"<h2>{escape(table.name)}</h2>" + (f'<p class="details">{escape(details)}</p>' if details else ""))
        for exam in table.exams:
            links = []
            if exam.text:
                links.append(f'<a href="/portale/compiti/{exam.id}/testo.pdf">Testo (PDF)</a>')
            if exam.solutions:
                links.append(f'<a href="/portale/compiti/{exam.id}/soluzioni.pdf">Soluzioni (PDF)</a>')
            if exam.answers_token:
                links.append(f'<a href="/r/{exam.answers_token}">Risposte giuste per codice</a>')
            parts.append(f"<p>{escape(exam.title)}: {' · '.join(links)}</p>")
    return "".join(parts)


@router.get("")
async def portal(request: Request):
    courses, problem = await load(store(request).portal_courses())
    if problem:
        return problem
    items = "".join(f'<li><a href="/portale/corsi/{course.id}">{escape(course.name)}</a> · {escape(course.academic_year)}</li>' for course in courses)
    return page("Corsi pubblicati", "<h1>Corsi pubblicati</h1>" + (f"<ul>{items}</ul>" if items else "<p>Nessun corso pubblicato.</p>")
                + '<p class="details"><a href="/">Accesso per i docenti</a></p>')


@router.get("/corsi/{course_id}")
async def portal_course(course_id: str, request: Request):
    data, problem = await load(store(request).portal_course(course_id))
    if problem:
        return problem
    return page(f"{data.course.name} · {data.course.academic_year}", course_body(data)) if data else missing()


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
        return page("Documento non disponibile", '<h1>Documento non disponibile</h1><p class="message">Il documento non si può generare: avvisare il docente.</p>', 503)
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
