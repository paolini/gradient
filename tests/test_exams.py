import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime
from uuid import uuid4

import pytest
import typst
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from gradient.app import create_app
from gradient.auth import COOKIE, save_login
from gradient.models import ContainerRef, Course, CourseTeacher, CourseTable, Exam, ExamVariant, LoginSession, StudentRow, User, UserIdentity, HistoryEntry
from gradient.services import InputError, Store, digest
from revision_cleanup import delete_user_exercises

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

EXAM = ("id courseId tableId date title pointsCorrect pointsWrong pointsBlank"
        " exercises { id sourceId title fixedOptions variants { text options correct } }"
        " variants { id code personal matricola firstName lastName key layout { exerciseId variant options } printedAt inUse }"
        " submissions { id variantId code hasData answers key score points { exerciseId value } student { rowId } studentMatch }")
RESULT = f"exam {{ {EXAM} }} errors {{ field code message }}"


def gql(client, document, **variables):
    response = client.post("/graphql", json={"query": document, "variables": variables})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    return body["data"]


@pytest.fixture
def users():
    """Due utenti reali con sessione; corsi, compiti ed esercizi creati vengono rimossi al termine."""
    subject = str(uuid4())
    app = create_app()
    with TestClient(app, headers={"X-Gradient-Request": "1"}) as client:
        db = app.state.store.database

        async def create(provider):
            return await save_login(db, provider, {"sub": subject, "email": f"{provider}-{subject}@example.invalid", "email_verified": True})

        async def cleanup():
            async with db.sessions.begin() as session:
                ids = list(await session.scalars(select(UserIdentity.user_id).where(UserIdentity.subject == subject)))
                courses = list(await session.scalars(select(CourseTeacher.course_id).where(CourseTeacher.user_id.in_(ids))))
                tables = select(CourseTable.id).where(CourseTable.course_id.in_(courses))
                await session.execute(delete(StudentRow).where(StudentRow.table_id.in_(tables)))
                await session.execute(delete(Exam).where(Exam.course_id.in_(courses)))
                await session.execute(delete(CourseTable).where(CourseTable.course_id.in_(courses)))
                # Compiti, esercizi copiati, varianti ed elaborati sono eliminati in cascata con il corso.
                await session.execute(delete(HistoryEntry).where(HistoryEntry.course_id.in_(courses)))
                await session.execute(delete(Course).where(Course.id.in_(courses)))
                await delete_user_exercises(session, ids)
                await session.execute(delete(LoginSession).where(LoginSession.user_id.in_(ids)))
                await session.execute(delete(User).where(User.id.in_(ids)))
        try:
            yield client, client.portal.call(create, "google"), client.portal.call(create, "unipi")
        finally:
            client.portal.call(cleanup)


def create_course(client, name="Analisi", degree=None):
    return gql(client, 'mutation($n: String!, $d: String) { createCourse(input: {name: $n, academicYear: "2026/27", degreeProgram: $d}) { course { id } } }', n=name, d=degree)["createCourse"]["course"]["id"]


def create_table(client, course_id, students=()):
    table_id = gql(client, 'mutation($id: ID!) { createTable(input: {courseId: $id, name: "Scritto"}) { table { id } } }', id=course_id)["createTable"]["table"]["id"]
    for matricola, last_name in students:
        add_student(client, table_id, matricola, last_name)
    return table_id


def add_student(client, table_id, matricola, last_name):
    gql(client, "mutation($id: ID!, $m: String, $l: String!) { addStudent(input: {tableId: $id, matricola: $m, lastName: $l, firstName: \"Anna\"}) { errors { code } } }",
        id=table_id, m=matricola, l=last_name)


def save_exercise(client, title, variants, exercise_id=None):
    data = gql(client, "mutation($input: SaveExerciseInput!) { saveExercise(input: $input) { exercise { id } errors { message } } }",
               input={"id": exercise_id, "title": title, "variants": variants})["saveExercise"]
    assert data["errors"] == []
    return data["exercise"]["id"]


def variant(text, options, correct):
    return {"text": text, "options": options, "correct": correct}


def create_exam(client, course_id, title="Primo scritto", table_id=None):
    """Compito di una prova: senza table_id ne crea una vuota."""
    table_id = table_id or create_table(client, course_id)
    return gql(client, f"mutation($input: CreateExamInput!) {{ createExam(input: $input) {{ {RESULT} }} }}", input={"tableId": table_id, "title": title})["createExam"]


def add_exercises(client, exam_id, ids):
    return gql(client, f"mutation($input: AddExamExercisesInput!) {{ addExamExercises(input: $input) {{ {RESULT} }} }}", input={"examId": exam_id, "exerciseIds": ids})["addExamExercises"]


def update_item(client, item_id, **values):
    return gql(client, f"mutation($input: UpdateExamExerciseInput!) {{ updateExamExercise(input: $input) {{ {RESULT} }} }}", input={"id": item_id, **values})["updateExamExercise"]


def link_table(client, exam_id, table_id):
    exam = read_exam(client, exam_id)
    return gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ {RESULT} }} }}",
               input={"id": exam_id, "title": exam["title"], "pointsCorrect": exam["pointsCorrect"], "pointsWrong": exam["pointsWrong"],
                      "pointsBlank": exam["pointsBlank"], "tableId": table_id})["updateExam"]


def update_table(client, exam_id, **values):
    """Modifica la prova del compito."""
    table_id = gql(client, "query($id: ID!) { exam(id: $id) { tableId } }", id=exam_id)["exam"]["tableId"]
    return gql(client, "mutation($input: UpdateTableInput!) { updateTable(input: $input) { table { name date location } errors { field code } } }",
               input={"id": table_id, "name": "Prova", **values})["updateTable"]


def generate(client, exam_id, table_id=None, count=None, personal=None):
    """Con table_id sposta prima il compito in quella prova e genera le varianti personali."""
    if table_id is not None:
        linked = link_table(client, exam_id, table_id)
        if linked["errors"]:
            return linked
        personal = True if personal is None else personal
    return gql(client, f"mutation($input: GenerateExamVariantsInput!) {{ generateExamVariants(input: $input) {{ createdCount warnings {RESULT} }} }}",
               input={"examId": exam_id, "personal": bool(personal), "count": count})["generateExamVariants"]


def delete_variants(client, exam_id, variant_ids=None):
    return gql(client, f"mutation($id: ID!, $ids: [ID!]) {{ deleteExamVariants(examId: $id, variantIds: $ids) {{ {RESULT} }} }}",
               id=exam_id, ids=variant_ids)["deleteExamVariants"]


def print_exam(client, exam_id, **params):
    response = client.get(f"/exams/{exam_id}/pdf", params=params)
    assert response.status_code == 200, response.text


def add_submission(client, exam_id, variant_id=None):
    return gql(client, f"mutation($id: ID!, $v: ID) {{ addExamSubmission(examId: $id, variantId: $v) {{ {RESULT} }} }}",
               id=exam_id, v=variant_id)["addExamSubmission"]


def update_submission(client, submission_id, **values):
    return gql(client, f"mutation($input: UpdateExamSubmissionInput!) {{ updateExamSubmission(input: $input) {{ {RESULT} }} }}",
               input={"id": submission_id, **values})["updateExamSubmission"]


def delete_submissions(client, exam_id, ids, with_data=False):
    return gql(client, f"mutation($input: DeleteExamSubmissionsInput!) {{ deleteExamSubmissions(input: $input) {{ {RESULT} }} }}",
               input={"examId": exam_id, "submissionIds": ids, "withData": with_data})["deleteExamSubmissions"]


def read_exam(client, exam_id):
    return gql(client, f"query($id: ID!) {{ exam(id: $id) {{ {EXAM} }} }}", id=exam_id)["exam"]


def pair(item):
    """Riferimento e revisione di un esercizio restituito dallo Store."""
    return item.ref, item.revision


def check_keys(exam):
    exercises = {item["id"]: item for item in exam["exercises"]}
    for code in exam["variants"]:
        assert len(code["key"]) == len(exam["exercises"])
        for letter, item in zip(code["key"], code["layout"]):
            written = exercises[item["exerciseId"]]["variants"][item["variant"]]
            assert item["options"]["ABCDEFGHIJ".index(letter)] == written["correct"]


