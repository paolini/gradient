"""Condivisione delle tabelle con utenti che non sono docenti del corso (MariaDB)."""
import os

import pytest

from gradient.auth import COOKIE
from test_columns import flat
from test_exams import call_errors, create_course, create_table, gql, users  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

COLUMNS = "query($t: ID!) { tableColumns(tableId: $t) { id kind name computed access formula { root } } }"
ROWS = "query($t: ID!) { studentRows(tableId: $t) { id matricola lastName firstName email dsa dis cells { columnId display } } }"
SHARE = "id name readColumns writeColumns members { userId name } invitations { id }"
CREATE_SHARE = f"mutation($t: ID!, $input: TableShareInput!) {{ createTableShare(tableId: $t, input: $input) {{ share {{ {SHARE} }} errors {{ field code message }} }} }}"
UPDATE_SHARE = f"mutation($id: ID!, $input: TableShareInput!) {{ updateTableShare(id: $id, input: $input) {{ share {{ {SHARE} }} errors {{ field code }} }} }}"
INVITE = "mutation($s: ID!) { createShareInvitation(shareId: $s) { token invitation { id } errors { code } } }"
ACCEPT = "mutation($t: String!) { acceptShareInvitation(token: $t) { table { table { id } course { name } } errors { code } } }"
PREVIEW = "query($t: String!) { shareInvitationPreview(token: $t) { table { table { id } } alreadyMember teacher } }"
SET_CELL = "mutation($r: ID!, $c: ID!, $v: String!) { setCell(input: {rowId: $r, columnId: $c, value: $v}) { row { lastName email cells { columnId display } } errors { field code } } }"
SAVE_VIEW = ("mutation($input: SaveViewInput!) { saveTableView(input: $input) { view { id columnOrder matchingRows } errors { field code } } }")


def add_column(client, table_id, kind, name, formula=None):
    result = gql(client, "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id } errors { message } } }",
                 input={"tableId": table_id, "kind": kind, "name": name, "formula": formula})["addColumn"]
    assert result["errors"] == []
    return result["column"]["id"]


def invite(client, share_id):
    result = gql(client, INVITE, s=share_id)["createShareInvitation"]
    assert result["errors"] == []
    return result["token"]


