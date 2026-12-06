import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from gradient.app import create_app
from gradient.auth import COOKIE, save_login
from gradient.models import Course, CourseTable, ExamPrint, LoginSession, StudentRow, User, HistoryEntry
from gradient.services import Store, digest

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

EXAM = ("id courseId title pointsCorrect pointsWrong pointsBlank"
        " exercises { id sourceId title fixedOptions variants { text options correct } }"
        " codes { id code personal matricola firstName lastName key layout { exerciseId variant options } }")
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
            return await save_login(db, provider, {"sub": subject, "email": "test@example.invalid", "email_verified": True})

        async def cleanup():
            async with db.sessions.begin() as session:
                ids = select(User.id).where(User.subject == subject)
                courses = select(Course.id).where(Course.owner_id.in_(ids))
                tables = select(CourseTable.id).where(CourseTable.course_id.in_(courses))
                await session.execute(delete(StudentRow).where(StudentRow.table_id.in_(tables)))
                await session.execute(delete(CourseTable).where(CourseTable.course_id.in_(courses)))
                # Compiti, esercizi copiati e codici sono eliminati in cascata con il corso.
                await session.execute(delete(HistoryEntry).where(HistoryEntry.course_id.in_(courses)))
                await session.execute(delete(Course).where(Course.owner_id.in_(ids)))
                await session.execute(delete(LoginSession).where(LoginSession.user_id.in_(ids)))
                await session.execute(delete(User).where(User.subject == subject))
        try:
            yield client, client.portal.call(create, "google"), client.portal.call(create, "unipi")
        finally:
            client.portal.call(cleanup)


def create_course(client, name="Analisi"):
    return gql(client, 'mutation($n: String!) { createCourse(input: {name: $n, academicYear: "2026/27"}) { course { id } } }', n=name)["createCourse"]["course"]["id"]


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


def create_exam(client, course_id, title="Primo scritto"):
    return gql(client, f"mutation($input: CreateExamInput!) {{ createExam(input: $input) {{ {RESULT} }} }}", input={"courseId": course_id, "title": title})["createExam"]


def add_exercises(client, exam_id, ids):
    return gql(client, f"mutation($input: AddExamExercisesInput!) {{ addExamExercises(input: $input) {{ {RESULT} }} }}", input={"examId": exam_id, "exerciseIds": ids})["addExamExercises"]


def update_item(client, item_id, **values):
    return gql(client, f"mutation($input: UpdateExamExerciseInput!) {{ updateExamExercise(input: $input) {{ {RESULT} }} }}", input={"id": item_id, **values})["updateExamExercise"]


def generate(client, exam_id, table_id=None, count=None):
    return gql(client, f"mutation($input: GenerateExamCodesInput!) {{ generateExamCodes(input: $input) {{ createdCount warnings {RESULT} }} }}",
               input={"examId": exam_id, "tableId": table_id, "count": count})["generateExamCodes"]


def read_exam(client, exam_id):
    return gql(client, f"query($id: ID!) {{ exam(id: $id) {{ {EXAM} }} }}", id=exam_id)["exam"]


def check_keys(exam):
    exercises = {item["id"]: item for item in exam["exercises"]}
    for code in exam["codes"]:
        assert len(code["key"]) == len(exam["exercises"])
        for letter, item in zip(code["key"], code["layout"]):
            written = exercises[item["exerciseId"]]["variants"][item["variant"]]
            assert item["options"]["ABCDEFGHIJ".index(letter)] == written["correct"]


