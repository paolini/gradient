import random
from collections import Counter

from gradient.exams import ExerciseCopy, answer_key, balanced_choices, generate_layouts


def variant(options, correct):
    return {"text": "Domanda", "options": [f"r{index}" for index in range(options)], "correct": correct}


EXERCISES = [
    ExerciseCopy("a", [variant(4, 0), variant(4, 2), variant(4, 3)], False),
    ExerciseCopy("b", [variant(3, 1)], False),
    ExerciseCopy("c", [variant(5, 4), variant(2, 0)], True),
]


def test_layouts_are_valid_permutations():
    layouts = generate_layouts(EXERCISES, 60, random.Random(1))
    assert len(layouts) == 60
    by_id = {exercise.id: exercise for exercise in EXERCISES}
    for layout in layouts:
        assert sorted(item["exercise"] for item in layout) == ["a", "b", "c"]
        for item in layout:
            options = by_id[item["exercise"]].variants[item["variant"]]["options"]
            assert sorted(item["options"]) == list(range(len(options)))


def test_fixed_options_keep_written_order():
    for layout in generate_layouts(EXERCISES, 30, random.Random(2)):
        fixed = next(item for item in layout if item["exercise"] == "c")
        assert fixed["options"] == sorted(fixed["options"])


def test_order_and_answers_are_shuffled():
    layouts = generate_layouts(EXERCISES, 60, random.Random(3))
    assert len({tuple(item["exercise"] for item in layout) for layout in layouts}) > 1
    first = [next(item["options"] for item in layout if item["exercise"] == "a") for layout in layouts]
    assert len({tuple(options) for options in first}) > 1


def test_variants_are_balanced():
    layouts = generate_layouts(EXERCISES, 10, random.Random(4))
    counts = Counter(next(item["variant"] for item in layout if item["exercise"] == "a") for layout in layouts)
    assert sorted(counts.values()) == [3, 3, 4]
    assert sorted(balanced_choices(7, 7, random.Random(5))) == list(range(7))


def test_answer_key_follows_permutation():
    by_id = {exercise.id: exercise for exercise in EXERCISES}
    layout = [
        {"exercise": "b", "variant": 0, "options": [2, 1, 0]},     # corretta 1 → B
        {"exercise": "a", "variant": 1, "options": [2, 0, 3, 1]},  # corretta 2 → A
        {"exercise": "c", "variant": 0, "options": [0, 1, 2, 3, 4]},  # corretta 4 → E
    ]
    assert answer_key(layout, by_id) == "BAE"
    for layout in generate_layouts(EXERCISES, 20, random.Random(6)):
        key = answer_key(layout, by_id)
        for letter, item in zip(key, layout):
            chosen = item["options"]["ABCDEFGHIJ".index(letter)]
            assert chosen == by_id[item["exercise"]].variants[item["variant"]]["correct"]


def sheets_for(layouts):
    from gradient.exams import PrintSheet
    return [PrintSheet(101 + index, "Rossi" if index == 0 else None, "Anna" if index == 0 else None, "123" if index == 0 else None, layout)
            for index, layout in enumerate(layouts)]


def test_print_document_follows_layout():
    import json
    from gradient.exams import print_document
    layout = [
        {"exercise": "b", "variant": 0, "options": [2, 0, 1]},
        {"exercise": "a", "variant": 1, "options": [3, 2, 1, 0]},
        {"exercise": "c", "variant": 0, "options": [0, 1, 2, 3, 4]},
    ]
    titles = {"a": "Primo", "b": "Secondo", "c": "Terzo"}
    data, files, labels = print_document("Analisi · 2026/2027", "Scritto", "", "", EXERCISES, titles, sheets_for([layout]))
    sheet = json.loads(data)["sheets"][0]
    assert json.loads(data)["header"] is False and "header" not in files
    assert [item["text"] for item in sheet["items"]] == ["x2v1", "x1v2", "x3v1"]
    assert sheet["items"][0]["options"] == ["x2v1o2", "x2v1o0", "x2v1o1"]
    assert sheet["items"][1]["options"] == ["x1v2o3", "x1v2o2", "x1v2o1", "x1v2o0"]
    assert (sheet["last_name"], sheet["matricola"], sheet["code"]) == ("Rossi", "123", 101)
    assert labels["x1v2o3"] == "esercizio «Primo», variante 2, risposta D"
    assert files["x1v2"] == "Domanda"


