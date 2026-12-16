"""Lettura ottica dall'interfaccia: caricamento, elaborazione in background, revisione."""
import os
import time

import pytest

from gradient.auth import COOKIE
from gradient.models import ExamScan
from test_exams import (add_exercises, add_submission, create_course, create_exam, create_table, delete_submissions, generate, gql, printed_variants,
                        read_exam, save_exercise, update_submission, users, variant)  # noqa: F401 (fixture)
from test_omr import scan

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

SCAN = ("id status pagesTotal pagesDone error sheetCount reviewCount errorCount"
        " sheets { id page code status answersToReview studentToConfirm readAnswers reviewedAnswers answers key score lastName matricola personal warnings error"
        " questions { status levels } submissionId linkIssue linkChoices { submissionId student hasData page } }")
HEADERS = {"Content-Type": "application/pdf", "X-Filename": "scansione%20prova.pdf"}


def wait_scan(client, scan_id, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        data = gql(client, f"query($id: ID!) {{ examScan(id: $id) {{ {SCAN} }} }}", id=scan_id)["examScan"]
        if data["status"] not in ("queued", "running") or time.monotonic() > deadline:
            return data
        time.sleep(0.3)


async def set_scan_status(client, scan_id, status):
    async with client.app.state.store.database.sessions.begin() as session:
        (await session.get(ExamScan, scan_id)).status = status


def print_layout(client, exam_id):
    """Coordinate delle caselle registrate nelle varianti, nel formato di omr.read_sheet."""
    return {code: [{"code": code, **bubble} for bubble in bubbles] for code, (bubbles, _) in client.portal.call(printed_variants, client, exam_id).items()}


def final_print(client, exam_id):
    """Stampa e rende definitive le varianti: ognuna riceve un elaborato senza dati, che le scansioni riempiono."""
    pdf = client.get(f"/exams/{exam_id}/pdf")
    assert pdf.status_code == 200, pdf.text
    made = gql(client, "mutation($id: ID!) { createVariantSubmissions(examId: $id) { createdCount errors { code } } }", id=exam_id)
    assert made["createVariantSubmissions"]["errors"] == []
    return pdf.content, print_layout(client, exam_id)


def prepare(client):
    """Compito con quattro esercizi da 4 risposte, due varianti personali e una anonima, non ancora stampato."""
    course_id = create_course(client)
    exam_id = create_exam(client, course_id, "Scritto")["exam"]["id"]
    ids = [save_exercise(client, f"E{n}", [variant(f"Domanda {n}", ["a", "b", "c", "d"], n % 4)]) for n in range(4)]
    add_exercises(client, exam_id, ids)
    gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { errors { code } } }",
        input={"id": exam_id, "title": "Scritto", "pointsCorrect": "2", "pointsWrong": "-0,5", "pointsBlank": "0"})
    generate(client, exam_id, table_id=create_table(client, course_id, [("100", "Rossi"), ("200", "Bianchi")]))
    generate(client, exam_id, count=1)
    return course_id, exam_id