def test_prepare_exam_and_generate_variants(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id, [("100", "Rossi"), (None, "Bianchi")])
    limits = save_exercise(client, "Limiti", [variant("$lim$", ["$0$", "$1$", "$2$"], 1), variant("$lim 2$", ["a", "b"], 0)])
    series = save_exercise(client, "Serie", [variant("Serie", ["converge", "diverge", "nessuna delle precedenti"], 2)])

    exam = create_exam(client, course_id)["exam"]
    assert (exam["pointsCorrect"], exam["pointsWrong"], exam["pointsBlank"]) == ("1", "0", "0")
    flag = gql(client, "query($id: ID!) { exam(id: $id) { complementCorrection } }", id=exam["id"])["exam"]["complementCorrection"]
    assert flag is True
    exam = add_exercises(client, exam["id"], [limits, series])["exam"]
    assert [item["title"] for item in exam["exercises"]] == ["Limiti", "Serie"]
    assert exam["exercises"][0]["variants"][1] == {"text": "$lim 2$", "options": ["a", "b"], "correct": 0}
    duplicate = add_exercises(client, exam["id"], [series])
    assert duplicate["errors"][0]["code"] == "DUPLICATE_EXERCISE"

    ids = [item["id"] for item in exam["exercises"]]
    reordered = gql(client, f"mutation($input: ReorderExamExercisesInput!) {{ reorderExamExercises(input: $input) {{ {RESULT} }} }}",
                    input={"examId": exam["id"], "exerciseIds": ids[::-1]})["reorderExamExercises"]["exam"]
    assert [item["title"] for item in reordered["exercises"]] == ["Serie", "Limiti"]
    fixed = update_item(client, ids[1], fixedOptions=True)["exam"]
    assert fixed["exercises"][0]["fixedOptions"] is True

    points = gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ {RESULT} }} }}",
                 input={"id": exam["id"], "title": "Scritto", "pointsCorrect": "3", "pointsWrong": "-0,5", "pointsBlank": "0"})["updateExam"]
    assert (points["exam"]["title"], points["exam"]["pointsWrong"]) == ("Scritto", "-0,5")

    personal = generate(client, exam["id"], table_id=table_id)
    assert personal["errors"] == [] and personal["createdCount"] == 2
    assert any("senza matricola" in warning for warning in personal["warnings"])
    codes = personal["exam"]["variants"]
    assert [(code["code"], code["lastName"], code["matricola"], code["personal"]) for code in codes] == [(101, "Bianchi", None, True), (102, "Rossi", "100", True)]
    series_item = next(item for item in codes[0]["layout"] if item["exerciseId"] == ids[1])
    assert series_item["options"] == [0, 1, 2]
    check_keys(personal["exam"])

    again = generate(client, exam["id"], table_id=table_id)
    assert again["errors"][0]["code"] == "NOTHING_TO_GENERATE"
    add_student(client, table_id, "200", "Verdi")
    late = generate(client, exam["id"], table_id=table_id)
    assert late["createdCount"] == 1 and late["exam"]["variants"][-1]["code"] == 103
    assert any("già una variante" in warning for warning in late["warnings"])
    anonymous = generate(client, exam["id"], count=3)
    assert [code["code"] for code in anonymous["exam"]["variants"][-3:]] == [104, 105, 106]
    assert not any(code["personal"] for code in anonymous["exam"]["variants"][-3:])
    check_keys(read_exam(client, exam["id"]))

    # I codici delle varianti eliminate si riassegnano: le nuove prendono i più bassi liberi.
    variants = {code["code"]: code["id"] for code in anonymous["exam"]["variants"]}
    assert [code["code"] for code in delete_variants(client, exam["id"], [variants[104], variants[105]])["exam"]["variants"]] == [101, 102, 103, 106]
    assert [code["code"] for code in generate(client, exam["id"], count=3)["exam"]["variants"]] == [101, 102, 103, 104, 105, 106, 107]

    # Una variante con un elaborato è in uso: gli esercizi sono bloccati, la variante non si elimina; titolo e punteggi no.
    variants = {code["code"]: code["id"] for code in read_exam(client, exam["id"])["variants"]}
    # Soltanto le varianti stampate ricevono elaborati a mano.
    assert add_submission(client, exam["id"], variants[101])["errors"][0]["code"] == "NOT_PRINTED"
    print_exam(client, exam["id"])
    added = add_submission(client, exam["id"], variants[101])["exam"]
    assert [(item["code"], item["hasData"]) for item in added["submissions"]] == [(101, False)]
    assert [code["inUse"] for code in added["variants"]] == [True] + [False] * 6
    assert add_exercises(client, exam["id"], [save_exercise(client, "Altro", [variant("x", ["a", "b"], 0)])])["errors"][0]["code"] == "EXAM_LOCKED"
    assert update_item(client, ids[0], fixedOptions=True)["errors"][0]["code"] == "EXAM_LOCKED"
    removed = gql(client, f"mutation($id: ID!) {{ removeExamExercise(id: $id) {{ {RESULT} }} }}", id=ids[0])["removeExamExercise"]
    assert removed["errors"][0]["code"] == "EXAM_LOCKED"
    assert delete_variants(client, exam["id"], [variants[101]])["errors"][0]["code"] == "IN_USE"
    # Senza indicare varianti si eliminano tutte le inutilizzate.
    assert [code["code"] for code in delete_variants(client, exam["id"])["exam"]["variants"]] == [101]

    # Un elaborato con dati si elimina soltanto con conferma esplicita.
    submission = added["submissions"][0]["id"]
    answered = update_submission(client, submission, answers="ab")
    assert answered["errors"] == [] and answered["exam"]["submissions"][0]["answers"] == "AB"
    assert update_submission(client, submission, answers="A")["errors"][0]["field"] == "answers"
    assert update_submission(client, submission, answers="AZ")["errors"][0]["field"] == "answers"
    assert delete_submissions(client, exam["id"], [submission])["errors"][0]["code"] == "HAS_DATA"
    assert delete_submissions(client, exam["id"], [submission], with_data=True)["exam"]["submissions"] == []
    assert read_exam(client, exam["id"])["variants"][0]["inUse"] is False

    # Varianti tutte inutilizzate: cambiando la struttura degli esercizi si eliminano.
    removed = gql(client, f"mutation($id: ID!) {{ removeExamExercise(id: $id) {{ {RESULT} }} }}", id=ids[0])["removeExamExercise"]["exam"]
    assert [item["title"] for item in removed["exercises"]] == ["Serie"] and removed["variants"] == []
    assert generate(client, exam["id"], count=1)["exam"]["variants"][0]["code"] == 101

    listed = gql(client, "query($id: ID!) { exams(courseId: $id) { id title exerciseCount variantCount submissionCount } }", id=course_id)["exams"]
    assert listed == [{"id": exam["id"], "title": "Scritto", "exerciseCount": 1, "variantCount": 1, "submissionCount": 0}]
    gql(client, "mutation($id: ID!) { deleteExam(id: $id) { errors { code } } }", id=exam["id"])
    assert gql(client, "query($id: ID!) { exams(courseId: $id) { id } }", id=course_id)["exams"] == []


def test_copy_is_independent_from_archive(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    source = save_exercise(client, "Originale", [variant("Testo", ["a", "b"], 0)])
    exam = add_exercises(client, create_exam(client, course_id)["exam"]["id"], [source])["exam"]
    item = exam["exercises"][0]
    save_exercise(client, "Modificato", [variant("Nuovo", ["c", "d", "e"], 2)], exercise_id=source)
    assert read_exam(client, exam["id"])["exercises"][0] == item
    refreshed = update_item(client, item["id"], refresh=True)["exam"]["exercises"][0]
    assert (refreshed["title"], refreshed["variants"][0]["options"]) == ("Modificato", ["c", "d", "e"])
    gql(client, "mutation($id: ID!) { deleteExercise(id: $id) { errors { code } } }", id=source)
    orphan = read_exam(client, exam["id"])["exercises"][0]
    assert orphan["sourceId"] is None and orphan["title"] == "Modificato"
    assert update_item(client, item["id"], refresh=True)["errors"][0]["code"] == "NOT_FOUND"


def test_validation(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    exam_id = create_exam(client, course_id)["exam"]["id"]
    assert create_exam(client, course_id, " ")["errors"][0]["field"] == "title"
    assert generate(client, exam_id, count=2)["errors"][0]["field"] == "examId"
    assert generate(client, exam_id)["errors"][0]["field"] == "count"
    assert generate(client, exam_id, personal=True, count=2)["errors"][0]["field"] == "count"
    assert generate(client, exam_id, count=0)["errors"][0]["field"] == "count"
    wrong = gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ {RESULT} }} }}",
                input={"id": exam_id, "title": "x", "pointsCorrect": "uno", "pointsWrong": "0", "pointsBlank": "0"})["updateExam"]
    assert wrong["errors"][0]["field"] == "pointsCorrect"
    add_exercises(client, exam_id, [save_exercise(client, "E", [variant("x", ["a", "b"], 0)])])
    other_course_table = create_table(client, create_course(client, "Altro"), [("1", "Neri")])
    assert generate(client, exam_id, personal=True)["errors"][0]["field"] == "tableId"
    assert generate(client, exam_id, table_id=other_course_table)["errors"][0]["code"] == "NOT_FOUND"
    assert generate(client, exam_id, table_id=create_table(client, course_id))["errors"][0]["field"] == "tableId"