def test_print_pdf_and_overflow():
    from gradient.exams import print_document
    from gradient.typst_render import render_exam_pdf
    titles = {"a": "Primo", "b": "Secondo", "c": "Terzo"}
    layouts = generate_layouts(EXERCISES, 2, random.Random(7))
    data, files, _ = print_document("Analisi", "Scritto", "15.1.2027", "Durata: *90* minuti.", EXERCISES, titles, sheets_for(layouts))
    pdf, summary, _ = render_exam_pdf(data, files)
    assert pdf.startswith(b"%PDF") and summary == [{"code": 101, "pages": 1}, {"code": 102, "pages": 1}]
    long = [ExerciseCopy("a", [{"text": "Testo molto lungo. " * 600, "options": ["a", "b"], "correct": 0}], False)]
    data, files, _ = print_document("Analisi", "Scritto", "", "", long, {"a": "Lungo"}, sheets_for(generate_layouts(long, 1)))
    assert render_exam_pdf(data, files)[1][0]["pages"] > 1


def test_print_reports_typst_errors_by_fragment():
    import pytest
    from gradient.exams import print_document
    from gradient.typst_render import TypstRenderError, render_exam_pdf
    broken = [ExerciseCopy("a", [{"text": "ok", "options": ["$x", "b"], "correct": 0}], False)]
    data, files, labels = print_document("Analisi", "Scritto", "", "", broken, {"a": "Rotto"}, sheets_for(generate_layouts(broken, 1)))
    with pytest.raises(TypstRenderError) as error:
        render_exam_pdf(data, files)
    assert labels[error.value.issues[0].field] == "esercizio «Rotto», variante 1, risposta A"
    data, files, _ = print_document("Analisi", "Scritto", "", '#import "@preview/altro:1.0.0"', broken[:0] or EXERCISES, {"a": "", "b": "", "c": ""}, sheets_for([]))
    with pytest.raises(TypstRenderError) as error:
        render_exam_pdf(data, files)
    assert error.value.issues[0].field == "header"


OPEN_EXERCISES = [
    ExerciseCopy("x", [{"text": "Primo aperto", "options": [], "correct": None, "solution": "Soluzione"}], False, "open"),
    ExerciseCopy("a", [variant(4, 0)], False),
    ExerciseCopy("y", [{"text": "Secondo aperto", "options": [], "correct": None}, {"text": "Variante", "options": [], "correct": None}], False, "open"),
    ExerciseCopy("b", [variant(3, 1)], False),
]


def test_open_exercises_follow_in_exam_order_and_have_no_key():
    layouts = generate_layouts(OPEN_EXERCISES, 40, random.Random(5))
    assert len({tuple(item["exercise"] for item in layout[:2]) for layout in layouts}) == 2
    for layout in layouts:
        assert [item["exercise"] for item in layout[2:]] == ["x", "y"]
        assert all(item["options"] == [] for item in layout[2:])
        key = answer_key(layout, {exercise.id: exercise for exercise in OPEN_EXERCISES})
        assert len(key) == 2
    assert Counter(layout[3]["variant"] for layout in layouts) == {0: 20, 1: 20}


