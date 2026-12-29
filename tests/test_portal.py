"""Portale pubblico su MariaDB: si vede senza login soltanto ciò che un docente ha pubblicato."""
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from gradient.auth import COOKIE
from test_exams import (add_exercises, answers_link, create_course, create_exam, create_table, generate, gql, save_exercise, update_table,
                        users, variant)  # noqa: F401 (fixture)

pytestmark = pytest.mark.database
PUBLISH = ("mutation($id: ID!, $text: Boolean, $solutions: Boolean, $yes: Boolean!) { setExamPublication(examId: $id, text: $text, solutions: $solutions, confirm: $yes)"
           " { exam { textPublished solutionsPublished } errors { code message } } }")


def publish_course(client, course_id, **values):
    return gql(client, "mutation($id: ID!, $published: Boolean!) { setCoursePublication(courseId: $id, published: $published)"
                       " { course { published } errors { code } } }", id=course_id, **values)["setCoursePublication"]


def publish_table(client, table_id, **values):
    return gql(client, "mutation($id: ID!, $published: Boolean, $location: Boolean) { setTablePublication(tableId: $id, published: $published, location: $location)"
                       " { table { published locationPublished } errors { code } } }", id=table_id, **values)["setTablePublication"]


def publish_exam(client, exam_id, confirm=False, **values):
    return gql(client, PUBLISH, id=exam_id, yes=confirm, **values)["setExamPublication"]


def public(client, path):
    """Richiesta di chi non ha fatto il login."""
    cookies = dict(client.cookies)
    client.cookies.clear()
    try:
        return client.get(path)
    finally:
        client.cookies.update(cookies)


def portal(client, course_id=None):
    """Corso pubblicato, o elenco dei corsi, come li legge il frontend senza login."""
    source = Path("frontend/src/api.ts").read_text()
    name = "publicCourses" if course_id is None else "publicCourse"
    query = re.search(rf"^  {name}: '(.*)',$", source, flags=re.MULTILINE)[1]
    cookies = dict(client.cookies)
    client.cookies.clear()
    try:
        response = client.post("/graphql", json={"query": query, "variables": {} if course_id is None else {"id": course_id}}, headers={"X-Gradient-Request": "1"})
    finally:
        client.cookies.update(cookies)
    assert response.status_code == 200 and "errors" not in response.json(), response.text
    return response.json()["data"]["public"]["courses" if course_id is None else "course"]


def exam_page(client, exam_id):
    source = Path("frontend/src/api.ts").read_text()
    query = re.search(r"^  publicExam: '(.*)',$", source, flags=re.MULTILINE)[1]
    cookies = dict(client.cookies)
    client.cookies.clear()
    try:
        return client.post("/graphql", json={"query": query, "variables": {"id": exam_id}}, headers={"X-Gradient-Request": "1"}).json()["data"]["public"]["exam"]
    finally:
        client.cookies.update(cookies)


