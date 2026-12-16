"""Caricamento delle scansioni dei compiti ed elaborazione in background.

Il PDF caricato viene scritto in un file temporaneo; un task asincrono nello stesso processo
del backend lo legge una pagina alla volta in un processo figlio dedicato (come per Typst),
salvando fogli e avanzamento nel database. Si elabora una scansione alla volta. Al riavvio del
backend le elaborazioni rimaste a metà risultano interrotte e il file va ricaricato.

Se il servizio di riconoscimento della scrittura è configurato (OCR_URL) e il compito ha una
tabella, i campi scritti a mano dei fogli con codice anonimo si inviano al servizio e, alla fine,
i fogli si abbinano agli studenti della tabella (gradient/handwriting.py)."""
import asyncio
import base64
import logging
import os
import tempfile
from collections import Counter
from urllib.parse import unquote

import httpx
from anyio import to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from gradient.auth import check_origin, require_user
from gradient.config import Settings
from gradient.database import Database
from gradient.models import ExamScan, ExamScanSheet
from gradient.omr import count_pages, read_page
from gradient.services import InputError, ScanJob, Store
from gradient.typst_render import TypstRenderError, TypstWorker

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MAX_PAGES = 1000
PAGE_TIMEOUT_SECONDS = 60
# Processo di lettura separato da quello di Typst: un'anteprima non attende la fine di una scansione.
worker = TypstWorker(timeout=PAGE_TIMEOUT_SECONDS, idle=120)
_queue_lock: asyncio.Lock | None = None
_tasks: set[asyncio.Task] = set()


def problem(message: str, code: str, status: int = 422) -> JSONResponse:
    return JSONResponse({"detail": message, "code": code}, status_code=status, headers={"Cache-Control": "no-store"})


async def interrupt_pending(database: Database):
    """All'avvio: le elaborazioni in corso al momento dell'arresto non riprendono."""
    async with database.sessions.begin() as session:
        await session.execute(update(ExamScan).where(ExamScan.status.in_(("queued", "running")))
                              .values(status="interrupted", error="Elaborazione interrotta dal riavvio del server: ricaricare il file."))


async def cancel_running():
    for task in list(_tasks):
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    await to_thread.run_sync(worker.close)


async def _set_scan(database: Database, scan_id: str, **values):
    # Tramite l'ORM, così l'avanzamento arriva come avviso alle pagine aperte del compito.
    async with database.sessions.begin() as session:
        scan = await session.get(ExamScan, scan_id)
        if scan is not None:
            for key, value in values.items():
                setattr(scan, key, value)


async def recognize(settings: Settings, fields: dict[str, bytes], job: ScanJob) -> dict:
    """Chiede al servizio di riconoscimento lettura libera e punteggi dei tre campi."""
    values = {
        "last_name": [candidate.last_name for candidate in job.candidates],
        "first_name": [candidate.first_name for candidate in job.candidates],
        "matricola": [candidate.matricola for candidate in job.candidates if candidate.matricola],
    }
    body = {"fields": [{"name": name, "image": base64.b64encode(image).decode(), "digits": name == "matricola",
                        "candidates": sorted(set(values[name]))} for name, image in fields.items()]}
    token = settings.ocr_token.get_secret_value()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(timeout=settings.ocr_timeout_seconds) as client:
        response = await client.post(settings.ocr_url.rstrip("/") + "/read", json=body, headers=headers)
        response.raise_for_status()
    return {field["name"]: {"text": field["text"], "scores": field["scores"]} for field in response.json()["fields"]}