def test_prepare_exam_and_generate_codes(users):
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
    codes = personal["exam"]["codes"]
    assert [(code["code"], code["lastName"], code["matricola"], code["personal"]) for code in codes] == [(101, "Bianchi", None, True), (102, "Rossi", "100", True)]
    series_item = next(item for item in codes[0]["layout"] if item["exerciseId"] == ids[1])
    assert series_item["options"] == [0, 1, 2]
    check_keys(personal["exam"])

    again = generate(client, exam["id"], table_id=table_id)
    assert again["errors"][0]["code"] == "NOTHING_TO_GENERATE"
    add_student(client, table_id, "200", "Verdi")
    late = generate(client, exam["id"], table_id=table_id)
    assert late["createdCount"] == 1 and late["exam"]["codes"][-1]["code"] == 103
    assert any("già un codice" in warning for warning in late["warnings"])
    anonymous = generate(client, exam["id"], count=3)
    assert [code["code"] for code in anonymous["exam"]["codes"][-3:]] == [104, 105, 106]
    assert not any(code["personal"] for code in anonymous["exam"]["codes"][-3:])
    check_keys(read_exam(client, exam["id"]))

    # Con codici generati gli esercizi sono bloccati; titolo e punteggi no.
    assert add_exercises(client, exam["id"], [save_exercise(client, "Altro", [variant("x", ["a", "b"], 0)])])["errors"][0]["code"] == "EXAM_LOCKED"
    assert update_item(client, ids[0], fixedOptions=True)["errors"][0]["code"] == "EXAM_LOCKED"
    removed = gql(client, f"mutation($id: ID!) {{ removeExamExercise(id: $id) {{ {RESULT} }} }}", id=ids[0])["removeExamExercise"]
    assert removed["errors"][0]["code"] == "EXAM_LOCKED"
    cleared = gql(client, f"mutation($id: ID!) {{ deleteExamCodes(examId: $id) {{ {RESULT} }} }}", id=exam["id"])["deleteExamCodes"]["exam"]
    assert cleared["codes"] == []
    removed = gql(client, f"mutation($id: ID!) {{ removeExamExercise(id: $id) {{ {RESULT} }} }}", id=ids[0])["removeExamExercise"]["exam"]
    assert [item["title"] for item in removed["exercises"]] == ["Serie"]
    assert generate(client, exam["id"], count=1)["exam"]["codes"][0]["code"] == 101

    listed = gql(client, "query($id: ID!) { exams(courseId: $id) { id title exerciseCount codeCount } }", id=course_id)["exams"]
    assert listed == [{"id": exam["id"], "title": "Scritto", "exerciseCount": 1, "codeCount": 1}]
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
    assert generate(client, exam_id)["errors"][0]["field"] == "tableId"
    assert generate(client, exam_id, table_id=create_table(client, course_id), count=2)["errors"][0]["field"] == "tableId"
    assert generate(client, exam_id, count=0)["errors"][0]["field"] == "count"
    wrong = gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ {RESULT} }} }}",
                input={"id": exam_id, "title": "x", "pointsCorrect": "uno", "pointsWrong": "0", "pointsBlank": "0"})["updateExam"]
    assert wrong["errors"][0]["field"] == "pointsCorrect"
    add_exercises(client, exam_id, [save_exercise(client, "E", [variant("x", ["a", "b"], 0)])])
    other_course_table = create_table(client, create_course(client, "Altro"), [("1", "Neri")])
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


async def session_user(client, token):
    async with client.app.state.store.database.sessions() as session:
        return await session.scalar(select(LoginSession.user_id).where(LoginSession.token_hash == digest(token)))


async def count_prints(client, exam_id):
    async with client.app.state.store.database.sessions() as session:
        return await session.scalar(select(func.count()).select_from(ExamPrint).where(ExamPrint.exam_id == exam_id))