def test_open_a3_booklet_pdf_and_overflow():
    import numpy as np
    import pypdfium2
    from gradient.exams import PrintSheet, open_print_document
    from gradient.typst_render import OPEN_TEMPLATE, render_exam_pdf
    pair = [OPEN_EXERCISES[0], OPEN_EXERCISES[2]]
    items = [{"exercise": "x", "variant": 0, "options": []}, {"exercise": "y", "variant": 1, "options": []}]
    sheets = [PrintSheet(101, "Rossi", "Ada", "123", items), PrintSheet(None, None, None, None, items)]
    titles = {"x": "Primo", "y": "Secondo"}
    data, files, labels = open_print_document("Analisi", "Scritto", "15.1.2027", "Istruzioni.", pair, titles, {"x": "8", "y": None}, sheets, duration=90)
    assert '"points": "8 punti"' in data and files["x2v2"] == "Variante" and labels["header"] == "intestazione"
    pdf, summary, bubbles = render_exam_pdf(data, files, OPEN_TEMPLATE)
    document = pypdfium2.PdfDocument(pdf)
    # Due fogli A3 orizzontali per studente: fronte (4|1) e retro (2|3).
    assert summary == [] and bubbles == [] and len(document) == 4
    assert round(document[0].get_width() / 72 * 25.4) == 420 and round(document[0].get_height() / 72 * 25.4) == 297
    # Retro capovolto: il retro è lo stesso ruotato di 180°, il fronte non cambia.
    data, files, _ = open_print_document("Analisi", "Scritto", "15.1.2027", "Istruzioni.", pair, titles, {"x": "8", "y": None}, sheets, duration=90, flip_back=True)
    flipped = pypdfium2.PdfDocument(render_exam_pdf(data, files, OPEN_TEMPLATE)[0])
    image = lambda doc, index: np.asarray(doc[index].render(scale=0.5, grayscale=True).to_pil().convert("L"), dtype=np.int16)
    assert np.abs(image(flipped, 0) - image(document, 0)).mean() < 0.5
    rotated = np.abs(image(flipped, 1) - image(document, 1)[::-1, ::-1]).mean()
    assert rotated < np.abs(image(flipped, 1) - image(document, 1)).mean() / 5
    data, files, _ = open_print_document("Analisi", "Scritto", "", "", pair, titles, {}, sheets[:1], paper="a4", flip_back=True)
    assert '"flip_back": false' in data
    document = pypdfium2.PdfDocument(render_exam_pdf(data, files, OPEN_TEMPLATE)[0])
    assert len(document) == 4 and round(document[0].get_width() / 72 * 25.4) == 210
    long = [ExerciseCopy("x", [{"text": "Testo molto lungo. " * 1500, "options": [], "correct": None}], False, "open"), OPEN_EXERCISES[2]]
    data, files, _ = open_print_document("Analisi", "Scritto", "", "", long, titles, {}, sheets[:1])
    assert render_exam_pdf(data, files, OPEN_TEMPLATE)[1] == [{"code": 101, "page": 2}]


def test_open_templates_place_exercises_on_pages():
    """a3-three: un esercizio nelle pagine 2, 3 e 4 del libretto; a4-open: uno per facciata di un A4."""
    import pypdfium2
    from gradient.exams import PrintSheet, open_print_document
    from gradient.typst_render import OPEN_TEMPLATE, render_exam_pdf
    exercises = [ExerciseCopy(name, [{"text": f"Testo {name}", "options": [], "correct": None}], False, "open") for name in ("uno", "due", "tre")]
    titles = {item.id: item.id for item in exercises}

    def pages(template, count, **options):
        chosen = exercises[:count]
        sheet = PrintSheet(101, "Rossi", "Ada", "123", [{"exercise": item.id, "variant": 0, "options": []} for item in chosen])
        data, files, _ = open_print_document("Analisi", "Scritto", "", "Istruzioni.", chosen, titles, {}, [sheet], template=template, **options)
        pdf, summary, bubbles = render_exam_pdf(data, files, OPEN_TEMPLATE)
        assert summary == [] and bubbles == []
        document = pypdfium2.PdfDocument(pdf)
        return [(round(page.get_width() / 72 * 25.4), page.get_textpage().get_text_range()) for page in document]

    def found(text):
        return [name for name in ("uno", "due", "tre") if f"Testo {name}" in text]

    booklet = pages("a3-three", 3, paper="a4")
    assert [found(text) for _, text in booklet] == [[], ["uno"], ["due"], ["tre"]] and "Rossi" in booklet[0][1]
    imposed = pages("a3-three", 3)
    assert [width for width, _ in imposed] == [420, 420] and [found(text) for _, text in imposed] == [["tre"], ["uno", "due"]]
    # Il formato A3 e il retro capovolto non riguardano il foglio A4.
    single = pages("a4-open", 2, paper="a3", flip_back=True)
    assert [width for width, _ in single] == [210, 210] and [found(text) for _, text in single] == [["uno"], ["due"]]
    assert "Rossi" in single[0][1] and "Istruzioni." in single[0][1]

    long = [ExerciseCopy("uno", [{"text": "Testo molto lungo. " * 1500, "options": [], "correct": None}], False, "open"), exercises[1]]
    sheet = PrintSheet(None, None, None, None, [{"exercise": item.id, "variant": 0, "options": []} for item in long])
    data, files, _ = open_print_document("Analisi", "Scritto", "", "", long, titles, {}, [sheet], template="a4-open")
    assert render_exam_pdf(data, files, OPEN_TEMPLATE)[1] == [{"code": None, "page": 1}]


