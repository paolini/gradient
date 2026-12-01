"""Stampa dei compiti: PDF con un foglio A4, solo fronte, per ogni codice."""
import re
import unicodedata
from urllib.parse import quote

from anyio import to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from gradient.auth import check_origin, require_user
from gradient.cells import format_decimal
from gradient.exams import ExerciseCopy, PrintSheet, print_document
from gradient.services import InputError, Store
from gradient.typst_render import TypstRenderError, render_exam_pdf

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


@router.get("/exams/{exam_id}/pdf", include_in_schema=False)
async def exam_pdf(exam_id: str, request: Request, user=Depends(require_user)):
    # Come per GraphQL: con il cookie serve l'intestazione dell'applicazione, con un token API no.
    if getattr(request.state, "api_token", None) is None:
        check_origin(request)
    store = Store(request.app.state.store.database, user.id)
    try:
        course, data = await store.exam_print(exam_id)
    except InputError as error:
        return problem(str(error), error.code, 404 if error.code == "NOT_FOUND" else 422)
    exercises = [ExerciseCopy(item.id, item.variants, item.fixed_options) for item in data.exercises]
    sheets = [PrintSheet(code.code, code.last_name, code.first_name, code.matricola, code.layout) for code in data.codes]
    document, files, labels = print_document(
        f"{course.name} · {course.academic_year}", data.exam.title,
        data.exam.date.strftime("%d/%m/%Y") if data.exam.date else "", data.exam.header or "",
        exercises, {item.id: item.title for item in data.exercises}, sheets,
        points=tuple(format_decimal(value) for value in (data.exam.points_correct, data.exam.points_wrong, data.exam.points_blank)),
        duration=data.exam.duration_minutes, complement=data.exam.complement_correction)
    try:
        pdf, summary, bubbles = await to_thread.run_sync(lambda: render_exam_pdf(document, files))
    except TypstRenderError as error:
        return typst_problem(error, labels)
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
    name = filename(data.exam.title)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })
