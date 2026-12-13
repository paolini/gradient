"""Conversione dei dati esistenti della migrazione 0026 (varianti ed elaborati), senza database."""
import importlib.util
from datetime import datetime
from itertools import count
from pathlib import Path

spec = importlib.util.spec_from_file_location("m0026", Path(__file__).parents[1] / "migrations" / "versions" / "0026_variants_submissions.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

WHEN = datetime(2026, 12, 1, 10)


def code(identifier, number, row_id=None, last_name=None, exam="x1"):
    personal = last_name is not None
    return {"id": identifier, "exam_id": exam, "code": number, "row_id": row_id, "matricola": "100" if personal else None,
            "first_name": "Anna" if personal else None, "last_name": last_name, "layout": [{"exercise": "e", "variant": 0, "options": [0, 1]}],
            "created_at": WHEN}


def sheet(identifier, scan, page, number, status="ok", read="AB", reviewed=None, row_id=None, match=None):
    return {"id": identifier, "scan_id": scan, "page": page, "code": number, "status": status, "read_answers": read,
            "reviewed_answers": reviewed, "student_row_id": row_id, "student_match": match, "match_margin": None,
            "new_student": None, "student_update": None}


def run(codes, prints=(), scans=(), sheets=()):
    numbers = count()
    return migration.plan(list(codes), list(prints), list(scans), list(sheets), new_id=lambda: f"s{next(numbers)}", now=WHEN)


def test_codes_become_variants_and_printed_codes_get_submissions():
    first = {"id": "p1", "exam_id": "x1", "created_at": datetime(2026, 12, 2), "code_ids": ["c1", "c2"],
             "layout": {"101": [{"kind": "answer", "x": 1}], "102": [{"kind": "answer", "x": 2}]}}
    latest = {"id": "p2", "exam_id": "x1", "created_at": datetime(2026, 12, 3), "code_ids": ["c1"], "layout": {"101": [{"kind": "answer", "x": 9}]}}
    result = run([code("c1", 101, "r1", "Rossi"), code("c2", 102), code("c3", 103)], [latest, first])
    variants = {variant["id"]: variant for variant in result["variants"]}
    # Stesso identificativo dei codici; coordinate e data dell'ultima stampa che comprende il codice.
    assert set(variants) == {"c1", "c2", "c3"}
    assert (variants["c1"]["bubbles"], variants["c1"]["printed_at"]) == ([{"kind": "answer", "x": 9}], datetime(2026, 12, 3))
    assert (variants["c2"]["bubbles"], variants["c2"]["printed_at"]) == ([{"kind": "answer", "x": 2}], datetime(2026, 12, 2))
    assert (variants["c3"]["bubbles"], variants["c3"]["printed_at"]) == (None, None)
    # Come dopo una stampa finale: un elaborato senza dati per ogni codice stampato, lo studente previsto nei personali.
    submissions = {item["variant_id"]: item for item in result["submissions"]}
    assert set(submissions) == {"c1", "c2"}
    assert (submissions["c1"]["row_id"], submissions["c1"]["student_match"], submissions["c1"]["answers"]) == ("r1", "personal", None)
    assert (submissions["c2"]["row_id"], submissions["c2"]["student_match"]) == (None, None)
    assert result["sheets"] == {}


def test_scanned_sheets_feed_their_submission():
    scans = [{"id": "a", "exam_id": "x1", "created_at": datetime(2026, 12, 4)}, {"id": "b", "exam_id": "x1", "created_at": datetime(2026, 12, 5)}]
    sheets = [
        sheet("k1", "a", 1, 101),                                      # personale, letto senza incertezze
        sheet("k2", "a", 2, 102, status="review", read="*B"),          # risposta incerta, non rivista
        sheet("k3", "a", 3, 103, status="review", read="*B", reviewed="AB", row_id="r9", match="manual"),
        sheet("k4", "a", 4, 999, status="review"),                     # codice sconosciuto
        sheet("k5", "a", 5, None, status="error", read=None),
        sheet("k6", "b", 1, 102, read="BA"),                           # seconda lettura dello stesso codice: prevale
    ]
    # Codici mai stampati: l'elaborato nasce dal foglio.
    result = run([code("c1", 101, "r1", "Rossi"), code("c2", 102), code("c3", 103)], [], scans, sheets)
    submissions = {item["variant_id"]: item for item in result["submissions"]}
    updates = result["sheets"]
    assert (submissions["c1"]["answers"], submissions["c1"]["student_match"], submissions["c1"]["row_id"]) == ("AB", "personal", "r1")
    assert updates["k1"] == {"submission_id": submissions["c1"]["id"], "status": "ok", "warning": None}
    # Rivisto a mano: risposte e studente scelto passano all'elaborato.
    assert (submissions["c3"]["answers"], submissions["c3"]["row_id"], submissions["c3"]["student_match"]) == ("AB", "r9", "manual")
    assert updates["k3"]["status"] == "reviewed"
    # Lo stesso codice in due fogli: il più recente alimenta l'elaborato, l'altro resta da rivedere.
    assert submissions["c2"]["answers"] == "BA" and updates["k6"]["submission_id"] == submissions["c2"]["id"]
    assert updates["k2"]["submission_id"] is None and updates["k2"]["status"] == "review" and "102" in updates["k2"]["warning"]
    # Codice sconosciuto e pagine illeggibili restano senza elaborato.
    assert updates["k4"] == {"submission_id": None, "status": "review", "warning": None}
    assert updates["k5"] == {"submission_id": None, "status": "error", "warning": None}
    assert len(result["submissions"]) == 3


def test_uncertain_answers_stay_to_review():
    scans = [{"id": "a", "exam_id": "x1", "created_at": WHEN}]
    result = run([code("c1", 101)], [], scans, [sheet("k1", "a", 1, 101, status="review", read="A?", row_id="r2", match="auto")])
    submission = result["submissions"][0]
    assert (submission["answers"], submission["row_id"], submission["student_match"]) == (None, "r2", "auto")
    assert result["sheets"]["k1"]["status"] == "review"


def test_codes_of_other_exams_do_not_match():
    scans = [{"id": "a", "exam_id": "x2", "created_at": WHEN}]
    result = run([code("c1", 101)], [], scans, [sheet("k1", "a", 1, 101)])
    assert result["submissions"] == [] and result["sheets"]["k1"]["submission_id"] is None