def test_shared_table_shows_and_writes_only_granted_columns(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    gql(client, 'mutation($c: ID!) { updateCourse(input: {id: $c, name: "Analisi", academicYear: "2026/27", teacherNames: "Ada Rossi"}) { errors { code } } }', c=course_id)
    table_id = create_table(client, course_id, [("001", "Rossi"), ("002", "Bianchi")])
    columns = {column["kind"]: column["id"] for column in gql(client, COLUMNS, t=table_id)["tableColumns"]}
    exercise = add_column(client, table_id, "NUMBER", "Es1")
    bonus = add_column(client, table_id, "NUMBER", "Bonus")
    total = add_column(client, table_id, "NUMBER", "Totale", flat(("sum", f"id:{exercise}", f"id:{bonus}")))
    rows = {row["matricola"]: row["id"] for row in gql(client, ROWS, t=table_id)["studentRows"]}
    gql(client, SET_CELL, r=rows["001"], c=bonus, v="2")
    gql(client, SET_CELL, r=rows["002"], c=bonus, v="1")

    # Anagrafiche e calcolate si condividono soltanto in lettura.
    for write, field in ((columns["DSA"], "writeColumns"), (total, "writeColumns")):
        refused = gql(client, CREATE_SHARE, t=table_id, input={"writeColumns": [write]})["createTableShare"]
        assert [error["field"] for error in refused["errors"]] == [field]
    read = [columns["MATRICOLA"], columns["LAST_NAME"], columns["FIRST_NAME"], total]
    share = gql(client, CREATE_SHARE, t=table_id, input={"readColumns": read, "writeColumns": [exercise]})["createTableShare"]["share"]
    assert share["name"] == "Condivisione 1" and share["writeColumns"] == [exercise] and set(share["readColumns"]) == set(read)
    token = invite(client, share["id"])

    # Un docente del corso non accetta l'invito.
    assert gql(client, PREVIEW, t=token)["shareInvitationPreview"]["teacher"] is True
    assert gql(client, ACCEPT, t=token)["acceptShareInvitation"]["errors"] == [{"code": "ALREADY_TEACHER"}]

    client.cookies.set(COOKIE, other)
    assert call_errors(client, COLUMNS, t=table_id) == ["NOT_FOUND"]
    assert gql(client, PREVIEW, t=token)["shareInvitationPreview"] == {"table": {"table": {"id": table_id}}, "alreadyMember": False, "teacher": False}
    assert gql(client, ACCEPT, t=token)["acceptShareInvitation"] == {"table": {"table": {"id": table_id}, "course": {"name": "Analisi"}}, "errors": []}
    assert gql(client, ACCEPT, t=token)["acceptShareInvitation"]["errors"] == [{"code": "NOT_FOUND"}]
    assert [item["table"]["id"] for item in gql(client, "{ sharedTables { table { id } course { id } } }")["sharedTables"]] == [table_id]

    # Del corso non si vede nient'altro, nemmeno l'elenco dei docenti.
    assert gql(client, "{ sharedTables { course { teacherNames } } }")["sharedTables"] == [{"course": {"teacherNames": None}}]
    assert gql(client, "{ courses { id } }")["courses"] == []
    assert call_errors(client, "query($c: ID!) { courseTables(courseId: $c) { id } }", c=course_id) == ["NOT_FOUND"]
    assert call_errors(client, "query($t: ID!) { tableShares(tableId: $t) { id } }", t=table_id) == ["NOT_FOUND"]

    # Soltanto le colonne condivise; la formula non si vede, ma il totale usa anche il bonus nascosto.
    visible = {column["id"]: column for column in gql(client, COLUMNS, t=table_id)["tableColumns"]}
    assert set(visible) == set(read) | {exercise}
    assert visible[exercise]["access"] == "WRITE" and visible[columns["LAST_NAME"]]["access"] == "READ"
    assert visible[total]["computed"] and visible[total]["access"] == "READ" and visible[total]["formula"] is None
    shared_rows = {row["matricola"]: row for row in gql(client, ROWS, t=table_id)["studentRows"]}
    assert shared_rows["001"]["lastName"] == "Rossi" and shared_rows["001"]["email"] is None and shared_rows["001"]["dsa"] is None
    assert shared_rows["001"]["cells"] == []

    written = gql(client, SET_CELL, r=rows["001"], c=exercise, v="10")["setCell"]
    assert written["errors"] == [] and written["row"]["email"] is None
    assert {cell["columnId"]: cell["display"] for cell in written["row"]["cells"]} == {exercise: "10", total: "12"}
    assert gql(client, SET_CELL, r=rows["001"], c=columns["LAST_NAME"], v="Verdi")["setCell"]["errors"] == [{"field": "columnId", "code": "READ_ONLY"}]
    assert gql(client, SET_CELL, r=rows["001"], c=total, v="3")["setCell"]["errors"] == [{"field": "columnId", "code": "READ_ONLY"}]
    assert gql(client, SET_CELL, r=rows["001"], c=bonus, v="3")["setCell"]["errors"] == [{"field": "columnId", "code": "NOT_FOUND"}]
    filled = gql(client, "mutation($input: SetCellsInput!) { setCells(input: $input) { rows { id } errors { code } } }",
                 input={"tableId": table_id, "columnId": exercise, "rowIds": list(rows.values()), "value": "7"})["setCells"]
    assert filled["errors"] == [] and len(filled["rows"]) == 2

    # Righe, colonne e condivisioni restano dei docenti.
    added = gql(client, "mutation($t: ID!) { addStudent(input: {tableId: $t, matricola: \"003\", lastName: \"Neri\"}) { errors { code } } }", t=table_id)
    assert added["addStudent"]["errors"] == [{"code": "NOT_FOUND"}]
    column = gql(client, "mutation($t: ID!) { addColumn(input: {tableId: $t, kind: TEXT, name: \"Mia\"}) { errors { code } } }", t=table_id)
    assert column["addColumn"]["errors"] == [{"code": "NOT_FOUND"}]
    removed = gql(client, "mutation($t: ID!, $r: [ID!]!) { deleteStudents(input: {tableId: $t, rowIds: $r}) { errors { code } } }", t=table_id, r=[rows["001"]])
    assert removed["deleteStudents"]["errors"] == [{"code": "NOT_FOUND"}]
    assert gql(client, INVITE, s=share["id"])["createShareInvitation"]["errors"] == [{"code": "NOT_FOUND"}]

    # Soltanto la vista predefinita, con le colonne visibili: le viste salvate restano dei docenti.
    view = {"tableId": table_id, "name": "Correzione", "columnOrder": [exercise], "hiddenColumns": [], "rowSort": []}
    assert gql(client, SAVE_VIEW, input=view)["saveTableView"]["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    saved = gql(client, SAVE_VIEW, input=view)["saveTableView"]
    assert saved["errors"] == []
    client.cookies.set(COOKIE, other)
    [default] = gql(client, "query($t: ID!) { tableViews(tableId: $t) { id name columnOrder } }", t=table_id)["tableViews"]
    assert default["id"] is None and default["name"] == "" and set(default["columnOrder"]) == set(read) | {exercise}
    assert gql(client, "mutation($v: ID!) { deleteTableView(viewId: $v) { errors { code } } }", v=saved["view"]["id"])["deleteTableView"]["errors"] == [{"code": "NOT_FOUND"}]
    # Il filtro usa soltanto colonne visibili, anche se il totale dipende dal bonus nascosto.
    matches = "query($t: ID!, $f: FormulaInput!) { tableFilterRows(tableId: $t, filter: $f) }"
    assert len(call_errors(client, matches, t=table_id, f=flat(("gt", f"id:{bonus}", "1")))) == 1
    assert gql(client, matches, t=table_id, f=flat(("gt", f"id:{total}", "8.5")))["tableFilterRows"] == [rows["001"]]
    preview = "query($t: ID!, $f: FormulaInput!, $c: ID) { formulaPreview(tableId: $t, formula: $f, rowIds: [], columnId: $c) { error } }"
    assert call_errors(client, preview, t=table_id, f=flat(("sum", f"id:{exercise}", "1")), c=total) == ["NOT_FOUND"]
    assert gql(client, preview, t=table_id, f=flat(("sum", f"id:{exercise}", "1")))["formulaPreview"]["error"] is None

    # Il docente vede le modifiche e, può togliere l'utente.
    client.cookies.set(COOKIE, owner)
    teacher_rows = {row["matricola"]: row for row in gql(client, ROWS, t=table_id)["studentRows"]}
    assert {cell["columnId"]: cell["display"] for cell in teacher_rows["002"]["cells"]}[exercise] == "7"
    shares = gql(client, f"query($t: ID!) {{ tableShares(tableId: $t) {{ {SHARE} }} }}", t=table_id)["tableShares"]
    [member] = shares[0]["members"]
    removed = gql(client, f"mutation($s: ID!, $u: ID!) {{ removeShareMember(shareId: $s, userId: $u) {{ share {{ {SHARE} }} errors {{ code }} }} }}",
                  s=share["id"], u=member["userId"])["removeShareMember"]
    assert removed["errors"] == [] and removed["share"]["members"] == []

    client.cookies.set(COOKIE, other)
    assert call_errors(client, ROWS, t=table_id) == ["NOT_FOUND"]
    assert gql(client, "{ sharedTables { table { id } } }")["sharedTables"] == []


def test_union_of_shares_leave_and_browser_only_management(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    table_id = create_table(client, course_id, [("001", "Rossi")])
    first = add_column(client, table_id, "NUMBER", "Es1")
    second = add_column(client, table_id, "NUMBER", "Es2")
    reader = gql(client, CREATE_SHARE, t=table_id, input={"name": " Colleghi ", "readColumns": [first, second]})["createTableShare"]["share"]
    writer = gql(client, CREATE_SHARE, t=table_id, input={"writeColumns": [second]})["createTableShare"]["share"]
    assert reader["name"] == "Colleghi" and writer["name"] == "Condivisione 2"
    renamed = gql(client, UPDATE_SHARE, id=writer["id"], input={"name": "", "readColumns": [first], "writeColumns": [second]})["updateTableShare"]["share"]
    assert renamed["name"] == "Condivisione 2" and renamed["readColumns"] == [first] and renamed["writeColumns"] == [second]
    tokens = [invite(client, reader["id"]), invite(client, writer["id"])]

    # Un token API non gestisce le condivisioni.
    secret = gql(client, 'mutation { createApiToken(input: {name: "prova"}) { secret } }')["createApiToken"]["secret"]
    response = client.post("/graphql", headers={"Authorization": f"Bearer {secret}", "Cookie": ""},
                           json={"query": INVITE, "variables": {"s": reader["id"]}}).json()
    assert response["errors"][0]["extensions"]["code"] == "SESSION_REQUIRED"

    client.cookies.set(COOKIE, other)
    for token in tokens:
        assert gql(client, ACCEPT, t=token)["acceptShareInvitation"]["errors"] == []
    # Unione dei permessi: Es2 è in scrittura grazie alla seconda condivisione.
    access = {column["id"]: column["access"] for column in gql(client, COLUMNS, t=table_id)["tableColumns"]}
    assert access == {first: "READ", second: "WRITE"}
    [row] = gql(client, ROWS, t=table_id)["studentRows"]
    assert row["matricola"] is None and row["lastName"] is None
    assert gql(client, SET_CELL, r=row["id"], c=second, v="4")["setCell"]["errors"] == []

    left = gql(client, "mutation($t: ID!) { leaveSharedTable(tableId: $t) { table { table { id } } errors { code } } }", t=table_id)["leaveSharedTable"]
    assert left == {"table": {"table": {"id": table_id}}, "errors": []}
    assert call_errors(client, COLUMNS, t=table_id) == ["NOT_FOUND"]

    client.cookies.set(COOKIE, owner)
    deleted = gql(client, "mutation($id: ID!) { deleteTableShare(id: $id) { id errors { code } } }", id=reader["id"])["deleteTableShare"]
    assert deleted == {"id": reader["id"], "errors": []}
    assert [share["id"] for share in gql(client, "query($t: ID!) { tableShares(tableId: $t) { id } }", t=table_id)["tableShares"]] == [writer["id"]]


def test_view_pdf_access(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    table_id = create_table(client, create_course(client), [("001", "Rossi")])
    content = {"title": "Primo scritto", "columns": [{}], "header": [[{"text": "Cognome"}]], "rows": [[{"text": "Rossi"}]]}
    headers = {"X-Gradient-Request": "1"}
    url = f"/tables/{table_id}/pdf"
    response = client.post(url, json=content, headers=headers)
    assert response.status_code == 200 and response.content.startswith(b"%PDF") and response.headers["cache-control"] == "no-store"
    assert client.post(url, json=content, headers={"X-Gradient-Request": "0"}).status_code == 403
    assert client.post(url, json={**content, "rows": [[]]}, headers=headers).status_code == 422
    last_name = next(column["id"] for column in gql(client, COLUMNS, t=table_id)["tableColumns"] if column["kind"] == "LAST_NAME")
    share = gql(client, CREATE_SHARE, t=table_id, input={"readColumns": [last_name]})["createTableShare"]["share"]
    token = invite(client, share["id"])
    client.cookies.set(COOKIE, other)
    assert client.post(url, json=content, headers=headers).status_code == 404
    assert gql(client, ACCEPT, t=token)["acceptShareInvitation"]["errors"] == []
    assert client.post(url, json=content, headers=headers).status_code == 200
    client.cookies.clear()
    assert client.post(url, json=content, headers=headers).status_code == 401
