import base64
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from gradient.app import create_app
from gradient.auth import COOKIE, save_login
from gradient.services import digest
from gradient.models import Cell, Course, CourseTeacher, CourseTable, LoginSession, StudentRow, TableColumn, TableView, User, UserIdentity, HistoryEntry

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

ROW = "id matricola firstName lastName dsa dis cells { columnId display flag gradeBase gradeModifier text }"
COLUMN = "id kind name grade { maximum allowAboveMaximum allowNegative passThreshold modifiers }"


def gql(client, document, **variables):
    response = client.post("/graphql", json={"query": document, "variables": variables})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    return body["data"]


@pytest.fixture
def users():
    """Due utenti reali con sessione; i dati creati vengono rimossi al termine."""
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
                await session.execute(delete(CourseTable).where(CourseTable.course_id.in_(courses)))
                await session.execute(delete(HistoryEntry).where(HistoryEntry.course_id.in_(courses)))
                await session.execute(delete(Course).where(Course.id.in_(courses)))
                await session.execute(delete(LoginSession).where(LoginSession.user_id.in_(ids)))
                await session.execute(delete(User).where(User.id.in_(ids)))
        try:
            yield client, client.portal.call(create, "google"), client.portal.call(create, "unipi")
        finally:
            client.portal.call(cleanup)


def setup_table(client):
    course_id = gql(client, 'mutation { createCourse(input: {name: "Colonne", academicYear: "2026/27"}) { course { id } } }')["createCourse"]["course"]["id"]
    table_id = gql(client, "mutation($id: ID!) { createTable(input: {courseId: $id, name: \"Compitino\"}) { table { id } } }", id=course_id)["createTable"]["table"]["id"]
    return course_id, table_id


def columns(client, table_id):
    return gql(client, f"query($id: ID!) {{ tableColumns(tableId: $id) {{ {COLUMN} }} }}", id=table_id)["tableColumns"]


def add_column(client, table_id, kind, name, grade=None):
    return gql(client, f"mutation($input: AddColumnInput!) {{ addColumn(input: $input) {{ column {{ {COLUMN} }} errors {{ field code message }} }} }}",
               input={"tableId": table_id, "kind": kind, "name": name, "grade": grade})["addColumn"]


def set_cell(client, row_id, column_id, value):
    return gql(client, f"mutation($input: SetCellInput!) {{ setCell(input: $input) {{ row {{ {ROW} }} errors {{ field code message }} }} }}",
               input={"rowId": row_id, "columnId": column_id, "value": value})["setCell"]


def add_student(client, table_id, matricola):
    return gql(client, f"mutation($id: ID!, $m: String) {{ addStudent(input: {{tableId: $id, matricola: $m, lastName: \"Rossi\"}}) {{ row {{ {ROW} }} }} }}",
               id=table_id, m=matricola)["addStudent"]["row"]


def count_cells(client, column_id):
    async def run():
        async with client.app.state.store.database.sessions() as session:
            return await session.scalar(select(func.count()).select_from(Cell).where(Cell.column_id == column_id))
    return client.portal.call(run)


