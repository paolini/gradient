"""PDF di una vista di una tabella, con le celle così come le mostra la griglia."""
from typing import Annotated, Literal

from anyio import to_thread
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator

from gradient.auth import check_origin, require_user
from gradient.printing import file_stem, pdf_response, problem, typst_problem
from gradient.services import InputError, Store
from gradient.typst_render import PRINT_TIMEOUT_SECONDS, TABLE_TEMPLATE, TypstRenderError, render_document_pdf

router = APIRouter()
MAX_CELLS = 100_000

Text = Annotated[str, StringConstraints(max_length=10_000)]
Label = Annotated[str, StringConstraints(max_length=500)]


class PdfColumn(BaseModel):
    align: Literal["left", "right", "center"] = "left"
    mono: bool = False


class PdfHeader(BaseModel):
    text: Text
    colspan: int = Field(1, ge=1)
    rowspan: int = Field(1, ge=1)


class PdfCell(BaseModel):
    text: Text
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")] | None = None


class TablePdfInput(BaseModel):
    """Contenuto da stampare: ordine, filtro, selezione, valori e colori sono quelli scelti nel client."""
    heading: Label = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    details: Label = ""
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    columns: list[PdfColumn] = Field(min_length=1, max_length=500)
    header: list[list[PdfHeader]] = Field(min_length=1, max_length=50)
    rows: list[list[PdfCell]]

    @model_validator(mode="after")
    def rectangular(self):
        width = len(self.columns)
        if any(len(row) != width for row in self.rows):
            raise ValueError("Ogni riga deve avere una cella per colonna.")
        # Le celle dell'intestazione, contando quelle unite, coprono esattamente le sue righe.
        if sum(item.colspan * item.rowspan for level in self.header for item in level) != width * len(self.header):
            raise ValueError("L'intestazione non corrisponde alle colonne.")
        if width * len(self.rows) > MAX_CELLS:
            raise ValueError("Tabella troppo grande.")
        return self


@router.post("/tables/{table_id}/pdf", include_in_schema=False)
async def table_pdf(table_id: str, content: TablePdfInput, request: Request, user=Depends(require_user)):
    """Impagina le celle ricevute, senza leggere né modificare la tabella: l'accesso si controlla soltanto
    perché la stampa non sia un servizio aperto a chi non vede la tabella."""
    if getattr(request.state, "api_token", None) is None:
        check_origin(request)
    try:
        await Store(request.app.state.store.database, user.id).check_table_access(table_id)
    except InputError as error:
        return problem(str(error), error.code, 404 if error.code == "NOT_FOUND" else 422)
    try:
        pdf = await to_thread.run_sync(lambda: render_document_pdf(content.model_dump_json(), TABLE_TEMPLATE, PRINT_TIMEOUT_SECONDS))
    except TypstRenderError as error:
        return typst_problem(error, {})
    return pdf_response(pdf, file_stem(content.title), None)
