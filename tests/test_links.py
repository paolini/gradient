"""Formule che usano le colonne di altre prove dello stesso corso (MariaDB)."""
import os

import pytest

from gradient.auth import COOKIE
from gradient.changes import broker
from test_columns import add_column, flat, set_cell
from test_exams import call_errors, create_course, create_table, gql, users  # noqa: F401 (fixture)
from test_sharing import ACCEPT, CREATE_SHARE, invite

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(os.getenv("GRADIENT_TEST_DB") != "1", reason="Usare make test-db per abilitare MariaDB"),
]

COLUMN = "id name computed grade { modifiers states { word abbreviation } } formula { root }"
ADD = f"mutation($input: AddColumnInput!) {{ addColumn(input: $input) {{ column {{ {COLUMN} }} errors {{ field code message }} }} }}"
UPDATE = f"mutation($input: UpdateColumnInput!) {{ updateColumn(input: $input) {{ column {{ {COLUMN} }} errors {{ field code message }} }} }}"
COLUMNS = f"query($t: ID!) {{ tableColumns(tableId: $t) {{ {COLUMN} }} }}"
ROWS = "query($t: ID!) { studentRows(tableId: $t) { id matricola cells { columnId display gradeBase gradeModifier text } } }"
LINKABLE = "query($t: ID!) { linkableTables(tableId: $t) { table { id name } columns { id name } } }"
FILTER = "query($t: ID!, $f: FormulaInput!) { tableFilterRows(tableId: $t, filter: $f) }"
PREVIEW = "query($t: ID!, $f: FormulaInput!, $r: [ID!]!) { formulaPreview(tableId: $t, formula: $f, rowIds: $r) { values { display } error } }"
DELETE_COLUMN = "mutation($id: ID!) { deleteColumn(columnId: $id) { errors { code message } } }"
DELETE_TABLE = "mutation($id: ID!) { deleteTable(id: $id) { errors { code message } } }"
SCALE = {"maximum": "30", "modifiers": ["L", "R"], "states": [{"word": "ritirato", "abbreviation": "X"}]}


def computed(client, table_id, name, tree):
    result = gql(client, ADD, input={"tableId": table_id, "kind": "GRADE", "name": name, "formula": flat(tree)})["addColumn"]
    assert result["errors"] == []
    return result["column"]


def shown(client, table_id, column_id):
    return {row["matricola"]: next((cell["display"] for cell in row["cells"] if cell["columnId"] == column_id), None)
            for row in gql(client, ROWS, t=table_id)["studentRows"]}


def row_ids(client, table_id):
    return {row["matricola"]: row["id"] for row in gql(client, ROWS, t=table_id)["studentRows"]}


