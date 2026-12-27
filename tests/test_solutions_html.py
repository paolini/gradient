"""Testo e soluzioni in HTML: nulla si perde rispetto al PDF e nessuno script può agire."""
import json
import re

import pytest

from gradient.exams import SolutionExercise, solutions_document
from gradient.typst_render import TypstRenderError, render_solutions_html


def exercise(text, options=(), correct=None, solution=None, kind="open", points=None):
    return SolutionExercise("e", "Titolo interno", kind, [{"text": text, "options": list(options), "correct": correct, "solution": solution}], False, points)


def render(*exercises, practice=False):
    document, files, _ = solutions_document("Corso", "Scritto", "", list(exercises), "seme", ("2", "-0,5", "0"), practice=practice)
    return render_solutions_html(document, files), json.loads(document)


def body(html):
    return html[html.index("<body>"):]


def test_same_order_and_answers_as_the_pdf():
    choice = exercise("Quanto vale $x^2$?", ["uno", "due", "tre", "quattro"], 2, kind="choice")
    html, data = render(choice, exercise("Dimostrare.", solution="Ovvio.", points="10"))
    variant = data["exercises"][0]["variants"][0]
    names = ["uno", "due", "tre", "quattro"]
    shown = re.findall(r"uno|due|tre|quattro", body(html))
    assert shown == [names[int(name[-1])] for name in variant["options"]]
    correct = re.search(r'<li class="correct">(.*?)</li>', html, re.S)[1]
    assert "tre" in correct and "risposta giusta" not in correct and html.count('class="correct"') == 1
    assert "<math" in html and "<svg" not in html and "Ovvio." in html and "10 punti" in html and "Titolo interno" not in html

    practice, _ = render(choice, exercise("Dimostrare.", solution="Ovvio."), practice=True)
    assert re.findall(r"uno|due|tre|quattro", body(practice)) == shown
    assert 'class="correct"' not in practice and "Ovvio" not in practice and "Soluzione" not in practice


@pytest.mark.parametrize("text", [
    "Sia $overline(z)$ il coniugato.",
    "#grid(columns: 2, [a], [b])",
    "#text(fill: red)[rosso]",
    '#import "@preview/cetz:0.5.3"\n#cetz.canvas({ import cetz.draw: *; line((0, 0), (1, 1)) })',
])
def test_lossy_text_becomes_an_image(text):
    html, _ = render(exercise(text), exercise("Normale $x$."))
    # Soltanto il testo interessato.
    assert body(html).count("<svg") == 1 and "Normale" in html and "<math" in html


def test_enumeration_keeps_its_numbering():
    html, _ = render(exercise('#set enum(numbering: "a)", start: 2)\n+ uno\n+ due'))
    assert re.findall(r'<span class="number">(.*?)</span>', html) == ["b)", "c)"] and "<svg" not in html


def test_policy_comes_before_any_content():
    html, _ = render(exercise('#html.elem("script")[alert(1)]'))
    policy = re.search(r'<head><meta http-equiv="Content-Security-Policy" content="([^"]*)">', html)
    assert policy and "default-src 'none'" in policy[1] and "script" not in policy[1]
    assert html.index("Content-Security-Policy") < html.index("<script")


def test_errors():
    with pytest.raises(TypstRenderError):
        render(exercise("$"))
    with pytest.raises(TypstRenderError):
        render(exercise('#import "@preview/altro:1.0.0"'))


def test_only_delimiters_around_tall_content_stretch():
    html, _ = render(exercise("$f'(g(x)) < 1$ e $(1/2)$"))
    first, second = re.findall(r"<math.*?</math>", html, re.S)
    assert first.count('stretchy="false"') == 4 and "&lt;" in first
    assert "stretchy" not in second and "<mfrac>" in second
