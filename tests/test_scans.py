"""Lettura ottica dall'interfaccia: caricamento, elaborazione in background, revisione."""
import os
import time

import pytest

from gradient.auth import COOKIE
from test_exams import (RESULT, add_exercises, create_course, create_exam, create_table, generate, gql, save_exercise,
                        session_user, users, variant)  # noqa: F401 (fixture)
from test_omr import scan
from gradient.services import Store

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

SCAN = ("id status pagesTotal pagesDone error sheetCount reviewCount errorCount"
        " sheets { id page code status readAnswers reviewedAnswers answers key score lastName matricola personal warnings error"
        " questions { status levels } }")
HEADERS = {"Content-Type": "application/pdf", "X-Filename": "scansione%20prova.pdf"}


def wait_scan(client, scan_id, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        data = gql(client, f"query($id: ID!) {{ examScan(id: $id) {{ {SCAN} }} }}", id=scan_id)["examScan"]
        if data["status"] not in ("queued", "running") or time.monotonic() > deadline:
            return data
        time.sleep(0.3)


def prepare(client):
    """Compito con quattro esercizi da 4 risposte, due codici personali e uno anonimo, già stampato."""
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
    pdf = client.get(f"/exams/{exam_id}/pdf")
    assert pdf.status_code == 200
    store = Store(client.app.state.store.database, client.portal.call(session_user, client, owner))
    layout = client.portal.call(store.latest_exam_print, exam_id)
    key = {code["code"]: code["key"] for code in gql(client, "query($id: ID!) { exam(id: $id) { codes { code key } } }", id=exam_id)["exam"]["codes"]}

    # 101: tutte giuste; 102: domanda 1 doppia (ABD) da rivedere e le altre vuote; 103: correzione complementare.
    letter = "ABCD".index
    marks = {
        101: {question: [letter(key[101][question])] for question in range(4)},
        102: {0: [0, 1]},
        103: {0: [option for option in range(4) if option != letter(key[103][0])]},
    }
    assert client.post(upload, content=b"non un pdf", headers=HEADERS).json()["code"] == "NOT_PDF"
    response = client.post(upload, content=scan(pdf.content, layout, marks, angle=0.7), headers=HEADERS)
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
    assert result["reviewCount"] == 1 and result["errorCount"] == 0

    review = "mutation($input: ReviewScanSheetInput!) { reviewScanSheet(input: $input) { scan { reviewCount sheets { id status answers score } } errors { field message } } }"
    assert gql(client, review, input={"id": sheets[102]["id"], "answers": "AB"})["reviewScanSheet"]["errors"][0]["field"] == "answers"
    assert gql(client, review, input={"id": sheets[102]["id"], "answers": "E---"})["reviewScanSheet"]["errors"][0]["field"] == "answers"
    wrong = next(letter for letter in "ABCD" if letter != key[102][0])
    reviewed = gql(client, review, input={"id": sheets[102]["id"], "answers": wrong.lower() + "---"})["reviewScanSheet"]["scan"]
    sheet = next(item for item in reviewed["sheets"] if item["id"] == sheets[102]["id"])
    assert (sheet["status"], sheet["answers"], sheet["score"], reviewed["reviewCount"]) == ("reviewed", wrong + "---", "-0,5", 0)
    restored = gql(client, review, input={"id": sheets[102]["id"], "answers": None})["reviewScanSheet"]["scan"]
    assert next(item for item in restored["sheets"] if item["id"] == sheets[102]["id"])["status"] == "review"

    image = gql(client, "query($id: ID!) { scanSheetImage(id: $id) }", id=sheets[101]["id"])["scanSheetImage"]
    assert image.startswith("/9j/")  # JPEG in base64
    listed = gql(client, "query($id: ID!) { examScans(examId: $id) { id filename status sheetCount reviewCount } }", id=exam_id)["examScans"]
    assert listed == [{"id": result["id"], "filename": "scansione prova.pdf", "status": "done", "sheetCount": 3, "reviewCount": 1}]

    client.cookies.set(COOKIE, other)
    assert client.post(upload, content=b"%PDF-1.7", headers=HEADERS).status_code == 404
    denied = client.post("/graphql", json={"query": "query($id: ID!) { examScan(id: $id) { id } }", "variables": {"id": result["id"]}}).json()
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
    assert client.get(f"/exams/{exam_id}/pdf").status_code == 200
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
    pdf = client.get(f"/exams/{exam_id}/pdf")
    store = Store(client.app.state.store.database, client.portal.call(session_user, client, owner))
    layout = client.portal.call(store.latest_exam_print, exam_id)
    response = client.post(f"/exams/{exam_id}/scans", content=scan(pdf.content, layout, {}, angle=0.4), headers=HEADERS)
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
    assert sheets[101]["student"] is None and sheets[101]["studentMatch"] is None and sheets[101]["handwriting"] is None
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
