"""Portale pubblico su MariaDB: si vede senza login soltanto ciò che un docente ha pubblicato."""
from datetime import UTC, datetime, timedelta

import pytest

from gradient.auth import COOKIE
from test_exams import (add_exercises, answers_link, create_course, create_exam, create_table, generate, gql, save_exercise, update_table,
                        users, variant)  # noqa: F401 (fixture)

pytestmark = pytest.mark.database
PUBLISH = ("mutation($id: ID!, $text: Boolean, $solutions: Boolean, $yes: Boolean!) { setExamPublication(examId: $id, text: $text, solutions: $solutions, confirm: $yes)"
           " { exam { textPublished solutionsPublished } errors { code message } } }")


def publish_course(client, course_id, **values):
    return gql(client, "mutation($id: ID!, $published: Boolean, $teachers: Boolean) { setCoursePublication(courseId: $id, published: $published, teachers: $teachers)"
                       " { course { published teachersPublished } errors { code } } }", id=course_id, **values)["setCoursePublication"]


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


def prepare(client):
    course_id = create_course(client, "Analisi <b>")
    table_id = create_table(client, course_id, [("100", "Rossi")])
    exam_id = create_exam(client, course_id, "Parte A", table_id=table_id)["exam"]["id"]
    add_exercises(client, exam_id, [save_exercise(client, "Titolo interno", [variant("Quanto fa $1+1$?", ["due", "tre"], 0)])])
    update_table(client, exam_id, name="Primo scritto", date="2020-01-20", location="Aula A")
    return course_id, table_id, exam_id


def test_nothing_is_public_until_published(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id, exam_id = prepare(client)
    course, text, solutions = f"/portale/corsi/{course_id}", f"/portale/compiti/{exam_id}/testo.pdf", f"/portale/compiti/{exam_id}/soluzioni.pdf"
    assert public(client, course).status_code == 404 and course_id not in public(client, "/portale").text
    assert public(client, "/portale/corsi/x").status_code == 404

    # Compito e prova pubblicati, corso no: non si vede ancora nulla.
    assert publish_exam(client, exam_id, text=True)["exam"] == {"textPublished": True, "solutionsPublished": False}
    assert publish_table(client, table_id, published=True)["table"] == {"published": True, "locationPublished": False}
    assert [public(client, path).status_code for path in (course, text, solutions)] == [404, 404, 404]

    assert publish_course(client, course_id, published=True)["course"] == {"published": True, "teachersPublished": False}
    listed = public(client, "/portale")
    assert listed.status_code == 200 and course in listed.text and "Analisi &lt;b&gt;" in listed.text
    shown = public(client, course).text
    assert "Primo scritto" in shown and "20.1.2020" in shown and "testo.pdf" in shown
    assert not any(hidden in shown for hidden in ("Aula A", "Docenti", "soluzioni.pdf", "Rossi", "Titolo interno", "<b>"))
    assert public(client, text).content.startswith(b"%PDF") and public(client, solutions).status_code == 404

    publish_table(client, table_id, location=True)
    publish_exam(client, exam_id, solutions=True)
    assert "Aula A" in public(client, course).text and public(client, solutions).content.startswith(b"%PDF")
    # Senza nome dal provider il nome dell'utente è l'email, che non si pubblica.
    publish_course(client, course_id, teachers=True)
    assert "example.invalid" not in public(client, course).text

    # Nascondere la prova nasconde anche i suoi compiti, senza perdere le scelte.
    publish_table(client, table_id, published=False)
    assert "Primo scritto" not in public(client, course).text and public(client, text).status_code == 404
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
    assert "/r/" not in public(client, f"/portale/corsi/{course_id}").text
    token = answers_link(client, exam_id, True, confirm=False)["exam"]["answersToken"]
    assert f"/r/{token}" in public(client, f"/portale/corsi/{course_id}").text
    answers_link(client, exam_id, False)
    assert token not in public(client, f"/portale/corsi/{course_id}").text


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