def prepare(client):
    course_id = create_course(client, "Analisi <b>", "Matematica")
    table_id = create_table(client, course_id, [("100", "Rossi")])
    exam_id = create_exam(client, course_id, "Parte A", table_id=table_id)["exam"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Titolo interno", [variant("Quanto fa $1+1$?", ["due", "tre"], 0)])])
    update_table(client, exam_id, name="Primo scritto", date="2020-01-20", location="Aula A")
    return course_id, table_id, exam_id


def test_nothing_is_public_until_published(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id, exam_id = prepare(client)
    text, solutions = f"/compiti/{exam_id}/testo.pdf", f"/compiti/{exam_id}/soluzioni.pdf"
    listed = lambda: [item for item in portal(client) if item["id"] == course_id]
    assert portal(client, course_id) is None and listed() == [] and portal(client, "x") is None

    # Compito e prova pubblicati, corso no: non si vede ancora nulla.
    assert publish_exam(client, exam_id, text=True)["exam"] == {"textPublished": True, "solutionsPublished": False}
    assert publish_table(client, table_id, published=True)["table"] == {"published": True, "locationPublished": False}
    assert portal(client, course_id) is None and listed() == []
    pages = [f"/compiti/{exam_id}/testo.html", f"/compiti/{exam_id}/soluzioni.html"]
    assert [public(client, path).status_code for path in (text, solutions, *pages)] == [404] * 4
    assert exam_page(client, exam_id) is None and exam_page(client, "x") is None

    assert publish_course(client, course_id, published=True)["course"] == {"published": True}
    summary = {"id": course_id, "name": "Analisi <b>", "academicYear": "2026/2027", "degreeProgram": "Matematica"}
    assert listed() == [summary]
    # Confronto completo: non compare nulla che non sia stato pubblicato, come luogo, docenti e soluzioni.
    exam = {"id": exam_id, "title": "Parte A", "textUrl": text, "solutionsUrl": None, "answersUrl": None}
    table = {"name": "Primo scritto", "date": "2020-01-20", "location": None, "exams": [exam]}
    assert portal(client, course_id) == {**summary, "teacherNames": None, "tables": [table]}
    assert public(client, text).content.startswith(b"%PDF") and public(client, solutions).status_code == 404

    assert exam_page(client, exam_id) == {"course": summary, "tableName": "Primo scritto", "date": "2020-01-20", "exam": exam}
    html = public(client, pages[0])
    assert html.status_code == 200 and "<math" in html.text and "due" in html.text and 'class="correct"' not in html.text
    assert "Titolo interno" not in html.text and "sandbox" in html.headers["content-security-policy"] and "noindex" in html.headers["x-robots-tag"]
    assert public(client, pages[1]).status_code == 404 and public(client, f"/compiti/{exam_id}/testo.txt").status_code in (404, 422)

    publish_table(client, table_id, location=True)
    publish_exam(client, exam_id, solutions=True)
    assert public(client, pages[1]).text.count('class="correct"') == 1
    assert portal(client, course_id)["tables"] == [{**table, "location": "Aula A", "exams": [{**exam, "solutionsUrl": solutions}]}]
    assert public(client, solutions).content.startswith(b"%PDF")
    # I docenti mostrati sono il testo scritto nelle proprietà del corso, non gli utenti che lo gestiscono.
    def rename(names):
        return gql(client, "mutation($i: UpdateCourseInput!) { updateCourse(input: $i) { course { name academicYear degreeProgram teacherNames } errors { code } } }",
                   i={"id": course_id, "name": "Analisi <b>", "academicYear": "2026/27", "degreeProgram": "Matematica", "teacherNames": names})["updateCourse"]
    assert rename(" Ada Rossi, Ugo Bianchi ")["course"] == {"name": "Analisi <b>", "academicYear": "2026/2027", "degreeProgram": "Matematica", "teacherNames": "Ada Rossi, Ugo Bianchi"}
    assert portal(client, course_id)["teacherNames"] == "Ada Rossi, Ugo Bianchi"
    client.cookies.set(COOKIE, other)
    assert rename("Intruso")["errors"] == [{"code": "NOT_FOUND"}]
    client.cookies.set(COOKIE, owner)
    assert rename("  ")["course"]["teacherNames"] is None and portal(client, course_id)["teacherNames"] is None

    # Nascondere la prova nasconde anche i suoi compiti, senza perdere le scelte.
    publish_table(client, table_id, published=False)
    assert portal(client, course_id)["tables"] == [] and public(client, text).status_code == 404
    assert exam_page(client, exam_id) is None and public(client, pages[0]).status_code == 404
    publish_table(client, table_id, published=True)
    assert public(client, text).status_code == 200

    client.cookies.set(COOKIE, other)
    assert [result["errors"][0]["code"] for result in (publish_course(client, course_id, published=False), publish_table(client, table_id, published=False),
                                                       publish_exam(client, exam_id, text=False))] == ["NOT_FOUND"] * 3
    client.cookies.set(COOKIE, owner)


def test_answers_in_the_portal(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id, exam_id = prepare(client)
    publish_course(client, course_id, published=True)
    publish_table(client, table_id, published=True)
    generate(client, exam_id, count=1)
    assert portal(client, course_id)["tables"][0]["exams"] == []
    token = answers_link(client, exam_id, True, confirm=False)["exam"]["answersToken"]
    assert portal(client, course_id)["tables"][0]["exams"][0]["answersUrl"] == f"/r/{token}"
    answers_link(client, exam_id, False)
    assert portal(client, course_id)["tables"][0]["exams"] == []


def test_confirmation_unless_surely_past(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, _, exam_id = prepare(client)
    today = datetime.now(UTC).date()
    for day in (None, today.isoformat(), (today + timedelta(days=30)).isoformat()):
        update_table(client, exam_id, date=day)
        for values in ({"text": True}, {"solutions": True}):
            assert publish_exam(client, exam_id, **values)["errors"][0]["code"] == "CONFIRMATION_REQUIRED"
        assert publish_exam(client, exam_id, confirm=True, text=True)["exam"]["textPublished"] is True
        # Lasciare o nascondere non chiede nulla.
        assert publish_exam(client, exam_id, text=True)["errors"] == []
        assert publish_exam(client, exam_id, text=False)["exam"]["textPublished"] is False
    update_table(client, exam_id, date=(today - timedelta(days=1)).isoformat())
    assert publish_exam(client, exam_id, text=True, solutions=True)["errors"] == []
