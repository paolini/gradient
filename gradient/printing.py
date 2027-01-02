"""Stampa dei compiti: un foglio A4 solo fronte per codice (risposta multipla) oppure, per
gli esercizi aperti, un A3 fronte-retro a libretto (due o tre esercizi, o quattro su due libretti) o un A4 (due, uno per
facciata, oppure un elenco di domande senza spazio per le risposte)."""
import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date as Date
from pathlib import Path
from urllib.parse import quote

from anyio import to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from gradient.auth import check_origin, require_user
from gradient.cells import format_date, format_decimal
from gradient.exams import LETTERS, OPEN, OPEN_TEMPLATES, PrintSheet, SolutionExercise, answer_key, copy_of, open_print_document, print_document, review_data, solutions_document
from gradient.services import InputError, Store, submission_score
from gradient.answers_sheet import SheetOverflow, sheet_data
from gradient.typst_render import ANSWERS_QR_TEMPLATE, EXAM_TEMPLATE, OPEN_TEMPLATE, SOLUTIONS_TEMPLATE, TypstRenderError, render_document_pdf, render_exam_pdf

router = APIRouter()
MAX_LISTED_CODES = 10


def problem(message: str, code: str, status: int = 422) -> JSONResponse:
    return JSONResponse({"detail": message, "code": code}, status_code=status, headers={"Cache-Control": "no-store"})


def file_stem(title: str, day: Date | None = None) -> str:
    """Nome dei file scaricati, senza estensione: la data del compito in formato inverso, se c'è, e il
    titolo in ASCII minuscolo (2027-01-20-primo-scritto), così in un elenco i file sono in ordine cronologico."""
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9]+", "-", ascii_title).strip("-").lower() or "compito"
    return f"{day.isoformat()}-{stem}" if day else stem


def attachment(content: bytes, media_type: str, name: str) -> Response:
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })


def typst_problem(error: TypstRenderError, labels: dict[str, str]) -> JSONResponse:
    issue = error.issues[0]
    where = labels.get(issue.field)
    position = f", riga {issue.line}" if where and issue.line else ""
    prefix = f"Errore Typst in {where}{position}: " if where else "Errore Typst: "
    return problem(prefix + issue.message, "TYPST_ERROR")


def pdf_response(pdf: bytes, title: str, day: Date | None) -> Response:
    return attachment(pdf, "application/pdf", file_stem(title, day) + ".pdf")


def inline_pdf(pdf: bytes, name: str) -> Response:
    """PDF da aprire nel browser invece che da scaricare."""
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"inline; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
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
    # Varianti stampate: vuoto per gli esercizi aperti senza varianti, che crea la variante unica.
    variants: list = field(default_factory=list)


def single_layout(exercises) -> list[dict]:
    """Composizione della variante unica: esercizi nell'ordine del compito, prima variante, risposte nell'ordine scritto."""
    return [{"exercise": item.id, "variant": 0, "options": list(range(len(item.variants[0]["options"])))} for item in exercises]


def sheet_of(variant) -> PrintSheet:
    return PrintSheet(variant.code, variant.last_name, variant.first_name, variant.matricola, variant.layout)


NUMBER_WORDS = {2: "due", 3: "tre", 4: "quattro"}


def open_mismatch(data) -> JSONResponse | None:
    """Errore se gli esercizi non sono quelli richiesti dal modello a esercizi aperti del compito."""
    count = OPEN_TEMPLATES[data.exam.template]
    fits = len(data.exercises) == count if count is not None else bool(data.exercises)
    if fits and all(item.kind == OPEN for item in data.exercises):
        return None
    if count is None:
        return problem("Il modello di stampa richiede almeno un esercizio a risposta aperta e nessuno a risposta multipla.", "TEMPLATE_MISMATCH")
    return problem(f"Il modello di stampa richiede esattamente {NUMBER_WORDS[count]} esercizi a risposta aperta "
                   "e nessuno a risposta multipla.", "TEMPLATE_MISMATCH")


