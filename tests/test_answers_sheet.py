"""Foglio del QR delle risposte: disposizione in una pagina, senza database."""
import json

import pytest

from gradient.answers_sheet import QR_SIDES, SheetOverflow, display_url, grouped, list_layout, qr_runs, sheet_data

URL = "https://gradient.example.org/r/dalimorefu"


def keys(count, length):
    return [(101 + index, "ABCDE"[index % 5] * length) for index in range(count)]


def test_without_codes_the_qr_is_largest():
    data = json.loads(sheet_data("Analisi · 2026/27", "Scritto", "", URL, []))
    assert data["qr_side"] == QR_SIDES[0] and data["columns"] == 0 and data["cells"] == []
    assert data["url"] == "gradient.example.org/r/dalimorefu"


def test_three_hundred_codes_fit_with_a_large_qr():
    layout = list_layout(keys(300, 20))
    assert layout.qr_side >= 120 and layout.size >= 5 and layout.columns * layout.rows >= 300
    assert list_layout(keys(40, 12)).qr_side > layout.qr_side


def test_too_many_codes():
    with pytest.raises(SheetOverflow):
        list_layout(keys(500, 60))


def test_cells_read_by_column():
    data = json.loads(sheet_data("C", "T", "", URL, [(101, "ABCDEAB"), (102, ""), (103, "BBBBBBB"), (104, "CCCCCCC")]))
    filled = [cell for cell in data["cells"] if cell[0]]
    assert filled[0] == ["101", ["ABCDE", "AB"]] and len(filled) == 3  # il codice senza domande non compare


def test_qr_and_url():
    modules, runs = qr_runs(URL)
    assert modules >= 29 + 8 and all(4 <= row < modules - 4 and length > 0 for row, _, length in runs)
    assert display_url("http://127.0.0.1:5173/r/x") == "http://127.0.0.1:5173/r/x"
    assert grouped("ABCDEFG") == ["ABCDE", "FG"]