def test_new_tables_have_builtin_columns(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    assert [column["kind"] for column in columns(client, table_id)] == ["MATRICOLA", "LAST_NAME", "FIRST_NAME", "EMAIL", "DSA", "DIS"]
    course_id = gql(client, '{ courses { id } }')["courses"][0]["id"]
    content = base64.b64encode(Path("examples/unipi-iscritti.csv").read_bytes()).decode("ascii")
    imported = gql(client, "mutation($input: ImportCsvInput!) { importCsvTable(input: $input) { table { id } } }",
                   input={"table": {"courseId": course_id, "name": "Import"}, "file": {"contentBase64": content}})["importCsvTable"]["table"]["id"]
    assert len(columns(client, imported)) == 6


def test_custom_columns_and_cells(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    present = add_column(client, table_id, "FLAG", "Presente")["column"]
    grade = add_column(client, table_id, "GRADE", "Voto", {"maximum": "30", "modifiers": ["+", "-", "L"], "passThreshold": "18"})["column"]
    exercise = add_column(client, table_id, "GRADE", "Es1", {"maximum": "4"})["column"]
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    assert grade["grade"] == {"maximum": "30", "allowAboveMaximum": False, "allowNegative": False, "passThreshold": "18", "modifiers": ["+", "-", "L"]}
    assert add_column(client, table_id, "TEXT", "voto")["errors"][0]["code"] == "DUPLICATE_NAME"
    assert add_column(client, table_id, "MATRICOLA", "Altra")["errors"][0]["field"] == "kind"

    row = add_student(client, table_id, "001")
    assert row["cells"] == []
    result = set_cell(client, row["id"], grade["id"], "30 e lode")
    assert result["row"]["cells"][0]["display"] == "30L"
    assert result["row"]["cells"][0]["gradeBase"] == "30"
    assert result["row"]["cells"][0]["gradeModifier"] == "L"
    assert set_cell(client, row["id"], present["id"], "no")["row"]["cells"]
    assert set_cell(client, row["id"], note["id"], "  ritirato a metà  ")["errors"] == []
    assert set_cell(client, row["id"], exercise["id"], "3,5")["errors"] == []
    for value, code in [("4+", "INVALID_INPUT"), ("4,5", "INVALID_INPUT")]:
        assert set_cell(client, row["id"], exercise["id"], value)["errors"][0]["code"] == code

    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    cells = {cell["columnId"]: cell for cell in rows[0]["cells"]}
    assert cells[present["id"]]["flag"] is False and cells[present["id"]]["display"] == "no"
    assert cells[note["id"]]["text"] == "ritirato a metà"
    assert cells[exercise["id"]]["display"] == "3,5"

    # Svuotare una cella la elimina: il vuoto non è memorizzato.
    assert count_cells(client, present["id"]) == 1
    assert set_cell(client, row["id"], present["id"], "")["errors"] == []
    assert count_cells(client, present["id"]) == 0
    assert set_cell(client, row["id"], note["id"], "   ")["errors"] == []
    assert count_cells(client, note["id"]) == 0


def test_builtin_cells_update_row_fields(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    by_kind = {column["kind"]: column["id"] for column in columns(client, table_id)}
    first = add_student(client, table_id, "001")
    second = add_student(client, table_id, None)
    assert set_cell(client, second["id"], by_kind["MATRICOLA"], "001")["errors"][0]["code"] == "DUPLICATE_MATRICOLA"
    assert set_cell(client, second["id"], by_kind["MATRICOLA"], " 002 ")["row"]["matricola"] == "002"
    assert set_cell(client, first["id"], by_kind["MATRICOLA"], "")["row"]["matricola"] is None
    assert set_cell(client, first["id"], by_kind["FIRST_NAME"], "Ada")["row"]["firstName"] == "Ada"
    assert set_cell(client, first["id"], by_kind["DSA"], "sì")["row"]["dsa"] is True
    assert set_cell(client, first["id"], by_kind["DSA"], "")["row"]["dsa"] is False


def test_grade_configuration_respects_existing_values(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    grade = add_column(client, table_id, "GRADE", "Orale", {"modifiers": ["+"]})["column"]
    row = add_student(client, table_id, "001")
    set_cell(client, row["id"], grade["id"], "7+")
    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { name grade { modifiers } } errors { code } } }"
    result = gql(client, update, input={"columnId": grade["id"], "grade": {"modifiers": []}})["updateColumn"]
    assert result["errors"][0]["code"] == "INVALID_EXISTING_VALUES"
    result = gql(client, update, input={"columnId": grade["id"], "name": "Orale finale"})["updateColumn"]
    assert result["column"]["name"] == "Orale finale"


def test_number_columns_switch_with_grade(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    count = add_column(client, table_id, "NUMBER", "Esatte")["column"]
    assert count["grade"] is None
    first, second = add_student(client, table_id, "001"), add_student(client, table_id, "002")
    assert set_cell(client, first["id"], count["id"], "3,5")["row"]["cells"][0]["display"] == "3,5"
    assert set_cell(client, second["id"], count["id"], "-2")["errors"] == []
    for value in ("4+", "30 e lode", "tre"):
        assert set_cell(client, first["id"], count["id"], value)["errors"][0]["code"] == "INVALID_INPUT"

    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { kind grade { maximum allowNegative modifiers } } errors { field code } } }"
    # Da numero a voto: senza scala, con i negativi ammessi perché ce n'è uno.
    grade = gql(client, update, input={"columnId": count["id"], "kind": "GRADE"})["updateColumn"]["column"]
    assert grade == {"kind": "GRADE", "grade": {"maximum": None, "allowNegative": True, "modifiers": []}}
    gql(client, update, input={"columnId": count["id"], "grade": {"allowNegative": True, "modifiers": ["+"]}})
    assert set_cell(client, first["id"], count["id"], "3+")["errors"] == []
    # Da voto a numero soltanto senza modificatori.
    refused = gql(client, update, input={"columnId": count["id"], "kind": "NUMBER"})["updateColumn"]["errors"]
    assert refused == [{"field": "kind", "code": "INVALID_EXISTING_VALUES"}]
    set_cell(client, first["id"], count["id"], "3")
    assert gql(client, update, input={"columnId": count["id"], "kind": "NUMBER"})["updateColumn"]["column"] == {"kind": "NUMBER", "grade": None}
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    assert sorted(row["cells"][0]["display"] for row in rows) == ["-2", "3"]
    flag = add_column(client, table_id, "FLAG", "Presente")["column"]
    assert gql(client, update, input={"columnId": flag["id"], "kind": "TEXT"})["updateColumn"]["errors"][0]["field"] == "kind"


def test_number_and_text_columns_convert_with_confirmation(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    grade = add_column(client, table_id, "GRADE", "Orale", {"maximum": "30", "passThreshold": "18", "modifiers": ["+", "L"]})["column"]
    count = add_column(client, table_id, "NUMBER", "Esatte")["column"]
    rows = [add_student(client, table_id, matricola)["id"] for matricola in ("001", "002", "003")]
    for row, value in zip(rows, ("28+", "30L", "17,5")):
        set_cell(client, row, grade["id"], value)
    for row, value in zip(rows, ("3,25", "-2", "")):
        set_cell(client, row, count["id"], value)
    update = ("mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { kind grade { maximum passThreshold allowNegative modifiers } } "
              "errors { field code message } } }")

    def texts(column_id):
        data = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
        found = {row["id"]: cell for row in data for cell in row["cells"] if cell["columnId"] == column_id}
        return [found[row]["text"] if row in found else None for row in rows]

    # Da numero a testo non si perde nulla: punto decimale, nessuna conferma.
    assert gql(client, update, input={"columnId": count["id"], "kind": "CODE"})["updateColumn"]["column"]["kind"] == "CODE"
    assert texts(count["id"]) == ["3.25", "-2", None]
    # E all'indietro si ritrovano i numeri.
    assert gql(client, update, input={"columnId": count["id"], "kind": "NUMBER"})["updateColumn"]["errors"] == []
    assert count_cells(client, count["id"]) == 2

    # Una colonna calcolata diventa testo fissando il risultato, arrotondato a quattro decimali.
    add = "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id } errors { message } } }"
    thirds = {"root": 0, "nodes": [{"function": "product", "args": [1, 2]}, {"column": count["id"]}, {"function": "inv", "args": [3]}, {"number": "3"}]}
    third = gql(client, add, input={"tableId": table_id, "kind": "NUMBER", "name": "Terzo", "formula": thirds})["addColumn"]["column"]
    refused = gql(client, update, input={"columnId": third["id"], "kind": "TEXT"})["updateColumn"]["errors"][0]
    assert refused["code"] == "CONFIRMATION_REQUIRED" and "formula" in refused["message"] and "2 valori sono arrotondati" in refused["message"]
    assert gql(client, update, input={"columnId": third["id"], "kind": "TEXT", "confirm": True})["updateColumn"]["errors"] == []
    assert texts(third["id"]) == ["1.0833", "-0.6667", None]
    assert gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code } } }", id=count["id"])["deleteColumn"]["errors"] == []

    # Da voto a testo la scala si perde: serve la conferma, e senza non cambia nulla.
    refused = gql(client, update, input={"columnId": grade["id"], "kind": "TEXT"})["updateColumn"]
    assert refused["errors"][0]["code"] == "CONFIRMATION_REQUIRED" and "massimo" in refused["errors"][0]["message"]
    assert texts(grade["id"]) == [None, None, None]
    assert gql(client, update, input={"columnId": grade["id"], "kind": "TEXT", "confirm": True})["updateColumn"]["errors"] == []
    assert texts(grade["id"]) == ["28+", "30L", "17.5"]

    # Da testo a voto: i valori non validi si cancellano e le scritture diverse cambiano, con conferma.
    set_cell(client, rows[2], grade["id"], "assente")
    refused = gql(client, update, input={"columnId": grade["id"], "kind": "GRADE"})["updateColumn"]["errors"][0]
    assert refused["code"] == "CONFIRMATION_REQUIRED" and "«assente»" in refused["message"]
    set_cell(client, rows[2], grade["id"], "30 e lode")
    refused = gql(client, update, input={"columnId": grade["id"], "kind": "GRADE"})["updateColumn"]["errors"][0]
    assert "«30 e lode» diventa «30L»" in refused["message"]
    set_cell(client, rows[2], grade["id"], "-1")
    converted = gql(client, update, input={"columnId": grade["id"], "kind": "GRADE"})["updateColumn"]
    assert converted["errors"] == []
    assert converted["column"]["grade"] == {"maximum": None, "passThreshold": None, "allowNegative": True, "modifiers": ["+", "L"]}

    # Una colonna testo usata come testo da una formula non diventa numero se la formula non lo accetta più.
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    nodes = [{"function": "contains", "args": [1, 2]}, {"column": note["id"]}, {"text": "ok"}]
    gql(client, add, input={"tableId": table_id, "kind": "FLAG", "name": "Ok", "formula": {"root": 0, "nodes": nodes}})
    assert gql(client, update, input={"columnId": note["id"], "kind": "NUMBER"})["updateColumn"]["errors"][0]["code"] == "IN_USE"


FORMULA_COLUMN = "id kind name grade { maximum passThreshold } formula { root nodes { column number function args } }"