def test_print_pdf(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    exam_id = create_exam(client, course_id, "Scritto di prova")["exam"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Limite", [variant("$lim_(x->0) x$", ["$0$", "$1$"], 0)])])
    updated = gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ exam {{ header date }} errors {{ code }} }} }}",
                  input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "header": " Durata: *90* minuti. ", "date": "2027-01-15", "durationMinutes": 90})
    assert updated["updateExam"]["exam"]["header"] == "Durata: *90* minuti."
    kept = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { date header durationMinutes } } }",
               input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0"})
    assert kept["updateExam"]["exam"] == {"date": "2027-01-15", "header": "Durata: *90* minuti.", "durationMinutes": 90}
    cleared = gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { exam { date durationMinutes } } }",
                  input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "date": None, "durationMinutes": None})
    assert cleared["updateExam"]["exam"] == {"date": None, "durationMinutes": None}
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

    # Ogni stampa riuscita memorizza le coordinate delle caselle; la lettura usa l'ultima.
    assert client.get(url).status_code == 200
    store = Store(client.app.state.store.database, client.portal.call(session_user, client, owner))
    layout = client.portal.call(store.latest_exam_print, exam_id)
    assert sorted(layout) == [101, 102, 103]
    assert {bubble["kind"] for bubble in layout[101]} == {"answer", "code"}
    assert len([bubble for bubble in layout[101] if bubble["kind"] == "answer"]) == 2
    assert client.portal.call(count_prints, client, exam_id) == 2
    assert client.get(url, headers={"X-Gradient-Request": ""}).status_code == 403
    gql(client, f"mutation($input: UpdateExamInput!) {{ updateExam(input: $input) {{ errors {{ code }} }} }}",
        input={"id": exam_id, "title": "Scritto di prova", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0", "header": "#rotto("})
    broken = client.get(url)
    assert broken.status_code == 422 and broken.json()["code"] == "TYPST_ERROR" and "intestazione" in broken.json()["detail"]
    gql(client, f"mutation($id: ID!) {{ deleteExamCodes(examId: $id) {{ {RESULT} }} }}", id=exam_id)
    assert client.portal.call(count_prints, client, exam_id) == 0
    assert client.portal.call(store.latest_exam_print, exam_id) is None
    client.cookies.set(COOKIE, other)
    assert client.get(url).status_code == 404
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_deleting_table_keeps_personal_codes(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id, [("100", "Rossi"), ("200", "Bianchi")])
    exercise = save_exercise(client, "Limiti", [variant("$lim$", ["$0$", "$1$"], 1)])
    exam = create_exam(client, course_id)["exam"]
    add_exercises(client, exam["id"], [exercise])
    assert generate(client, exam["id"], table_id)["createdCount"] == 2

    result = gql(client, "mutation($id: ID!) { deleteTable(id: $id) { errors { code } } }", id=table_id)["deleteTable"]
    assert result["errors"] == []
    # I codici personali conservano i dati anagrafici copiati alla generazione.
    codes = read_exam(client, exam["id"])["codes"]
    assert sorted((code["matricola"], code["lastName"], code["personal"]) for code in codes) == [("100", "Rossi", True), ("200", "Bianchi", True)]


SAVE = "mutation($input: SaveExerciseInput!) { saveExercise(input: $input) { exercise { id kind points variants { options correct solution } } errors { field message } } }"
OPEN_EXAM = ("template exercises { id kind points variants { text options correct solution } }"
             " codes { key layout { exerciseId variant options } }")


def open_exercise(client, title, points="8", solution="Si integra.", exercise_id=None):
    return gql(client, SAVE, input={"id": exercise_id, "title": title, "kind": "OPEN", "points": points,
                                    "variants": [{"text": f"Testo di {title}", "solution": solution}]})["saveExercise"]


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

    # Il tipo non cambia; risposte e punteggio sono controllati secondo il tipo.
    assert gql(client, SAVE, input={"id": first_id, "title": "Integrale", "kind": "CHOICE", "variants": [{"text": "x", "options": ["a", "b"], "correct": 0}]})["saveExercise"]["errors"][0]["field"] == "kind"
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
    generate(client, exam_id, count=3)
    codes = gql(client, f"query($id: ID!) {{ exam(id: $id) {{ {OPEN_EXAM} }} }}", id=exam_id)["exam"]["codes"]
    ids = [item["id"] for item in exam["exercises"]]
    assert [code["key"] for code in codes] == ["", "", ""]
    assert all([item["exerciseId"] for item in code["layout"]] == ids for code in codes)
    assert client.get(url).status_code == 200
    # Il modello A3 non registra coordinate: la lettura ottica non si applica.
    store = Store(client.app.state.store.database, client.portal.call(session_user, client, owner))
    assert client.portal.call(store.latest_exam_print, exam_id) is None

    # Controlli del modello: A4 solo risposta multipla, A3 esattamente due esercizi aperti.
    assert set_template(client, exam_id, "A4")["exam"]["template"] == "A4"
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
    set_template(client, exam_id, "A3")
    gql(client, f"mutation($id: ID!) {{ deleteExamCodes(examId: $id) {{ {RESULT} }} }}", id=exam_id)
    add_exercises(client, exam_id, [choice_id])
    assert client.get(url).json()["code"] == "TEMPLATE_MISMATCH"