def test_two_parts_are_separate_sheets():
    """a4-two-parts: due fogli autonomi con intestazione completa, prima tutte le prime parti e poi le seconde."""
    import pypdfium2
    from gradient.exams import PrintSheet, open_print_document
    from gradient.typst_render import OPEN_TEMPLATE, render_exam_pdf
    exercises = [ExerciseCopy(f"e{number}", [{"text": f"Testo {number}.", "options": [], "correct": None}], False, "open") for number in range(1, 5)]
    titles = {item.id: item.id for item in exercises}
    layout = [{"exercise": item.id, "variant": 0, "options": []} for item in exercises]

    def render(sheets):
        data, files, _ = open_print_document("Analisi", "Scritto", "7.1.2027", "Istruzioni.", exercises, titles, {}, sheets, duration=60, template="a4-two-parts")
        pdf, summary, _ = render_exam_pdf(data, files, OPEN_TEMPLATE)
        return [page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(pdf)], summary

    pages, summary = render([PrintSheet(101, "Rossi", "Ada", "123", layout), PrintSheet(102, "Bianchi", "Ugo", "456", layout)])
    assert summary == [] and len(pages) == 8
    for page, (code, name, number) in zip(pages, [(101, "Rossi", 1), (101, "", 2), (102, "Bianchi", 1), (102, "", 2),
                                                   (101, "Rossi", 3), (101, "", 4), (102, "Bianchi", 3), (102, "", 4)], strict=True):
        part = "Prima parte" if number <= 2 else "Seconda parte"
        assert f"Esercizio {number}" in page and f"Testo {number}." in page
        assert f"Codice {code} · {part} · pagina {number}" in page
        if name:
            for text in (name, "Matricola", "Analisi · 7.1.2027", f"Scritto — {part}", "60 minuti", "Istruzioni."):
                assert text in page
    assert len(render([PrintSheet(None, None, None, None, layout)])[0]) == 4
    exercises[2].variants[0]["text"] = "Testo molto lungo. " * 1500
    assert render([PrintSheet(None, None, None, None, layout)])[1] == [{"code": None, "page": 3}]


def test_two_parts_a3_are_separate_booklets():
    """a3-two-parts: due libretti A3 autonomi, disposti come nel modello a3, prima tutte le prime parti."""
    import pypdfium2
    from gradient.exams import PrintSheet, open_print_document
    from gradient.typst_render import OPEN_TEMPLATE, render_exam_pdf
    exercises = [ExerciseCopy(f"e{number}", [{"text": f"Testo {number}.", "options": [], "correct": None}], False, "open") for number in range(1, 5)]
    titles = {item.id: item.id for item in exercises}
    layout = [{"exercise": item.id, "variant": 0, "options": []} for item in exercises]
    sheets = [PrintSheet(101, "Rossi", "Ada", "123", layout), PrintSheet(102, "Bianchi", "Ugo", "456", layout)]

    def render(**options):
        data, files, _ = open_print_document("Analisi", "Scritto", "", "Istruzioni.", exercises, titles, {}, sheets, duration=60, template="a3-two-parts", **options)
        pdf, summary, _ = render_exam_pdf(data, files, OPEN_TEMPLATE)
        return [(round(page.get_width() / 72 * 25.4), page.get_textpage().get_text_range()) for page in pypdfium2.PdfDocument(pdf)], summary

    def texts(page):
        return [number for number in range(1, 5) if f"Testo {number}." in page]

    pages, summary = render(paper="a4")
    assert summary == [] and [width for width, _ in pages] == [210] * 16
    for start, code, name, part, first in [(0, 101, "Rossi", "Prima parte", 1), (4, 102, "Bianchi", "Prima parte", 1),
                                           (8, 101, "Rossi", "Seconda parte", 3), (12, 102, "Bianchi", "Seconda parte", 3)]:
        booklet = [text for _, text in pages[start:start + 4]]
        first_page = 1 if first == 1 else 5
        assert [texts(page) for page in booklet] == [[], [first], [], [first + 1]]
        for text in (name, f"Scritto — {part}", "60 minuti", "Istruzioni.", f"esercizio {first + 1}, che inizia a pagina {first_page + 3}"):
            assert text in booklet[0]
        for offset, page in enumerate(booklet):
            assert f"Codice {code} · {part} · pagina {first_page + offset}" in page
    # Imposti: per ogni libretto fronte (4|1) e retro (2|3).
    for flip_back in (False, True):
        imposed, summary = render(flip_back=flip_back)
        assert summary == [] and [width for width, _ in imposed] == [420] * 8
        assert [texts(page) for _, page in imposed] == [[2], [1], [2], [1], [4], [3], [4], [3]]
    exercises[3].variants[0]["text"] = "Testo molto lungo. " * 1500
    assert render()[1] == [{"code": 101, "page": 8}, {"code": 102, "page": 8}]


def test_open_list_flows_to_the_back():
    """a4-list: domande di seguito; se un foglio usa il retro anche gli altri hanno due facciate, oltre è un errore."""
    import pypdfium2
    from gradient.exams import PrintSheet, open_print_document
    from gradient.typst_render import OPEN_TEMPLATE, render_exam_pdf
    exercises = [ExerciseCopy(f"d{number}", [{"text": f"Domanda {number}.", "options": [], "correct": None},
                                             {"text": f"Domanda {number}. " + "Testo lungo. " * 60, "options": [], "correct": None}], False, "open") for number in range(1, 7)]
    titles = {item.id: item.id for item in exercises}

    def render(*variants, count=6):
        sheets = [PrintSheet(101 + index, None, None, None, [{"exercise": item.id, "variant": variant, "options": []} for item in exercises[:count]])
                  for index, variant in enumerate(variants)]
        data, files, _ = open_print_document("Analisi", "Scritto", "", "", exercises[:count], titles, {}, sheets, template="a4-list")
        pdf, summary, _ = render_exam_pdf(data, files, OPEN_TEMPLATE)
        return [page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(pdf)], summary

    pages, summary = render(0, 0)
    assert len(pages) == 2 and summary == []
    assert all(f"Domanda {number}." in page for page in pages for number in range(1, 7))
    assert "Codice 102" in pages[1] and "pagina 1" in pages[1]
    assert len(render(0, count=1)[0]) == 1
    pages, summary = render(0, 1, 0)
    assert len(pages) == 6 and summary == []
    assert "Domanda" not in pages[1] and "Domanda 6." in pages[3] and "Domanda 1." in pages[4]
    for item in exercises:
        item.variants[1]["text"] *= 4
    assert render(1)[1] == [{"code": 101, "page": 3}]


def test_layout_fits():
    """Una variante del compito resta valida se ogni variante dell'esercizio che usa esiste ancora
    con lo stesso numero di risposte e il tipo non cambia; le varianti aggiunte non contano."""
    from gradient.revisions import layout_fits
    layout = [{"exercise": "a", "variant": 1, "options": [2, 0, 1]}, {"exercise": "b", "variant": 0, "options": []}]
    three = {"text": "x", "options": ["1", "2", "3"], "correct": 0}
    two = {"text": "x", "options": ["1", "2"], "correct": 0}
    open_ = {"text": "x", "options": [], "correct": None}
    assert layout_fits(layout, "a", False, [two, three])
    assert layout_fits(layout, "a", False, [two, three, two])
    assert not layout_fits(layout, "a", False, [three])
    assert not layout_fits(layout, "a", False, [three, two])
    assert not layout_fits(layout, "a", True, [two, three])
    # Esercizio aperto: niente caselle, conta soltanto che la variante usata esista.
    assert layout_fits(layout, "b", False, [open_, open_, open_])
    assert not layout_fits(layout, "b", True, [three])
    assert layout_fits(layout, "c", True, [])