async def process_scan(database: Database, job: ScanJob, path: str, settings: Settings | None = None):
    global _queue_lock
    scan_id, layout, complement = job.scan.id, job.layout, job.complement
    store = Store(database)
    use_ocr = bool(settings and settings.ocr_url and job.candidates)
    _queue_lock = _queue_lock or asyncio.Lock()
    try:
        async with _queue_lock:
            pages = await to_thread.run_sync(lambda: worker.run(count_pages, path))
            if not 0 < pages <= MAX_PAGES:
                await _set_scan(database, scan_id, status="failed", pages_total=pages,
                                error=f"Il PDF deve avere da 1 a {MAX_PAGES} pagine.")
                return
            await _set_scan(database, scan_id, status="running", pages_total=pages)
            for index in range(pages):
                try:
                    result = await to_thread.run_sync(lambda: worker.run(read_page, path, index, layout, complement))
                except TypstRenderError:
                    result = {"status": "error", "error": "Lettura della pagina interrotta (tempo scaduto o errore).", "image": None}
                sheet = ExamScanSheet(
                    scan_id=scan_id, page=index + 1, code=result.get("code"), status=result["status"],
                    read_answers=result.get("answers"), details=result.get("details"),
                    warnings=result.get("warnings", []), error=result.get("error"), image=result.get("image"),
                    header_image=result.get("header"),
                )
                async with database.sessions.begin() as session:
                    session.add(sheet)
                # Il foglio alimenta l'elaborato senza dati del suo codice, se c'è (Store.link_sheet).
                await store.link_scan_sheet(sheet.id)
                if use_ocr and result.get("fields") and result.get("code") in job.anonymous_codes:
                    try:
                        await store.save_sheet_handwriting(sheet.id, await recognize(settings, result["fields"], job))
                    except (httpx.HTTPError, KeyError, ValueError) as error:
                        logger.warning("Riconoscimento della scrittura non riuscito (scansione %s, pagina %d): %s",
                                       scan_id, index + 1, type(error).__name__)
                        async with database.sessions.begin() as session:
                            record = await session.get(ExamScanSheet, sheet.id)
                            record.warnings = [*record.warnings, "Riconoscimento della scrittura non riuscito: scegliere lo studente a mano."]
                await _set_scan(database, scan_id, pages_done=index + 1)
            if use_ocr:
                await store.finish_scan_matching(scan_id)
            await mark_duplicates(database, scan_id)
            await _set_scan(database, scan_id, status="done")
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Elaborazione della scansione %s non riuscita", scan_id)
        await _set_scan(database, scan_id, status="failed", error="Elaborazione non riuscita: verificare che il file sia un PDF valido.")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def mark_duplicates(database: Database, scan_id: str):
    """Uno stesso codice letto in più pagine è sospetto (pagina scansionata due volte, o fotocopia?):
    da rivedere. Soltanto il primo foglio alimenta l'elaborato senza dati del codice."""
    async with database.sessions.begin() as session:
        sheets = list(await session.scalars(select(ExamScanSheet).where(ExamScanSheet.scan_id == scan_id, ExamScanSheet.code.is_not(None))))
        counts = Counter(sheet.code for sheet in sheets)
        for sheet in sheets:
            if counts[sheet.code] > 1:
                pages = ", ".join(str(other.page) for other in sheets if other.code == sheet.code)
                sheet.warnings = [*sheet.warnings, f"Codice {sheet.code} letto in più pagine ({pages})."]
                sheet.status = "review" if sheet.status == "ok" else sheet.status


@router.post("/exams/{exam_id}/scans", include_in_schema=False)
async def upload_scan(exam_id: str, request: Request, user=Depends(require_user)):
    """Riceve il PDF scansionato (corpo application/pdf) e ne avvia l'elaborazione in background."""
    if getattr(request.state, "api_token", None) is None:
        check_origin(request)
    if getattr(request.state, "api_token", None) is not None and request.state.api_token.read_only:
        return problem("Il token API è in sola lettura.", "READ_ONLY_TOKEN", 403)
    handle, path = tempfile.mkstemp(prefix="gradient-scan-", suffix=".pdf")
    size, started = 0, False
    try:
        with os.fdopen(handle, "wb") as file:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    return problem(f"Il file supera {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", "TOO_LARGE", 413)
                file.write(chunk)
        with open(path, "rb") as file:
            if file.read(5) != b"%PDF-":
                return problem("Il file non è un PDF.", "NOT_PDF")
        store = Store(request.app.state.store.database, user.id)
        try:
            job = await store.create_exam_scan(exam_id, unquote(request.headers.get("x-filename", "")))
        except InputError as error:
            return problem(str(error), error.code, 404 if error.code == "NOT_FOUND" else 422)
        scan = job.scan
        task = asyncio.create_task(process_scan(store.database, job, path, getattr(request.app.state, "settings", None)))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        started = True
        return JSONResponse({"id": scan.id}, status_code=202)
    finally:
        if not started:
            try:
                os.unlink(path)
            except OSError:
                pass