def test_formulas_use_columns_of_other_tables(users):
    client, owner, other = users
    client.cookies.set(COOKIE, owner)
    course_id = create_course(client)
    written = create_table(client, course_id, [("001", "Rossi"), ("002", "Bianchi"), ("004", "Neri")])
    oral = create_table(client, course_id, [("001", "Rossi"), ("002", "Bianchi"), ("003", "Verdi")])
    summary = create_table(client, course_id, [("001", "Rossi"), ("002", "Bianchi"), ("003", "Verdi")])
    grade = add_column(client, written, "GRADE", "Voto", SCALE)["column"]["id"]
    exam = add_column(client, oral, "GRADE", "Orale", SCALE)["column"]["id"]
    written_rows, oral_rows = row_ids(client, written), row_ids(client, oral)
    for row, column, value in ((written_rows["001"], grade, "30L"), (written_rows["002"], grade, "ritirato"), (oral_rows["001"], exam, "22R"),
                               (oral_rows["003"], exam, "25")):
        assert set_cell(client, row, column, value)["errors"] == []

    # Il voto si copia intero, anche attraverso una terza prova, e la colonna riporta modificatori e stati.
    copy = computed(client, oral, "Scritto", f"id:{grade}")
    assert copy["grade"]["modifiers"] == ["L", "R"] and copy["grade"]["states"] == [{"word": "ritirato", "abbreviation": "X"}]
    assert shown(client, oral, copy["id"]) == {"001": "30L", "002": "ritirato", "003": None}
    final = computed(client, summary, "Finale", ("first", f"id:{exam}", f"id:{copy['id']}"))
    assert shown(client, summary, final["id"]) == {"001": "30L", "002": None, "003": "25"}
    [read] = [column for column in gql(client, COLUMNS, t=summary)["tableColumns"] if column["id"] == final["id"]]
    assert read == final and read["computed"]

    # Prove collegabili, filtro e anteprima.
    linkable = gql(client, LINKABLE, t=summary)["linkableTables"]
    assert {item["table"]["id"] for item in linkable} == {written, oral}
    summary_rows = row_ids(client, summary)
    assert set(gql(client, FILTER, t=summary, f=flat(("is_empty", f"id:{grade}")))["tableFilterRows"]) == {summary_rows["002"], summary_rows["003"]}
    preview = gql(client, PREVIEW, t=summary, f=flat(("sum", f"id:{grade}", "1")), r=[summary_rows["001"]])["formulaPreview"]
    assert preview == {"values": [{"display": "31"}], "error": None}
    view = gql(client, "mutation($input: SaveViewInput!) { saveTableView(input: $input) { view { matchingRows } errors { code } } }", input={
        "tableId": summary, "name": "Senza scritto", "columnOrder": [], "hiddenColumns": [], "rowSort": [], "filter": flat(("is_empty", f"id:{grade}"))})["saveTableView"]
    assert view["errors"] == [] and len(view["view"]["matchingRows"]) == 2
    saved = gql(client, "query($t: ID!) { tableViews(tableId: $t) { name matchingRows } }", t=summary)["tableViews"]
    assert len(next(item for item in saved if item["name"])["matchingRows"]) == 2

    # Una modifica avvisa le tabelle che ne dipendono, anche indirettamente, e non le altre.
    with broker.subscribe(f"table:{summary}", None) as indirect, broker.subscribe(f"table:{written}", None) as source:
        set_cell(client, written_rows["001"], grade, "28")
        assert indirect.changed.is_set() and source.changed.is_set()
        source.changed.clear()
        set_cell(client, oral_rows["002"], exam, "26")
        assert not source.changed.is_set()
    assert shown(client, summary, final["id"]) == {"001": "28", "002": "26", "003": "25"}

    # Cicli fra prove, colonne e prove in uso.
    cycle = gql(client, UPDATE, input={"columnId": copy["id"], "formula": flat(f"id:{final['id']}")})["updateColumn"]
    assert "ciclo" in cycle["errors"][0]["message"]
    [error] = gql(client, DELETE_COLUMN, id=grade)["deleteColumn"]["errors"]
    assert error["code"] == "IN_USE" and "› Scritto»" in error["message"]
    assert gql(client, DELETE_TABLE, id=written)["deleteTable"]["errors"][0]["code"] == "IN_USE"
    [error] = gql(client, UPDATE, input={"columnId": grade, "kind": "TEXT", "confirm": True})["updateColumn"]["errors"]
    assert error["code"] == "IN_USE" and "› Scritto»" in error["message"]
    # Fissata in testo, la colonna conserva i voti interi e non dipende più dall'altra prova.
    set_cell(client, written_rows["001"], grade, "30L")
    assert gql(client, UPDATE, input={"columnId": final["id"], "kind": "TEXT", "confirm": True})["updateColumn"]["errors"] == []
    assert shown(client, summary, final["id"]) == {"001": "30L", "002": "26", "003": "25"}
    assert gql(client, DELETE_TABLE, id=summary)["deleteTable"]["errors"] == []

    # Chi riceve una condivisione vede i valori, ma non le altre prove né le loro colonne.
    share = gql(client, CREATE_SHARE, t=oral, input={"readColumns": [copy["id"]], "writeColumns": [exam]})["createTableShare"]["share"]
    token = invite(client, share["id"])
    client.cookies.set(COOKIE, other)
    assert gql(client, ACCEPT, t=token)["acceptShareInvitation"]["errors"] == []
    [column] = [item for item in gql(client, COLUMNS, t=oral)["tableColumns"] if item["id"] == copy["id"]]
    assert column["formula"] is None and column["computed"]
    assert "30L" in {cell["display"] for row in gql(client, ROWS, t=oral)["studentRows"] for cell in row["cells"]}
    assert call_errors(client, LINKABLE, t=oral) == ["NOT_FOUND"]
    assert call_errors(client, FILTER, t=oral, f=flat(("is_empty", f"id:{grade}"))) != []
    assert "non esiste" in gql(client, PREVIEW, t=oral, f=flat(("sum", f"id:{grade}", "1")), r=[oral_rows["001"]])["formulaPreview"]["error"]


def test_columns_of_other_courses_are_rejected(users):
    client, owner, _ = users
    client.cookies.set(COOKIE, owner)
    first, second = (create_table(client, create_course(client)) for _ in range(2))
    foreign = add_column(client, first, "GRADE", "Voto")["column"]["id"]
    [error] = gql(client, ADD, input={"tableId": second, "kind": "GRADE", "name": "Copia", "formula": flat(f"id:{foreign}")})["addColumn"]["errors"]
    assert error["field"] == "formula" and "non esiste" in error["message"]
    assert gql(client, LINKABLE, t=second)["linkableTables"] == []
