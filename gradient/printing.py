"""Stampa dei compiti: un foglio A4 solo fronte per codice (risposta multipla) oppure un A3
fronte-retro a libretto con due esercizi aperti."""
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from anyio import to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from gradient.auth import check_origin, require_user
from gradient.cells import format_decimal
from gradient.exams import OPEN, PrintSheet, answer_key, copy_of, open_print_document, print_document
from gradient.services import InputError, Store
from gradient.answers_sheet import SheetOverflow, sheet_data
from gradient.typst_render import ANSWERS_QR_TEMPLATE, EXAM_TEMPLATE, OPEN_TEMPLATE, TypstRenderError, render_document_pdf, render_exam_pdf

router = APIRouter()
MAX_LISTED_CODES = 10


def problem(message: str, code: str, status: int = 422) -> JSONResponse:
    return JSONResponse({"detail": message, "code": code}, status_code=status, headers={"Cache-Control": "no-store"})


def filename(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return (re.sub(r"[^A-Za-z0-9]+", "-", ascii_title).strip("-").lower() or "compito") + ".pdf"


def typst_problem(error: TypstRenderError, labels: dict[str, str]) -> JSONResponse:
    issue = error.issues[0]
    where = labels.get(issue.field)
    position = f", riga {issue.line}" if where and issue.line else ""
    prefix = f"Errore Typst in {where}{position}: " if where else "Errore Typst: "
    return problem(prefix + issue.message, "TYPST_ERROR")


def pdf_response(pdf: bytes, title: str) -> Response:
    name = filename(title)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })


@dataclass
class Prepared:
    """Documento pronto per la compilazione: dati, frammenti Typst e modello."""
    title: str
    document: str
    files: dict[str, str]
    labels: dict[str, str]
    template: Path
    open: bool


def prepare(course, data, paper: str, flip_back: bool = False) -> Prepared | JSONResponse:
    """Dati e frammenti del modello del compito, oppure l'errore da restituire."""
    date = data.exam.date.strftime("%d/%m/%Y") if data.exam.date else ""
    heading = f"{course.name} · {course.academic_year}"
    titles = {item.id: item.title for item in data.exercises}
    exercises = [copy_of(item) for item in data.exercises]
    if data.exam.template == "a3":
        if paper not in ("a3", "a4"):
            return problem("Formato non valido: a3 oppure a4.", "INVALID_INPUT")
        # Modello A3 a libretto: esattamente due esercizi aperti; codici facoltativi.
        if len(data.exercises) != 2 or any(item.kind != OPEN for item in data.exercises):
            return problem("Il modello A3 richiede esattamente due esercizi a risposta aperta e nessuno a risposta multipla.", "TEMPLATE_MISMATCH")
        if data.codes:
            sheets = [PrintSheet(code.code, code.last_name, code.first_name, code.matricola, code.layout) for code in data.codes]
        else:
            # Senza codici un solo foglio uguale per tutti, con la prima variante di ogni esercizio.
            sheets = [PrintSheet(None, None, None, None, [{"exercise": item.id, "variant": 0, "options": []} for item in data.exercises])]
        document, files, labels = open_print_document(
            heading, data.exam.title, date, data.exam.header or "", exercises, titles,
            {item.id: format_decimal(item.points) if item.points is not None else None for item in data.exercises},
            sheets, duration=data.exam.duration_minutes, paper=paper, flip_back=flip_back)
        return Prepared(data.exam.title, document, files, labels, OPEN_TEMPLATE, True)
    if not data.codes:
        return problem("Il compito non ha codici: generarli prima di stampare.", "NO_CODES")
    if any(item.kind == OPEN for item in data.exercises):
        return problem("Il modello A4 stampa soltanto esercizi a risposta multipla: scegliere un altro modello o rimuovere gli esercizi aperti.", "TEMPLATE_MISMATCH")
    sheets = [PrintSheet(code.code, code.last_name, code.first_name, code.matricola, code.layout) for code in data.codes]
    document, files, labels = print_document(
        heading, data.exam.title, date, data.exam.header or "", exercises, titles, sheets,
        points=tuple(format_decimal(value) for value in (data.exam.points_correct, data.exam.points_wrong, data.exam.points_blank)),
        duration=data.exam.duration_minutes, complement=data.exam.complement_correction)
    return Prepared(data.exam.title, document, files, labels, EXAM_TEMPLATE, False)


async def load(exam_id: str, request: Request, user):
    """Store e dati del compito, con gli stessi controlli di GraphQL; oppure l'errore."""
    # Come per GraphQL: con il cookie serve l'intestazione dell'applicazione, con un token API no.
    if getattr(request.state, "api_token", None) is None:
        check_origin(request)
    store = Store(request.app.state.store.database, user.id)
    try:
        return store, *await store.exam_print(exam_id)
    except InputError as error:
        return problem(str(error), error.code, 404 if error.code == "NOT_FOUND" else 422)


