"""PDF di una vista: dati ricevuti e impaginazione, senza database."""
import pypdfium2
import pytest
from pydantic import ValidationError

from gradient.table_pdf import TablePdfInput
from gradient.typst_render import TABLE_TEMPLATE, render_document_pdf


def content(width=3, count=2, text="Rossi", **changes):
    return {"heading": "Analisi · 2026/2027", "title": "Primo scritto", "details": "20.1.2027",
            "columns": [{"align": "left"}] * width, "header": [[{"text": f"C{index}"} for index in range(width)]],
            "rows": [[{"text": text}] * width for _ in range(count)], **changes}


def pages(data):
    document = pypdfium2.PdfDocument(render_document_pdf(TablePdfInput.model_validate(data).model_dump_json(), TABLE_TEMPLATE))
    return [(page.get_size(), page.get_textpage().get_text_range()) for page in document]


def test_text_is_not_typst_and_header_repeats():
    result = pages(content(count=100, text="#pagebreak() $x$ *a*"))
    assert len(result) > 1
    for number, ((width, height), text) in enumerate(result, 1):
        assert width < height and "C0" in text and "#pagebreak() $x$ *a*" in text
        assert f"pagina {number} di {len(result)}" in text


def test_orientation():
    def landscape(**changes):
        (width, height), _ = pages(content(**changes))[0]
        return width > height
    assert landscape(width=30) and landscape(orientation="landscape")
    assert not landscape(width=30, orientation="portrait")


def test_grouped_header_colors_and_no_rows():
    header = [[{"text": "Cognome", "rowspan": 2}, {"text": "Esercizi", "colspan": 2}], [{"text": "1"}, {"text": "2"}]]
    row = [{"text": "Rossi"}, {"text": "7,5", "color": "#fbd7b5"}, {"text": ""}]
    assert "Esercizi" in pages(content(header=header, rows=[row]))[0][1]
    assert len(pages(content(rows=[]))) == 1


@pytest.mark.parametrize("changes", [
    {"rows": [[{"text": "x"}]]},
    {"header": [[{"text": "x"}]]},
    {"title": "  "},
    {"columns": [], "header": [[]], "rows": []},
    {"rows": [[{"text": "x", "color": "red"}] * 3]},
])
def test_invalid_content(changes):
    with pytest.raises(ValidationError):
        TablePdfInput.model_validate(content(**changes))
