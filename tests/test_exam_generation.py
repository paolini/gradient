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
    data, files, _ = print_document("Analisi", "Scritto", "15/01/2027", "Durata: *90* minuti.", EXERCISES, titles, sheets_for(layouts))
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