@router.get("/exams/{exam_id}/pdf", include_in_schema=False)
async def exam_pdf(exam_id: str, request: Request, paper: str = "a3", flip_back: bool = False, user=Depends(require_user)):
    """paper vale soltanto per il modello A3: a3 (fogli già imposti) oppure a4 (pagine in ordine);
    flip_back, soltanto con a3, ruota di 180° il retro dei fogli."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    store, course, data = loaded
    prepared = prepare(course, data, paper, flip_back)
    if isinstance(prepared, JSONResponse):
        return prepared
    try:
        pdf, summary, bubbles = await to_thread.run_sync(lambda: render_exam_pdf(prepared.document, prepared.files, prepared.template))
    except TypstRenderError as error:
        return typst_problem(error, prepared.labels)
    if prepared.open:
        overflow = sorted({entry["page"] for entry in summary})
        if overflow:
            return problem("Il testo non sta nella pagina: " + ", ".join(f"pagina {page}" for page in overflow)
                           + ". Ridurre il testo dell'esercizio o l'intestazione.", "SHEET_OVERFLOW")
        return pdf_response(pdf, prepared.title)
    overflow = [entry["code"] for entry in summary if entry["pages"] > 1]
    if overflow:
        listed = ", ".join(str(code) for code in overflow[:MAX_LISTED_CODES]) + ("…" if len(overflow) > MAX_LISTED_CODES else "")
        return problem(f"Il compito non sta in un solo foglio per {len(overflow)} codici ({listed}). "
                       "Ridurre i testi, gli esercizi o l'intestazione.", "SHEET_OVERFLOW")
    # Coordinate delle caselle così come sono stampate, per leggere poi le scansioni di questi fogli.
    try:
        await store.save_exam_print(exam_id, [code.id for code in data.codes], bubbles)
    except InputError as error:
        return problem(str(error), error.code, 409)
    return pdf_response(pdf, prepared.title)


README = """Sorgente Typst del compito «{title}», esportato da Gradient.

Per compilarlo con Typst (https://typst.app), dalla cartella estratta:

    typst compile main.typ

main.typ è il modello di stampa, data.json contiene i dati dei fogli (studenti, codici,
composizione) e ogni altro file .typ è un testo del docente (esercizi, risposte, intestazione).
I pacchetti importati dagli esercizi, se presenti, vengono scaricati da Typst alla prima compilazione.
{omr}"""
OMR_NOTE = """
La lettura ottica delle scansioni usa le posizioni delle caselle dell'ultimo PDF scaricato da
Gradient: i fogli stampati da questo sorgente modificato potrebbero non essere leggibili.
"""


@router.get("/exams/{exam_id}/typst", include_in_schema=False)
async def exam_typst(exam_id: str, request: Request, paper: str = "a3", flip_back: bool = False, user=Depends(require_user)):
    """Sorgente Typst del PDF in uno ZIP compilabile con typst compile main.typ; non registra stampe."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    _, course, data = loaded
    prepared = prepare(course, data, paper, flip_back)
    if isinstance(prepared, JSONResponse):
        return prepared
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("main.typ", prepared.template.read_text(encoding="utf-8"))
        archive.writestr("data.json", prepared.document)
        for name, content in prepared.files.items():
            archive.writestr(f"{name}.typ", content)
        archive.writestr("LEGGIMI.txt", README.format(title=prepared.title, omr="" if prepared.open else OMR_NOTE))
    name = filename(prepared.title).removesuffix(".pdf") + "-typst.zip"
    return Response(buffer.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })


@router.get("/exams/{exam_id}/answers-qr", include_in_schema=False)
async def exam_answers_qr(exam_id: str, request: Request, user=Depends(require_user)):
    """Foglio A4 con il QR del link pubblico alle risposte e l'elenco codice compito → risposte giuste.
    Si scarica anche con il link disattivato, per stamparlo prima della prova."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    _, course, data = loaded
    if data.exam.answers_token is None:
        return problem("Il compito non ha un link alle risposte: crearlo prima di stampare il QR.", "NO_ANSWERS_LINK", 409)
    url = request.app.state.settings.auth_base_url.rstrip("/") + f"/r/{data.exam.answers_token}"
    copies = {item.id: copy_of(item) for item in data.exercises}
    keys = [(code.code, answer_key(code.layout, copies)) for code in data.codes]
    date = data.exam.date.strftime("%d/%m/%Y") if data.exam.date else ""
    try:
        document = sheet_data(f"{course.name} · {course.academic_year}", data.exam.title, date, url, keys)
    except SheetOverflow:
        return problem("I codici sono troppi per stare in una pagina insieme al QR.", "SHEET_OVERFLOW")
    try:
        pdf = await to_thread.run_sync(lambda: render_document_pdf(document, ANSWERS_QR_TEMPLATE))
    except TypstRenderError as error:
        return typst_problem(error, {})
    import pypdfium2

    if len(pypdfium2.PdfDocument(pdf)) > 1:
        return problem("I codici sono troppi per stare in una pagina insieme al QR.", "SHEET_OVERFLOW")
    return pdf_response(pdf, data.exam.title + " risposte QR")