def flat(tree):
    """Lista piatta del contratto da un albero scritto come tuple: ("sum", a, b), colonna "id:…", numero "1"."""
    nodes = []

    def add(node):
        index = len(nodes)
        nodes.append(None)
        if isinstance(node, tuple):
            nodes[index] = {"function": node[0], "args": [add(arg) for arg in node[1:]]}
        elif node.startswith("id:"):
            nodes[index] = {"column": node[3:]}
        elif node.startswith("text:"):
            nodes[index] = {"text": node[5:]}
        elif node in ("sì", "no"):
            nodes[index] = {"boolean": node == "sì"}
        else:
            nodes[index] = {"number": node}
        return index

    return {"root": add(tree), "nodes": nodes}


def test_computed_columns(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    first = add_column(client, table_id, "GRADE", "Es|1", {"modifiers": ["+", "-"]})["column"]
    second = add_column(client, table_id, "NUMBER", "Es|2")["column"]
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    add = f"mutation($input: AddColumnInput!) {{ addColumn(input: $input) {{ column {{ {FORMULA_COLUMN} }} errors {{ field code message }} }} }}"
    update = f"mutation($input: UpdateColumnInput!) {{ updateColumn(input: $input) {{ column {{ {FORMULA_COLUMN} }} errors {{ field code message }} }} }}"
    total_formula = flat(("sum", f"id:{first['id']}", f"id:{second['id']}"))
    total = gql(client, add, input={"tableId": table_id, "kind": "GRADE", "name": "Totale", "formula": total_formula,
                                    "grade": {"maximum": "30", "passThreshold": "18"}})["addColumn"]
    assert total["errors"] == [] and total["column"]["formula"]["nodes"][0]["function"] == "sum"
    total = total["column"]
    assert total["grade"] == {"maximum": "30", "passThreshold": "18"}

    # Formule non valide, o su colonne che non possono essere calcolate.
    wrong = gql(client, add, input={"tableId": table_id, "kind": "GRADE", "name": "Errata", "formula": flat(("sum", f"id:{first['id']}", f"id:{note['id']}"))})["addColumn"]
    assert wrong["errors"][0]["field"] == "formula" and "Note" in wrong["errors"][0]["message"]
    text_formula = gql(client, add, input={"tableId": table_id, "kind": "TEXT", "name": "Errata", "formula": total_formula})["addColumn"]
    assert text_formula["errors"][0]["field"] == "formula"
    broken = gql(client, add, input={"tableId": table_id, "kind": "NUMBER", "name": "Errata", "formula": {"root": 0, "nodes": [{"number": "1", "column": first["id"]}]}})["addColumn"]
    assert broken["errors"][0]["field"] == "formula"

    # Il valore si calcola alla lettura e torna con la riga modificata; un vuoto rende vuoto il risultato.
    row = add_student(client, table_id, "001")
    assert set_cell(client, row["id"], first["id"], "7+")["row"]["cells"] == [
        {"columnId": first["id"], "display": "7+", "flag": None, "gradeBase": "7", "gradeModifier": "+", "text": None}]
    cells = {cell["columnId"]: cell for cell in set_cell(client, row["id"], second["id"], "3")["row"]["cells"]}
    assert cells[total["id"]]["display"] == "10,33" and cells[total["id"]]["gradeBase"] == "10.333333333333"
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    assert any(cell["columnId"] == total["id"] for cell in rows[0]["cells"])
    assert set_cell(client, row["id"], total["id"], "5")["errors"][0]["field"] == "value"

    # Rinominare una colonna usata non cambia la formula; eliminarla è rifiutato.
    gql(client, update, input={"columnId": first["id"], "name": "Esercizio|1"})
    assert gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code message } } }", id=second["id"])["deleteColumn"]["errors"][0]["code"] == "IN_USE"

    # Nuova formula, cambio di tipo e di scala conservano la formula; i cicli sono rifiutati.
    double = gql(client, add, input={"tableId": table_id, "kind": "NUMBER", "name": "Doppio",
                                     "formula": flat(("product", f"id:{total['id']}", "2"))})["addColumn"]["column"]
    cycle = gql(client, update, input={"columnId": total["id"], "formula": flat(("sum", f"id:{first['id']}", f"id:{double['id']}"))})["updateColumn"]
    assert "ciclo" in cycle["errors"][0]["message"]
    changed = gql(client, update, input={"columnId": total["id"], "formula": flat(("round", ("sum", f"id:{first['id']}", f"id:{second['id']}"), "0"))})["updateColumn"]
    assert changed["errors"] == []
    assert gql(client, update, input={"columnId": total["id"], "grade": {"maximum": "33"}})["updateColumn"]["column"]["formula"] is not None
    assert gql(client, update, input={"columnId": total["id"], "kind": "NUMBER"})["updateColumn"]["column"]["formula"] is not None
    assert gql(client, update, input={"columnId": second["id"], "formula": total_formula})["updateColumn"]["errors"][0]["field"] == "formula"
    cells = {cell["columnId"]: cell["display"] for cell in gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"][0]["cells"]}
    assert (cells[total["id"]], cells[double["id"]]) == ("10", "20")

    # Anteprima senza salvare.
    preview = "query($t: ID!, $f: FormulaInput!, $r: [ID!]!, $c: ID) { formulaPreview(tableId: $t, formula: $f, rowIds: $r, columnId: $c) { values { rowId display } error } }"
    result = gql(client, preview, t=table_id, f=flat(("product", f"id:{first['id']}", ("inv", "0"))), r=[row["id"]], c=None)["formulaPreview"]
    assert result == {"values": [{"rowId": row["id"], "display": None}], "error": None}
    result = gql(client, preview, t=table_id, f=flat(("sum", f"id:{double['id']}", "1")), r=[row["id"]], c=total["id"])["formulaPreview"]
    assert result["values"] == [] and "ciclo" in result["error"]
    functions = gql(client, "{ formulaFunctions { key label minArgs maxArgs argLabels } }")["formulaFunctions"]
    assert {"key": "round", "label": "Arrotonda", "minArgs": 2, "maxArgs": 2, "argLabels": ["valore", "decimali"]} in functions


def test_computed_flags_and_view_filters(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]
    group = add_column(client, table_id, "CODE", "Gruppo")["column"]
    by_kind = {column["kind"]: column["id"] for column in columns(client, table_id)}
    add = f"mutation($input: AddColumnInput!) {{ addColumn(input: $input) {{ column {{ {FORMULA_COLUMN} }} errors {{ field code message }} }} }}"
    failing = gql(client, add, input={"tableId": table_id, "kind": "FLAG", "name": "Insufficiente",
                                      "formula": flat(("lt", f"id:{grade['id']}", "18"))})["addColumn"]
    assert failing["errors"] == []
    failing = failing["column"]
    wrong = gql(client, add, input={"tableId": table_id, "kind": "FLAG", "name": "Errata", "formula": flat(("sum", f"id:{grade['id']}", "1"))})["addColumn"]
    assert "serve un sì/no" in wrong["errors"][0]["message"]

    rows = {}
    for matricola, value, team in (("001", "15", "A"), ("002", "27", "b"), ("003", None, "B")):
        row = add_student(client, table_id, matricola)
        if value:
            set_cell(client, row["id"], grade["id"], value)
        result = set_cell(client, row["id"], group["id"], team)["row"]
        rows[matricola] = result
    flags = {matricola: next((cell["display"] for cell in row["cells"] if cell["columnId"] == failing["id"]), None) for matricola, row in rows.items()}
    assert flags == {"001": "sì", "002": "no", "003": None}

    # Filtro della vista: formula sì/no valutata dal server; vuoto e no escludono la riga.
    order = [column["id"] for column in columns(client, table_id)]
    view_fields = "id filter { root nodes { column number boolean text function args } } matchingRows"
    save = f"mutation($input: SaveViewInput!) {{ saveTableView(input: $input) {{ view {{ {view_fields} }} errors {{ field message }} }} }}"
    def save_filter(tree, view_id=None):
        return gql(client, save, input={"tableId": table_id, "viewId": view_id, "name": "Filtrata", "columnOrder": order, "hiddenColumns": [],
                                        "rowSort": [], **({"filter": flat(tree)} if tree else {})})["saveTableView"]
    team_b = save_filter(("text_eq", f"id:{group['id']}", "text:B"))
    assert team_b["errors"] == [] and set(team_b["view"]["matchingRows"]) == {rows["002"]["id"], rows["003"]["id"]}
    view_id = team_b["view"]["id"]
    # Con E e O rigorosi i vuoti si gestiscono con Se, che valuta soltanto il ramo scelto.
    assert save_filter(("or", f"id:{failing['id']}", ("is_empty", f"id:{grade['id']}")), view_id)["view"]["matchingRows"] == [rows["001"]["id"]]
    insufficient = save_filter(("if", ("is_empty", f"id:{grade['id']}"), "sì", f"id:{failing['id']}"), view_id)["view"]
    assert set(insufficient["matchingRows"]) == {rows["001"]["id"], rows["003"]["id"]}
    dsa = save_filter(("not", f"id:{by_kind['DSA']}"), view_id)["view"]
    assert len(dsa["matchingRows"]) == 3
    assert "serve un sì/no" in save_filter(("sum", f"id:{grade['id']}", "1"), view_id)["errors"][0]["message"]
    views = gql(client, f"query($id: ID!) {{ tableViews(tableId: $id) {{ {view_fields} }} }}", id=table_id)["tableViews"]
    assert views[0]["filter"] is None
    assert len(views[1]["matchingRows"]) == 3 and views[1]["filter"]["nodes"][0]["function"] == "not"
    cleared = save_filter(None, view_id)["view"]
    assert cleared["filter"] is None and cleared["matchingRows"] is None

    # Filtro non salvato in una vista.
    matches = "query($t: ID!, $f: FormulaInput!) { tableFilterRows(tableId: $t, filter: $f) }"
    unsaved = gql(client, matches, t=table_id, f=flat(("text_eq", f"id:{group['id']}", "text:B")))["tableFilterRows"]
    assert set(unsaved) == {rows["002"]["id"], rows["003"]["id"]}
    wrong = client.post("/graphql", json={"query": matches, "variables": {"t": table_id, "f": flat(("sum", f"id:{grade['id']}", "1"))}}).json()
    assert wrong["errors"][0]["extensions"]["field"] == "formula"

    # Un filtro che usa una colonna eliminata si ignora.
    save_filter(("text_eq", f"id:{group['id']}", "text:B"), view_id)
    gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code } } }", id=group["id"])
    views = gql(client, f"query($id: ID!) {{ tableViews(tableId: $id) {{ {view_fields} }} }}", id=table_id)["tableViews"]
    assert views[1]["filter"] is None and views[1]["matchingRows"] is None

    preview = "query($t: ID!, $f: FormulaInput!, $r: [ID!]!) { formulaPreview(tableId: $t, formula: $f, rowIds: $r, type: BOOLEAN) { values { rowId display } error matchCount } }"
    result = gql(client, preview, t=table_id, f=flat(("ge", f"id:{grade['id']}", "18")), r=[rows["002"]["id"]])["formulaPreview"]
    assert result == {"values": [{"rowId": rows["002"]["id"], "display": "sì"}], "error": None, "matchCount": 1}