def test_solutions_and_practice_documents():
    """Soluzioni: tutte le varianti, risposte mescolate con la giusta segnata e soluzioni degli aperti.
    Testo degli esercizi: niente soluzioni né risposta segnata, risposte nello stesso ordine delle soluzioni."""
    import json
    import pypdfium2
    from gradient.exams import SolutionExercise, solutions_document
    from gradient.typst_render import SOLUTIONS_TEMPLATE, render_exam_pdf
    options = [f"risposta {n}" for n in range(8)]
    exercises = [
        SolutionExercise("a", "Somma", "choice", [{"text": "Prima", "options": options, "correct": 5}, {"text": "Seconda", "options": ["$x$", "$y$"], "correct": 1}], False),
        SolutionExercise("f", "Fisso", "choice", [{"text": "Fisso", "options": options, "correct": 2}], True),
        SolutionExercise("x", "Studio", "open", [{"text": "Aperto", "options": [], "correct": None, "solution": "$x = 2$"},
                                                 {"text": "Senza", "options": [], "correct": None, "solution": " "}], False, "8"),
    ]
    data, files, labels = solutions_document("Analisi · 2026/27", "Scritto", "20.1.2027", exercises, "seme", ("2", "-0,5", "0"))
    document = json.loads(data)
    first, fixed, open_ = document["exercises"]
    solution_order = first["variants"][0]["options"]
    assert sorted(solution_order) == sorted(f"x1v1o{n}" for n in range(8)) and solution_order != sorted(solution_order)
    assert solution_order[first["variants"][0]["correct"]] == "x1v1o5"
    assert first["variants"][1]["options"][first["variants"][1]["correct"]] == "x1v2o1"
    assert fixed["variants"][0]["options"] == [f"x2v1o{n}" for n in range(8)] and fixed["variants"][0]["correct"] == 2
    assert open_ == {"open": True, "points": "8 punti", "variants": [
        {"text": "x3v1", "options": [], "correct": None, "solution": "x3v1s"}, {"text": "x3v2", "options": [], "correct": None, "solution": None}]}
    assert document["points"] == ["2", "\u22120,5", "0"] and files["x3v1s"] == "$x = 2$" and labels["x3v1s"] == "esercizio «Studio», variante 1, soluzione"
    pdf = render_exam_pdf(data, files, SOLUTIONS_TEMPLATE)[0]
    text = "".join(page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(pdf))
    assert "Soluzioni" in text and "Soluzione" in text and "8 punti" in text and "Somma" not in text

    practice, files, _ = solutions_document("Analisi · 2026/27", "Scritto", "", exercises, "seme", ("2", "-0,5", "0"), practice=True)
    document = json.loads(practice)
    first, fixed, open_ = document["exercises"]
    assert first["variants"][0]["options"] == solution_order
    assert fixed["variants"][0]["options"] == [f"x2v1o{n}" for n in range(8)]
    assert all(variant["correct"] is None and variant["solution"] is None for item in document["exercises"] for variant in item["variants"])
    assert "x3v1s" not in files
    assert solutions_document("Analisi · 2026/27", "Scritto", "", exercises, "seme", ("2", "-0,5", "0"), practice=True)[0] == practice
    pdf = render_exam_pdf(practice, files, SOLUTIONS_TEMPLATE)[0]
    text = "".join(page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(pdf))
    assert "Testo esercizi" in text and "Soluzione" not in text
    # Senza esercizi a risposta multipla lo schema di punteggio non compare.
    assert json.loads(solutions_document("A", "B", "", exercises[2:], "seme", ("1", "0", "0"))[0])["points"] is None


def test_review_sheet_marks_given_and_correct_answers():
    import json
    from dataclasses import replace
    from gradient.exams import print_document, review_data
    from gradient.typst_render import render_exam_pdf
    layout = [
        {"exercise": "b", "variant": 0, "options": [2, 0, 1]},
        {"exercise": "a", "variant": 1, "options": [3, 2, 1, 0]},
        {"exercise": "c", "variant": 0, "options": [0, 1, 2, 3, 4]},
    ]
    by_id = {exercise.id: exercise for exercise in EXERCISES}
    key = answer_key(layout, by_id)
    assert key == "CBE"
    review = review_data(layout, by_id, "CA-", "Punteggio 1")
    assert review == {"summary": "Punteggio 1", "marks": [
        {"correct": 2, "given": 2, "status": "right"},
        {"correct": 1, "given": 0, "status": "wrong"},
        {"correct": 4, "given": None, "status": "blank"},
    ]}
    assert [mark["status"] for mark in review_data(layout, by_id, "*?C", "")["marks"]] == ["unsure", "unsure", "wrong"]
    assert review_data(layout, by_id, None, "Senza risposte") == {"summary": "Senza risposte", "marks": []}

    titles = {"a": "Primo", "b": "Secondo", "c": "Terzo"}
    plain = sheets_for([layout])
    data, files, _ = print_document("Analisi", "Scritto", "", "", EXERCISES, titles, plain)
    assert "review" not in json.loads(data)["sheets"][0]
    reviewed, files, _ = print_document("Analisi", "Scritto", "", "", EXERCISES, titles, [replace(plain[0], review=review)])
    assert json.loads(reviewed)["sheets"][0]["review"] == review
    pdf, summary, _ = render_exam_pdf(reviewed, files)
    assert pdf.startswith(b"%PDF") and summary == [{"code": 101, "pages": 1}]
    empty, files, _ = print_document("Analisi", "Scritto", "", "", EXERCISES, titles, [replace(plain[0], review=review_data(layout, by_id, None, "Senza risposte"))])
    assert render_exam_pdf(empty, files)[0].startswith(b"%PDF")