def test_scan_flow(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, exam_id = prepare(client)
    upload = f"/exams/{exam_id}/scans"
    assert client.post(upload, content=b"%PDF-1.7", headers=HEADERS).json()["code"] == "NOT_PRINTED"
    pdf, layout = final_print(client, exam_id)
    key = {code["code"]: code["key"] for code in read_exam(client, exam_id)["variants"]}

    # 101: tutte giuste; 102: domanda 1 doppia (ABD) da rivedere e le altre vuote; 103: correzione complementare.
    letter = "ABCD".index
    marks = {
        101: {question: [letter(key[101][question])] for question in range(4)},
        102: {0: [0, 1]},
        103: {0: [option for option in range(4) if option != letter(key[103][0])]},
    }
    assert client.post(upload, content=b"non un pdf", headers=HEADERS).json()["code"] == "NOT_PDF"
    response = client.post(upload, content=scan(pdf, layout, marks, angle=0.7), headers=HEADERS)
    assert response.status_code == 202, response.text
    result = wait_scan(client, response.json()["id"])
    assert (result["status"], result["pagesTotal"], result["pagesDone"], result["sheetCount"]) == ("done", 3, 3, 3)
    sheets = {sheet["code"]: sheet for sheet in result["sheets"]}
    assert sheets[101]["answers"] == key[101] and sheets[101]["score"] == "8" and sheets[101]["status"] == "ok"
    assert sheets[101]["lastName"] == "Bianchi" or sheets[101]["lastName"] == "Rossi"
    assert sheets[102]["readAnswers"] == "*---" and sheets[102]["status"] == "review" and sheets[102]["score"] is None
    assert sheets[102]["questions"][0]["status"] == "multiple"
    assert sheets[103]["readAnswers"][0] == key[103][0] and sheets[103]["questions"][0]["status"] == "corrected"
    assert sheets[103]["personal"] is False
    # 103 è anonimo, con la tabella collegata e senza riconoscimento: lo studente è da scegliere.
    assert (sheets[102]["answersToReview"], sheets[102]["studentToConfirm"]) == (True, False)
    assert (sheets[103]["status"], sheets[103]["answersToReview"], sheets[103]["studentToConfirm"]) == ("review", False, True)
    assert result["reviewCount"] == 2 and result["errorCount"] == 0
    # Ogni foglio riempie l'elaborato senza dati del suo codice; le risposte incerte restano da confermare.
    submissions = {item["code"]: item for item in read_exam(client, exam_id)["submissions"]}
    assert all(sheets[code]["submissionId"] == submissions[code]["id"] and sheets[code]["linkIssue"] is None for code in (101, 102, 103))
    assert submissions[101]["answers"] == key[101] and submissions[101]["score"] == "8" and submissions[102]["answers"] is None

    review = "mutation($input: ReviewScanSheetInput!) { reviewScanSheet(input: $input) { scan { reviewCount sheets { id status answers score } } errors { field message } } }"
    assert gql(client, review, input={"id": sheets[102]["id"], "answers": "AB"})["reviewScanSheet"]["errors"][0]["field"] == "answers"
    assert gql(client, review, input={"id": sheets[102]["id"], "answers": "E---"})["reviewScanSheet"]["errors"][0]["field"] == "answers"
    wrong = next(letter for letter in "ABCD" if letter != key[102][0])
    reviewed = gql(client, review, input={"id": sheets[102]["id"], "answers": wrong.lower() + "---"})["reviewScanSheet"]["scan"]
    sheet = next(item for item in reviewed["sheets"] if item["id"] == sheets[102]["id"])
    assert (sheet["status"], sheet["answers"], sheet["score"], reviewed["reviewCount"]) == ("reviewed", wrong + "---", "-0,5", 1)
    assert next(item for item in read_exam(client, exam_id)["submissions"] if item["code"] == 102)["answers"] == wrong + "---"
    restored = gql(client, review, input={"id": sheets[102]["id"], "answers": None})["reviewScanSheet"]["scan"]
    assert next(item for item in restored["sheets"] if item["id"] == sheets[102]["id"])["status"] == "review"

    image = gql(client, "query($id: ID!) { scanSheetImage(id: $id) }", id=sheets[101]["id"])["scanSheetImage"]
    assert image.startswith("/9j/")  # JPEG in base64
    listed = gql(client, "query($id: ID!) { examScans(examId: $id) { id filename status sheetCount reviewCount } }", id=exam_id)["examScans"]
    assert listed == [{"id": result["id"], "filename": "scansione prova.pdf", "status": "done", "sheetCount": 3, "reviewCount": 2}]

    # Conferma unica: risposte e studente insieme, in una sola transazione.
    confirm = ("mutation($input: ConfirmScanSheetInput!) { confirmScanSheet(input: $input) {"
               " scan { reviewCount sheets { id status answersToReview studentToConfirm answers studentMatch student { rowId } } } errors { field message code } } }")

    # Finché la scansione è in lettura i suoi fogli non sono da rivedere e non si confermano.
    client.portal.call(set_scan_status, client, result["id"], "running")
    running = gql(client, f"query($id: ID!) {{ examScan(id: $id) {{ {SCAN} }} }}", id=result["id"])["examScan"]
    assert {sheet["status"] for sheet in running["sheets"]} == {"processing"} and running["reviewCount"] == 0
    assert not any(sheet["answersToReview"] or sheet["studentToConfirm"] for sheet in running["sheets"])
    busy = gql(client, confirm, input={"id": sheets[102]["id"], "answers": "A---"})["confirmScanSheet"]
    assert busy["errors"][0]["code"] == "BUSY"
    # Nemmeno gli elaborati del compito si modificano, aggiungono, eliminano o registrano.
    submission_id = sheets[102]["submissionId"]
    assert update_submission(client, submission_id, answers="A---")["errors"][0]["code"] == "BUSY"
    assert add_submission(client, exam_id)["errors"][0]["code"] == "BUSY"
    assert delete_submissions(client, exam_id, [submission_id], with_data=True)["errors"][0]["code"] == "BUSY"
    recorded = gql(client, RECORD, input={"examId": exam_id, "columns": []})["recordExamResults"]
    assert recorded["errors"][0]["code"] == "BUSY"
    client.portal.call(set_scan_status, client, result["id"], "done")
    table_id = gql(client, "query($id: ID!) { courseTables(courseId: $id) { id } }", id=course_id)["courseTables"][0]["id"]
    row_id = gql(client, "query($id: ID!) { studentRows(tableId: $id) { id } }", id=table_id)["studentRows"][0]["id"]
    # Un errore nelle risposte non salva neppure lo studente.
    failed = gql(client, confirm, input={"id": sheets[103]["id"], "answers": "Z", "student": {"rowId": row_id}})["confirmScanSheet"]
    assert failed["errors"][0]["field"] == "answers"
    assert next(item for item in gql(client, f"query($id: ID!) {{ examScan(id: $id) {{ {SCAN} }} }}", id=result["id"])["examScan"]["sheets"]
                if item["id"] == sheets[103]["id"])["status"] == "review"
    done = gql(client, confirm, input={"id": sheets[103]["id"], "student": {"rowId": row_id}})["confirmScanSheet"]["scan"]
    sheet = next(item for item in done["sheets"] if item["id"] == sheets[103]["id"])
    assert (sheet["status"], sheet["studentMatch"], sheet["student"]["rowId"], sheet["answers"]) == ("reviewed", "manual", row_id, sheets[103]["answers"])
    both = gql(client, confirm, input={"id": sheets[102]["id"], "answers": key[102][0] + "---"})["confirmScanSheet"]["scan"]
    assert both["reviewCount"] == 0

    # Lo stesso foglio scansionato di nuovo: il codice ha già un elaborato con dati, si sceglie a mano.
    again = client.post(upload, content=scan(pdf, {101: layout[101]}, {101: marks[101]}, angle=0.2), headers=HEADERS)
    second = wait_scan(client, again.json()["id"])
    copy = second["sheets"][0]
    assert (copy["code"], copy["status"], copy["submissionId"], copy["linkIssue"]) == (101, "review", None, "taken")
    assert [choice["submissionId"] for choice in copy["linkChoices"]] == [submissions[101]["id"]] and copy["linkChoices"][0]["hasData"]
    link = ("mutation($input: ConfirmScanSheetInput!) { confirmScanSheet(input: $input) {"
            " scan { sheets { id status submissionId linkIssue } } errors { field code message } } }")
    assert gql(client, link, input={"id": copy["id"], "answers": key[101]})["confirmScanSheet"]["errors"][0]["code"] == "LINK_REQUIRED"
    # Stessa lettura: la nuova sostituisce la precedente, il vecchio foglio è scartato.
    replaced = gql(client, link, input={"id": copy["id"], "link": {"submissionId": submissions[101]["id"]}})["confirmScanSheet"]["scan"]["sheets"][0]
    assert (replaced["status"], replaced["submissionId"]) == ("ok", submissions[101]["id"])
    first = next(item for item in wait_scan(client, result["id"])["sheets"] if item["id"] == sheets[101]["id"])
    assert (first["status"], first["submissionId"]) == ("discarded", None)
    # Un altro studente con una fotocopia dello stesso foglio: un nuovo elaborato della stessa variante.
    copied = gql(client, link, input={"id": sheets[101]["id"], "link": {"new": True}})["confirmScanSheet"]["scan"]
    assert next(item for item in copied["sheets"] if item["id"] == sheets[101]["id"])["submissionId"] not in (None, submissions[101]["id"])
    assert sorted(item["code"] for item in read_exam(client, exam_id)["submissions"]) == [101, 101, 102, 103]
    discarded = gql(client, link, input={"id": copy["id"], "link": {"discard": True}})["confirmScanSheet"]["scan"]["sheets"][0]
    assert (discarded["status"], discarded["submissionId"]) == ("discarded", None)
    # Elenco degli elaborati: i fogli di tutte le scansioni, dalla meno recente, anche senza elaborato.
    all_sheets = gql(client, "query($id: ID!) { examSheets(examId: $id) { id scanId page code status submissionId } }", id=exam_id)["examSheets"]
    assert [(item["scanId"], item["code"]) for item in all_sheets] == [(result["id"], 101), (result["id"], 102), (result["id"], 103), (second["id"], 101)]
    assert next(item for item in all_sheets if item["id"] == copy["id"])["submissionId"] is None
    # Gli elaborati conservano i dati anche eliminando la scansione.
    gql(client, "mutation($id: ID!) { deleteExamScan(id: $id) { errors { code } } }", id=second["id"])
    assert next(item for item in read_exam(client, exam_id)["submissions"] if item["id"] == submissions[101]["id"])["answers"] == key[101]

    client.cookies.set(COOKIE, other)
    assert client.post(upload, content=b"%PDF-1.7", headers=HEADERS).status_code == 404
    denied = client.post("/graphql", json={"query": "query($id: ID!) { examScan(id: $id) { id } }", "variables": {"id": result["id"]}}).json()
    assert denied["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    denied = client.post("/graphql", json={"query": "query($id: ID!) { examSheets(examId: $id) { id } }", "variables": {"id": exam_id}}).json()
    assert denied["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    deleted = gql(client, "mutation($id: ID!) { deleteExamScan(id: $id) { errors { code } } }", id=result["id"])["deleteExamScan"]
    assert deleted["errors"] == []
    assert gql(client, "query($id: ID!) { examScans(examId: $id) { id } }", id=exam_id)["examScans"] == []


def test_unreadable_pages_are_reported(users):
    import io
    from PIL import Image
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, exam_id = prepare(client)
    final_print(client, exam_id)
    buffer = io.BytesIO()
    Image.new("L", (1654, 2339), 255).save(buffer, "PDF", resolution=200)
    response = client.post(f"/exams/{exam_id}/scans", content=buffer.getvalue(), headers=HEADERS)
    result = wait_scan(client, response.json()["id"])
    assert (result["status"], result["errorCount"]) == ("done", 1)
    assert "Segni di registrazione" in result["sheets"][0]["error"]


def test_handwriting_matching(users, monkeypatch):
    """Riconoscimento simulato: il foglio anonimo si abbina allo studente della tabella del compito,
    che si può poi cambiare a mano o riportare alla proposta."""
    from gradient import scanning

    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, exam_id = prepare(client)
    table_id = create_table(client, course_id, [("300", "Verdi"), ("400", "Neri")])
    other_table = create_table(client, create_course(client, "Altro"), [("500", "Gialli")])
    update = "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { tableId } errors { field code } } }"
    base = {"id": exam_id, "title": "Scritto", "pointsCorrect": "2", "pointsWrong": "-0,5", "pointsBlank": "0"}
    assert gql(client, update, input={**base, "tableId": other_table})["updateExam"]["errors"][0]["field"] == "tableId"
    assert gql(client, update, input={**base, "tableId": table_id})["updateExam"]["exam"]["tableId"] == table_id
    # Assente: resta invariata.
    assert gql(client, update, input=base)["updateExam"]["exam"]["tableId"] == table_id

    calls = []

    async def fake_recognize(settings, fields, job):
        calls.append(sorted(fields))
        assert sorted(candidate.last_name for candidate in job.candidates) == ["Neri", "Verdi"]
        return {"last_name": {"text": "Neri", "scores": {"Neri": -0.1, "Verdi": -9.0}},
                "first_name": {"text": "Anna", "scores": {"Anna": 0.0}},
                "matricola": {"text": "400", "scores": {"400": -0.2, "300": -6.0}}}

    monkeypatch.setattr(scanning, "recognize", fake_recognize)
    monkeypatch.setattr(client.app.state, "settings", client.app.state.settings.model_copy(update={"ocr_url": "http://ocr.invalid"}))
    pdf, layout = final_print(client, exam_id)
    response = client.post(f"/exams/{exam_id}/scans", content=scan(pdf, layout, {}, angle=0.4), headers=HEADERS)
    assert response.status_code == 202, response.text
    assert wait_scan(client, response.json()["id"])["status"] == "done"
    # Soltanto il foglio del codice anonimo passa dal riconoscimento.
    assert calls == [["first_name", "last_name", "matricola"]]

    fields = "tableId sheets { id code personal student { rowId lastName matricola } studentMatch matchMargin handwriting { lastName matricola } }"
    query = f"query($id: ID!) {{ examScan(id: $id) {{ {fields} }} }}"
    result = gql(client, query, id=response.json()["id"])["examScan"]
    assert result["tableId"] == table_id
    sheets = {sheet["code"]: sheet for sheet in result["sheets"]}
    anonymous = sheets[103]
    assert anonymous["student"]["lastName"] == "Neri" and anonymous["studentMatch"] == "auto" and anonymous["matchMargin"] >= 5
    assert anonymous["handwriting"] == {"lastName": "Neri", "matricola": "400"}
    # I fogli personali hanno lo studente previsto, senza riconoscimento.
    assert sheets[101]["student"]["lastName"] == "Bianchi" and sheets[101]["studentMatch"] == "personal" and sheets[101]["handwriting"] is None
    image = gql(client, "query($id: ID!) { scanSheetHeaderImage(id: $id) }", id=anonymous["id"])["scanSheetHeaderImage"]
    assert image and image.startswith("/9j/")

    assign = f"mutation($input: AssignScanSheetStudentInput!) {{ assignScanSheetStudent(input: $input) {{ scan {{ {fields} }} errors {{ field code }} }} }}"
    rows = gql(client, "query($id: ID!) { studentRows(tableId: $id) { id lastName } }", id=table_id)["studentRows"]
    verdi = next(row["id"] for row in rows if row["lastName"] == "Verdi")
    foreign = gql(client, "query($id: ID!) { studentRows(tableId: $id) { id } }", id=other_table)["studentRows"][0]["id"]
    assert gql(client, assign, input={"id": anonymous["id"], "rowId": foreign})["assignScanSheetStudent"]["errors"][0]["field"] == "rowId"
    changed = gql(client, assign, input={"id": anonymous["id"], "rowId": verdi})["assignScanSheetStudent"]["scan"]
    sheet = next(item for item in changed["sheets"] if item["code"] == 103)
    assert sheet["student"]["lastName"] == "Verdi" and sheet["studentMatch"] == "manual" and sheet["matchMargin"] is None
    cleared = gql(client, assign, input={"id": anonymous["id"], "rowId": None})["assignScanSheetStudent"]["scan"]
    sheet = next(item for item in cleared["sheets"] if item["code"] == 103)
    assert sheet["student"] is None and sheet["studentMatch"] == "manual"
    restored = gql(client, assign, input={"id": anonymous["id"], "automatic": True})["assignScanSheetStudent"]["scan"]
    sheet = next(item for item in restored["sheets"] if item["code"] == 103)
    assert sheet["student"]["lastName"] == "Neri" and sheet["studentMatch"] == "auto"

    # Un altro utente non vede l'intestazione e non sceglie studenti.
    client.cookies.set(COOKIE, other)
    assert gql(client, assign, input={"id": anonymous["id"], "rowId": verdi})["assignScanSheetStudent"]["errors"][0]["code"] == "NOT_FOUND"


RECORD_PREVIEW = ("query($id: ID!, $columns: [RecordColumnInput!]) { examRecordPreview(examId: $id, columns: $columns) {"
                  " tableId columns { field label kind columnId newName }"
                  " entries { submissionId code rowId matricola lastName firstName values { field value current status } }"
                  " skipped { submissionId code reason } } }")
RECORD = ("mutation($input: RecordExamResultsInput!) { recordExamResults(input: $input) {"
          " summary { written overwritten kept addedStudents createdColumns skipped } errors { field code message } } }")


def test_record_exam_results(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, exam_id = prepare(client)
    table_id = gql(client, "query($id: ID!) { courseTables(courseId: $id) { id } }", id=course_id)["courseTables"][0]["id"]
    pdf, layout = final_print(client, exam_id)
    key = {code["code"]: code["key"] for code in read_exam(client, exam_id)["variants"]}
    letter = "ABCD".index
    # 101 tutte giuste; 102 domanda 1 doppia (da rivedere); 103 (anonimo) tutte giuste tranne la 4 vuota.
    marks = {101: {q: [letter(key[101][q])] for q in range(4)}, 102: {0: [0, 1]}, 103: {q: [letter(key[103][q])] for q in range(3)}}
    scan_id = client.post(f"/exams/{exam_id}/scans", content=scan(pdf, layout, marks, angle=0.3), headers=HEADERS).json()["id"]
    assert wait_scan(client, scan_id)["status"] == "done"

    # Senza tabella collegata al compito non si registra.
    gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { errors { code } } }",
        input={"id": exam_id, "title": "Scritto", "pointsCorrect": "2", "pointsWrong": "-0,5", "pointsBlank": "0", "tableId": None})
    assert "Collegare una tabella" in client.post("/graphql", json={"query": RECORD_PREVIEW, "variables": {"id": exam_id}}).json()["errors"][0]["message"]
    gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { errors { code } } }",
        input={"id": exam_id, "title": "Scritto", "pointsCorrect": "2", "pointsWrong": "-0,5", "pointsBlank": "0", "tableId": table_id})

    preview = gql(client, RECORD_PREVIEW, id=exam_id)["examRecordPreview"]
    assert [(c["field"], c["newName"]) for c in preview["columns"]] == [
        ("CODE", "Codice"), ("ANSWERS", "Risposte"), ("KEY", "Risposte attese"), ("SCORE", "Punteggio"),
        ("CORRECT", "Esatte"), ("WRONG", "Sbagliate"), ("BLANK", "Vuote")]
    assert [entry["code"] for entry in preview["entries"]] == [101]
    values = {item["field"]: item for item in preview["entries"][0]["values"]}
    assert values["SCORE"]["value"] == "8" and values["CORRECT"]["value"] == "4" and values["KEY"]["value"] == key[101]
    assert {item["code"]: item["reason"] for item in preview["skipped"]} == {102: "Da rivedere: risposte incerte.", 103: "Da rivedere: studente da scegliere."}

    # Il foglio anonimo è di uno studente assente dalla tabella: si aggiunge.
    sheets = {sheet["code"]: sheet for sheet in wait_scan(client, scan_id)["sheets"]}
    assign = "mutation($input: AssignScanSheetStudentInput!) { assignScanSheetStudent(input: $input) { errors { code } } }"
    assert not gql(client, assign, input={"id": sheets[103]["id"], "new": True})["assignScanSheetStudent"]["errors"]
    # I dati corretti a mano sul foglio si salvano e passano all'anteprima della registrazione.
    corrected = {"matricola": " 998 ", "lastName": " Neri", "firstName": "Ugo "}
    assert not gql(client, assign, input={"id": sheets[103]["id"], "new": True, "newStudent": corrected})["assignScanSheetStudent"]["errors"]
    saved = next(sheet for sheet in gql(client, "query($id: ID!) { examScan(id: $id) { sheets { code studentMatch newStudent { matricola lastName firstName } } } }",
                                        id=scan_id)["examScan"]["sheets"] if sheet["code"] == 103)
    assert saved == {"code": 103, "studentMatch": "new", "newStudent": {"matricola": "998", "lastName": "Neri", "firstName": "Ugo"}}
    entries = {entry["code"]: entry for entry in gql(client, RECORD_PREVIEW, id=exam_id)["examRecordPreview"]["entries"]}
    assert entries[103]["rowId"] is None
    assert (entries[103]["matricola"], entries[103]["lastName"], entries[103]["firstName"]) == ("998", "Neri", "Ugo")
    new_values = {item["field"]: item["value"] for item in entries[103]["values"]}
    assert (new_values["SCORE"], new_values["CORRECT"], new_values["BLANK"], new_values["ANSWERS"][3]) == ("6", "3", "1", "-")

    columns = [{"field": c["field"], "newName": c["newName"]} for c in preview["columns"] if c["field"] != "WRONG"]
    student = {"submissionId": sheets[103]["submissionId"], "matricola": "999", "lastName": "Neri", "firstName": "Ugo"}
    summary = gql(client, RECORD, input={"examId": exam_id, "columns": columns, "newStudents": [student]})["recordExamResults"]
    assert not summary["errors"], summary
    assert summary["summary"] == {"written": 12, "overwritten": 0, "kept": 0, "addedStudents": 1, "createdColumns": 6, "skipped": 1}

    data = gql(client, "query($id: ID!) { tableColumns(tableId: $id) { id name kind grade { maximum allowNegative } }"
               " studentRows(tableId: $id) { id matricola lastName cells { columnId text grade: display } } }", id=table_id)
    named = {column["name"]: column for column in data["tableColumns"]}
    assert "Sbagliate" not in named and named["Punteggio"]["grade"] == {"maximum": "8", "allowNegative": True}
    assert {named[name]["kind"] for name in ("Codice", "Risposte", "Risposte attese")} == {"CODE"}
    assert named["Punteggio"]["kind"] == "GRADE" and {named[name]["kind"] for name in ("Esatte", "Vuote")} == {"NUMBER"}
    rows = {row["lastName"]: row for row in data["studentRows"]}
    assert rows["Neri"]["matricola"] == "999"
    score_cell = next(cell for cell in rows["Neri"]["cells"] if cell["columnId"] == named["Punteggio"]["id"])
    assert score_cell["grade"] == "6"

    # Seconda registrazione: si ripropongono le stesse colonne; il punteggio cambiato a mano è diverso.
    scored = next(row for row in data["studentRows"] if any(cell["columnId"] == named["Punteggio"]["id"] and cell["grade"] == "8" for cell in row["cells"]))
    gql(client, "mutation($r: ID!, $c: ID!) { setCell(input: {rowId: $r, columnId: $c, value: \"7,5\"}) { errors { code } } }",
        r=scored["id"], c=named["Punteggio"]["id"])
    # Una colonna testo accoglie le risposte come una colonna codice.
    gql(client, "mutation($c: ID!) { updateColumn(input: {columnId: $c, kind: TEXT}) { errors { code } } }", c=named["Risposte"]["id"])
    # E una colonna voto accoglie i conteggi come una colonna numero.
    gql(client, "mutation($c: ID!) { updateColumn(input: {columnId: $c, kind: GRADE}) { errors { code } } }", c=named["Esatte"]["id"])
    again = gql(client, RECORD_PREVIEW, id=exam_id)["examRecordPreview"]
    # Lo studente aggiunto non si ripropone come nuovo: l'elaborato è collegato alla sua riga.
    assert next(entry for entry in again["entries"] if entry["code"] == 103)["rowId"] == rows["Neri"]["id"]
    assert {c["field"]: c["columnId"] for c in again["columns"] if c["columnId"]} == {
        field: named[name]["id"] for field, name in (("CODE", "Codice"), ("ANSWERS", "Risposte"), ("KEY", "Risposte attese"),
                                                     ("SCORE", "Punteggio"), ("CORRECT", "Esatte"), ("BLANK", "Vuote"))}
    statuses = {(entry["code"], item["field"]): (item["status"], item["current"]) for entry in again["entries"] for item in entry["values"]}
    assert statuses[(101, "SCORE")] == ("different", "7,5") and statuses[(101, "CODE")] == ("same", "101")
    columns = [{"field": c["field"], "columnId": c["columnId"]} for c in again["columns"] if c["columnId"]]
    kept = gql(client, RECORD, input={"examId": exam_id, "columns": columns})["recordExamResults"]["summary"]
    assert (kept["written"], kept["kept"]) == (0, 1)
    over = gql(client, RECORD, input={"examId": exam_id, "columns": columns, "overwrite": True})["recordExamResults"]["summary"]
    assert (over["written"], over["overwritten"]) == (1, 1)

    # La tabella non dipende dal compito: eliminandolo i valori restano.
    gql(client, "mutation($id: ID!) { deleteExam(id: $id) { errors { code } } }", id=exam_id)
    rows = gql(client, "query($id: ID!) { studentRows(tableId: $id) { lastName cells { text grade: display } } }", id=table_id)["studentRows"]
    assert any(cell["grade"] == "6" for row in rows if row["lastName"] == "Neri" for cell in row["cells"])


