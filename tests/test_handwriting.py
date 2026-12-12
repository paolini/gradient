from gradient.handwriting import MARGIN, MISMATCH, Candidate, match_sheets, score

ROSSI = Candidate("r1", "700001", "ROSSI", "MARIO")
BIANCHI = Candidate("r2", "700002", "BIANCHI", "ANNA")
VERDI = Candidate("r3", None, "VERDI", "LUCA")
CANDIDATES = [ROSSI, BIANCHI, VERDI]


def reading(last=None, first=None, matricola=None):
    """Letture con le log-probabilità date per i valori valutati (gli altri valgono la penalità)."""
    return {"last_name": {"text": "", "scores": last or {}}, "first_name": {"text": "", "scores": first or {}},
            "matricola": {"text": "", "scores": matricola or {}}}


def test_score_uses_penalty_for_missing_and_unscored_values():
    assert score(reading(), ROSSI) == -3 * MISMATCH
    assert score(reading(last={"ROSSI": -0.5}, matricola={"700001": -20.0}), ROSSI) == -0.5 - 2 * MISMATCH
    # Senza matricola nella tabella il campo vale la penalità anche se il foglio ne riporta una.
    assert score(reading(last={"VERDI": 0.0}, first={"LUCA": 0.0}, matricola={"700001": 0.0}), VERDI) == -MISMATCH


def test_clear_match_is_automatic():
    matches = match_sheets({"s1": reading(last={"ROSSI": -0.1}, first={"MARIO": -0.2}, matricola={"700001": -0.1})}, CANDIDATES)
    assert matches["s1"].row_id == "r1" and matches["s1"].automatic and matches["s1"].margin >= MARGIN


def test_names_win_over_wrong_matricola():
    # Matricola scritta male, vicina a quella di un altro studente: i nomi decidono.
    sheet = reading(last={"BIANCHI": -0.5}, first={"ANNA": -0.1}, matricola={"700001": -1.0})
    match = match_sheets({"s1": sheet}, CANDIDATES)["s1"]
    assert match.row_id == "r2"


def test_small_margin_goes_to_review():
    sheet = reading(matricola={"700001": -1.0, "700002": -2.0})
    match = match_sheets({"s1": sheet}, CANDIDATES)["s1"]
    assert match.row_id == "r1" and not match.automatic


def test_same_student_on_two_sheets_goes_to_review():
    sheet = reading(last={"ROSSI": 0.0}, first={"MARIO": 0.0}, matricola={"700001": 0.0})
    matches = match_sheets({"s1": sheet, "s2": sheet}, CANDIDATES)
    assert all(match.row_id == "r1" and not match.automatic for match in matches.values())


def test_clearly_better_sheet_keeps_shared_student():
    # Il secondo foglio (studente assente dalla tabella) somiglia a Rossi soltanto nel nome.
    own = reading(last={"ROSSI": 0.0}, first={"MARIO": 0.0}, matricola={"700001": 0.0})
    stranger = reading(first={"MARIO": 0.0})
    matches = match_sheets({"s1": own, "s2": stranger}, CANDIDATES)
    assert matches["s1"].row_id == "r1" and matches["s1"].automatic
    assert not matches["s2"].automatic


def test_taken_students_are_not_proposed():
    sheet = reading(last={"ROSSI": 0.0}, first={"MARIO": 0.0}, matricola={"700001": 0.0})
    match = match_sheets({"s1": sheet}, CANDIDATES, taken={"r1"})["s1"]
    assert match.row_id != "r1" and not match.automatic


def test_no_candidates():
    assert match_sheets({"s1": reading()}, []) == {"s1": match_sheets({"s1": reading()}, [])["s1"]}
    assert match_sheets({"s1": reading()}, [])["s1"].row_id is None