def prepare(course, data, paper: str, flip_back: bool = False, unprinted: bool = False) -> Prepared | JSONResponse:
    """Dati e frammenti del modello del compito, oppure l'errore da restituire. Con unprinted soltanto
    le varianti mai stampate."""
    date = format_date(data.table.date) if data.table.date else ""
    heading = f"{course.name} · {course.academic_year}"
    titles = {item.id: item.title for item in data.exercises}
    exercises = [copy_of(item) for item in data.exercises]
    variants = data.variants
    if unprinted:
        variants = [variant for variant in variants if variant.printed_at is None]
        if not variants:
            return problem("Non ci sono varianti da stampare.", "NO_CODES")
    if data.exam.template in OPEN_TEMPLATES:
        if paper not in ("a3", "a4"):
            return problem("Formato non valido: a3 oppure a4.", "INVALID_INPUT")
        # Numero esatto di esercizi aperti; codici facoltativi.
        if mismatch := open_mismatch(data):
            return mismatch
        # Senza varianti un solo foglio uguale per tutti: la variante unica, creata alla stampa.
        sheets = [sheet_of(variant) for variant in variants] or [PrintSheet(None, None, None, None, single_layout(data.exercises))]
        document, files, labels = open_print_document(
            heading, data.exam.title, date, data.exam.header or "", exercises, titles,
            {item.id: format_decimal(item.points) if item.points is not None else None for item in data.exercises},
            sheets, duration=data.exam.duration_minutes, paper=paper, flip_back=flip_back, template=data.exam.template)
        return Prepared(data.exam.title, document, files, labels, OPEN_TEMPLATE, True, variants)
    variants = [variant for variant in variants if variant.code is not None]
    if not variants:
        return problem("Il compito non ha varianti con codice: generarle prima di stampare.", "NO_CODES")
    if any(item.kind == OPEN for item in data.exercises):
        return problem("Il modello A4 stampa soltanto esercizi a risposta multipla: scegliere un altro modello o rimuovere gli esercizi aperti.", "TEMPLATE_MISMATCH")
    document, files, labels = print_document(
        heading, data.exam.title, date, data.exam.header or "", exercises, titles, [sheet_of(variant) for variant in variants],
        points=tuple(format_decimal(value) for value in (data.exam.points_correct, data.exam.points_wrong, data.exam.points_blank)),
        duration=data.exam.duration_minutes, complement=data.exam.complement_correction)
    return Prepared(data.exam.title, document, files, labels, EXAM_TEMPLATE, False, variants)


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
async def exam_pdf(exam_id: str, request: Request, paper: str = "a3", flip_back: bool = False,
                   unprinted: bool = False, user=Depends(require_user)):
    """paper vale soltanto per i modelli A3 a libretto: a3 (fogli già imposti) oppure a4 (pagine in ordine);
    flip_back, soltanto con a3, ruota di 180° il retro dei fogli. unprinted: soltanto le varianti mai
    stampate. La stampa registra nelle varianti le coordinate delle caselle; gli elaborati si creano
    a parte («Rendi definitive»)."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    store, course, data = loaded
    prepared = prepare(course, data, paper, flip_back, unprinted)
    if isinstance(prepared, JSONResponse):
        return prepared
    try:
        pdf, summary, bubbles = await to_thread.run_sync(lambda: render_exam_pdf(prepared.document, prepared.files, prepared.template))
    except TypstRenderError as error:
        return typst_problem(error, prepared.labels)
    if prepared.open:
        overflow = sorted({entry["page"] for entry in summary})
        if overflow and data.exam.template == "a4-list":
            return problem("Le domande non stanno in un foglio A4 fronte-retro. Ridurre i testi, gli esercizi o l'intestazione.", "SHEET_OVERFLOW")
        if overflow:
            return problem("Il testo non sta nella pagina: " + ", ".join(f"pagina {page}" for page in overflow)
                           + ". Ridurre il testo dell'esercizio o l'intestazione.", "SHEET_OVERFLOW")
    else:
        overflow = [entry["code"] for entry in summary if entry["pages"] > 1]
        if overflow:
            listed = ", ".join(str(code) for code in overflow[:MAX_LISTED_CODES]) + ("…" if len(overflow) > MAX_LISTED_CODES else "")
            return problem(f"Il compito non sta in un solo foglio per {len(overflow)} codici ({listed}). "
                           "Ridurre i testi, gli esercizi o l'intestazione.", "SHEET_OVERFLOW")
    # Coordinate delle caselle così come sono stampate, per leggere poi le scansioni di questi fogli.
    try:
        await store.save_exam_print(exam_id, [variant.id for variant in prepared.variants], [] if prepared.open else bubbles,
                                    single_layout(data.exercises) if prepared.open and not prepared.variants else None)
    except InputError as error:
        return problem(str(error), error.code, 409)
    return pdf_response(pdf, prepared.title, data.table.date)



def review_student(data, submission, variant) -> tuple[str | None, str | None, str | None]:
    """Cognome, nome e matricola dello studente dell'elaborato: dalla tabella, quelli corretti dello
    studente nuovo o quelli previsti dalla variante personalizzata; altrimenti nessuno."""
    row = data.rows.get(submission.row_id) if submission.row_id else None
    if row is not None:
        return row.last_name, row.first_name, row.matricola
    if submission.new_student:
        return submission.new_student.get("last_name"), submission.new_student.get("first_name"), submission.new_student.get("matricola")
    if variant.first_name is not None:
        return variant.last_name, variant.first_name, variant.matricola
    return None, None, None


def review_summary(answers: str | None, key: str, score) -> str:
    if answers is None:
        return "Elaborato senza risposte."
    counts = [sum(given == right for given, right in zip(answers, key)),
              sum(given in LETTERS and given != right for given, right in zip(answers, key)), answers.count("-")]
    parts = [f"Punteggio {format_decimal(score)}" if score is not None else "Punteggio non calcolato: risposte da rivedere",
             f"esatte {counts[0]}", f"sbagliate {counts[1]}", f"vuote {counts[2]}"]
    unsure = sum(given in "*?" for given in answers)
    if unsure:
        parts.append(f"da rivedere {unsure}")
    return " · ".join(parts)


@router.get("/exams/{exam_id}/submissions/{submission_id}/pdf", include_in_schema=False)
async def submission_pdf(exam_id: str, submission_id: str, request: Request, user=Depends(require_user)):
    """Foglio della variante di un elaborato, da consultare: con il modello A4 lo studente effettivo, le
    risposte date (verdi se giuste, rosse se sbagliate), le giuste cerchiate e il punteggio; con i modelli
    a esercizi aperti le pagine A4 in ordine. Testo e chiave sono quelli della revisione in uso. Non registra stampe."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    _, course, data = loaded
    submission = next((item for item in data.submissions if item.id == submission_id), None)
    if submission is None:
        return problem("Elaborato non trovato.", "NOT_FOUND", 404)
    variant = next(item for item in data.variants if item.id == submission.variant_id)
    last_name, first_name, matricola = review_student(data, submission, variant)
    date = format_date(data.table.date) if data.table.date else ""
    heading = f"{course.name} · {course.academic_year}"
    titles = {item.id: item.title for item in data.exercises}
    exercises = [copy_of(item) for item in data.exercises]
    if data.exam.template in OPEN_TEMPLATES:
        if mismatch := open_mismatch(data):
            return mismatch
        sheet = PrintSheet(variant.code, last_name, first_name, matricola, variant.layout)
        document, files, labels = open_print_document(
            heading, data.exam.title, date, data.exam.header or "", exercises, titles,
            {item.id: format_decimal(item.points) if item.points is not None else None for item in data.exercises},
            [sheet], duration=data.exam.duration_minutes, paper="a4", template=data.exam.template)
        template = OPEN_TEMPLATE
    else:
        if variant.code is None:
            return problem("La variante dell'elaborato non ha un codice.", "NO_CODES")
        if any(item.kind == OPEN for item in data.exercises):
            return problem("Il modello A4 stampa soltanto esercizi a risposta multipla: scegliere un altro modello o rimuovere gli esercizi aperti.", "TEMPLATE_MISMATCH")
        copies = {item.id: item for item in exercises}
        answers, key, score = submission_score(data.exam, variant, copies, submission.answers)
        review = review_data(variant.layout, copies, answers, review_summary(answers, key, score))
        sheet = PrintSheet(variant.code, last_name, first_name, matricola, variant.layout, review)
        document, files, labels = print_document(
            heading, data.exam.title, date, data.exam.header or "", exercises, titles, [sheet],
            points=tuple(format_decimal(value) for value in (data.exam.points_correct, data.exam.points_wrong, data.exam.points_blank)),
            duration=data.exam.duration_minutes, complement=data.exam.complement_correction)
        template = EXAM_TEMPLATE
    try:
        pdf, _, _ = await to_thread.run_sync(lambda: render_exam_pdf(document, files, template))
    except TypstRenderError as error:
        return typst_problem(error, labels)
    suffix = f" {variant.code}" if variant.code is not None else ""
    return inline_pdf(pdf, file_stem(data.exam.title + suffix, data.table.date) + ".pdf")

