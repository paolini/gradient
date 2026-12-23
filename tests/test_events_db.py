"""Avvisi in tempo reale su MariaDB: pubblicazione al commit e accesso alla route."""
import os

import pytest

from gradient.auth import COOKIE
from gradient.changes import broker
from test_exams import create_course, create_exam, create_table, gql, users  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

OWN, OTHER = "scheda-prova-1", "scheda-prova-2"


def from_client(client, document, **variables):
    """Richiesta GraphQL di una scheda del browser, che non riceve gli avvisi delle proprie modifiche."""
    response = client.post("/graphql", json={"query": document, "variables": variables}, headers={"X-Gradient-Client": OWN})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_changes_published_on_commit(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id)
    add = "mutation($t: ID!) { addStudent(input: {tableId: $t, matricola: \"123\", lastName: \"Rossi\", firstName: \"Anna\"}) { row { id } errors { code } } }"

    with broker.subscribe(f"table:{table_id}", OWN) as own, broker.subscribe(f"table:{table_id}", OTHER) as other, \
            broker.subscribe("table:altra", None) as unrelated:
        row_id = from_client(client, add, t=table_id)["addStudent"]["row"]["id"]
        assert other.changed.is_set() and not own.changed.is_set() and not unrelated.changed.is_set()
        other.changed.clear()
        # Una modifica non riuscita (matricola duplicata) non avvisa nessuno.
        assert from_client(client, add, t=table_id)["addStudent"]["errors"]
        assert not other.changed.is_set()
        # Le celle risalgono alla tabella tramite la riga.
        column_id = gql(client, "mutation($t: ID!) { addColumn(input: {tableId: $t, kind: TEXT, name: \"Note\"}) { column { id } } }",
                        t=table_id)["addColumn"]["column"]["id"]
        other.changed.clear()
        gql(client, "mutation($r: ID!, $c: ID!) { setCell(input: {rowId: $r, columnId: $c, value: \"ok\"}) { errors { code } } }",
            r=row_id, c=column_id)
        assert other.changed.is_set() and own.changed.is_set()
        other.changed.clear()
        # Le viste sono comuni ai docenti.
        gql(client, "mutation($t: ID!) { saveTableView(input: {tableId: $t, name: \"Voti\", columnOrder: [], hiddenColumns: [], rowSort: []}) { errors { code } } }",
            t=table_id)
        assert other.changed.is_set()

    exam_id = create_exam(client, course_id)["exam"]["id"]
    with broker.subscribe(f"exam:{exam_id}", OTHER) as other:
        gql(client, "mutation($input: UpdateExamInput!) { updateExam(input: $input) { errors { code } } }",
            input={"id": exam_id, "title": "Secondo scritto", "pointsCorrect": "1", "pointsWrong": "0", "pointsBlank": "0"})
        assert other.changed.is_set()


def test_event_route_access(users):
    client, owner, stranger = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id)
    exam_id = create_exam(client, course_id)["exam"]["id"]
    assert client.get(f"/events/tables/{table_id}", headers={"Origin": "https://altro.example"}).status_code == 403
    assert client.get("/events/tables/non-valido").status_code == 404
    client.cookies.set(COOKIE, stranger)
    assert client.get(f"/events/tables/{table_id}").status_code == 404
    assert client.get(f"/events/exams/{exam_id}").status_code == 404
    client.cookies.clear()
    assert client.get(f"/events/exams/{exam_id}").status_code == 401