def test_code_columns_switch_with_text(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    answers = add_column(client, table_id, "CODE", "Risposte")["column"]
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]
    row = add_student(client, table_id, "001")
    assert set_cell(client, row["id"], answers["id"], " AB-D  C ")["row"]["cells"][0]["text"] == "AB-D  C"
    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { kind } errors { field } } }"
    # Testo e codice si scambiano senza toccare le celle; verso voto serve la conferma, perché il testo non è un voto.
    assert gql(client, update, input={"columnId": answers["id"], "kind": "TEXT"})["updateColumn"]["column"]["kind"] == "TEXT"
    assert gql(client, update, input={"columnId": answers["id"], "kind": "CODE"})["updateColumn"]["column"]["kind"] == "CODE"
    assert gql(client, update, input={"columnId": answers["id"], "kind": "GRADE"})["updateColumn"]["errors"] == [{"field": "kind"}]
    assert gql(client, update, input={"columnId": grade["id"], "kind": "FLAG"})["updateColumn"]["errors"] == [{"field": "kind"}]
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    assert rows[0]["cells"][0]["text"] == "AB-D  C"


def test_delete_column_removes_cells_but_not_builtins(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    row = add_student(client, table_id, "001")
    set_cell(client, row["id"], note["id"], "x")
    remove = "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { field } } }"
    builtin = columns(client, table_id)[0]["id"]
    assert gql(client, remove, id=builtin)["deleteColumn"]["errors"]
    assert gql(client, remove, id=note["id"])["deleteColumn"]["errors"] == []
    assert count_cells(client, note["id"]) == 0
    assert len(columns(client, table_id)) == 6


VIEW = "id name columnOrder hiddenColumns uncoloredColumns rowSort { columnId descending }"
VIEWS = f"query($id: ID!) {{ tableViews(tableId: $id) {{ {VIEW} }} }}"
SAVE = f"mutation($input: SaveViewInput!) {{ saveTableView(input: $input) {{ view {{ {VIEW} }} errors {{ field code }} }} }}"


def save_view(client, table_id, name, order, view_id=None, hidden=(), sort=(), uncolored=None):
    extra = {} if uncolored is None else {"uncoloredColumns": list(uncolored)}
    return gql(client, SAVE, input={"tableId": table_id, "viewId": view_id, "name": name, "columnOrder": order,
                                     "hiddenColumns": list(hidden), "rowSort": list(sort), **extra})["saveTableView"]


def test_view_uncolored_columns(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]["id"]
    order = [column["id"] for column in columns(client, table_id)]
    # Colori dei voti disattivati per colonna nella vista; senza il campo la vista li riattiva tutti.
    plain = save_view(client, table_id, "Senza colori", order, uncolored=[grade])["view"]
    assert plain["uncoloredColumns"] == [grade]
    assert gql(client, VIEWS, id=table_id)["tableViews"][1]["uncoloredColumns"] == [grade]
    assert save_view(client, table_id, "Senza colori", order, view_id=plain["id"])["view"]["uncoloredColumns"] == []
    assert save_view(client, table_id, "Errata", order, uncolored=[str(uuid4())])["errors"][0]["code"] == "NOT_FOUND"


def test_table_views(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id = setup_table(client)
    ids = [column["id"] for column in columns(client, table_id)]
    names = lambda views: [view["name"] for view in views]

    # La vista predefinita, senza nome e non memorizzata, ha tutte le colonne.
    [default] = gql(client, VIEWS, id=table_id)["tableViews"]
    assert default["id"] is None and default["name"] == ""
    assert default["columnOrder"] == ids and default["hiddenColumns"] == [] and default["uncoloredColumns"] == []
    assert [item["columnId"] for item in default["rowSort"]] == [ids[1], ids[2]]

    first = save_view(client, table_id, "Anagrafica", [ids[2], ids[1], ids[0]], hidden=[ids[3]], sort=[{"columnId": ids[0], "descending": True}])
    assert first["errors"] == []
    first = first["view"]
    assert first["columnOrder"] == [ids[2], ids[1], ids[0]] + ids[3:]
    second = save_view(client, table_id, "Solo nomi", ids, hidden=ids[3:])["view"]
    assert save_view(client, table_id, "solo nomi", ids)["errors"][0]["code"] == "DUPLICATE_NAME"
    assert save_view(client, table_id, " ", ids)["errors"][0]["field"] == "name"

    # Salvare viste non cambia la predefinita, sempre la prima.
    views = gql(client, VIEWS, id=table_id)["tableViews"]
    assert views[0] == default and names(views) == ["", "Anagrafica", "Solo nomi"]

    # Le colonne aggiunte dopo compaiono in fondo a ogni vista; la tabella non cambia.
    note = add_column(client, table_id, "TEXT", "Note")["column"]["id"]
    assert all(view["columnOrder"][-1] == note for view in gql(client, VIEWS, id=table_id)["tableViews"])
    assert [column["id"] for column in columns(client, table_id)] == ids + [note]

    # Più criteri di ordinamento, conservati in ordine e senza colonne ripetute.
    criteria = [{"columnId": note, "descending": True}, {"columnId": ids[1], "descending": False}]
    assert save_view(client, table_id, "Solo nomi", ids, view_id=second["id"], hidden=ids[3:], sort=criteria)["view"]["rowSort"] == criteria
    assert save_view(client, table_id, "Errata", ids, sort=[criteria[0], criteria[0]])["errors"][0]["field"] == "rowSort"
    assert save_view(client, table_id, "Errata", [str(uuid4())])["errors"][0]["code"] == "NOT_FOUND"
    # Una vista si salva soltanto nella propria tabella.
    _, elsewhere = setup_table(client)
    assert save_view(client, elsewhere, "Solo nomi", [], view_id=second["id"])["errors"][0]["code"] == "NOT_FOUND"

    remove = f"mutation($id: ID!) {{ deleteTableView(viewId: $id) {{ views {{ {VIEW} }} errors {{ code }} }} }}"
    # Chi non è docente del corso non vede né modifica le viste.
    client.cookies.set(COOKIE, other)
    response = client.post("/graphql", json={"query": VIEWS, "variables": {"id": table_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    assert save_view(client, table_id, "Intrusa", [])["errors"][0]["code"] == "NOT_FOUND"
    assert save_view(client, table_id, "Intrusa", [], view_id=first["id"])["errors"][0]["code"] == "NOT_FOUND"
    assert gql(client, remove, id=first["id"])["deleteTableView"]["errors"][0]["code"] == "NOT_FOUND"

    # Le viste sono comuni a tutti i docenti: un collega le vede, le sostituisce e le elimina.
    async def add_teacher():
        async with client.app.state.store.database.sessions.begin() as session:
            login = await session.scalar(select(LoginSession).where(LoginSession.token_hash == digest(other)))
            session.add(CourseTeacher(course_id=course_id, user_id=login.user_id, created_at=datetime.now(UTC).replace(tzinfo=None)))
    client.portal.call(add_teacher)
    assert names(gql(client, VIEWS, id=table_id)["tableViews"]) == ["", "Anagrafica", "Solo nomi"]
    assert save_view(client, table_id, "Nomi", ids, view_id=second["id"])["errors"] == []
    assert names(gql(client, remove, id=first["id"])["deleteTableView"]["views"]) == ["", "Nomi"]
    client.cookies.set(COOKIE, owner)
    assert names(gql(client, VIEWS, id=table_id)["tableViews"]) == ["", "Nomi"]
    assert names(gql(client, remove, id=second["id"])["deleteTableView"]["views"]) == [""]


def test_other_users_cannot_touch_columns_or_cells(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    row = add_student(client, table_id, "001")
    client.cookies.set(COOKIE, other)
    assert set_cell(client, row["id"], note["id"], "x")["errors"][0]["code"] == "NOT_FOUND"
    response = client.post("/graphql", json={"query": "query($id: ID!) { tableColumns(tableId: $id) { id } }", "variables": {"id": table_id}}).json()
    assert response["errors"][0]["extensions"]["code"] == "NOT_FOUND"
    remove = gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code } } }", id=note["id"])["deleteColumn"]
    assert remove["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    assert count_cells(client, note["id"]) == 0
    assert len(columns(client, table_id)) == 7


def test_cell_from_another_table_is_rejected(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    course_id, first = setup_table(client)
    second = gql(client, "mutation($id: ID!) { createTable(input: {courseId: $id, name: \"Orale\"}) { table { id } } }", id=course_id)["createTable"]["table"]["id"]
    note = add_column(client, second, "TEXT", "Note")["column"]
    row = add_student(client, first, "001")
    assert set_cell(client, row["id"], note["id"], "x")["errors"][0]["code"] == "NOT_FOUND"


def test_database_rejects_cells_without_value(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    note = add_column(client, table_id, "TEXT", "Note")["column"]
    row = add_student(client, table_id, "001")

    async def insert_empty():
        async with client.app.state.store.database.sessions.begin() as session:
            session.add(Cell(row_id=row["id"], column_id=note["id"]))
    with pytest.raises((IntegrityError, OperationalError)):
        client.portal.call(insert_empty)


def delete_students(client, table_id, row_ids):
    return gql(client, "mutation($input: DeleteStudentsInput!) { deleteStudents(input: $input) { deletedIds errors { field code message } } }",
               input={"tableId": table_id, "rowIds": row_ids})["deleteStudents"]


def row_ids(client, table_id):
    return {row["id"] for row in gql(client, "query($id: ID!) { studentRows(tableId: $id) { id } }", id=table_id)["studentRows"]}


def test_delete_students_removes_rows_and_cells_only_from_their_table(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id = setup_table(client)
    second = gql(client, "mutation($id: ID!) { createTable(input: {courseId: $id, name: \"Scritto\"}) { table { id } } }", id=course_id)["createTable"]["table"]["id"]
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]
    first, kept, unnamed = add_student(client, table_id, "001"), add_student(client, table_id, "002"), add_student(client, table_id, None)
    same_student = add_student(client, second, "001")
    assert set_cell(client, first["id"], grade["id"], "7")["errors"] == []

    # Lista vuota, righe di un'altra tabella o inesistenti: non si rimuove nulla.
    assert delete_students(client, table_id, []) == {"deletedIds": [], "errors": []}
    assert delete_students(client, table_id, [first["id"], same_student["id"]])["errors"][0]["code"] == "NOT_FOUND"
    assert delete_students(client, table_id, [first["id"], str(uuid4())])["errors"][0]["code"] == "NOT_FOUND"
    assert row_ids(client, table_id) == {first["id"], kept["id"], unnamed["id"]}

    # Un altro utente non può rimuovere righe dei corsi altrui.
    client.cookies.set(COOKIE, other)
    assert delete_students(client, table_id, [first["id"]])["errors"][0]["code"] == "NOT_FOUND"
    assert delete_students(client, table_id, [])["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)

    result = delete_students(client, table_id, [first["id"], unnamed["id"], first["id"]])
    assert result["errors"] == [] and set(result["deletedIds"]) == {first["id"], unnamed["id"]}
    assert row_ids(client, table_id) == {kept["id"]}
    assert count_cells(client, grade["id"]) == 0
    # La stessa matricola nelle altre tabelle del corso resta invariata.
    assert row_ids(client, second) == {same_student["id"]}
    # La matricola si può aggiungere di nuovo come nuova riga.
    assert add_student(client, table_id, "001")["id"] != first["id"]


def set_cells(client, table_id, column_id, row_ids, value):
    return gql(client, f"mutation($input: SetCellsInput!) {{ setCells(input: $input) {{ rows {{ {ROW} }} errors {{ field code message }} }} }}",
               input={"tableId": table_id, "columnId": column_id, "rowIds": row_ids, "value": value})["setCells"]


def test_set_cells_fills_a_column_on_many_rows_atomically(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id = setup_table(client)
    second = gql(client, "mutation($id: ID!) { createTable(input: {courseId: $id, name: \"Scritto\"}) { table { id } } }", id=course_id)["createTable"]["table"]["id"]
    group = add_column(client, table_id, "TEXT", "Gruppo")["column"]
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]
    columns = {column["kind"]: column["id"] for column in gql(client, "query($id: ID!) { tableColumns(tableId: $id) { id kind } }", id=table_id)["tableColumns"]}
    first, second_row, untouched = add_student(client, table_id, "001"), add_student(client, table_id, None), add_student(client, table_id, "003")
    foreign = add_student(client, second, "001")

    result = set_cells(client, table_id, group["id"], [first["id"], second_row["id"], first["id"]], " B ")
    assert result["errors"] == [] and {row["id"] for row in result["rows"]} == {first["id"], second_row["id"]}
    assert all(row["cells"] == [{"columnId": group["id"], "display": "B", "flag": None, "gradeBase": None, "gradeModifier": "", "text": "B"}] for row in result["rows"])
    assert count_cells(client, group["id"]) == 2

    # Valore non valido, riga di un'altra tabella, matricola, altro utente: non cambia nulla.
    assert set_cells(client, table_id, grade["id"], [first["id"], second_row["id"]], "7,5+")["errors"][0]["field"] == "value"
    assert set_cells(client, table_id, group["id"], [first["id"], foreign["id"]], "C")["errors"][0]["code"] == "NOT_FOUND"
    assert set_cells(client, table_id, columns["MATRICOLA"], [first["id"]], "999")["errors"][0]["field"] == "columnId"
    client.cookies.set(COOKIE, other)
    assert set_cells(client, table_id, group["id"], [first["id"]], "C")["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    assert count_cells(client, grade["id"]) == 0
    rows = {row["id"]: row for row in gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]}
    assert rows[first["id"]]["cells"][0]["text"] == "B" and rows[untouched["id"]]["cells"] == []

    # Anche le colonne anagrafiche e i flag; il testo vuoto svuota le celle.
    assert set_cells(client, table_id, columns["DSA"], [first["id"], untouched["id"]], "sì")["errors"] == []
    assert set_cells(client, table_id, group["id"], [first["id"], second_row["id"]], "")["errors"] == []
    assert count_cells(client, group["id"]) == 0
    rows = {row["id"]: row for row in gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]}
    assert rows[first["id"]]["dsa"] and rows[untouched["id"]]["dsa"] and not rows[second_row["id"]]["dsa"]
    assert set_cells(client, table_id, group["id"], [], "B") == {"rows": [], "errors": []}


def delete_table(client, table_id):
    return gql(client, "mutation($id: ID!) { deleteTable(id: $id) { table { id name } errors { field code message } } }", id=table_id)["deleteTable"]


def table_ids(client, course_id):
    return {table["id"] for table in gql(client, "query($id: ID!) { courseTables(courseId: $id) { id } }", id=course_id)["courseTables"]}


def test_delete_table_removes_rows_columns_and_views_only_of_that_table(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id, table_id = setup_table(client)
    second = gql(client, "mutation($id: ID!) { createTable(input: {courseId: $id, name: \"Scritto\"}) { table { id } } }", id=course_id)["createTable"]["table"]["id"]
    grade = add_column(client, table_id, "GRADE", "Voto")["column"]
    first = add_student(client, table_id, "001")
    add_student(client, table_id, None)
    same_student = add_student(client, second, "001")
    assert set_cell(client, first["id"], grade["id"], "7")["errors"] == []
    view_input = {"tableId": table_id, "viewId": None, "name": "Mia", "columnOrder": [], "hiddenColumns": [], "rowSort": []}
    assert gql(client, "mutation($input: SaveViewInput!) { saveTableView(input: $input) { errors { code } } }", input=view_input)["saveTableView"]["errors"] == []

    # Un altro utente non può eliminare tabelle dei corsi altrui; un identificativo inesistente non elimina nulla.
    client.cookies.set(COOKIE, other)
    assert delete_table(client, table_id)["errors"][0]["code"] == "NOT_FOUND"
    client.cookies.set(COOKIE, owner)
    assert delete_table(client, str(uuid4()))["errors"][0]["code"] == "NOT_FOUND"
    assert table_ids(client, course_id) == {table_id, second}

    result = delete_table(client, table_id)
    assert result["errors"] == [] and result["table"] == {"id": table_id, "name": "Compitino"}
    assert table_ids(client, course_id) == {second}
    assert count_cells(client, grade["id"]) == 0

    async def leftovers():
        async with client.app.state.store.database.sessions() as session:
            return [await session.scalar(select(func.count()).select_from(model).where(model.table_id == table_id)) for model in (StudentRow, TableColumn, TableView)]
    assert client.portal.call(leftovers) == [0, 0, 0]
    # Le altre tabelle del corso restano invariate.
    assert row_ids(client, second) == {same_student["id"]}
    assert delete_table(client, table_id)["errors"][0]["code"] == "NOT_FOUND"


def history(client, course_id):
    async def run():
        async with client.app.state.store.database.sessions() as session:
            entries = await session.scalars(select(HistoryEntry).where(HistoryEntry.course_id == course_id).order_by(HistoryEntry.id))
            return [(entry.action, entry.source, entry.record_id, entry.table_id, entry.user_id, entry.data) for entry in entries]
    return client.portal.call(run)


def session_user(client, token):
    async def run():
        async with client.app.state.store.database.sessions() as session:
            return await session.scalar(select(LoginSession.user_id).where(LoginSession.token_hash == digest(token)))
    return client.portal.call(run)


def test_history_records_previous_values_of_changes_and_deletions(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    user_id = session_user(client, owner)
    course_id, table_id = setup_table(client)
    grade = add_column(client, table_id, "GRADE", "Voto", {"modifiers": ["+", "-", "L"]})["column"]
    matricola = next(column for column in columns(client, table_id) if column["kind"] == "MATRICOLA")
    row = add_student(client, table_id, "001")

    # Inserimenti e valori invariati non entrano nello storico.
    assert set_cell(client, row["id"], grade["id"], "7+")["errors"] == []
    assert set_cell(client, row["id"], grade["id"], "7+")["errors"] == []
    assert history(client, course_id) == []

    assert set_cell(client, row["id"], grade["id"], "8")["errors"] == []
    assert set_cell(client, row["id"], matricola["id"], "002")["errors"] == []
    assert set_cell(client, row["id"], grade["id"], "")["errors"] == []
    entries = history(client, course_id)
    cell_key = f"{row['id']}:{grade['id']}"
    assert [entry[:5] for entry in entries] == [
        ("update", "cells", cell_key, table_id, user_id),
        ("update", "student_rows", row["id"], table_id, user_id),
        ("delete", "cells", cell_key, table_id, user_id),
    ]
    assert (entries[0][5]["grade_base"], entries[0][5]["grade_modifier"]) == ("7.0000", "+")
    assert entries[1][5]["matricola"] == "001" and entries[1][5]["last_name"] == "Rossi"
    assert entries[2][5]["grade_base"] == "8.0000"

    # Eliminando la tabella si conservano tutti i record, con corso e tabella di provenienza.
    assert set_cell(client, row["id"], grade["id"], "6")["errors"] == []
    assert delete_table(client, table_id)["errors"] == []
    deleted = history(client, course_id)[3:]
    assert {entry[0] for entry in deleted} == {"delete"}
    assert all(entry[3] == table_id and entry[4] == user_id for entry in deleted)
    sources = [entry[1] for entry in deleted]
    assert sources.count("cells") == 1 and sources.count("student_rows") == 1 and sources[-1] == "course_tables"
    # Sei colonne anagrafiche e la colonna voto.
    assert sources.count("table_columns") == 7
    table_entry = deleted[-1][5]
    assert table_entry["name"] == "Compitino" and table_entry["course_id"] == course_id


def test_refused_and_frozen_grades_are_kept_but_count_as_empty(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    oral = add_column(client, table_id, "GRADE", "Orale", {"maximum": "30", "modifiers": ["L", "R", "C"]})["column"]
    assert oral["grade"]["modifiers"] == ["L", "R", "C"]
    plain = add_column(client, table_id, "GRADE", "Scritto", {"modifiers": ["L"]})["column"]
    total = gql(client, "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id } errors { message } } }",
                input={"tableId": table_id, "kind": "GRADE", "name": "Totale",
                       "formula": {"root": 0, "nodes": [{"function": "sum", "args": [1, 2]}, {"column": oral["id"]}, {"number": "1"}]}})["addColumn"]["column"]
    student = add_student(client, table_id, "001")
    for value, base, modifier in (("22r", "22", "R"), ("17,5C", "17.5", "C")):
        cells = {cell["columnId"]: cell for cell in set_cell(client, student["id"], oral["id"], value)["row"]["cells"]}
        assert cells[oral["id"]] == {"columnId": oral["id"], "display": base.replace(".", ",") + modifier, "flag": None,
                                     "gradeBase": base, "gradeModifier": modifier, "text": None}
        assert total["id"] not in cells
    cells = {cell["columnId"]: cell for cell in set_cell(client, student["id"], oral["id"], "22")["row"]["cells"]}
    assert cells[total["id"]]["display"] == "23"
    assert set_cell(client, student["id"], plain["id"], "22R")["errors"]
    # Un modificatore usato non si toglie dalla colonna.
    set_cell(client, student["id"], oral["id"], "22R")
    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { id } errors { code } } }"
    assert gql(client, update, input={"columnId": oral["id"], "grade": {"modifiers": ["L"]}})["updateColumn"]["errors"]


def test_date_columns_and_conversion_from_and_to_text(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    day = add_column(client, table_id, "DATE", "Data orale")["column"]
    first, second = add_student(client, table_id, "001"), add_student(client, table_id, "002")
    expected = {"columnId": day["id"], "display": "16.7.2026", "flag": None, "gradeBase": None, "gradeModifier": "", "text": "2026-07-16"}
    assert set_cell(client, first["id"], day["id"], "16/7/26")["row"]["cells"] == [expected]
    assert set_cell(client, second["id"], day["id"], "31.2.2026")["errors"][0]["field"] == "value"
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    assert [row["cells"] for row in rows if row["matricola"] == "001"] == [[expected]]
    filtered = gql(client, "query($t: ID!, $f: FormulaInput!) { tableFilterRows(tableId: $t, filter: $f) }", t=table_id,
                   f={"root": 0, "nodes": [{"function": "text_eq", "args": [1, 3]}, {"function": "text", "args": [2]}, {"column": day["id"]}, {"text": "16.7.2026"}]})
    assert filtered["tableFilterRows"] == [first["id"]]

    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { kind } errors { field code message } } }"
    def convert(kind, **extra):
        return gql(client, update, input={"columnId": day["id"], "kind": kind, **extra})["updateColumn"]
    def shown():
        rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
        return {row["matricola"]: [(cell["display"], cell["text"]) for cell in row["cells"]] for row in rows}
    assert convert("NUMBER")["errors"][0]["field"] == "kind"
    assert convert("TEXT")["errors"] == [] and shown()["001"] == [("16.7.2026", "16.7.2026")]
    # Senza perdite la conversione inversa non chiede conferma.
    assert convert("DATE")["errors"] == [] and shown()["001"] == [("16.7.2026", "2026-07-16")]
    convert("TEXT")
    set_cell(client, second["id"], day["id"], "a luglio")
    assert convert("DATE")["errors"][0]["code"] == "CONFIRMATION_REQUIRED"
    assert shown()["002"] == [("a luglio", "a luglio")]
    assert convert("DATE", confirm=True)["errors"] == []
    assert shown() == {"001": [("16.7.2026", "2026-07-16")], "002": []}
    # Svuotare la cella la elimina.
    assert set_cell(client, first["id"], day["id"], " ")["row"]["cells"] == [] and count_cells(client, day["id"]) == 0


def test_grade_states_replace_the_grade_and_count_as_empty(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    states = [{"word": "ritirato", "abbreviation": "R"}, {"word": "respinto", "abbreviation": "X"}]
    oral = add_column(client, table_id, "GRADE", "Orale", {"maximum": "30", "passThreshold": "18", "modifiers": ["L"], "states": states})["column"]
    written = add_column(client, table_id, "GRADE", "Scritto")["column"]
    first, second = add_student(client, table_id, "001"), add_student(client, table_id, "002")
    total = gql(client, "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id } errors { message } } }",
                input={"tableId": table_id, "kind": "GRADE", "name": "Totale",
                       "formula": {"root": 0, "nodes": [{"function": "sum", "args": [1, 2]}, {"column": oral["id"]}, {"column": written["id"]}]}})["addColumn"]["column"]
    empty = gql(client, "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id } errors { message } } }",
                input={"tableId": table_id, "kind": "FLAG", "name": "Vuoto",
                       "formula": {"root": 0, "nodes": [{"function": "is_empty", "args": [1]}, {"column": oral["id"]}]}})["addColumn"]["column"]
    set_cell(client, first["id"], written["id"], "20")
    set_cell(client, second["id"], written["id"], "20")

    # Si scrive l'abbreviazione o la parola, senza distinguere maiuscole e minuscole; si memorizza la parola.
    cells = {cell["columnId"]: cell for cell in set_cell(client, first["id"], oral["id"], "r")["row"]["cells"]}
    assert cells[oral["id"]] == {"columnId": oral["id"], "display": "ritirato", "flag": None, "gradeBase": None, "gradeModifier": "", "text": "ritirato"}
    # Nei calcoli vale come vuoto.
    assert total["id"] not in cells and cells[empty["id"]]["flag"] is True
    def oral_cell(value):
        return next(cell for cell in set_cell(client, second["id"], oral["id"], value)["row"]["cells"] if cell["columnId"] == oral["id"])
    assert oral_cell("Respinto")["text"] == "respinto"
    assert oral_cell("30L")["gradeBase"] == "30"
    refused = set_cell(client, second["id"], oral["id"], "assente")["errors"][0]["message"]
    assert "R (ritirato), X (respinto)" in refused

    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { grade { states { word abbreviation } } } errors { field code message } } }"
    read = "query($id: ID!) { tableColumns(tableId: $id) { id grade { states { word abbreviation } } } }"
    listed = {column["id"]: column for column in gql(client, read, id=table_id)["tableColumns"]}
    assert listed[oral["id"]]["grade"]["states"] == states and listed[written["id"]]["grade"]["states"] == []
    # Uno stato usato non si toglie; uno inutilizzato sì. Le sigle non possono essere voti né ripetersi.
    base = {"maximum": "30", "passThreshold": "18", "modifiers": ["L"]}
    used = gql(client, update, input={"columnId": oral["id"], "grade": {**base, "states": states[1:]}})["updateColumn"]["errors"][0]
    assert used["code"] == "INVALID_EXISTING_VALUES" and "«ritirato»" in used["message"]
    assert gql(client, update, input={"columnId": oral["id"], "grade": {**base, "states": states[:1]}})["updateColumn"]["errors"] == []
    for wrong in ([{"word": "trenta", "abbreviation": "30"}], [{"word": "ritirato", "abbreviation": "R"}, {"word": "rinviato", "abbreviation": "r"}],
                  [{"word": "", "abbreviation": "R"}]):
        assert gql(client, update, input={"columnId": oral["id"], "grade": {**base, "states": wrong}})["updateColumn"]["errors"][0]["field"] == "grade"
    assert gql(client, update, input={"columnId": total["id"], "grade": {"states": states}})["updateColumn"]["errors"][0]["field"] == "grade"

    # Da voto a numero gli stati si cancellano, con conferma; da voto a testo restano come parola.
    kind = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { errors { code message } } }"
    gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code } } }", id=total["id"])
    gql(client, "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code } } }", id=empty["id"])
    refused = gql(client, kind, input={"columnId": oral["id"], "kind": "TEXT"})["updateColumn"]["errors"][0]
    assert refused["code"] == "CONFIRMATION_REQUIRED" and "stati" in refused["message"]
    assert gql(client, kind, input={"columnId": oral["id"], "kind": "TEXT", "confirm": True})["updateColumn"]["errors"] == []
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    assert sorted(cell["text"] for row in rows for cell in row["cells"] if cell["columnId"] == oral["id"]) == ["30L", "ritirato"]
    set_cell(client, first["id"], written["id"], "")
    gql(client, update, input={"columnId": written["id"], "grade": {"states": states}})
    set_cell(client, first["id"], written["id"], "X")
    refused = gql(client, kind, input={"columnId": written["id"], "kind": "NUMBER"})["updateColumn"]["errors"][0]
    assert refused["code"] == "CONFIRMATION_REQUIRED" and "«respinto»" in refused["message"]
    assert gql(client, kind, input={"columnId": written["id"], "kind": "NUMBER", "confirm": True})["updateColumn"]["errors"] == []
    assert count_cells(client, written["id"]) == 1


def test_computed_text_columns(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    _, table_id = setup_table(client)
    oral = add_column(client, table_id, "GRADE", "Orale", {"modifiers": ["+"], "states": [{"word": "ritirato", "abbreviation": "R"}]})["column"]
    first, second = add_student(client, table_id, "001"), add_student(client, table_id, "002")
    set_cell(client, first["id"], oral["id"], "28+")
    set_cell(client, second["id"], oral["id"], "R")
    names = {column["kind"]: column["id"] for column in columns(client, table_id)}
    nodes = [{"function": "concat", "args": [1, 2, 3, 4, 5]}, {"column": names["LAST_NAME"]}, {"text": " "}, {"column": names["MATRICOLA"]},
             {"text": ": "}, {"function": "text", "args": [6]}, {"column": oral["id"]}]
    add = "mutation($input: AddColumnInput!) { addColumn(input: $input) { column { id kind computed } errors { message } } }"
    label = gql(client, add, input={"tableId": table_id, "kind": "TEXT", "name": "Etichetta", "formula": {"root": 0, "nodes": nodes}})["addColumn"]
    assert label["errors"] == [] and label["column"]["computed"]
    label = label["column"]
    rows = gql(client, f"query($id: ID!) {{ studentRows(tableId: $id) {{ {ROW} }} }}", id=table_id)["studentRows"]
    texts = {row["matricola"]: next(cell for cell in row["cells"] if cell["columnId"] == label["id"]) for row in rows}
    assert texts["001"] == {"columnId": label["id"], "display": "Rossi 001: 28+", "flag": None, "gradeBase": None, "gradeModifier": "", "text": "Rossi 001: 28+"}
    assert texts["002"]["text"] == "Rossi 002: ritirato"
    assert set_cell(client, first["id"], label["id"], "x")["errors"][0]["field"] == "value"
    # Una colonna testo calcolata diventa codice conservando la formula, e numero fissando i valori.
    update = "mutation($input: UpdateColumnInput!) { updateColumn(input: $input) { column { kind computed } errors { code message } } }"
    assert gql(client, update, input={"columnId": label["id"], "kind": "CODE"})["updateColumn"]["column"] == {"kind": "CODE", "computed": True}
    refused = gql(client, update, input={"columnId": label["id"], "kind": "NUMBER"})["updateColumn"]["errors"][0]
    assert refused["code"] == "CONFIRMATION_REQUIRED" and "formula" in refused["message"] and "2 valori non sono numeri" in refused["message"]
    assert gql(client, update, input={"columnId": label["id"], "kind": "NUMBER", "confirm": True})["updateColumn"]["column"] == {"kind": "NUMBER", "computed": False}
    assert count_cells(client, label["id"]) == 0