README = """Sorgente Typst del compito «{title}», esportato da Gradient.

Per compilarlo con Typst (https://typst.app), dalla cartella estratta:

    typst compile {stem}.typ

{stem}.typ è il modello di stampa, {stem}.json contiene i dati dei fogli (studenti, codici,
composizione) e la cartella {stem}/ i testi del docente (esercizi, risposte, intestazione).
I nomi iniziano con la data del compito, se indicata: i sorgenti di compiti diversi possono
stare nella stessa cartella.
I pacchetti importati dagli esercizi, se presenti, vengono scaricati da Typst alla prima compilazione.
{omr}"""
OMR_NOTE = """
La lettura ottica delle scansioni usa le posizioni delle caselle registrate da Gradient all'ultima
stampa di ogni variante: i fogli stampati da questo sorgente modificato potrebbero non essere leggibili.
"""


def typst_zip(stem: str, template: Path, document: str, files: dict[str, str], readme: str) -> Response:
    """Sorgente Typst in uno ZIP compilabile con typst compile, con i nomi che iniziano con la data,
    perché i sorgenti di compiti diversi possano stare nella stessa cartella: il modello
    {stem}.typ, i dati {stem}.json, i testi del docente nella cartella {stem}/ e {stem}-LEGGIMI.txt.
    Il modello legge data.json e include i testi dalla cartella indicata da dir nei dati."""
    source = template.read_text(encoding="utf-8")
    assert source.count('json("data.json")') == 1, template
    data = json.loads(document)
    data["dir"] = f"{stem}/"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{stem}.typ", source.replace('json("data.json")', f'json("{stem}.json")'))
        archive.writestr(f"{stem}.json", json.dumps(data, ensure_ascii=False))
        for name, content in files.items():
            archive.writestr(f"{stem}/{name}.typ", content)
        archive.writestr(f"{stem}-LEGGIMI.txt", readme)
    return attachment(buffer.getvalue(), "application/zip", f"{stem}-typst.zip")


