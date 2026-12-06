"""Conversione dei dati esistenti della migrazione 0015, senza database."""
import importlib.util
from datetime import datetime
from decimal import Decimal
from itertools import count
from pathlib import Path

spec = importlib.util.spec_from_file_location("m0015", Path(__file__).parents[1] / "migrations" / "versions" / "0015_revisions.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

WHEN = datetime(2026, 12, 1, 10)


def exercise(identifier, owner, title, variants, kind="choice", points=None):
    return {"id": identifier, "owner_id": owner, "title": title, "kind": kind, "points": points,
            "created_at": WHEN, "updated_at": WHEN, "variants": variants}


def item(identifier, source, title, variants, kind="choice", points=None):
    return {"id": identifier, "source_id": source, "title": title, "kind": kind, "points": points,
            "variants": variants, "author_id": "owner", "created_at": WHEN}


def test_plan_links_exam_copies_to_the_archive():
    choice = [{"text": "T", "options": ["a", "b"], "correct": 1}]
    open_ = [{"text": "A", "options": [], "correct": None, "solution": "S"}]
    numbers = count()
    result = migration.plan(
        [exercise("e1", "u1", "Uno", choice), exercise("e2", "u1", "Due", choice), exercise("e3", "u2", "Tre", open_, "open", Decimal("8.0000"))],
        [item("i1", "e1", "Uno", choice), item("i2", "e2", "Due ritoccato", choice), item("i3", None, "Orfano", choice),
         item("i4", "e3", "Tre", open_, "open", Decimal("8")), item("i5", "gone", "Sparito", choice)],
        new_id=lambda: f"r{next(numbers)}", now=WHEN)
    revisions = {revision["id"]: revision for revision in result["revisions"]}
    refs = {ref["id"]: ref for ref in result["refs"]}
    # Un contenitore personale per proprietario; i riferimenti conservano l'id degli esercizi.
    assert sorted(container["user_id"] for container in result["containers"]) == ["u1", "u2"]
    assert set(refs) == {"e1", "e2", "e3"}
    assert all(revisions[ref["revision_id"]]["parent_id"] is None for ref in refs.values())
    mapped = result["exam_revisions"]
    assert mapped["i1"] == refs["e1"]["revision_id"]
    assert mapped["i4"] == refs["e3"]["revision_id"]
    assert revisions[mapped["i2"]]["parent_id"] == refs["e2"]["revision_id"] and revisions[mapped["i2"]]["title"] == "Due ritoccato"
    assert revisions[mapped["i3"]]["parent_id"] is None and revisions[mapped["i5"]]["parent_id"] is None
    assert revisions[mapped["i2"]]["author_id"] == "owner"
    assert revisions[mapped["i1"]]["variants"] == [{"text": "T", "options": ["a", "b"], "correct": 1, "solution": None}]
    assert len(revisions) == 6