def test_student_update_from_sheet(users):
    """Il foglio anonimo abbinato a uno studente della tabella indica dati anagrafici da aggiornare
    (qui la matricola mancante), che si applicano alla registrazione soltanto se confermati."""
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id, exam_id = prepare(client)
    table_id = gql(client, "query($id: ID!) { courseTables(courseId: $id) { id } }", id=course_id)["courseTables"][0]["id"]
    row_id = gql(client, "mutation($input: AddStudentInput!) { addStudent(input: $input) { row { id } errors { code } } }",
                 input={"tableId": table_id, "lastName": "Verdi", "firstName": "Anna"})["addStudent"]["row"]["id"]
    pdf, layout = final_print(client, exam_id)
    scan_id = client.post(f"/exams/{exam_id}/scans", content=scan(pdf, layout, {}, angle=0.2), headers=HEADERS).json()["id"]
    sheet = next(sheet for sheet in wait_scan(client, scan_id)["sheets"] if sheet["code"] == 103)
    sheet_id, submission_id = sheet["id"], sheet["submissionId"]

    confirm = ("mutation($input: ConfirmScanSheetInput!) { confirmScanSheet(input: $input) {"
               " scan { sheets { id studentMatch studentUpdate { matricola lastName firstName } } } errors { field code message } } }")
    taken = gql(client, confirm, input={"id": sheet_id, "student": {"rowId": row_id, "update": {"matricola": "100", "lastName": "Verdi", "firstName": "Anna"}}})
    assert taken["confirmScanSheet"]["errors"][0]["code"] == "DUPLICATE_MATRICOLA"
    saved = gql(client, confirm, input={"id": sheet_id, "student": {"rowId": row_id, "update": {"matricola": " 300 ", "lastName": "Verdi", "firstName": "Anna Maria"}}})
    sheet = next(item for item in saved["confirmScanSheet"]["scan"]["sheets"] if item["id"] == sheet_id)
    assert sheet == {"id": sheet_id, "studentMatch": "manual", "studentUpdate": {"matricola": "300", "lastName": "Verdi", "firstName": "Anna Maria"}}

    preview = gql(client, "query($id: ID!) { examRecordPreview(examId: $id) { columns { field newName } entries { submissionId studentChanges { field current value } } } }",
                  id=exam_id)["examRecordPreview"]
    changes = next(entry["studentChanges"] for entry in preview["entries"] if entry["submissionId"] == submission_id)
    assert changes == [{"field": "matricola", "current": None, "value": "300"}, {"field": "firstName", "current": "Anna", "value": "Anna Maria"}]
    columns = [{"field": "CODE", "newName": "Codice"}]
    record = "mutation($input: RecordExamResultsInput!) { recordExamResults(input: $input) { summary { updatedStudents } errors { message } } }"
    rows = "query($id: ID!) { studentRows(tableId: $id) { id matricola firstName } }"
    # Senza conferma la riga resta invariata.
    assert gql(client, record, input={"examId": exam_id, "columns": columns})["recordExamResults"]["summary"]["updatedStudents"] == 0
    assert next(row for row in gql(client, rows, id=table_id)["studentRows"] if row["id"] == row_id)["matricola"] is None
    code_column = next(column["id"] for column in gql(client, "query($id: ID!) { tableColumns(tableId: $id) { id name } }", id=table_id)["tableColumns"]
                       if column["name"] == "Codice")
    columns = [{"field": "CODE", "columnId": code_column}]
    done = gql(client, record, input={"examId": exam_id, "columns": columns, "updateStudents": [submission_id]})["recordExamResults"]
    assert not done["errors"], done
    assert done["summary"]["updatedStudents"] == 1
    assert next(row for row in gql(client, rows, id=table_id)["studentRows"] if row["id"] == row_id) == {"id": row_id, "matricola": "300", "firstName": "Anna Maria"}

    # Scegliendo un altro studente i dati da aggiornare si tolgono.
    cleared = gql(client, confirm, input={"id": sheet_id, "student": {"new": True}})["confirmScanSheet"]["scan"]
    assert next(item for item in cleared["sheets"] if item["id"] == sheet_id)["studentUpdate"] is None
