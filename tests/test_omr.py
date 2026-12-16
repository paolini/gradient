"""Lettura ottica su scansioni sintetiche: fogli generati dal modello, segni disegnati, foglio storto."""
import io
import random

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from gradient.exams import ExerciseCopy, PrintSheet, generate_layouts, print_document
from gradient.omr import OmrError, read_sheet, render_pages
from gradient.typst_render import exam_bubbles, render_exam_pdf

EXERCISES = [
    ExerciseCopy("a", [{"text": "Domanda $x^2$", "options": ["$1$", "$2$", "$3$", "$4$"], "correct": 0}], False),
    ExerciseCopy("b", [{"text": "Seconda", "options": ["sì", "no", "forse"], "correct": 1}], False),
    ExerciseCopy("c", [{"text": "Terza", "options": ["a", "b", "c", "d", "e"], "correct": 4}], True),
]
SCAN_DPI = 200


@pytest.fixture(scope="module")
def printed():
    layouts = generate_layouts(EXERCISES, 3, random.Random(1))
    sheets = [PrintSheet(101 + index, None, None, None, layout) for index, layout in enumerate(layouts)]
    data, files, _ = print_document("Analisi", "Scritto", "", "", EXERCISES, {"a": "A", "b": "B", "c": "C"}, sheets)
    pdf, _, _ = render_exam_pdf(data, files)
    bubbles: dict[int, list[dict]] = {}
    for bubble in exam_bubbles(data, files):
        bubbles.setdefault(bubble["code"], []).append(bubble)
    return pdf, bubbles


def scan(pdf: bytes, bubbles: dict[int, list[dict]], marks: dict[int, dict[int, list[int]]], angle=0.0, flip=False) -> bytes:
    """Disegna i segni (codice → domanda → opzioni), ruota il foglio e lo risalva come PDF di immagini."""
    import pypdfium2
    document = pypdfium2.PdfDocument(pdf)
    px = SCAN_DPI / 25.4
    pages = []
    for index, code in enumerate(sorted(bubbles)):
        image = document[index].render(scale=SCAN_DPI / 72, grayscale=True).to_pil().convert("L")
        draw = ImageDraw.Draw(image)
        for bubble in bubbles[code]:
            if bubble["kind"] == "answer" and bubble["option"] in marks.get(code, {}).get(bubble["question"], []):
                x, y, r = bubble["x"] * px, bubble["y"] * px, 1.6 * px
                draw.ellipse([x - r, y - r, x + r, y + r], fill=50)
        image = image.rotate(angle, resample=Image.BILINEAR, fillcolor=255).filter(ImageFilter.GaussianBlur(0.7))
        if flip:
            image = image.rotate(180)
        pages.append(image)
    document.close()
    buffer = io.BytesIO()
    pages[0].save(buffer, "PDF", resolution=SCAN_DPI, save_all=True, append_images=pages[1:])
    return buffer.getvalue()


def test_reads_codes_and_answers(printed):
    pdf, bubbles = printed
    marks = {101: {0: [1], 2: [2]}, 102: {0: [0], 1: [0, 2]}, 103: {}}  # opzioni presenti in ogni domanda
    # Senza la correzione complementare: due caselle annerite sono sempre una risposta doppia.
    readings = [read_sheet(ink, bubbles, complement=False) for ink in render_pages(scan(pdf, bubbles, marks, angle=1.2))]
    assert [reading.code for reading in readings] == [101, 102, 103]
    assert [reading.answers for reading in readings] == ["B-C", "A*-", "---"]
    assert [reading.needs_review for reading in readings] == [False, True, False]


def test_upside_down_sheet(printed):
    pdf, bubbles = printed
    reading = next(read_sheet(ink, bubbles) for ink in render_pages(scan(pdf, bubbles, {101: {1: [2]}}, angle=-0.8, flip=True)))
    assert (reading.code, reading.answers, reading.rotated) == (101, "-C-", True)


def test_unreadable_page(printed):
    _, bubbles = printed
    buffer = io.BytesIO()
    Image.new("L", (1654, 2339), 255).save(buffer, "PDF", resolution=SCAN_DPI)
    with pytest.raises(OmrError):
        read_sheet(next(render_pages(buffer.getvalue())), bubbles)


def test_unknown_code(printed):
    pdf, bubbles = printed
    # Stesse caselle ma codici di un altro compito: il foglio 101 non vi appartiene.
    others = {code + 100: items for code, items in bubbles.items()}
    with pytest.raises(OmrError, match="non appartiene"):
        read_sheet(next(render_pages(pdf)), others)


@pytest.mark.parametrize("marked, options, complement, status, chosen", [
    ([], 4, True, "blank", None),
    ([2], 4, True, "answered", 2),
    ([0, 1, 3], 4, True, "corrected", 2),
    ([0, 1, 2, 3], 4, True, "cancelled", None),
    ([0, 2], 4, True, "multiple", None),
    ([0, 2], 3, True, "corrected", 1),
    ([0, 1], 2, True, "cancelled", None),
    ([0, 1, 3], 4, False, "multiple", None),
    ([0, 1, 2, 3], 4, False, "multiple", None),
])
def test_complement_rule(marked, options, complement, status, chosen):
    from gradient.omr import Question
    question = Question(marked=marked, uncertain=[], levels=[0.0] * options, complement=complement)
    assert (question.status, question.chosen) == (status, chosen)


def test_reads_corrections(printed):
    pdf, bubbles = printed
    # Foglio 101: tutte tranne una (correzione) e tutte (annullata), dove le domande lo permettono.
    sizes = {bubble["question"]: bubble["option"] + 1 for bubble in bubbles[101] if bubble["kind"] == "answer"}
    marks = {101: {0: list(range(sizes[0]))[1:], 1: list(range(sizes[1]))}}
    reading = next(read_sheet(ink, bubbles) for ink in render_pages(scan(pdf, bubbles, marks)))
    assert reading.answers == "A--" and not reading.needs_review
    reading = next(read_sheet(ink, bubbles, complement=False) for ink in render_pages(scan(pdf, bubbles, marks)))
    assert reading.answers == "**-" and reading.needs_review


@pytest.mark.parametrize("levels, complement, suggestion", [
    ([0.0, 0.3, 0.0, 0.0], False, "B"),   # segno leggero
    ([0.9, 0.3, 0.0, 0.0], False, "A"),   # sbavatura accanto a un segno pieno
    ([0.0, 0.3, 0.35, 0.0], False, None),  # due segni leggeri
    ([0.9, 0.9, 0.3, 0.0], False, None),   # più caselle annerite
    ([0.9, 0.9, 0.9, 0.3], True, "D"),     # correzione complementare
    ([0.3, 0.3, 0.0, 0.0], True, None),
])
def test_suggested_answer(levels, complement, suggestion):
    from gradient.omr import suggested_answer
    assert suggested_answer(levels, complement) == suggestion
