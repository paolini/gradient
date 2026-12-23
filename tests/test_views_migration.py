"""Nomi delle viste nella migrazione 0029 (viste comuni ai docenti), senza database."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("m0029", Path(__file__).parents[1] / "migrations" / "versions" / "0029_table_views_shared.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def view(identifier, name, user, table="t1"):
    return {"id": identifier, "table_id": table, "name": name, "user": user}


def test_names_become_unique_per_table():
    names = migration.plan([view("a", "Voti", "Anna"), view("b", "vòti", "Bruno"), view("c", "Voti", "Anna", "t2"),
                            view("d", "Predefinita", "Anna"), view("e", "Predefinita", "Bruno"), view("f", "Orali", "Bruno")])
    assert names == {"a": "Voti (Anna)", "b": "vòti (Bruno)", "c": "Voti", "d": "Vista di Anna", "e": "Vista di Bruno", "f": "Orali"}


def test_homonymous_users_taken_names_and_length():
    names = migration.plan([view("a", "Voti", "Anna"), view("b", "Voti", "Anna"), view("c", "Voti (Anna)", "Carla"),
                            view("d", "x" * 100, "Anna"), view("e", "X" * 100, "Bruno")])
    assert names["c"] == "Voti (Anna)" and names["a"] == "Voti (Anna 2)" and names["b"] == "Voti (Anna 3)"
    assert len({migration.key(name) for name in names.values()}) == 5 and all(len(name) <= 100 for name in names.values())
    long = migration.plan([view(str(index), "Voti", "n" * 200) for index in range(3)])
    assert len(set(long.values())) == 3 and all(len(name) <= 100 for name in long.values())