@router.get("/exams/{exam_id}/typst", include_in_schema=False)
async def exam_typst(exam_id: str, request: Request, paper: str = "a3", flip_back: bool = False, unprinted: bool = False, user=Depends(require_user)):
    """Sorgente Typst del PDF in uno ZIP compilabile con typst compile (vedi typst_zip); non registra stampe."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    _, course, data = loaded
    prepared = prepare(course, data, paper, flip_back, unprinted)
    if isinstance(prepared, JSONResponse):
        return prepared
    stem = file_stem(prepared.title, data.table.date)
    return typst_zip(stem, prepared.template, prepared.document, prepared.files,
                     README.format(title=prepared.title, stem=stem, omr="" if prepared.open else OMR_NOTE))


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
    keys = [(variant.code, answer_key(variant.layout, copies)) for variant in data.variants if variant.code is not None]
    date = format_date(data.table.date) if data.table.date else ""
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
    return pdf_response(pdf, data.exam.title + " risposte QR", data.table.date)


SOLUTIONS_README = """Sorgente Typst {what} del compito «{title}», esportato da Gradient.

Per compilarlo con Typst (https://typst.app), dalla cartella estratta:

    typst compile {stem}.typ

{stem}.typ è il modello di stampa, {stem}.json contiene titolo, esercizi e varianti nell'ordine
del documento e la cartella {stem}/ i testi del docente (esercizi, risposte, soluzioni).
I nomi iniziano con la data del compito, se indicata: i sorgenti di compiti diversi possono
stare nella stessa cartella.
I pacchetti importati dagli esercizi, se presenti, vengono scaricati da Typst alla prima compilazione.
"""


def solutions_of(course, table, exam, items, practice: bool) -> tuple[str, dict[str, str], dict[str, str]]:
    """Documento delle soluzioni, o del testo con practice: lo stesso per il docente e per il portale."""
    exercises = [SolutionExercise(item.id, item.title, item.kind, item.variants, item.fixed_options,
                                  format_decimal(item.points) if item.points is not None else None) for item in items]
    return solutions_document(
        f"{course.name} · {course.academic_year}", exam.title, format_date(table.date) if table.date else "", exercises,
        seed=exam.id, practice=practice,
        points=tuple(format_decimal(value) for value in (exam.points_correct, exam.points_wrong, exam.points_blank)))


async def solutions_source(exam_id: str, request: Request, practice: bool, user):
    """Titolo e data del compito, data.json, testi e nomi dei campi delle soluzioni del compito; oppure l'errore."""
    loaded = await load(exam_id, request, user)
    if isinstance(loaded, JSONResponse):
        return loaded
    _, course, data = loaded
    if not data.exercises:
        return problem("Il compito non ha esercizi.", "NO_EXERCISES")
    document, files, labels = solutions_of(course, data.table, data.exam, data.exercises, practice)
    return data.exam.title, data.table.date, document, files, labels


@router.get("/exams/{exam_id}/solutions", include_in_schema=False)
async def exam_solutions(exam_id: str, request: Request, practice: bool = False, user=Depends(require_user)):
    """PDF A4 da distribuire agli studenti: tutti gli esercizi con tutte le varianti, le risposte mescolate,
    la giusta segnata e le soluzioni degli aperti; con practice, il testo degli esercizi, senza soluzioni e con
    le risposte nello stesso ordine. Vale per ogni modello di stampa, non dipende dalle varianti e non registra stampe."""
    source = await solutions_source(exam_id, request, practice, user)
    if isinstance(source, JSONResponse):
        return source
    title, day, document, files, labels = source
    try:
        pdf, _, _ = await to_thread.run_sync(lambda: render_exam_pdf(document, files, SOLUTIONS_TEMPLATE))
    except TypstRenderError as error:
        return typst_problem(error, labels)
    return pdf_response(pdf, title + (" esercitazione" if practice else " soluzioni"), day)


@router.get("/exams/{exam_id}/solutions/typst", include_in_schema=False)
async def exam_solutions_typst(exam_id: str, request: Request, practice: bool = False, user=Depends(require_user)):
    """Sorgente Typst delle soluzioni (o, con practice, degli esercizi per esercitarsi) in uno ZIP
    compilabile con typst compile (vedi typst_zip)."""
    source = await solutions_source(exam_id, request, practice, user)
    if isinstance(source, JSONResponse):
        return source
    title, day, document, files, _ = source
    what = "del testo degli esercizi" if practice else "delle soluzioni"
    stem = file_stem(title + (" esercitazione" if practice else " soluzioni"), day)
    return typst_zip(stem, SOLUTIONS_TEMPLATE, document, files, SOLUTIONS_README.format(what=what, title=title, stem=stem))
