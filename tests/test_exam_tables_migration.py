"""Conversione dei dati esistenti della migrazione 0030 (compiti nelle prove), senza database."""
import importlib.util
from datetime import date
from itertools import count
from pathlib import Path

from gradient.cells import BUILTIN_KINDS, BUILTIN_NAMES

spec = importlib.util.spec_from_file_location("m0030", Path(__file__).parents[1] / "migrations" / "versions" / "0030_exams_in_tables.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

FIRST, SECOND = date(2027, 1, 20), date(2027, 2, 3)


def exam(identifier, table_id=None, day=None):
    return {"id": identifier, "course_id": "c", "title": f"Compito {identifier}", "date": day, "table_id": table_id}


def table(identifier, day=None):
    return {"id": identifier, "name": f"Tabella {identifier}", "date": day}


def run(exams, tables=()):
    numbers = count(1)
    return migration.plan(exams, list(tables), new_id=lambda: f"n{next(numbers)}")


def test_unlinked_exams_get_their_own_table():
    created, links, dates, conflicts = run([exam("a", day=FIRST), exam("b")])
    assert created == [{"id": "n1", "course_id": "c", "name": "Compito a", "date": FIRST}, {"id": "n2", "course_id": "c", "name": "Compito b", "date": None}]
    assert (links, dates, conflicts) == ({"a": "n1", "b": "n2"}, {}, [])


def test_dates_move_to_the_table():
    exams = [exam("a", "t", FIRST), exam("b", "t"), exam("c", "u", SECOND), exam("d", "v")]
    created, links, dates, conflicts = run(exams, [table("t"), table("u", SECOND), table("v", FIRST)])
    assert (created, links, dates, conflicts) == ([], {}, {"t": FIRST}, [])


def test_different_dates_are_listed():
    exams = [exam("a", "t", FIRST), exam("b", "u", FIRST), exam("c", "u", SECOND)]
    _, _, dates, conflicts = run(exams, [table("t", SECOND), table("u")])
    assert dates == {} and [item["id"] for item, _ in conflicts] == ["t", "u"]
    message = migration.describe(conflicts)
    assert "«Tabella t» (t), 3.2.2027: compito «Compito a» 20.1.2027" in message and "senza data" in message


def test_builtin_columns():
    assert migration.BUILTIN == tuple((kind, BUILTIN_NAMES[kind]) for kind in BUILTIN_KINDS)