def test_exams_are_private(users):
    client, owner, other = users
    client.cookies.set(COOKIE, other)
    foreign_exercise = save_exercise(client, "Altrui", [variant("x", ["a", "b"], 0)])
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    exam_id = create_exam(client, course_id)["exam"]["id"]
    assert add_exercises(client, exam_id, [foreign_exercise])["errors"][0]["code"] == "NOT_FOUND"
    item_id = add_exercises(client, exam_id, [save_exercise(client, "Mio", [variant("x", ["a", "b"], 0)])])["exam"]["exercises"][0]["id"]
    client.cookies.set(COOKIE, other)
    response = client.post("/graphql", json={"query": "query($id: ID!) { exam(id: $id) { id } }", "variables": {"id": exam_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    response = client.post("/graphql", json={"query": "query($id: ID!) { exams(courseId: $id) { id } }", "variables": {"id": course_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    assert generate(client, exam_id, count=1)["errors"][0]["code"] == "NOT_FOUND"
    assert update_item(client, item_id, fixedOptions=True)["errors"][0]["code"] == "NOT_FOUND"
    assert gql(client, f"mutation($id: ID!) {{ deleteExam(id: $id) {{ {RESULT} }} }}", id=exam_id)["deleteExam"]["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    assert len(read_exam(client, exam_id)["exercises"]) == 1


LINK = "exam { answersToken answersEnabled } errors { code }"


def answers_link(client, exam_id, enabled, confirm=True):
    return gql(client, f"mutation($id: ID!, $on: Boolean!, $yes: Boolean!) {{ setExamAnswersLink(examId: $id, enabled: $on, confirm: $yes) {{ {LINK} }} }}",
               id=exam_id, on=enabled, yes=confirm)["setExamAnswersLink"]


def link_operation(client, name, exam_id):
    return gql(client, f"mutation($id: ID!) {{ {name}(examId: $id) {{ {LINK} }} }}", id=exam_id)[name]


def test_public_answers_link(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id, [("100", "Rossi")])
    exam_id = create_exam(client, course_id)["exam"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Limiti", [variant("x", ["a", "b", "c"], 1)]),
                                    save_exercise(client, "Serie", [variant("y", ["a", "b"], 0)])])
    exam = generate(client, exam_id, table_id=table_id)["exam"]
    key = exam["variants"][0]["key"]
    assert answers_link(client, exam_id, False)["exam"] == {"answersToken": None, "answersEnabled": False}
    assert client.get(f"/exams/{exam_id}/answers-qr").json()["code"] == "NO_ANSWERS_LINK"

    # Il link si crea disattivato e il codice non cambia più, né ricreandolo né attivandolo.
    created = link_operation(client, "createExamAnswersLink", exam_id)["exam"]
    token = created["answersToken"]
    assert re.fullmatch("([bdflmnprstvz][aeiou]){5}", token) and created["answersEnabled"] is False
    assert link_operation(client, "createExamAnswersLink", exam_id)["exam"]["answersToken"] == token
    client.cookies.clear()
    assert client.get(f"/r/{token}", params={"codice": "101"}).status_code == 404
    client.cookies.set(COOKIE, owner)
    # La prova non ha una data: attivare richiede conferma.
    assert answers_link(client, exam_id, True, confirm=False)["errors"][0]["code"] == "CONFIRMATION_REQUIRED"
    assert answers_link(client, exam_id, True)["exam"] == {"answersToken": token, "answersEnabled": True}
    client.cookies.set(COOKIE, other)
    for name in ("createExamAnswersLink", "deleteExamAnswersLink"):
        assert link_operation(client, name, exam_id)["errors"][0]["code"] == "NOT_FOUND"
    assert answers_link(client, exam_id, False)["errors"][0]["code"] == "NOT_FOUND"
    assert client.get(f"/exams/{exam_id}/answers-qr").status_code == 404

    # Pagina pubblica: senza cookie, senza nomi degli studenti, codice del link senza distinzione di maiuscole.
    client.cookies.clear()
    page = client.get(f"/r/{token.upper()}", params={"codice": "101"})
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert "Primo scritto" in page.text and "Rossi" not in page.text
    assert "".join(f"<td>{letter}</td>" for letter in key) in page.text
    assert "non esiste" in client.get(f"/r/{token}", params={"codice": "999"}).text
    assert "è un numero" in client.get(f"/r/{token}", params={"codice": "abc"}).text
    assert client.get(f"/r/{token}").status_code == 200
    assert client.get("/r/zuzuzuzuzu").status_code == 404
    assert client.get("/r/babababa").status_code == 404
    assert client.get(f"/exams/{exam_id}/answers-qr").status_code == 401

    # Disattivato e riattivato, il link resta lo stesso.
    client.cookies.set(COOKIE, owner)
    assert answers_link(client, exam_id, False)["exam"] == {"answersToken": token, "answersEnabled": False}
    client.cookies.clear()
    assert client.get(f"/r/{token}", params={"codice": "101"}).status_code == 404
    client.cookies.set(COOKIE, owner)
    assert answers_link(client, exam_id, True)["exam"]["answersToken"] == token
    client.cookies.clear()
    assert client.get(f"/r/{token}", params={"codice": "101"}).status_code == 200

    # Foglio con il QR e le risposte, in una pagina.
    client.cookies.set(COOKIE, owner)
    response = client.get(f"/exams/{exam_id}/answers-qr")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf" and response.headers["cache-control"] == "no-store"
    import pypdfium2
    document = pypdfium2.PdfDocument(response.content)
    text = document[0].get_textpage().get_text_range()
    assert len(document) == 1 and f"/r/{token}" in text and f"101 {key}" in text and "Rossi" not in text

    # Eliminato, il vecchio link non funziona più; ricreandolo il codice cambia.
    assert link_operation(client, "deleteExamAnswersLink", exam_id)["exam"] == {"answersToken": None, "answersEnabled": False}
    client.cookies.clear()
    assert client.get(f"/r/{token}", params={"codice": "101"}).status_code == 404
    client.cookies.set(COOKIE, owner)
    assert answers_link(client, exam_id, True)["exam"]["answersToken"] not in (None, token)


async def session_user(client, token):
    async with client.app.state.store.database.sessions() as session:
        return await session.scalar(select(LoginSession.user_id).where(LoginSession.token_hash == digest(token)))


async def printed_variants(client, exam_id):
    """Coordinate delle caselle e data di stampa delle varianti stampate, per codice."""
    async with client.app.state.store.database.sessions() as session:
        variants = await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam_id, ExamVariant.printed_at.is_not(None)))
        return {variant.code: (variant.bubbles, variant.printed_at) for variant in variants}


def zip_stem(content: bytes) -> str:
    """Prefisso comune dei file del sorgente scaricato: {stem}.typ, {stem}.json, {stem}-LEGGIMI.txt e la cartella {stem}/."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
    [main] = [name for name in names if "/" not in name and name.endswith(".typ")]
    stem = main.removesuffix(".typ")
    assert {f"{stem}.json", f"{stem}-LEGGIMI.txt"} <= set(names)
    assert all(name in (main, f"{stem}.json", f"{stem}-LEGGIMI.txt") or name.startswith(f"{stem}/") for name in names)
    return stem


def compile_zip(content: bytes) -> bytes:
    """Compila con Typst il sorgente scaricato, come farebbe il docente sul proprio computer, nella
    stessa cartella di un altro sorgente estratto prima: i file non si sovrappongono."""
    stem = zip_stem(content)
    with tempfile.TemporaryDirectory() as directory:
        (Path(directory) / "data.json").write_text("{}")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            archive.extractall(directory)
        return typst.compile(os.path.join(directory, f"{stem}.typ"))


def test_print_pdf(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    exam_id = create_exam(client, course_id, "Scritto di prova")["exam"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Limite", [variant("$lim_(x->0) x$", ["$0$", "$1$"], 0)])])
    updated = gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ exam {{ header date }} errors {{ code }} }} }}",
                  input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "header": " Durata: *90* minuti. ", "durationMinutes": 90})
    assert update_table(client, exam_id, date="2027-01-15", location=" Aula A ")["table"] == {"name": "Prova", "date": "2027-01-15", "location": "Aula A"}
    # Data e luogo assenti: invariati.
    assert update_table(client, exam_id, name="Scritto")["table"] == {"name": "Scritto", "date": "2027-01-15", "location": "Aula A"}
    assert update_table(client, exam_id, name=" ")["errors"][0]["field"] == "name"
    assert updated["updateExam"]["exam"]["header"] == "Durata: *90* minuti."
    kept = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { date header durationMinutes } } }",
               input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0"})
    assert kept["updateExam"]["exam"] == {"date": "2027-01-15", "header": "Durata: *90* minuti.", "durationMinutes": 90}
    cleared = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { date durationMinutes } } }",
                  input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "durationMinutes": None})
    assert cleared["updateExam"]["exam"] == {"date": "2027-01-15", "durationMinutes": None}
    assert update_table(client, exam_id, date=None, location=None)["table"] == {"name": "Prova", "date": None, "location": None}
    assert read_exam(client, exam_id)["date"] is None
    off = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { complementCorrection } } }",
              input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "complementCorrection": False})
    assert off["updateExam"]["exam"]["complementCorrection"] is False
    too_long = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { errors { field } } }",
                   input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "durationMinutes": 0})
    assert too_long["updateExam"]["errors"][0]["field"] == "durationMinutes"
    url = f"/exams/{exam_id}/pdf"
    assert client.get(url).json()["code"] == "NO_CODES"
    generate(client, exam_id, table_id=create_table(client, course_id, [("100", "Rossi")]), count=None)
    generate(client, exam_id, count=2)
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf" and response.content.startswith(b"%PDF")
    assert 'filename="scritto-di-prova.pdf"' in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"

    # Ogni stampa riuscita memorizza nelle varianti le coordinate delle caselle, usate dalla lettura.
    assert client.get(url).status_code == 200
    printed = client.portal.call(printed_variants, client, exam_id)
    assert sorted(printed) == [101, 102, 103]
    assert {bubble["kind"] for bubble in printed[101][0]} == {"answer", "code"}
    assert len([bubble for bubble in printed[101][0] if bubble["kind"] == "answer"]) == 2
    assert read_exam(client, exam_id)["submissions"] == []
    assert client.get(url, headers={"X-Gradient-Request": ""}).status_code == 403

    # Il sorgente Typst si compila da solo e non registra stampe.
    source = client.get(f"/exams/{exam_id}/typst")
    assert source.status_code == 200 and source.headers["content-type"] == "application/zip"
    assert 'filename="scritto-di-prova-typst.zip"' in source.headers["content-disposition"]
    assert compile_zip(source.content).startswith(b"%PDF")
    assert client.portal.call(printed_variants, client, exam_id) == printed
    assert client.get(f"/exams/{exam_id}/typst", headers={"X-Gradient-Request": ""}).status_code == 403

    # Con la data della prova i nomi dei file iniziano con la data in formato inverso, anche dentro lo ZIP.
    update_table(client, exam_id, date="2027-01-15")
    assert 'filename="2027-01-15-scritto-di-prova.pdf"' in client.get(url).headers["content-disposition"]
    dated = client.get(f"/exams/{exam_id}/typst")
    assert 'filename="2027-01-15-scritto-di-prova-typst.zip"' in dated.headers["content-disposition"]
    assert zip_stem(dated.content) == "2027-01-15-scritto-di-prova" and compile_zip(dated.content).startswith(b"%PDF")
    printed = client.portal.call(printed_variants, client, exam_id)

    # Rese definitive: un elaborato senza dati per variante stampata; le varianti definitive si ristampano soltanto con le stesse caselle.
    made = gql(client, "mutation($id: ID!) { createVariantSubmissions(examId: $id) { createdCount errors { code } } }", id=exam_id)["createVariantSubmissions"]
    assert made == {"createdCount": 3, "errors": []}
    exam = read_exam(client, exam_id)
    assert sorted(item["code"] for item in exam["submissions"]) == [101, 102, 103] and all(code["inUse"] for code in exam["variants"])
    assert [item["studentMatch"] for item in exam["submissions"] if item["code"] == 101] == ["personal"]

    # Il foglio di un elaborato si apre nel browser, con le risposte date, senza registrare stampe.
    first = next(item for item in exam["submissions"] if item["code"] == 101)
    review_url = f"/exams/{exam_id}/submissions/{first['id']}/pdf"
    blank = client.get(review_url)
    assert blank.status_code == 200, blank.text
    assert blank.content.startswith(b"%PDF") and blank.headers["cache-control"] == "no-store"
    assert blank.headers["content-disposition"].startswith('inline; filename="2027-01-15-scritto-di-prova-101.pdf"')
    assert update_submission(client, first["id"], answers="b")["errors"] == []
    assert client.get(review_url).status_code == 200
    assert client.portal.call(printed_variants, client, exam_id) == printed
    assert client.get(f"/exams/{exam_id}/submissions/{uuid4()}/pdf").status_code == 404
    assert client.get(review_url, headers={"X-Gradient-Request": ""}).status_code == 403
    assert client.get(url, params={"unprinted": "true"}).json()["code"] == "NO_CODES"
    assert client.get(url).status_code == 200
    assert len(read_exam(client, exam_id)["submissions"]) == 3
    gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ errors {{ code }} }} }}",
        input={"id": exam_id, "title": "Scritto di prova con un titolo così lungo da andare a capo e spostare la griglia delle risposte più in basso", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0"})
    moved = client.get(url)
    assert moved.status_code == 409 and moved.json()["code"] == "LAYOUT_CHANGED"
    assert {code: bubbles for code, (bubbles, _) in client.portal.call(printed_variants, client, exam_id).items()} == {code: bubbles for code, (bubbles, _) in printed.items()}
    # Una variante nuova si stampa da sola, con le caselle nella nuova posizione.
    generate(client, exam_id, count=1)
    assert client.get(url, params={"unprinted": "true"}).status_code == 200
    assert sorted(client.portal.call(printed_variants, client, exam_id)) == [101, 102, 103, 104]

    gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ errors {{ code }} }} }}",
        input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "header": "#rotto("})
    broken = client.get(url)
    assert broken.status_code == 422 and broken.json()["code"] == "TYPST_ERROR" and "intestazione" in broken.json()["detail"]
    assert delete_variants(client, exam_id)["exam"]["variants"] != []
    assert delete_submissions(client, exam_id, [item["id"] for item in read_exam(client, exam_id)["submissions"]], with_data=True)["errors"] == []
    assert delete_variants(client, exam_id)["exam"]["variants"] == []
    assert client.portal.call(printed_variants, client, exam_id) == {}
    client.cookies.set(COOKIE, other)
    assert client.get(url).status_code == 404
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_deleting_table_keeps_personal_variants(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id, [("100", "Rossi"), ("200", "Bianchi")])
    exercise = save_exercise(client, "Limiti", [variant("$lim$", ["$0$", "$1$"], 1)])
    exam = create_exam(client, course_id)["exam"]
    add_exercises(client, exam["id"], [exercise])
    assert generate(client, exam["id"], table_id)["createdCount"] == 2

    result = gql(client, "mutation($id: ID!) { deleteTable(id: $id) { errors { code } } }", id=table_id)["deleteTable"]
    # Una prova con compiti non si elimina, e non perde nulla.
    assert result["errors"][0]["code"] == "TABLE_HAS_EXAMS"
    assert len(read_exam(client, exam["id"])["variants"]) == 2
    assert len(gql(client, "query($id: ID!) { studentRows(tableId: $id) { id } }", id=table_id)["studentRows"]) == 2
    gql(client, "mutation($id: ID!) { deleteExam(id: $id) { errors { code } } }", id=exam["id"])
    assert gql(client, "mutation($id: ID!) { deleteTable(id: $id) { errors { code } } }", id=table_id)["deleteTable"]["errors"] == []


def test_exam_belongs_to_a_table(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id)
    exam = create_exam(client, course_id, table_id=table_id)["exam"]
    listed = gql(client, "query($id: ID!) { exams(courseId: $id) { id tableId } }", id=course_id)["exams"]
    assert listed == [{"id": exam["id"], "tableId": table_id}]
    assert create_exam(client, course_id, table_id=str(uuid4()))["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, other)
    assert create_exam(client, course_id, table_id=table_id)["errors"][0]["code"] == "NOT_FOUND"
    denied = gql(client, "mutation($id: ID!) { updateTable(input: {id: $id, name: \"x\"}) { errors { code } } }", id=table_id)
    assert denied["updateTable"]["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    # Il corso si elimina con prove e compiti.
    deleted = gql(client, "mutation($id: ID!) { deleteCourse(id: $id) { errors { code } } }", id=course_id)
    assert deleted["deleteCourse"]["errors"] == []
    assert client.post("/graphql", json={"query": "query($id: ID!) { exam(id: $id) { id } }", "variables": {"id": exam["id"]}}).json()["errors"]


SAVE = "mutation($input: SaveExerciseInput!) { saveExercise(input: $input) { exercise { id kind points variants { options correct solution } } errors { field message } } }"
OPEN_EXAM = ("template exercises { id kind points variants { text options correct solution } }"
             " variants { code key layout { exerciseId variant options } printedAt inUse } submissions { id code studentMatch student { rowId } points { exerciseId value } hasData }")


def open_exercise(client, title, points="8", solution="Si integra.", exercise_id=None):
    return gql(client, SAVE, input={"id": exercise_id, "title": title, "kind": "OPEN", "points": points,
                                    "variants": [{"text": f"Testo di {title}", "solution": solution}]})["saveExercise"]


def test_solutions_pdf(users):
    """Soluzioni e testo degli esercizi: per compiti misti, senza varianti e senza registrare stampe."""
    import pypdfium2
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    exam_id = create_exam(client, course_id)["exam"]["id"]
    url = f"/exams/{exam_id}/solutions"
    assert client.get(url).json()["code"] == "NO_EXERCISES"
    open_id = open_exercise(client, "Integrale", points="6")["exercise"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Limite", [variant("Primo limite", ["zero", "uno"], 0), variant("Secondo limite", ["due", "tre"], 1)]), open_id])

    text = lambda response: "".join(page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(getattr(response, "content", response)))
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf" and "soluzioni" in response.headers["content-disposition"]
    solutions = text(response)
    assert all(part in solutions for part in ("Primo scritto", "Soluzioni", "Variante 2", "Secondo limite", "6 punti", "Si integra."))
    practice = client.get(url, params={"practice": "true"})
    assert practice.status_code == 200 and "esercitazione" in practice.headers["content-disposition"]
    assert "Testo esercizi" in text(practice) and "Si integra." not in text(practice)
    # Lo stesso sorgente in Typst, compilabile fuori da Gradient.
    source = client.get(url + "/typst")
    assert source.status_code == 200 and "soluzioni-typst.zip" in source.headers["content-disposition"]
    assert "Si integra." in text(compile_zip(source.content))
    practice_source = client.get(url + "/typst", params={"practice": "true"})
    assert "esercitazione-typst.zip" in practice_source.headers["content-disposition"]
    assert "Si integra." not in text(compile_zip(practice_source.content))
    exam = gql(client, "query($id: ID!) { exam(id: $id) { variants { code } } }", id=exam_id)["exam"]
    assert exam["variants"] == []

    client.cookies.set(COOKIE, other)
    assert client.get(url).status_code == 404
    assert client.get(url + "/typst").status_code == 404
    client.cookies.clear()
    assert client.get(url).status_code == 401
    assert client.get(url + "/typst").status_code == 401


def set_template(client, exam_id, template):
    return gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ exam {{ {OPEN_EXAM} }} errors {{ field }} }} }}",
               input={"id": exam_id, "title": "Scritto aperto", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "template": template})["updateExam"]


def test_open_exercises_and_a3_print(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    first = open_exercise(client, "Integrale", points="7,50")
    assert first["errors"] == [] and first["exercise"]["kind"] == "OPEN" and first["exercise"]["points"] == "7,5"
    assert first["exercise"]["variants"] == [{"options": [], "correct": None, "solution": "Si integra."}]
    first_id = first["exercise"]["id"]
    second_id = open_exercise(client, "Serie", points="", solution=" ")["exercise"]["id"]
    choice_id = save_exercise(client, "Limite", [variant("$lim_(x->0) x$", ["$0$", "$1$"], 0)])

    # Risposte e punteggio sono controllati secondo il tipo, anche quando una modifica lo cambia.
    assert gql(client, SAVE, input={"id": first_id, "title": "Integrale", "kind": "CHOICE", "points": "7,5",
                                    "variants": [{"text": "x", "options": ["a", "b"], "correct": 0}]})["saveExercise"]["errors"][0]["field"] == "points"
    assert gql(client, SAVE, input={"title": "Aperto", "kind": "OPEN", "variants": [{"text": "x", "options": ["a"]}]})["saveExercise"]["errors"][0]["field"] == "variants.0.options"
    assert gql(client, SAVE, input={"title": "Chiuso", "points": "3", "variants": [{"text": "x", "options": ["a", "b"], "correct": 0}]})["saveExercise"]["errors"][0]["field"] == "points"
    assert gql(client, SAVE, input={"title": "Chiuso", "variants": [{"text": "x", "options": ["a", "b"]}]})["saveExercise"]["errors"][0]["field"] == "variants.0.correct"
    listed = gql(client, 'query { exercises(kind: OPEN) { id kind points } }')["exercises"]
    assert {item["id"] for item in listed} == {first_id, second_id} and {item["kind"] for item in listed} == {"OPEN"}
    assert [item["id"] for item in gql(client, 'query { exercises(search: "integra") { id } }')["exercises"]] == [first_id]

    course_id = create_course(client)
    exam_id = create_exam(client, course_id, "Scritto aperto")["exam"]["id"]
    add_exercises(client, exam_id, [first_id, second_id])
    exam = set_template(client, exam_id, "A3")["exam"]
    assert exam["template"] == "A3"
    assert [(item["kind"], item["points"]) for item in exam["exercises"]] == [("OPEN", "7,5"), ("OPEN", None)]
    assert exam["exercises"][0]["variants"][0]["solution"] == "Si integra."

    # Senza codici: un solo foglio uguale per tutti, A3 imposto oppure A4 in ordine.
    url = f"/exams/{exam_id}/pdf"
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")
    assert client.get(url + "?paper=a4").status_code == 200
    assert client.get(url + "?paper=a5").json()["code"] == "INVALID_INPUT"
    assert compile_zip(client.get(f"/exams/{exam_id}/typst?paper=a4").content).startswith(b"%PDF")
    assert client.get(url + "?flip_back=true").status_code == 200
    with zipfile.ZipFile(io.BytesIO(client.get(f"/exams/{exam_id}/typst?flip_back=true").content)) as archive:
        assert json.loads(archive.read("scritto-aperto.json"))["flip_back"] is True
    assert client.get(f"/exams/{exam_id}/typst?paper=a5").json()["code"] == "INVALID_INPUT"
    ids = [item["id"] for item in exam["exercises"]]
    # La prima stampa senza codici crea la variante unica, senza codice e ancora inutilizzata.
    single = gql(client, f"query($id: ID!) {{ exam(id: $id) {{ {OPEN_EXAM} }} }}", id=exam_id)["exam"]["variants"]
    assert [(code["code"], code["key"], code["inUse"]) for code in single] == [(None, "", False)] and single[0]["printedAt"]
    assert [item["exerciseId"] for item in single[0]["layout"]] == ids

    # Elaborati della variante unica: uno per studente della tabella, più quelli aggiunti a mano.
    table_id = create_table(client, course_id, [("100", "Rossi"), ("200", "Bianchi")])
    link_table(client, exam_id, table_id)
    created = gql(client, f"mutation($id: ID!) {{ createTableSubmissions(examId: $id) {{ createdCount exam {{ {OPEN_EXAM} }} errors {{ code }} }} }}", id=exam_id)["createTableSubmissions"]
    assert created["createdCount"] == 2 and {item["studentMatch"] for item in created["exam"]["submissions"]} == {"manual"}
    again = gql(client, f"mutation($id: ID!) {{ createTableSubmissions(examId: $id) {{ createdCount }} }}", id=exam_id)["createTableSubmissions"]
    assert again["createdCount"] == 0
    extra = add_submission(client, exam_id)
    assert extra["errors"] == [] and len(extra["exam"]["submissions"]) == 3 and {item["code"] for item in extra["exam"]["submissions"]} == {None}
    # Punti degli esercizi aperti con i modificatori, entro il massimo dell'esercizio.
    submission = created["exam"]["submissions"][0]["id"]
    scored = update_submission(client, submission, points=[{"exerciseId": ids[0], "value": "7+"}, {"exerciseId": ids[1], "value": "12"}])
    assert scored["errors"] == []
    assert {item["exerciseId"]: item["value"] for item in next(entry for entry in scored["exam"]["submissions"] if entry["id"] == submission)["points"]} == {ids[0]: "7+", ids[1]: "12"}
    assert update_submission(client, submission, points=[{"exerciseId": ids[0], "value": "8+"}])["errors"][0]["field"] == "points"
    assert update_submission(client, submission, answers="A")["errors"][0]["field"] == "answers"
    cleared = update_submission(client, submission, points=[{"exerciseId": ids[1], "value": ""}])["exam"]
    assert [item["value"] for entry in cleared["submissions"] if entry["id"] == submission for item in entry["points"]] == ["7+"]
    # Anche nel modello A3 il foglio dell'elaborato si apre nel browser, in pagine A4.
    sheet = client.get(f"/exams/{exam_id}/submissions/{submission}/pdf")
    assert sheet.status_code == 200 and sheet.content.startswith(b"%PDF") and sheet.headers["content-disposition"].startswith("inline;")
    # La variante unica è in uso: non si generano varianti con codice.
    assert generate(client, exam_id, count=3)["errors"][0]["code"] == "EXAM_LOCKED"
    delete_submissions(client, exam_id, [item["id"] for item in cleared["submissions"]], with_data=True)

    # Senza elaborati, generando varianti con codice la variante unica si elimina.
    generate(client, exam_id, count=3)
    codes = gql(client, f"query($id: ID!) {{ exam(id: $id) {{ {OPEN_EXAM} }} }}", id=exam_id)["exam"]["variants"]
    assert [code["code"] for code in codes] == [101, 102, 103]
    assert [code["key"] for code in codes] == ["", "", ""]
    assert all([item["exerciseId"] for item in code["layout"]] == ids for code in codes)
    assert client.get(url).status_code == 200
    # Il modello A3 non registra coordinate: la lettura ottica non si applica.
    assert all(bubbles is None for bubbles, _ in client.portal.call(printed_variants, client, exam_id).values())

    # Controlli del modello: A4 solo risposta multipla, A3 esattamente due esercizi aperti.
    assert set_template(client, exam_id, "A4")["exam"]["template"] == "A4"
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    # A4 con due esercizi aperti: stessi esercizi, un foglio fronte-retro; il modello A3 da tre ne richiede un altro.
    assert set_template(client, exam_id, "A4_OPEN")["exam"]["template"] == "A4_OPEN"
    assert client.get(url).status_code == 200
    assert set_template(client, exam_id, "A3_THREE")["exam"]["template"] == "A3_THREE"
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    delete_variants(client, exam_id)
    third_id = open_exercise(client, "Limite aperto", points="")["exercise"]["id"]
    add_exercises(client, exam_id, [third_id])
    assert client.get(url).status_code == 200
    # Due parti: quattro esercizi aperti, qui ce ne sono tre.
    assert set_template(client, exam_id, "A4_TWO_PARTS")["exam"]["template"] == "A4_TWO_PARTS"
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    assert set_template(client, exam_id, "A3_TWO_PARTS")["exam"]["template"] == "A3_TWO_PARTS"
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    # Elenco di domande: qualunque numero di esercizi aperti.
    assert set_template(client, exam_id, "A4_LIST")["exam"]["template"] == "A4_LIST"
    assert client.get(url).status_code == 200
    set_template(client, exam_id, "A3")
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    delete_variants(client, exam_id)
    add_exercises(client, exam_id, [choice_id])
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"


async def link_to_personal(client, user_id, revision_id):
    """Simula il collegamento, non ancora disponibile, di una revisione altrui all'archivio personale."""
    store = Store(client.app.state.store.database, user_id)
    async with store.sessions.begin() as session:
        container = await store.personal_container(session, create=True)
        ref = ContainerRef(id=str(uuid4()), container_id=container.id, revision_id=revision_id,
                           created_at=datetime(2026, 12, 6), updated_at=datetime(2026, 12, 6))
        session.add(ref)
    return ref.id


def choice(text, options=("a", "b"), correct=0):
    return {"text": text, "options": list(options), "correct": correct, "solution": None}


def test_revisions_archive_and_exam(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    store = Store(client.app.state.store.database, client.portal.call(session_user, client, owner))
    call = client.portal.call
    ref, root = pair(call(store.save_exercise, None, "Limite", [choice("Primo")]))
    assert root.parent_id is None and ref.revision_id == root.id
    # Salvare senza cambiare nulla non crea revisioni; una modifica crea una figlia e sposta il riferimento.
    assert call(store.save_exercise, ref.id, "Limite", [choice("Primo")]).revision.id == root.id
    _, second = pair(call(store.save_exercise, ref.id, "Limite", [choice("Secondo")]))
    assert second.parent_id == root.id and call(store.exercise, ref.id).ref.revision_id == second.id

    course_id = create_course(client)
    exam_id = create_exam(client, course_id)["exam"]["id"]
    item_id = add_exercises(client, exam_id, [ref.id])["exam"]["exercises"][0]["id"]
    assert call(store.exam, exam_id).exercises[0].revision_id == second.id
    assert call(store.exam, exam_id).exercises[0].source_id == ref.id
    # Lo stesso esercizio (lo stesso albero) non entra due volte.
    other_ref = call(link_to_personal, client, store.user_id, root.id)
    assert add_exercises(client, exam_id, [other_ref])["errors"][0]["code"] == "DUPLICATE_EXERCISE"
    call(store.delete_exercise, other_ref)

    # La modifica dell'archivio non tocca il compito, che propone la versione più recente.
    _, third = pair(call(store.save_exercise, ref.id, "Limite", [choice("Terzo")]))
    assert call(store.exam, exam_id).exercises[0].revision_id == second.id
    assert call(store.exam, exam_id).exercises[0].newer_count == 1
    assert [node.revision.id for node in call(store.exam_exercise_revisions, item_id)] == [third.id, second.id, root.id]
    # Si può scegliere una revisione dello stesso esercizio, non di un altro.
    assert call(store.update_exam_exercise, item_id, None, False, root.id).exercises[0].revision_id == root.id
    unrelated, _ = pair(call(store.save_exercise, None, "Altro", [choice("Altro")]))
    with pytest.raises(InputError):
        call(store.update_exam_exercise, item_id, None, False, call(store.exercise, unrelated.id).revision.id)
    assert call(store.update_exam_exercise, item_id, None, True).exercises[0].revision_id == third.id

    # Ritocco per il compito: figlia propria, l'archivio non cambia.
    data = call(store.revise_exam_exercise, item_id, "Limite per il compito", [choice("Terzo, ritoccato")])
    retouched = data.exercises[0].revision_id
    assert retouched != third.id and call(store.exercise, ref.id).ref.revision_id == third.id

    # Storia: antenati e discendenti visibili, con i compiti che usano ciascuna revisione.
    _, history = call(store.exercise_history, ref.id)
    assert {node.revision.id for node in history} == {root.id, second.id, third.id, retouched}
    assert [exam.id for node in history if node.revision.id == retouched for exam in node.exams] == [exam_id]

    # Togliere il riferimento non elimina revisioni: il compito resta com'è.
    call(store.delete_exercise, ref.id)
    assert call(store.exam, exam_id).exercises[0].revision_id == retouched
    assert call(store.exam, exam_id).exercises[0].source_id is None
    with pytest.raises(InputError):
        call(store.exercise, ref.id)
    # Con varianti in uso la struttura dell'esercizio del compito è bloccata.
    new_variant = generate(client, exam_id, count=1)["exam"]["variants"][0]["id"]
    print_exam(client, exam_id)
    add_submission(client, exam_id, new_variant)
    with pytest.raises(InputError):
        call(store.revise_exam_exercise, item_id, "x", [choice("y", options=("a", "b", "c"))])


def test_correct_exercises_after_variants(users):
    """Con varianti in uso si correggono testi e risposta giusta e si aggiungono varianti: la chiave
    segue, i layout no; il tipo e il numero di risposte delle varianti usate restano bloccati, anche
    scegliendo una versione; le varianti inutilizzate per cui la modifica non va bene si eliminano."""
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    call = client.portal.call
    store = Store(client.app.state.store.database, call(session_user, client, owner))
    ref, _ = pair(call(store.save_exercise, None, "Limite", [choice("Uno", ("a", "b", "c"), 0), choice("Due", ("a", "b", "c"), 1)]))
    exam_id = create_exam(client, create_course(client))["exam"]["id"]
    item_id = add_exercises(client, exam_id, [ref.id])["exam"]["exercises"][0]["id"]
    before = generate(client, exam_id, count=4)["exam"]
    check_keys(before)
    print_exam(client, exam_id)
    before = add_submission(client, exam_id, before["variants"][0]["id"])["exam"]

    # Corretta la risposta giusta della seconda variante, e ritoccato un testo.
    corrected = call(store.revise_exam_exercise, item_id, "Limite corretto", [choice("Uno, ritoccato", ("a", "b", "c"), 0), choice("Due", ("a", "b", "c"), 2)])
    assert corrected.exercises[0].title == "Limite corretto"
    after = read_exam(client, exam_id)
    assert [code["layout"] for code in after["variants"]] == [code["layout"] for code in before["variants"]]
    check_keys(after)
    changed = [code["code"] for old, code in zip(before["variants"], after["variants"]) if old["key"] != code["key"]]
    assert changed == [code["code"] for code in after["variants"] if code["layout"][0]["variant"] == 1] and changed

    # Modifiche che non vanno bene per la variante con elaborati: tipo, risposte della variante usata.
    used = before["variants"][0]["layout"][0]["variant"]
    other = 1 - used
    fewer = [choice("Uno", ("a", "b", "c"), 0), choice("Due", ("a", "b", "c"), 2)]
    fewer[used] = choice(fewer[used]["text"], ("a", "b"))
    for kind, variants in ((None, fewer),
                           ("open", [{"text": "Uno", "options": [], "correct": None}, {"text": "Due", "options": [], "correct": None}])):
        with pytest.raises(InputError) as error:
            call(store.revise_exam_exercise, item_id, "x", variants, None, kind)
        assert error.value.code == "EXAM_LOCKED"
    assert len(read_exam(client, exam_id)["variants"]) == 4

    # Una variante aggiunta in fondo non tocca le varianti generate.
    three = [choice("Uno", ("a", "b", "c"), 0), choice("Due", ("a", "b", "c"), 2), choice("Tre", ("a", "b"), 1)]
    call(store.revise_exam_exercise, item_id, "Limite corretto", three)
    assert [code["layout"] for code in read_exam(client, exam_id)["variants"]] == [code["layout"] for code in before["variants"]]

    # Le varianti inutilizzate per cui la modifica non va bene si eliminano, le altre restano.
    changed = [dict(item) for item in three]
    changed[other] = choice(changed[other]["text"], ("a", "b"))
    call(store.revise_exam_exercise, item_id, "Limite corretto", changed)
    kept = read_exam(client, exam_id)["variants"]
    assert [code["layout"] for code in kept] == [code["layout"] for code in before["variants"] if code["layout"][0]["variant"] != other]
    check_keys(read_exam(client, exam_id))
    call(store.revise_exam_exercise, item_id, "Limite corretto", [choice("Uno", ("a", "b", "c"), 0), choice("Due", ("a", "b", "c"), 2)])
    before = read_exam(client, exam_id)

    # Versioni: compatibile sì, incompatibile no; l'ordine fisso resta bloccato.
    _, compatible = pair(call(store.save_exercise, ref.id, "Limite", [choice("Uno", ("x", "y", "z"), 1), choice("Due", ("a", "b", "c"), 2)]))
    assert call(store.update_exam_exercise, item_id, None, False, compatible.id).exercises[0].revision_id == compatible.id
    _, incompatible = pair(call(store.save_exercise, ref.id, "Limite", [choice("Uno")]))
    with pytest.raises(InputError) as error:
        call(store.update_exam_exercise, item_id, None, True)
    assert error.value.code == "EXAM_LOCKED"
    with pytest.raises(InputError):
        call(store.update_exam_exercise, item_id, None, False, incompatible.id)
    assert update_item(client, item_id, fixedOptions=True)["errors"][0]["code"] == "EXAM_LOCKED"
    assert [code["layout"] for code in read_exam(client, exam_id)["variants"]] == [code["layout"] for code in before["variants"]]


def test_revisions_do_not_leak(users):
    """B vede una revisione di A tramite un proprio riferimento; nulla di ciò che A ne ricava trapela."""
    client, owner, other = users
    call = client.portal.call
    alice = Store(client.app.state.store.database, call(session_user, client, owner))
    bob = Store(client.app.state.store.database, call(session_user, client, other))
    shared_ref, shared = pair(call(alice.save_exercise, None, "Condiviso", [choice("Testo comune")]))
    bob_ref = call(link_to_personal, client, bob.user_id, shared.id)

    # A modifica il proprio riferimento e ritocca l'esercizio in un proprio compito.
    _, private = pair(call(alice.save_exercise, shared_ref.id, "Condiviso", [choice("Segreto di Alice")]))
    client.cookies.set(COOKIE, owner)
    alice_exam = create_exam(client, create_course(client, "Corso di A"))["exam"]["id"]
    alice_ref2 = call(link_to_personal, client, alice.user_id, shared.id)
    alice_item = add_exercises(client, alice_exam, [alice_ref2])["exam"]["exercises"][0]["id"]
    call(alice.revise_exam_exercise, alice_item, "Condiviso", [choice("Ritocco per il compito di Alice")])

    # B vede soltanto la revisione comune: niente discendenti, niente compiti di A.
    _, history = call(bob.exercise_history, bob_ref)
    assert [(node.revision.id, node.exams) for node in history] == [(shared.id, [])]
    assert [ref.id for ref, _ in call(bob.exercises, None)] == [bob_ref]
    assert call(bob.exercises, "Segreto") == [] and call(bob.exercises, "Ritocco") == []

    # Nel compito di B la revisione comune non propone le versioni di A, né si può sceglierle.
    client.cookies.set(COOKIE, other)
    bob_exam = create_exam(client, create_course(client, "Corso di B"))["exam"]["id"]
    bob_item = add_exercises(client, bob_exam, [bob_ref])["exam"]["exercises"][0]["id"]
    assert [node.revision.id for node in call(bob.exam_exercise_revisions, bob_item)] == [shared.id]
    assert call(bob.exam, bob_exam).exercises[0].newer_count == 0
    with pytest.raises(InputError):
        call(bob.update_exam_exercise, bob_item, None, True)
    for revision_id in (private.id, call(alice.exam, alice_exam).exercises[0].revision_id):
        with pytest.raises(InputError) as error:
            call(bob.update_exam_exercise, bob_item, None, False, revision_id)
        assert error.value.code == "NOT_FOUND"
    # I riferimenti e gli esercizi dei compiti di A non sono raggiungibili da B.
    for operation in (bob.exercise, bob.exercise_history, bob.delete_exercise):
        with pytest.raises(InputError) as error:
            call(operation, shared_ref.id)
        assert error.value.code == "NOT_FOUND"
    assert add_exercises(client, bob_exam, [shared_ref.id])["errors"][0]["code"] == "NOT_FOUND"
    with pytest.raises(InputError):
        call(bob.exam_exercise_revisions, alice_item)
    # B modifica la revisione comune dal proprio riferimento: A non vede la figlia di B.
    _, bobs = pair(call(bob.save_exercise, bob_ref, "Condiviso", [choice("Versione di B")]))
    _, alice_history = call(alice.exercise_history, shared_ref.id)
    assert bobs.id not in {node.revision.id for node in alice_history}
    assert bobs.id not in {node.revision.id for node in call(alice.exam_exercise_revisions, alice_item)}
    assert call(alice.exam, alice_exam).exercises[0].newer_count == 0


def test_revisions_graphql(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    first = gql(client, "mutation($input: SaveExerciseInput!) { saveExercise(input: $input) { exercise { id revisionId } } }",
                input={"title": "Limite", "variants": [variant("Uno", ["a", "b"], 0)]})["saveExercise"]["exercise"]
    ref_id = first["id"]
    exam_id = create_exam(client, create_course(client))["exam"]["id"]
    item = gql(client, "mutation($input: AddExamExercisesInput!) { addExamExercises(input: $input) { exam { exercises { id revisionId newerCount sourceId } } } }",
               input={"examId": exam_id, "exerciseIds": [ref_id]})["addExamExercises"]["exam"]["exercises"][0]
    assert item["revisionId"] == first["revisionId"] and item["newerCount"] == 0 and item["sourceId"] == ref_id
    second = save_exercise(client, "Limite", [variant("Due", ["a", "b"], 1)], exercise_id=ref_id)
    assert second == ref_id
    history = gql(client, "query($id: ID!) { exerciseHistory(id: $id) { id parentId author title variants { text } exams { examId title } } }", id=ref_id)["exerciseHistory"]
    assert [node["variants"][0]["text"] for node in history] == ["Due", "Uno"]
    assert history[0]["parentId"] == first["revisionId"] and history[1]["exams"] == [{"examId": exam_id, "title": "Primo scritto"}]
    assert history[0]["author"]
    exam = read_exam_revisions(client, exam_id)
    assert exam["exercises"][0]["newerCount"] == 1
    choices = gql(client, "query($id: ID!) { examExerciseRevisions(id: $id) { id } }", id=item["id"])["examExerciseRevisions"]
    assert [choice["id"] for choice in choices] == [history[0]["id"], first["revisionId"]]
    moved = gql(client, "mutation($input: UpdateExamExerciseInput!) { updateExamExercise(input: $input) { exam { exercises { revisionId newerCount } } errors { code } } }",
                input={"id": item["id"], "revisionId": history[0]["id"]})["updateExamExercise"]
    assert moved["exam"]["exercises"][0] == {"revisionId": history[0]["id"], "newerCount": 0}
    revised = gql(client, "mutation($input: ReviseExamExerciseInput!) { reviseExamExercise(input: $input) { exam { exercises { revisionId title } } errors { field } } }",
                  input={"id": item["id"], "title": "Limite (compito)", "variants": [variant("Tre", ["a", "b"], 0)]})["reviseExamExercise"]
    assert revised["exam"]["exercises"][0]["title"] == "Limite (compito)"
    assert gql(client, "mutation($input: ReviseExamExerciseInput!) { reviseExamExercise(input: $input) { errors { field } } }",
               input={"id": item["id"], "title": "x", "variants": [variant("x", ["a"], 0)]})["reviseExamExercise"]["errors"][0]["field"] == "variants.0.options"
    client.cookies.set(COOKIE, other)
    for query in ("query($id: ID!) { exerciseHistory(id: $id) { id } }", "query($id: ID!) { examExerciseRevisions(id: $id) { id } }"):
        response = client.post("/graphql", json={"query": query, "variables": {"id": ref_id if "History" in query else item["id"]}}).json()
        assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"


def read_exam_revisions(client, exam_id):
    return gql(client, "query($id: ID!) { exam(id: $id) { exercises { id revisionId newerCount } } }", id=exam_id)["exam"]


COURSE_EXERCISE = "id revisionId courseId kind title"


def course_exercise(client, course_id, title, variants, kind=None):
    data = gql(client, f"mutation($input: SaveExerciseInput!) {{ saveExercise(input: $input) {{ exercise {{ {COURSE_EXERCISE} }} errors {{ field code message }} }} }}",
               input={"title": title, "variants": variants, "kind": kind, "courseId": course_id})["saveExercise"]
    assert data["errors"] == []
    return data["exercise"]


def list_exercises(client, course_id=None):
    return [item["id"] for item in gql(client, "query($c: ID) { exercises(courseId: $c) { id } }", c=course_id)["exercises"]]


def link(client, exercise_id, course_id=None):
    return gql(client, f"mutation($input: LinkExerciseInput!) {{ linkExercise(input: $input) {{ exercise {{ {COURSE_EXERCISE} }} errors {{ field code }} }} }}",
               input={"id": exercise_id, "courseId": course_id})["linkExercise"]


def test_course_exercises(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    proposal = course_exercise(client, course_id, "Proposta", [variant("Quanto vale $2+2$?", ["$4$", "$5$"], 0)])
    assert proposal["courseId"] == course_id and proposal["kind"] == "CHOICE"
    assert list_exercises(client, course_id) == [proposal["id"]] and proposal["id"] not in list_exercises(client)

    # Il compito sceglie fra gli esercizi del corso senza copiarli.
    exam_id = create_exam(client, course_id)["exam"]["id"]
    item = gql(client, "mutation($input: AddExamExercisesInput!) { addExamExercises(input: $input) { exam { exercises { id revisionId sourceId courseSourceId } } } }",
               input={"examId": exam_id, "exerciseIds": [proposal["id"]]})["addExamExercises"]["exam"]["exercises"][0]
    assert item == {"id": item["id"], "revisionId": proposal["revisionId"], "sourceId": None, "courseSourceId": proposal["id"]}

    # Collegamento all'archivio personale: stesso contenuto, nessuna copia, al più una volta.
    linked = link(client, proposal["id"])
    assert linked["errors"] == [] and linked["exercise"]["courseId"] is None and linked["exercise"]["revisionId"] == proposal["revisionId"]
    assert link(client, proposal["id"])["errors"][0]["code"] == "DUPLICATE_EXERCISE"
    assert link(client, linked["exercise"]["id"], course_id)["errors"][0]["code"] == "DUPLICATE_EXERCISE"
    other_course = create_course(client, "Fisica")
    assert link(client, linked["exercise"]["id"], other_course)["exercise"]["courseId"] == other_course

    # Il tipo cambia in una nuova revisione, che sposta soltanto il riferimento del corso.
    changed = gql(client, f"mutation($input: SaveExerciseInput!) {{ saveExercise(input: $input) {{ exercise {{ {COURSE_EXERCISE} }} errors {{ field }} }} }}",
                  input={"id": proposal["id"], "title": "Proposta", "kind": "OPEN", "points": "6", "variants": [{"text": "Calcolare $2+2$.", "solution": "$4$"}]})["saveExercise"]
    assert changed["errors"] == [] and changed["exercise"]["kind"] == "OPEN" and changed["exercise"]["revisionId"] != proposal["revisionId"]
    assert gql(client, "query($id: ID!) { exercise(id: $id) { kind revisionId } }", id=linked["exercise"]["id"])["exercise"] == {"kind": "CHOICE", "revisionId": proposal["revisionId"]}
    history = gql(client, "query($id: ID!) { exerciseHistory(id: $id) { kind parentId } }", id=proposal["id"])["exerciseHistory"]
    assert [node["kind"] for node in history] == ["OPEN", "CHOICE"] and history[0]["parentId"] == proposal["revisionId"]
    assert read_exam_revisions(client, exam_id)["exercises"][0]["newerCount"] == 1

    # Anche il ritocco per il compito può cambiare il tipo.
    revised = gql(client, "mutation($input: ReviseExamExerciseInput!) { reviseExamExercise(input: $input) { exam { exercises { kind courseSourceId revisionId } } errors { field } } }",
                  input={"id": item["id"], "title": "Proposta", "kind": "OPEN", "variants": [{"text": "Calcolare $2+2$."}]})["reviseExamExercise"]
    exam_revision = revised["exam"]["exercises"][0].pop("revisionId")
    assert revised["errors"] == [] and revised["exam"]["exercises"] == [{"kind": "OPEN", "courseSourceId": proposal["id"]}]

    # L'esercizio del corso torna alla versione usata dal compito e passa poi a quella ritoccata nel compito,
    # che ne discende, senza nuove revisioni.
    use = "mutation($input: SetExerciseRevisionInput!) { setExerciseRevision(input: $input) { exercise { revisionId courseId } errors { field code } } }"
    back = gql(client, use, input={"id": proposal["id"], "revisionId": proposal["revisionId"]})["setExerciseRevision"]
    assert back == {"exercise": {"revisionId": proposal["revisionId"], "courseId": course_id}, "errors": []}
    history = gql(client, "query($id: ID!) { exerciseHistory(id: $id) { id parentId } }", id=proposal["id"])["exerciseHistory"]
    assert {"id": exam_revision, "parentId": proposal["revisionId"]} in history
    moved = gql(client, use, input={"id": proposal["id"], "revisionId": exam_revision})["setExerciseRevision"]
    assert moved["errors"] == [] and moved["exercise"]["revisionId"] == exam_revision
    stranger = course_exercise(client, course_id, "Altro", [variant("x", ["a", "b"], 0)])
    assert gql(client, use, input={"id": proposal["id"], "revisionId": stranger["revisionId"]})["setExerciseRevision"]["errors"] == [{"field": "revisionId", "code": "NOT_FOUND"}]
    gql(client, "mutation($id: ID!) { deleteExercise(id: $id) { errors { code } } }", id=stranger["id"])

    # Chi non insegna nel corso non vede né modifica gli esercizi del corso.
    client.cookies.set(COOKIE, other)
    response = client.post("/graphql", json={"query": "query($c: ID) { exercises(courseId: $c) { id } }", "variables": {"c": course_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    response = client.post("/graphql", json={"query": "query($id: ID!) { exercise(id: $id) { id } }", "variables": {"id": proposal["id"]}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    denied = gql(client, "mutation($input: SaveExerciseInput!) { saveExercise(input: $input) { errors { field code } } }",
                 input={"title": "Intrusa", "variants": [variant("x", ["a", "b"], 0)], "courseId": course_id})["saveExercise"]
    assert denied["errors"] == [{"field": "courseId", "code": "NOT_FOUND"}]
    assert link(client, proposal["id"])["errors"][0]["code"] == "NOT_FOUND"
    assert gql(client, use, input={"id": proposal["id"], "revisionId": exam_revision})["setExerciseRevision"]["errors"][0]["code"] == "NOT_FOUND"

    client.cookies.set(COOKIE, owner)
    removed = gql(client, "mutation($id: ID!) { deleteExercise(id: $id) { errors { code } } }", id=proposal["id"])["deleteExercise"]
    assert removed["errors"] == [] and list_exercises(client, course_id) == []
    assert read_exam_revisions(client, exam_id)["exercises"][0]["revisionId"]


def call_errors(client, document, **variables):
    """Errori GraphQL di primo livello (codici), per le operazioni che non restituiscono errori strutturati."""
    response = client.post("/graphql", json={"query": document, "variables": variables}).json()
    return [error["extensions"]["code"] for error in response.get("errors", [])]


INVITE = "mutation($c: ID!) { createCourseInvitation(courseId: $c) { token invitation { id createdBy } errors { code } } }"
ACCEPT = "mutation($t: String!) { acceptCourseInvitation(token: $t) { course { id } errors { code } } }"
LEAVE = "mutation($c: ID!) { leaveCourse(courseId: $c) { course { id } errors { code } } }"
DELETE_COURSE = "mutation($c: ID!) { deleteCourse(id: $c) { course { id } errors { code } } }"


def course_ids(client):
    return [course["id"] for course in gql(client, "{ courses { id } }")["courses"]]


def test_course_teachers(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    create_table(client, course_id, [("001", "Rossi")])
    exam_id = create_exam(client, course_id)["exam"]["id"]
    proposal = course_exercise(client, course_id, "Proposta", [variant("x", ["a", "b"], 0)])
    teachers = gql(client, "query($c: ID!) { courseTeachers(courseId: $c) { me name } }", c=course_id)["courseTeachers"]
    assert [teacher["me"] for teacher in teachers] == [True]
    assert gql(client, LEAVE, c=course_id)["leaveCourse"]["errors"] == [{"code": "LAST_TEACHER"}]

    invited = gql(client, INVITE, c=course_id)["createCourseInvitation"]
    assert invited["errors"] == [] and invited["token"] and invited["invitation"]["createdBy"]
    pending = gql(client, "query($c: ID!) { courseInvitations(courseId: $c) { id } }", c=course_id)["courseInvitations"]
    assert [item["id"] for item in pending] == [invited["invitation"]["id"]]

    # Chi riceve il link vede il corso e lo accetta; l'invito non si può riusare.
    client.cookies.set(COOKIE, other)
    assert course_id not in course_ids(client)
    preview = gql(client, "query($t: String!) { invitationPreview(token: $t) { course { id } alreadyTeacher } }", t=invited["token"])["invitationPreview"]
    assert preview == {"course": {"id": course_id}, "alreadyTeacher": False}
    assert gql(client, ACCEPT, t=invited["token"])["acceptCourseInvitation"] == {"course": {"id": course_id}, "errors": []}
    assert gql(client, ACCEPT, t=invited["token"])["acceptCourseInvitation"]["errors"] == [{"code": "NOT_FOUND"}]
    assert call_errors(client, "query($t: String!) { invitationPreview(token: $t) { alreadyTeacher } }", t=invited["token"]) == ["NOT_FOUND"]

    # Il nuovo docente ha accesso a tutto il corso, compresi compiti ed esercizi del corso.
    assert course_id in course_ids(client)
    assert read_exam(client, exam_id)["id"] == exam_id
    assert list_exercises(client, course_id) == [proposal["id"]]
    create_table(client, course_id)
    assert len(gql(client, "query($c: ID!) { courseTeachers(courseId: $c) { userId } }", c=course_id)["courseTeachers"]) == 2

    # Un invito revocato non vale più; con più docenti il corso non si elimina.
    revoked = gql(client, INVITE, c=course_id)["createCourseInvitation"]
    assert gql(client, "mutation($id: ID!) { revokeCourseInvitation(id: $id) { errors { code } } }", id=revoked["invitation"]["id"])["revokeCourseInvitation"]["errors"] == []
    assert gql(client, ACCEPT, t=revoked["token"])["acceptCourseInvitation"]["errors"] == [{"code": "NOT_FOUND"}]
    assert gql(client, DELETE_COURSE, c=course_id)["deleteCourse"]["errors"] == [{"code": "OTHER_TEACHERS"}]

    # Un token API non gestisce docenti e inviti.
    secret = gql(client, 'mutation { createApiToken(input: {name: "prova"}) { secret } }')["createApiToken"]["secret"]
    bearer = {"Authorization": f"Bearer {secret}", "Cookie": ""}
    response = client.post("/graphql", headers=bearer, json={"query": INVITE, "variables": {"c": course_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "SESSION_REQUIRED"

    # Chi abbandona perde l'accesso; l'ultimo docente elimina il corso con tutto il contenuto.
    assert gql(client, LEAVE, c=course_id)["leaveCourse"]["errors"] == []
    assert course_id not in course_ids(client)
    assert call_errors(client, "query($id: ID!) { exam(id: $id) { id } }", id=exam_id) == ["NOT_FOUND"]
    client.cookies.set(COOKIE, owner)
    assert gql(client, DELETE_COURSE, c=course_id)["deleteCourse"] == {"course": {"id": course_id}, "errors": []}
    assert course_id not in course_ids(client)
    assert call_errors(client, "query($id: ID!) { exam(id: $id) { id } }", id=exam_id) == ["NOT_FOUND"]
