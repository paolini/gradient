import base64
from dataclasses import dataclass, field as dataclass_field
import logging
from datetime import date as Date, datetime
from enum import Enum
from pathlib import Path

import strawberry
from anyio import to_thread
from graphql import GraphQLError
from sqlalchemy.exc import SQLAlchemyError
from strawberry.extensions import SchemaExtension
from strawberry.types import ExecutionContext, Info
from strawberry.types.graphql import OperationType

from gradient.cells import GradeScale as GradeScaleData, format_decimal, format_flag, format_grade
from gradient.database import database_error_details
from gradient.exams import answer_key, copy_of
from gradient.csv_import import FIELDS, Mapping, preview_csv
from gradient.recording import FIELD_KINDS, FIELD_NAMES as FIELD_LABELS, ColumnChoice
from gradient import formulas
from gradient.omr import suggested_answer
from gradient.public_access import only_public
from gradient.services import UNCHANGED, ComputedCell, InputError, link_issue, sheet_review, sheet_status, submission_score
from gradient.typst_render import TypstRenderError, render_variant

logger = logging.getLogger(__name__)


class HandledError(GraphQLError):
    """Errore previsto e già gestito: non si registra con traceback."""


class HandledDatabaseError(HandledError):
    """Errore operativo già diagnosticato e registrato dal backend."""


class ReadOnlyTokens(SchemaExtension):
    """Un token API in sola lettura non può eseguire mutation, nemmeno senza effetti sui dati."""

    def on_execute(self):
        context = self.execution_context.context
        api_token = context.get("api_token") if isinstance(context, dict) else None
        if api_token is not None and api_token.read_only and self.execution_context.operation_type == OperationType.MUTATION:
            raise HandledError("Il token API è in sola lettura.", extensions={"code": "READ_ONLY_TOKEN"})
        yield


class PublicOnly(SchemaExtension):
    """Chi non ha fatto l'accesso può chiedere soltanto il campo public. L'endpoint lo rifiuta già con 401:
    questo controllo vale sul documento che si sta davvero per eseguire."""

    def on_execute(self):
        context = self.execution_context.context
        anonymous = isinstance(context, dict) and "user" in context and context["user"] is None
        if anonymous and not only_public(self.execution_context.graphql_document):
            raise HandledError("Accedi per utilizzare Gradient.", extensions={"code": "UNAUTHENTICATED"})
        yield


class GradientSchema(strawberry.Schema):
    def process_errors(
        self,
        errors: list[GraphQLError],
        execution_context: ExecutionContext | None = None,
    ) -> None:
        unexpected = [
            error for error in errors
            if not isinstance(error, HandledError)
            and not isinstance(error.original_error, HandledError)
        ]
        if unexpected:
            super().process_errors(unexpected, execution_context)


@strawberry.type
class Course:
    id: strawberry.ID
    name: str
    academic_year: str
    degree_program: str | None
    teacher_names: str | None = strawberry.field(description="Docenti dell'insegnamento, testo libero indipendente dagli utenti che gestiscono il corso, mostrato nel portale pubblico; assente per chi vede soltanto una prova condivisa.")
    published: bool = strawberry.field(description="Nome, corso di laurea, anno accademico e docenti nel portale pubblico; senza, non si vede nulla del corso.")


@strawberry.type
class CourseTable:
    id: strawberry.ID
    course_id: strawberry.ID
    name: str
    date: Date | None
    location: str | None
    published: bool = strawberry.field(description="Nome e data della prova nel portale pubblico, se il corso è pubblicato.")
    location_published: bool = strawberry.field(description="Luogo della prova nel portale pubblico.")


@strawberry.enum
class ColumnKind(Enum):
    MATRICOLA = "matricola"
    LAST_NAME = "last_name"
    FIRST_NAME = "first_name"
    EMAIL = "email"
    DSA = "dsa"
    DIS = "dis"
    FLAG = "flag"
    GRADE = "grade"
    TEXT = "text"
    CODE = "code"
    NUMBER = "number"
    DATE = "date"


@strawberry.type
class GradeScale:
    maximum: str | None
    allow_above_maximum: bool
    allow_negative: bool
    pass_threshold: str | None
    modifiers: list[str]
    states: list["GradeState"] = strawberry.field(description="Stati che sostituiscono il voto, come «ritirato»: la cella ne contiene la parola nel testo e nei calcoli vale come vuota.")


@strawberry.type(description="Stato di una colonna voto: parola memorizzata nella cella e abbreviazione mostrata nella griglia.")
class GradeState:
    word: str
    abbreviation: str


@strawberry.enum(description="Accesso dell'utente alle celle di una colonna.")
class ColumnAccess(Enum):
    READ = strawberry.enum_value("read", description="Soltanto lettura: colonna calcolata, oppure condivisa in lettura.")
    WRITE = strawberry.enum_value("write", description="Celle modificabili.")


@strawberry.type(description="Colonna della tabella. Chi riceve una condivisione vede soltanto le colonne condivise.")
class TableColumn:
    id: strawberry.ID
    table_id: strawberry.ID
    kind: ColumnKind
    name: str
    grade: GradeScale | None
    formula: "Formula | None" = strawberry.field(description="Albero di valutazione delle colonne calcolate, in sola lettura nella griglia; "
                                                             "soltanto per i docenti del corso.")
    computed: bool = strawberry.field(default=False, description="Colonna calcolata: le celle derivano dalla formula.")
    access: ColumnAccess = strawberry.field(default=ColumnAccess.WRITE, description="Accesso dell'utente alle celle della colonna.")


@strawberry.enum(description="Tipo di un valore nelle formule; ANY e SAME soltanto nei parametri delle funzioni (qualunque tipo; lo stesso tipo del risultato).")
class FormulaValueType(Enum):
    NUMBER = "number"
    BOOLEAN = "boolean"
    TEXT = "text"
    ANY = "any"
    SAME = "same"


@strawberry.type(description="Elemento di una formula: una colonna, un valore (numero, sì/no, testo) oppure una funzione con i suoi argomenti.")
class FormulaNode:
    column: strawberry.ID | None
    number: str | None = strawberry.field(description="Numero decimale con il punto.")
    boolean: bool | None
    text: str | None
    function: str | None = strawberry.field(description="Chiave di una funzione di formulaFunctions.")
    args: list[int] = strawberry.field(description="Argomenti della funzione: indici in Formula.nodes.")


@strawberry.type(description="Albero di valutazione come lista di elementi; root è l'indice della radice.")
class Formula:
    root: int
    nodes: list[FormulaNode]


@strawberry.input
class FormulaNodeInput:
    column: strawberry.ID | None = None
    number: str | None = None
    boolean: bool | None = None
    text: str | None = None
    function: str | None = None
    args: list[int] = strawberry.field(default_factory=list)


@strawberry.input(description="Ogni elemento deve essere usato una volta sola, a partire dalla radice.")
class FormulaInput:
    root: int
    nodes: list[FormulaNodeInput]


@strawberry.type
class FormulaFunction:
    key: str
    label: str
    description: str
    min_args: int
    max_args: int | None = strawberry.field(description="Assente se la funzione accetta quanti argomenti si vuole.")
    arg_labels: list[str] = strawberry.field(description="Nomi degli argomenti per le funzioni con argomenti fissi.")
    arg_types: list[FormulaValueType] = strawberry.field(description="Tipo di ogni argomento; con argomenti a piacere un solo tipo per tutti.")
    result_type: FormulaValueType


@strawberry.type
class FormulaPreviewValue:
    row_id: strawberry.ID
    display: str | None = strawberry.field(description="Valore mostrato; assente se il risultato è vuoto.")


@strawberry.type
class FormulaPreview:
    values: list[FormulaPreviewValue]
    error: str | None = strawberry.field(description="Formula non valida: il motivo.")
    match_count: int | None = strawberry.field(default=None, description="Per le formule sì/no: righe della tabella in cui dà sì.")


@strawberry.type
class Cell:
    column_id: strawberry.ID
    display: str
    flag: bool | None
    grade_base: str | None
    grade_modifier: str
    text: str | None = strawberry.field(description="Testo della cella; nelle colonne data il giorno in formato ISO (2026-07-16).")


@strawberry.type(description="Riga di uno studente. Per chi riceve una condivisione i campi anagrafici delle colonne non condivise "
                              "sono null, e le celle sono soltanto quelle delle colonne condivise.")
class StudentRow:
    id: strawberry.ID
    table_id: strawberry.ID
    matricola: str | None
    first_name: str | None
    last_name: str | None
    email: str | None
    dsa: bool | None
    dis: bool | None
    cells: list[Cell]


@strawberry.type
class RowSort:
    column_id: strawberry.ID
    descending: bool


@strawberry.type
class TableView:
    id: strawberry.ID | None = strawberry.field(description="Assente per la vista predefinita, che non si salva.")
    name: str = strawberry.field(description="Vuoto per la vista predefinita.")
    column_order: list[strawberry.ID]
    hidden_columns: list[strawberry.ID]
    row_sort: list[RowSort]
    uncolored_columns: list[strawberry.ID] = strawberry.field(description="Colonne voto in cui la vista non colora i voti secondo sufficienza e massimo.")
    filter: Formula | None = strawberry.field(description="Filtro delle righe: formula sì/no; si mostrano le righe in cui dà sì.")
    matching_rows: list[strawberry.ID] | None = strawberry.field(description="Righe che soddisfano il filtro, calcolate dal server alla lettura; assente senza filtro.")


def course_type(row, shared: bool = False):
    return Course(id=strawberry.ID(row.id), name=row.name, academic_year=row.academic_year, degree_program=row.degree_program,
                  teacher_names=None if shared else row.teacher_names, published=row.published)


def table_type(row):
    return CourseTable(id=strawberry.ID(row.id), course_id=strawberry.ID(row.course_id), name=row.name, date=row.date, location=row.location,
                       published=row.published, location_published=row.location_published)


def cell_type(cell):
    if isinstance(cell, ComputedCell):
        if isinstance(cell.value, Date):
            return Cell(column_id=strawberry.ID(cell.column_id), display=formulas.display_text(cell.value), flag=None,
                        grade_base=None, grade_modifier="", text=cell.value.isoformat())
        if isinstance(cell.value, formulas.Grade):  # voto riportato intero: stesso contratto di una cella inserita
            grade = cell.value
            return Cell(column_id=strawberry.ID(cell.column_id), display=formulas.display_text(grade), flag=None,
                        grade_base=None if grade.base is None else formulas.plain(grade.base), grade_modifier=grade.modifier, text=grade.state)
        boolean, text = isinstance(cell.value, bool), isinstance(cell.value, str)
        return Cell(column_id=strawberry.ID(cell.column_id), display=formulas.display_text(cell.value), flag=cell.value if boolean else None,
                    grade_base=None if boolean or text else formulas.value_text(cell.value), grade_modifier="", text=cell.value if text else None)
    if cell.flag is not None:
        display = format_flag(cell.flag)
    elif cell.grade_base is not None:
        display = format_grade(cell.grade_base, cell.grade_modifier)
    else:
        display = cell.text_value or ""
    return Cell(
        column_id=strawberry.ID(cell.column_id), display=display, flag=cell.flag,
        grade_base=None if cell.grade_base is None else format_decimal(cell.grade_base).replace(",", "."),
        grade_modifier=cell.grade_modifier or "", text=cell.text_value,
    )


def student_type(pair):
    row, cells = pair
    return StudentRow(
        id=strawberry.ID(row.id), table_id=strawberry.ID(row.table_id), matricola=row.matricola,
        first_name=row.first_name, last_name=row.last_name, email=row.email, dsa=row.dsa, dis=row.dis,
        cells=[cell_type(cell) for cell in cells],
    )


def column_type(column, access=None):
    """access: TableAccess dell'utente; None per i docenti del corso."""
    grade = None
    if column.kind == "grade":
        scale = GradeScaleData.from_json(column.config)
        # Una colonna calcolata non ha modificatori e stati propri, ma riporta quelli dei voti che copia.
        modifiers, states = column.passed_scale if formulas.formula_of(column) else (scale.modifiers, scale.states)
        grade = GradeScale(
            maximum=None if scale.maximum is None else format_decimal(scale.maximum),
            allow_above_maximum=scale.allow_above_maximum, allow_negative=scale.allow_negative,
            pass_threshold=None if scale.pass_threshold is None else format_decimal(scale.pass_threshold),
            modifiers=modifiers, states=[GradeState(word=word, abbreviation=abbreviation) for word, abbreviation in states],
        )
    tree = formulas.formula_of(column)
    teacher = access is None or access.teacher
    # La formula può nominare colonne non condivise: la vedono soltanto i docenti.
    formula = formula_type(tree) if tree and teacher else None
    level = ColumnAccess.READ if tree else ColumnAccess.WRITE
    if access is not None:
        level = ColumnAccess(access.column_access(column))
    return TableColumn(id=strawberry.ID(column.id), table_id=strawberry.ID(column.table_id), kind=ColumnKind(column.kind), name=column.name,
                       grade=grade, formula=formula, computed=bool(tree), access=level)


async def add_column(store, input: "AddColumnInput"):
    # La conversione della formula sta nella coroutine, così i suoi errori diventano errori di input.
    return await store.add_column(str(input.table_id), input.kind.value, input.name, scale_data(input.grade), formula_data(input.formula))


async def update_column(store, input: "UpdateColumnInput"):
    return await store.update_column(str(input.column_id), input.name, scale_data(input.grade), input.kind.value if input.kind else None,
                                     formula_data(input.formula), input.confirm)


async def filter_rows(store, table_id: str, row_filter: "FormulaInput"):
    return await store.filter_rows(table_id, formula_data(row_filter))


async def save_view(store, input: "SaveViewInput"):
    sort = [{"column": str(item.column_id), "descending": item.descending} for item in input.row_sort]
    return await store.save_view(str(input.table_id), str(input.view_id) if input.view_id else None, input.name, [str(item) for item in input.column_order],
                                 [str(item) for item in input.hidden_columns], sort, [str(item) for item in input.uncolored_columns], formula_data(input.filter))


def formula_type(tree: dict) -> Formula:
    root, nodes = formulas.to_flat(tree)
    return Formula(root=root, nodes=[FormulaNode(column=strawberry.ID(node.column) if node.column else None, number=node.number, boolean=node.boolean,
                                                 text=node.text, function=node.function, args=list(node.args)) for node in nodes])


def formula_data(formula: "FormulaInput | None") -> dict | None:
    """Albero dalla lista piatta del contratto; la struttura sbagliata diventa un errore di input."""
    if formula is None:
        return None
    nodes = [formulas.FlatNode(str(node.column) if node.column is not None else None, node.number, node.function, tuple(node.args), node.boolean, node.text)
             for node in formula.nodes]
    try:
        return formulas.from_flat(formula.root, nodes)
    except formulas.FormulaError as error:
        raise InputError("formula", str(error)) from None


@strawberry.type(description="Un'altra prova del corso con le colonne che le formule possono usare: vale la riga con la stessa matricola.")
class LinkableTable:
    table: CourseTable
    columns: list[TableColumn]


def view_type(view):
    return TableView(
        id=strawberry.ID(view.id) if view.id else None, name=view.name,
        column_order=[strawberry.ID(item) for item in view.column_order],
        hidden_columns=[strawberry.ID(item) for item in view.hidden_columns],
        row_sort=[RowSort(column_id=strawberry.ID(item["column"]), descending=item["descending"]) for item in view.row_sort],
        uncolored_columns=[strawberry.ID(item) for item in view.uncolored_columns],
        filter=formula_type(view.row_filter) if view.row_filter else None,
        matching_rows=None if view.matching_rows is None else [strawberry.ID(item) for item in view.matching_rows],
    )


@strawberry.type
class FieldError:
    field: str
    code: str
    message: str


@strawberry.type
class CourseResult:
    course: Course | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class CourseNotesResult:
    notes: str | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class TableResult:
    table: CourseTable | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class StudentResult:
    row: StudentRow | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class StudentsResult:
    rows: list[StudentRow] | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class ColumnResult:
    column: TableColumn | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class ViewResult:
    view: TableView | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class ViewsResult:
    views: list[TableView] | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.input
class GradeScaleInput:
    maximum: str | None = None
    allow_above_maximum: bool = False
    allow_negative: bool = False
    pass_threshold: str | None = None
    modifiers: list[str] = strawberry.field(default_factory=list)
    states: list["GradeStateInput"] = strawberry.field(default_factory=list, description="Stati ammessi; quelli usati nelle celle non si tolgono.")


@strawberry.input
class GradeStateInput:
    word: str
    abbreviation: str


def scale_data(scale: GradeScaleInput | None) -> dict | None:
    if scale is None:
        return None
    return {
        "maximum": scale.maximum, "allow_above_maximum": scale.allow_above_maximum,
        "allow_negative": scale.allow_negative, "pass_threshold": scale.pass_threshold, "modifiers": scale.modifiers,
        "states": [{"word": item.word, "abbreviation": item.abbreviation} for item in scale.states],
    }


@strawberry.input
class AddColumnInput:
    table_id: strawberry.ID
    kind: ColumnKind
    name: str
    grade: GradeScaleInput | None = None
    formula: FormulaInput | None = strawberry.field(default=None, description="Colonna calcolata: soltanto per GRADE e NUMBER, scelta alla creazione.")


@strawberry.input
class UpdateColumnInput:
    column_id: strawberry.ID
    name: str | None = None
    grade: GradeScaleInput | None = None
    kind: ColumnKind | None = strawberry.field(default=None, description=(
        "Nuovo tipo, fra TEXT, CODE, GRADE e NUMBER. Fra TEXT e CODE o fra GRADE e NUMBER le celle non cambiano; "
        "da GRADE o NUMBER a TEXT o CODE diventano testo con il punto decimale (una colonna calcolata fissa il risultato), "
        "al contrario i testi che non sono numeri si cancellano."))
    formula: FormulaInput | None = strawberry.field(default=None, description="Nuova formula di una colonna già calcolata.")
    confirm: bool = strawberry.field(default=False, description=(
        "Conferma un cambio di tipo che non si può annullare (valori cancellati o riscritti, formula o scala perse): "
        "senza conferma la mutation fallisce con il codice CONFIRMATION_REQUIRED e il messaggio spiega che cosa si perde."))


@strawberry.input
class DeleteStudentsInput:
    table_id: strawberry.ID
    row_ids: list[strawberry.ID]


@strawberry.type
class DeleteStudentsResult:
    deleted_ids: list[strawberry.ID] | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.input
class SetCellInput:
    row_id: strawberry.ID
    column_id: strawberry.ID
    value: str


@strawberry.input
class SetCellsInput:
    table_id: strawberry.ID
    column_id: strawberry.ID
    row_ids: list[strawberry.ID]
    value: str


@strawberry.input
class RowSortInput:
    column_id: strawberry.ID
    descending: bool = False


@strawberry.input
class SaveViewInput:
    table_id: strawberry.ID
    view_id: strawberry.ID | None = strawberry.field(default=None, description="Assente per creare una nuova vista.")
    name: str
    column_order: list[strawberry.ID]
    hidden_columns: list[strawberry.ID]
    row_sort: list[RowSortInput]
    uncolored_columns: list[strawberry.ID] = strawberry.field(default_factory=list, description="Colonne voto senza colori.")
    filter: FormulaInput | None = strawberry.field(default=None, description="Filtro delle righe (formula sì/no); assente per nessun filtro.")


@strawberry.input
class CreateCourseInput:
    name: str
    academic_year: str
    degree_program: str | None = None
    teacher_names: str | None = None


@strawberry.input(description="Proprietà del corso; il salvataggio le sostituisce tutte.")
class UpdateCourseInput:
    id: strawberry.ID
    name: str
    academic_year: str
    degree_program: str | None = strawberry.field(default=None, description="Assente o vuoto per nessun corso di laurea.")
    teacher_names: str | None = strawberry.field(default=None, description="Assente o vuoto per nessun elenco di docenti.")


@strawberry.input
class CreateTableInput:
    course_id: strawberry.ID
    name: str
    date: Date | None = None
    location: str | None = None


@strawberry.input
class UpdateTableInput:
    id: strawberry.ID
    name: str
    date: Date | None = strawberry.field(default=strawberry.UNSET, description="Data della prova e dei suoi compiti; assente per lasciarla invariata, null per toglierla.")
    location: str | None = strawberry.field(default=strawberry.UNSET, description="Assente per lasciarlo invariato, null per toglierlo.")


@strawberry.input
class AddStudentInput:
    table_id: strawberry.ID
    matricola: str | None = None
    first_name: str = ""
    last_name: str = ""


@strawberry.input
class CsvMappingInput:
    matricola: int | None = None
    last_name: int | None = None
    first_name: int | None = None
    email: int | None = None
    dsa: int | None = None
    dis: int | None = None


@strawberry.type
class CsvMapping:
    matricola: int | None
    last_name: int | None
    first_name: int | None
    email: int | None
    dsa: int | None
    dis: int | None


@strawberry.type
class CsvIssue:
    row: int | None
    field: str
    message: str


@strawberry.type
class CsvStudent:
    row_number: int
    matricola: str | None
    last_name: str
    first_name: str
    email: str | None
    dsa: bool
    dis: bool


@strawberry.type
class CsvPreview:
    headers: list[str]
    mapping: CsvMapping
    total_rows: int
    rows: list[CsvStudent]
    errors: list[CsvIssue]
    warnings: list[CsvIssue]
    delimiter: str
    header_row: int


@strawberry.input
class PreviewCsvInput:
    content_base64: str
    mapping: CsvMappingInput | None = None


@strawberry.input
class ImportCsvInput:
    table: CreateTableInput
    file: PreviewCsvInput


@strawberry.type
class CsvImportResult:
    table: CourseTable | None
    imported_count: int
    errors: list[CsvIssue]
    warnings: list[CsvIssue]


@strawberry.input
class ImportCsvIntoTableInput:
    table_id: strawberry.ID
    file: PreviewCsvInput


@strawberry.type
class CsvFieldChange:
    field: str = strawberry.field(description="lastName, firstName, email, dsa o dis.")
    old_value: str | None = strawberry.field(description="Valore attuale; i flag valgono true o false, il vuoto è null.")
    new_value: str | None = strawberry.field(description="Valore del CSV, con la stessa codifica.")


@strawberry.type
class CsvStudentUpdate:
    matricola: str
    last_name: str = strawberry.field(description="Cognome attuale nella tabella.")
    first_name: str = strawberry.field(description="Nome attuale nella tabella.")
    changes: list[CsvFieldChange]


@strawberry.type(description="Effetto del CSV su una tabella esistente: si confrontano le matricole.")
class CsvMerge:
    added_count: int = strawberry.field(description="Nuove righe: matricole assenti dalla tabella e righe senza matricola.")
    updated_count: int = strawberry.field(description="Matricole presenti con anagrafica diversa, che viene aggiornata.")
    unchanged_count: int
    absent_count: int = strawberry.field(description="Righe della tabella assenti dal CSV, che restano invariate.")
    updates: list[CsvStudentUpdate] = strawberry.field(description="Al massimo 100 aggiornamenti.")


@strawberry.type
class CsvMergePreview:
    preview: CsvPreview
    merge: CsvMerge | None = strawberry.field(description="Assente se il CSV contiene errori.")


@strawberry.type
class CsvMergeResult:
    merge: CsvMerge | None
    errors: list[CsvIssue]
    warnings: list[CsvIssue]


@dataclass
class MergeOutcome:
    merge: CsvMerge | None = None
    errors: list = dataclass_field(default_factory=list)


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def merge_type(summary) -> CsvMerge | None:
    if summary is None:
        return None
    return CsvMerge(
        added_count=summary.added_count, updated_count=summary.updated_count,
        unchanged_count=summary.unchanged_count, absent_count=summary.absent_count,
        updates=[CsvStudentUpdate(
            matricola=item.matricola, last_name=item.last_name, first_name=item.first_name,
            changes=[CsvFieldChange(field=camel(change.field), old_value=change.old_value, new_value=change.new_value) for change in item.changes],
        ) for item in summary.updates[:100]],
    )


def preview_type(preview) -> CsvPreview:
    return CsvPreview(
        headers=preview.headers, mapping=CsvMapping(**vars(preview.mapping)),
        total_rows=preview.total_rows, rows=[CsvStudent(**vars(row)) for row in preview.rows[:100]],
        errors=[CsvIssue(**vars(error)) for error in preview.errors],
        warnings=[CsvIssue(**vars(warning)) for warning in preview.warnings],
        delimiter=preview.delimiter, header_row=preview.header_row,
    )


async def read_csv(input: PreviewCsvInput):
    mapping = Mapping(**{field: getattr(input.mapping, field) for field in FIELDS}) if input.mapping else None
    return await to_thread.run_sync(lambda: preview_csv(input.content_base64, mapping))


async def execute(operation):
    try:
        return await operation
    except InputError as error:
        raise GraphQLError(str(error), extensions={"code": error.code, "field": error.field}) from None
    except SQLAlchemyError as error:
        code, message = database_error_details(error)
        logger.error("%s [%s]", message, code)
        error_type = HandledDatabaseError if code != "DATABASE_ERROR" else GraphQLError
        raise error_type("Database non disponibile o non inizializzato. Verificare la connessione e le migrazioni.", extensions={"code": "DATABASE_ERROR"}) from None


async def mutate(operation, result_type, field, convert):
    try:
        row = await operation
        return result_type(**{field: convert(row)})
    except InputError as error:
        return result_type(errors=[FieldError(field=error.field, code=error.code, message=str(error))])
    except SQLAlchemyError as error:
        code, message = database_error_details(error)
        logger.error("%s [%s]", message, code)
        error_type = HandledDatabaseError if code != "DATABASE_ERROR" else GraphQLError
        raise error_type("Impossibile salvare i dati. Verificare la connessione e le migrazioni.", extensions={"code": "DATABASE_ERROR"}) from None


@strawberry.enum(description="Tipo di esercizio: a risposta multipla o a risposta aperta.")
class ExerciseKind(Enum):
    CHOICE = "choice"
    OPEN = "open"


@strawberry.enum(description="Modello di stampa del compito.")
class ExamTemplate(Enum):
    A4 = strawberry.enum_value("a4", description="Risposta multipla: un foglio A4 solo fronte per codice, con griglia per la lettura ottica.")
    A3 = strawberry.enum_value("a3", description="Due esercizi aperti: un A3 fronte-retro piegato a libretto per codice.")
    A3_THREE = strawberry.enum_value("a3-three", description="Tre esercizi aperti: un A3 fronte-retro piegato a libretto per codice, con un esercizio in ciascuna delle pagine 2, 3 e 4.")
    A4_OPEN = strawberry.enum_value("a4-open", description="Due esercizi aperti: un A4 fronte-retro per codice, con un esercizio per facciata.")
    A4_TWO_PARTS = strawberry.enum_value("a4-two-parts", description="Quattro esercizi aperti in due parti consegnate separatamente: due A4 fronte-retro per codice, ciascuno con l'intestazione completa e due esercizi, uno per facciata. Il tempo a disposizione vale per ciascuna parte.")
    A3_TWO_PARTS = strawberry.enum_value("a3-two-parts", description="Quattro esercizi aperti in due parti consegnate separatamente: due A3 fronte-retro piegati a libretto per codice, ciascuno con l'intestazione completa e due esercizi, disposti come nel modello A3. Il tempo a disposizione vale per ciascuna parte.")
    A4_LIST = strawberry.enum_value("a4-list", description="Uno o più esercizi aperti di seguito, senza spazio per le risposte: un A4 per codice, che continua sul retro se serve.")


@strawberry.type
class ExerciseVariant:
    id: strawberry.ID
    text: str = strawberry.field(description="Testo della domanda in Typst.")
    options: list[str] = strawberry.field(description="Risposte in Typst, nell'ordine base (A, B, C…); vuoto negli esercizi aperti.")
    correct: int | None = strawberry.field(description="Indice della risposta corretta, da 0; null negli esercizi aperti.")
    solution: str | None = strawberry.field(description="Soluzione in Typst, facoltativa, soltanto negli esercizi aperti; non viene stampata nel compito.")


@strawberry.type
class Exercise:
    id: strawberry.ID = strawberry.field(description="Riferimento dell'archivio personale o degli esercizi di un corso; il contenuto è quello della revisione a cui punta.")
    revision_id: strawberry.ID = strawberry.field(description="Revisione attuale del riferimento; ogni modifica ne crea una nuova.")
    course_id: strawberry.ID | None = strawberry.field(description="Corso di cui fa parte l'esercizio; null nell'archivio personale.")
    title: str
    kind: ExerciseKind
    points: str | None = strawberry.field(description="Punteggio massimo degli esercizi aperti, facoltativo.")
    created_at: datetime
    updated_at: datetime
    variants: list[ExerciseVariant]


@strawberry.type
class ExerciseUsage:
    exam_id: strawberry.ID
    course_id: strawberry.ID
    title: str


@strawberry.type(description="Revisione immutabile di un esercizio; soltanto revisioni e compiti visibili all'utente.")
class ExerciseRevision:
    id: strawberry.ID
    parent_id: strawberry.ID | None = strawberry.field(description="Revisione da cui è stata ricavata; null nelle radici.")
    author: str | None = strawberry.field(description="Nome dell'autore, se l'account esiste ancora.")
    created_at: datetime
    title: str
    kind: ExerciseKind
    points: str | None
    variants: list[ExerciseVariant]
    exams: list[ExerciseUsage] = strawberry.field(description="Compiti visibili che usano esattamente questa revisione.")


@strawberry.type
class ExerciseSummary:
    id: strawberry.ID
    title: str
    kind: ExerciseKind
    points: str | None
    updated_at: datetime
    variant_count: int


@strawberry.type
class ExerciseResult:
    exercise: Exercise | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.input
class ExerciseVariantInput:
    text: str
    options: list[str] = strawberry.field(default_factory=list, description="Vuoto negli esercizi aperti.")
    correct: int | None = strawberry.field(default=None, description="Obbligatorio negli esercizi a risposta multipla.")
    solution: str | None = strawberry.field(default=None, description="Soltanto negli esercizi aperti.")


@strawberry.input
class SaveExerciseInput:
    id: strawberry.ID | None = strawberry.field(default=None, description="Assente per creare un nuovo esercizio.")
    title: str
    variants: list[ExerciseVariantInput]
    kind: ExerciseKind | None = strawberry.field(default=None, description="Tipo (alla creazione predefinito CHOICE, poi quello attuale); cambiarlo crea una nuova revisione come ogni altra modifica.")
    points: str | None = strawberry.field(default=None, description="Punteggio massimo, soltanto negli esercizi aperti; assente o vuoto per nessun punteggio. Il salvataggio sostituisce tutto l'esercizio.")
    course_id: strawberry.ID | None = strawberry.field(default=None, description="Soltanto alla creazione: crea l'esercizio fra gli esercizi del corso anziché nell'archivio personale.")


@strawberry.input
class LinkExerciseInput:
    id: strawberry.ID = strawberry.field(description="Esercizio da collegare.")
    course_id: strawberry.ID | None = strawberry.field(default=None, description="Corso di destinazione; null per l'archivio personale.")


@strawberry.input
class SetExerciseRevisionInput:
    id: strawberry.ID = strawberry.field(description="Esercizio (riferimento nell'archivio personale o negli esercizi del corso).")
    revision_id: strawberry.ID = strawberry.field(description="Revisione visibile dello stesso esercizio, per esempio una più recente ricavata in un compito.")


@strawberry.type
class TypstIssue:
    field: str = strawberry.field(description="text oppure options.N")
    message: str
    line: int | None
    column: int | None


@strawberry.type
class TypstPreview:
    pages: list[str] = strawberry.field(description="Pagine SVG; da mostrare come immagini, non da inserire nel DOM.")
    errors: list[TypstIssue]


def exercise_type(item):
    """Esercizio di un contenitore: l'identificativo è quello del riferimento, il contenuto quello della sua revisione."""
    ref, revision = item.ref, item.revision
    return Exercise(
        id=strawberry.ID(ref.id), revision_id=strawberry.ID(revision.id), course_id=strawberry.ID(item.course_id) if item.course_id else None,
        title=revision.title, kind=ExerciseKind(revision.kind),
        points=optional_decimal(revision.points), created_at=ref.created_at, updated_at=ref.updated_at,
        variants=variants_type(revision.id, revision.variants),
    )


def variants_type(revision_id: str, variants: list[dict]) -> list[ExerciseVariant]:
    return [ExerciseVariant(id=strawberry.ID(f"{revision_id}:{index}"), text=variant["text"], options=list(variant["options"]),
                            correct=variant["correct"], solution=variant.get("solution")) for index, variant in enumerate(variants)]


def revision_type(node) -> ExerciseRevision:
    revision = node.revision
    return ExerciseRevision(
        id=strawberry.ID(revision.id), parent_id=strawberry.ID(revision.parent_id) if revision.parent_id else None, author=node.author,
        created_at=revision.created_at, title=revision.title, kind=ExerciseKind(revision.kind), points=optional_decimal(revision.points),
        variants=variants_type(revision.id, revision.variants),
        exams=[ExerciseUsage(exam_id=strawberry.ID(exam.id), course_id=strawberry.ID(exam.course_id), title=exam.title) for exam in node.exams],
    )


def variant_input(variants: list[ExerciseVariantInput]) -> list[dict]:
    return [{"text": variant.text, "options": list(variant.options), "correct": variant.correct, "solution": variant.solution} for variant in variants]


def optional_decimal(value) -> str | None:
    return format_decimal(value) if value is not None else None


async def preview_variant(variant: ExerciseVariantInput) -> TypstPreview:
    if len(variant.text) > 20000 or len(variant.options) > 10 or any(len(option) > 5000 for option in variant.options):
        return TypstPreview(pages=[], errors=[TypstIssue(field="text", message="Testo troppo lungo per l'anteprima.", line=None, column=None)])
    correct = variant.correct if variant.correct is not None and 0 <= variant.correct < len(variant.options) else None
    try:
        pages = await to_thread.run_sync(lambda: render_variant(variant.text, list(variant.options), correct))
    except TypstRenderError as error:
        return TypstPreview(pages=[], errors=[TypstIssue(**vars(issue)) for issue in error.issues])
    return TypstPreview(pages=pages, errors=[])


@strawberry.type
class ExamExerciseVariant:
    text: str
    options: list[str]
    correct: int | None = strawberry.field(description="Indice della risposta corretta nell'ordine scritto, da 0; null negli esercizi aperti.")
    solution: str | None


@strawberry.type
class ExamExercise:
    id: strawberry.ID
    source_id: strawberry.ID | None = strawberry.field(description="Esercizio dell'archivio personale con lo stesso esercizio (stesso albero di revisioni), se esiste.")
    course_source_id: strawberry.ID | None = strawberry.field(description="Esercizio del corso del compito con lo stesso esercizio (stesso albero di revisioni), se esiste.")
    revision_id: strawberry.ID = strawberry.field(description="Revisione usata dal compito.")
    newer_count: int = strawberry.field(description="Revisioni più recenti visibili dello stesso esercizio, proposte per aggiornare il compito.")
    title: str
    kind: ExerciseKind
    points: str | None
    fixed_options: bool = strawberry.field(description="Risposte stampate nell'ordine scritto, senza permutazione.")
    variants: list[ExamExerciseVariant]


@strawberry.type
class ExamSheetItem:
    exercise_id: strawberry.ID
    variant: int = strawberry.field(description="Indice della variante, da 0.")
    options: list[int] = strawberry.field(description="Per ogni lettera stampata, l'indice della risposta nell'ordine scritto.")


@strawberry.type
class ScanStudent:
    row_id: strawberry.ID
    matricola: str | None
    last_name: str
    first_name: str


@strawberry.type(description="Studente nuovo di un elaborato, con i dati corretti a mano.")
class ScanNewStudent:
    matricola: str | None
    last_name: str
    first_name: str


@strawberry.input
class ScanNewStudentDataInput:
    matricola: str | None = None
    last_name: str = ""
    first_name: str = ""


@strawberry.type(description="Variante del compito: composizione stampata, con un codice (vuoto soltanto se è l'unica).")
class ExamVariant:
    id: strawberry.ID
    code: int | None
    personal: bool
    matricola: str | None = strawberry.field(description="Studente previsto dei codici personalizzati, come stampato.")
    first_name: str | None
    last_name: str | None
    row_id: strawberry.ID | None = strawberry.field(description="Riga della tabella dello studente previsto delle varianti personalizzate; null se la riga è stata eliminata.")
    layout: list[ExamSheetItem] = strawberry.field(description="Composizione del foglio, una voce per posizione.")
    key: str = strawberry.field(description="Lettere corrette nell'ordine del foglio.")
    printed_at: datetime | None = strawberry.field(description="Ultima stampa; null se mai stampata.")
    in_use: bool = strawberry.field(description="Ha elaborati: non si elimina e si ristampa soltanto con le caselle nella stessa posizione.")


@strawberry.type
class ExamSubmissionPoints:
    exercise_id: strawberry.ID
    value: str


@strawberry.type(description="Elaborato: il compito di uno studente, con la sua variante.")
class ExamSubmission:
    id: strawberry.ID
    variant_id: strawberry.ID
    code: int | None
    personal: bool = strawberry.field(description="Variante personale: lo studente previsto è stampato sul foglio.")
    student: ScanStudent | None = strawberry.field(description="Studente effettivo della tabella.")
    student_match: str | None = strawberry.field(description="personal (studente previsto), auto (riconosciuto), review (proposta da confermare), manual (scelto a mano), new (studente nuovo); null da identificare.")
    new_student: ScanNewStudent | None = strawberry.field(description="Dati corretti a mano dello studente nuovo (studentMatch new).")
    student_update: ScanNewStudent | None = strawberry.field(description="Dati anagrafici da aggiornare nella tabella per lo studente.")
    answers: str | None = strawberry.field(description="Risposte confermate della risposta multipla; null senza dati.")
    key: str | None
    score: str | None = strawberry.field(description="Punteggio della risposta multipla secondo lo schema del compito.")
    points: list[ExamSubmissionPoints] = strawberry.field(description="Punti degli esercizi aperti.")
    has_data: bool
    sheet_id: strawberry.ID | None = strawberry.field(description="Foglio scansionato che alimenta l'elaborato.")
    scan_id: strawberry.ID | None
    page: int | None
    created_at: datetime
    updated_at: datetime


@strawberry.type
class Exam:
    id: strawberry.ID
    course_id: strawberry.ID
    title: str
    points_correct: str
    points_wrong: str
    points_blank: str
    header: str = strawberry.field(description="Intestazione in Typst stampata in ogni foglio.")
    date: Date | None = strawberry.field(description="Data della prova: si modifica con updateTable.")
    duration_minutes: int | None = strawberry.field(description="Tempo a disposizione in minuti.")
    complement_correction: bool = strawberry.field(description="Annerire le altre caselle corregge la risposta, annerirle tutte la annulla.")
    template: ExamTemplate
    answers_token: str | None = strawberry.field(description="Codice del link pubblico /r/{codice} con le risposte giuste di ogni codice compito; null se il link non è stato creato. Non cambia mai.")
    answers_enabled: bool = strawberry.field(description="Il link pubblico mostra le risposte soltanto se attivo.")
    text_published: bool = strawberry.field(description="Testo degli esercizi nel portale pubblico, se prova e corso sono pubblicati.")
    solutions_published: bool = strawberry.field(description="Soluzioni nel portale pubblico, se prova e corso sono pubblicati.")
    table_id: strawberry.ID = strawberry.field(description="Prova del compito: i suoi studenti sono i candidati per i fogli dei codici anonimi.")
    created_at: datetime
    updated_at: datetime
    exercises: list[ExamExercise]
    variants: list[ExamVariant]
    submissions: list[ExamSubmission]


@strawberry.type
class ExamSummary:
    id: strawberry.ID
    table_id: strawberry.ID
    title: str
    updated_at: datetime
    exercise_count: int
    variant_count: int
    submission_count: int


@strawberry.type
class ExamResult:
    exam: Exam | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class GenerateExamVariantsResult:
    exam: Exam | None = None
    created_count: int = 0
    warnings: list[str] = strawberry.field(default_factory=list)
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class CreateSubmissionsResult:
    exam: Exam | None = None
    created_count: int = 0
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.input
class CreateExamInput:
    table_id: strawberry.ID = strawberry.field(description="Prova del compito.")
    title: str


@strawberry.input
class UpdateExamInput:
    id: strawberry.ID
    title: str
    points_correct: str
    points_wrong: str
    points_blank: str
    header: str | None = strawberry.field(default=None, description="Assente per lasciarla invariata.")
    duration_minutes: int | None = strawberry.field(default=strawberry.UNSET, description="Assente per lasciarlo invariato, null per toglierlo.")
    complement_correction: bool | None = strawberry.field(default=None, description="Assente per lasciarla invariata.")
    template: ExamTemplate | None = strawberry.field(default=None, description="Assente per lasciarlo invariato.")
    table_id: strawberry.ID | None = strawberry.field(default=None, description="Prova del compito, nello stesso corso; assente per lasciarla invariata.")


@strawberry.input
class AddExamExercisesInput:
    exam_id: strawberry.ID
    exercise_ids: list[strawberry.ID] = strawberry.field(description="Esercizi dell'archivio personale o di un corso da aggiungere in fondo al compito.")


@strawberry.input
class UpdateExamExerciseInput:
    id: strawberry.ID
    fixed_options: bool | None = None
    refresh: bool = strawberry.field(default=False, description="Passa alla revisione visibile più recente dello stesso esercizio.")
    revision_id: strawberry.ID | None = strawberry.field(default=None, description="Revisione visibile dello stesso esercizio da usare nel compito.")


@strawberry.input
class ReviseExamExerciseInput:
    id: strawberry.ID
    title: str
    variants: list[ExerciseVariantInput]
    points: str | None = None
    kind: ExerciseKind | None = strawberry.field(default=None, description="Nuovo tipo; assente per mantenere quello attuale.")


@strawberry.input
class ReorderExamExercisesInput:
    exam_id: strawberry.ID
    exercise_ids: list[strawberry.ID] = strawberry.field(description="Tutti gli esercizi del compito nel nuovo ordine.")


@strawberry.input
class GenerateExamVariantsInput:
    exam_id: strawberry.ID
    personal: bool = strawberry.field(default=False, description="Varianti personalizzate per gli studenti della prova.")
    count: int | None = strawberry.field(default=None, description="Numero di varianti anonime.")


@strawberry.input
class StudentChoiceInput:
    row_id: strawberry.ID | None = strawberry.field(default=None, description="Studente della tabella del compito; null per nessuno.")
    automatic: bool = strawberry.field(default=False, description="Torna allo studente previsto (codici personalizzati) o alla proposta del riconoscimento; ignora rowId.")
    new: bool = strawberry.field(default=False, description="Studente assente dalla tabella, da aggiungere quando si registrano i risultati.")
    update: ScanNewStudentDataInput | None = strawberry.field(default=strawberry.UNSET, description="Con rowId: dati anagrafici da aggiornare nella tabella; null per toglierli, assente per lasciarli.")
    new_student: ScanNewStudentDataInput | None = strawberry.field(default=None, description="Con new: matricola, cognome e nome corretti.")


@strawberry.input
class ExamSubmissionPointsInput:
    exercise_id: strawberry.ID
    value: str = strawberry.field(description="Voto, anche con +, - o L; vuoto per togliere i punti.")


@strawberry.input
class UpdateExamSubmissionInput:
    id: strawberry.ID
    student: StudentChoiceInput | None = strawberry.field(default=None, description="Assente per lasciarlo invariato.")
    answers: str | None = strawberry.field(default=strawberry.UNSET, description="Una lettera per domanda, '-' per la vuota; null le toglie, assente le lascia.")
    points: list[ExamSubmissionPointsInput] | None = strawberry.field(default=None, description="Punti degli esercizi indicati; gli altri restano.")


@strawberry.input
class DeleteExamSubmissionsInput:
    exam_id: strawberry.ID
    submission_ids: list[strawberry.ID]
    with_data: bool = strawberry.field(default=False, description="Conferma l'eliminazione di elaborati con risposte o punti.")


def student_choice(choice):
    """Tupla per Store.apply_submission_student."""
    data = choice.new_student
    return (str(choice.row_id) if choice.row_id else None, choice.automatic, choice.new,
            {"matricola": data.matricola, "last_name": data.last_name, "first_name": data.first_name} if data else None,
            UNCHANGED if choice.update is strawberry.UNSET else None if choice.update is None else
            {"matricola": choice.update.matricola, "last_name": choice.update.last_name, "first_name": choice.update.first_name})


def given(value):
    """Valore di un campo facoltativo: None sia se assente sia se null (clear_* distingue i due casi)."""
    return None if value is strawberry.UNSET else value


def new_student_type(data):
    return ScanNewStudent(matricola=data.get("matricola"), last_name=data.get("last_name") or "", first_name=data.get("first_name") or "") if data else None


def student_update_type(submission):
    update = submission.student_update
    return new_student_type(update) if update and update.get("row_id") == submission.row_id else None


def exam_type(data):
    exam = data.exam
    copies = {item.id: copy_of(item) for item in data.exercises}
    variants = {variant.id: variant for variant in data.variants}
    used = {item.variant_id for item in data.submissions}
    submissions = []
    for item in data.submissions:
        variant = variants[item.variant_id]
        answers, key, score = submission_score(exam, variant, copies, item.answers)
        sheet_id, scan_id, page = data.sources.get(item.id, (None, None, None))
        submissions.append(ExamSubmission(
            id=strawberry.ID(item.id), variant_id=strawberry.ID(variant.id), code=variant.code, personal=variant.first_name is not None,
            student=scan_student(data.rows.get(item.row_id)) if item.row_id else None, student_match=item.student_match,
            new_student=new_student_type(item.new_student), student_update=student_update_type(item),
            answers=answers, key=key or None, score=None if score is None else format_decimal(score),
            points=[ExamSubmissionPoints(exercise_id=strawberry.ID(exercise_id), value=value) for exercise_id, value in (item.points or {}).items()],
            has_data=item.answers is not None or bool(item.points),
            sheet_id=strawberry.ID(sheet_id) if sheet_id else None, scan_id=strawberry.ID(scan_id) if scan_id else None, page=page,
            created_at=item.created_at, updated_at=item.updated_at,
        ))
    return Exam(
        id=strawberry.ID(exam.id), course_id=strawberry.ID(exam.course_id), title=exam.title,
        points_correct=format_decimal(exam.points_correct), points_wrong=format_decimal(exam.points_wrong),
        points_blank=format_decimal(exam.points_blank), header=exam.header or "", date=data.table.date, duration_minutes=exam.duration_minutes, complement_correction=exam.complement_correction, template=ExamTemplate(exam.template), answers_token=exam.answers_token, answers_enabled=exam.answers_enabled,
        text_published=exam.text_published, solutions_published=exam.solutions_published,
        table_id=strawberry.ID(exam.table_id), created_at=exam.created_at, updated_at=exam.updated_at,
        exercises=[ExamExercise(
            id=strawberry.ID(item.id), source_id=strawberry.ID(item.source_id) if item.source_id else None,
            course_source_id=strawberry.ID(item.course_source_id) if item.course_source_id else None, title=item.title,
            revision_id=strawberry.ID(item.revision_id), newer_count=item.newer_count,
            kind=ExerciseKind(item.kind), points=optional_decimal(item.points), fixed_options=item.fixed_options,
            variants=[ExamExerciseVariant(text=v["text"], options=list(v["options"]), correct=v["correct"], solution=v.get("solution")) for v in item.variants],
        ) for item in data.exercises],
        variants=[ExamVariant(
            id=strawberry.ID(variant.id), code=variant.code, personal=variant.first_name is not None, matricola=variant.matricola,
            first_name=variant.first_name, last_name=variant.last_name, row_id=strawberry.ID(variant.row_id) if variant.row_id else None,
            key=answer_key(variant.layout, copies),
            layout=[ExamSheetItem(exercise_id=strawberry.ID(item["exercise"]), variant=item["variant"], options=list(item["options"])) for item in variant.layout],
            printed_at=variant.printed_at, in_use=variant.id in used,
        ) for variant in data.variants],
        submissions=submissions,
    )


def generated_type(generated):
    return GenerateExamVariantsResult(exam=exam_type(generated.data), created_count=generated.created, warnings=generated.warnings)


@strawberry.type
class ScanQuestion:
    status: str = strawberry.field(description="answered, corrected, cancelled, blank, multiple, uncertain.")
    levels: list[float] = strawberry.field(description="Annerimento normalizzato di ogni casella: 0 vuota, 1 come le caselle stampate piene.")
    suggestion: str | None = strawberry.field(default=None, description="Per un segno incerto, risposta proposta da confermare: lettera, '-' per la vuota; null se non si può proporre.")


@strawberry.type
class ScanHandwriting:
    last_name: str
    first_name: str
    matricola: str


@strawberry.type
class ScanSheet:
    id: strawberry.ID
    scan_id: strawberry.ID
    page: int
    code: int | None
    status: str = strawberry.field(description="processing (scansione ancora in lettura), ok, review (elaborato, risposte o studente da rivedere), reviewed (rivisto a mano), error (pagina non leggibile), discarded (scartato).")
    answers_to_review: bool = strawberry.field(description="Lettura delle risposte incerta, non ancora confermata.")
    student_to_confirm: bool = strawberry.field(description="Codice anonimo il cui studente è soltanto proposto o non ancora scelto.")
    read_answers: str | None = strawberry.field(description="Una lettera per domanda; '-' vuota o annullata, '*' multipla, '?' incerta.")
    reviewed_answers: str | None = strawberry.field(description="Risposte dell'elaborato confermate a mano dopo la lettura.")
    answers: str | None = strawberry.field(description="Risposte dell'elaborato del foglio, se confermate, altrimenti quelle lette.")
    key: str | None
    score: str | None = strawberry.field(description="Punteggio secondo lo schema del compito; assente se restano risposte multiple o incerte.")
    last_name: str | None
    first_name: str | None
    matricola: str | None
    personal: bool
    warnings: list[str]
    error: str | None
    questions: list[ScanQuestion]
    student: ScanStudent | None = strawberry.field(description="Studente della tabella dell'elaborato del foglio.")
    student_match: str | None = strawberry.field(description="auto (abbinato dal riconoscimento), review (proposta da confermare), manual (scelto a mano).")
    match_margin: float | None = strawberry.field(description="Scarto del riconoscimento tra il primo e il secondo candidato; più è grande, più l'abbinamento è sicuro.")
    handwriting: ScanHandwriting | None = strawberry.field(description="Lettura libera della scrittura a mano, se riconosciuta.")
    new_student: ScanNewStudent | None = strawberry.field(default=None, description="Dati corretti a mano dello studente nuovo (studentMatch new).")
    student_update: ScanNewStudent | None = strawberry.field(default=None, description="Dati anagrafici da aggiornare nella tabella per lo studente abbinato.")
    submission_id: strawberry.ID | None = strawberry.field(default=None, description="Elaborato alimentato dal foglio.")
    link_issue: str | None = strawberry.field(default=None, description="Perché il foglio non alimenta un elaborato: unknown (codice non del compito), unused (variante inutilizzata), taken (l'elaborato del codice ha già dati o un altro foglio).")
    link_choices: list["ScanSheetLinkChoice"] = strawberry.field(default_factory=list, description="Elaborati del codice del foglio, per scegliere a quale appartiene.")


@strawberry.type
class ScanSheetLinkChoice:
    submission_id: strawberry.ID
    student: str = strawberry.field(description="Studente effettivo, o previsto, dell'elaborato; vuoto se da identificare.")
    has_data: bool
    page: int | None = strawberry.field(description="Pagina del foglio che lo alimenta, se è di questa scansione.")


@strawberry.type
class ExamScan:
    id: strawberry.ID
    exam_id: strawberry.ID
    filename: str
    status: str = strawberry.field(description="queued, running, done, failed, interrupted.")
    table_id: strawberry.ID | None = strawberry.field(description="Tabella i cui studenti sono candidati per i fogli dei codici anonimi.")
    pages_total: int | None
    pages_done: int
    error: str | None
    created_at: datetime
    sheet_count: int
    review_count: int
    error_count: int
    sheets: list[ScanSheet] | None = strawberry.field(default=None, description="Presente soltanto in examScan.")


@strawberry.type
class ExamScanResult:
    scan: ExamScan | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.input
class AssignScanSheetStudentInput:
    id: strawberry.ID
    row_id: strawberry.ID | None = strawberry.field(default=None, description="Studente della tabella della scansione; null per nessuno.")
    automatic: bool = strawberry.field(default=False, description="Torna alla proposta del riconoscimento, ignorando rowId.")
    new: bool = strawberry.field(default=False, description="Studente assente dalla tabella, da aggiungere quando si registrano i risultati; ignora rowId.")
    new_student: ScanNewStudentDataInput | None = strawberry.field(default=None, description="Con new: matricola, cognome e nome corretti; assente per lasciare quelli salvati.")


@strawberry.enum(description="Dati degli elaborati registrabili nella tabella.")
class RecordField(Enum):
    CODE = "code"
    ANSWERS = "answers"
    KEY = "key"
    SCORE = "score"
    CORRECT = "correct"
    WRONG = "wrong"
    BLANK = "blank"


@strawberry.input
class RecordColumnInput:
    field: RecordField
    column_id: strawberry.ID | None = strawberry.field(default=None, description="Colonna esistente della tabella del compito, del tipo del dato.")
    new_name: str | None = strawberry.field(default=None, description="Nome di una nuova colonna; ignorato con columnId.")


@strawberry.type
class RecordColumn:
    field: RecordField
    label: str
    kind: ColumnKind = strawberry.field(description="Tipo della colonna: CODE (accetta anche colonne TEXT), GRADE oppure NUMBER (accetta anche colonne GRADE).")
    column_id: strawberry.ID | None
    new_name: str | None


@strawberry.type
class RecordValue:
    field: RecordField
    value: str
    current: str | None = strawberry.field(description="Valore già nella cella; null se vuota o se lo studente è nuovo.")
    status: str = strawberry.field(description="new (cella vuota), same (valore uguale), different (si sovrascrive soltanto con conferma).")


@strawberry.type
class RecordEntry:
    submission_id: strawberry.ID
    code: int | None
    row_id: strawberry.ID | None = strawberry.field(description="Riga della tabella; null per uno studente nuovo, da aggiungere.")
    matricola: str | None
    last_name: str
    first_name: str
    values: list[RecordValue]
    student_changes: list["RecordStudentChange"] = strawberry.field(description="Dati anagrafici da aggiornare nella riga, indicati sull'elaborato.")


@strawberry.type
class RecordStudentChange:
    field: str = strawberry.field(description="matricola, lastName o firstName.")
    current: str | None
    value: str | None


@strawberry.type
class RecordSkipped:
    submission_id: strawberry.ID
    code: int | None
    reason: str


@strawberry.type
class RecordPreview:
    table_id: strawberry.ID
    columns: list[RecordColumn] = strawberry.field(description="Colonne scelte o proposte, nell'ordine dei dati; i dati senza colonna non si registrano.")
    entries: list[RecordEntry]
    skipped: list[RecordSkipped]


@strawberry.input
class RecordNewStudentInput:
    submission_id: strawberry.ID
    matricola: str | None = None
    last_name: str = ""
    first_name: str = ""


@strawberry.input
class RecordExamResultsInput:
    exam_id: strawberry.ID
    columns: list[RecordColumnInput] = strawberry.field(description="Dati da registrare e loro colonne; i dati assenti non si registrano.")
    overwrite: bool = strawberry.field(default=False, description="Sovrascrive le celle con un valore diverso; altrimenti restano invariate.")
    new_students: list[RecordNewStudentInput] = strawberry.field(default_factory=list, description="Studenti nuovi da aggiungere, con i dati confermati; gli altri non si registrano.")
    update_students: list[strawberry.ID] = strawberry.field(default_factory=list, description="Elaborati i cui dati anagrafici indicati si applicano alla riga della tabella.")


@strawberry.type
class RecordSummary:
    written: int = strawberry.field(description="Celle scritte, comprese quelle sovrascritte.")
    overwritten: int
    kept: int = strawberry.field(description="Celle con un valore diverso lasciate invariate.")
    added_students: int
    created_columns: int
    skipped: int = strawberry.field(description="Elaborati non registrati.")
    updated_students: int = strawberry.field(description="Righe della tabella con i dati anagrafici aggiornati.")


@strawberry.type
class RecordResult:
    summary: RecordSummary | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


def record_choices(columns):
    if columns is None:
        return None
    return [ColumnChoice(column.field.value, column_id=str(column.column_id) if column.column_id else None, new_name=column.new_name) for column in columns]


def record_preview_type(plan):
    return RecordPreview(
        table_id=strawberry.ID(plan.table_id),
        columns=[RecordColumn(field=RecordField(choice.field), label=FIELD_LABELS[choice.field],
                                  kind=ColumnKind(FIELD_KINDS[choice.field]), column_id=strawberry.ID(choice.column_id) if choice.column_id else None,
                                  new_name=choice.new_name) for choice in plan.columns],
        entries=[RecordEntry(submission_id=strawberry.ID(entry.submission_id), code=entry.code,
                                 row_id=strawberry.ID(entry.row_id) if entry.row_id else None, matricola=entry.matricola,
                                 last_name=entry.last_name, first_name=entry.first_name,
                                 values=[RecordValue(field=RecordField(item.field), value=item.value, current=item.current, status=item.status) for item in entry.values],
                                 student_changes=[RecordStudentChange(field={"last_name": "lastName", "first_name": "firstName"}.get(change.field, change.field),
                                                                          current=change.current, value=change.value) for change in entry.changes])
                 for entry in plan.entries],
        skipped=[RecordSkipped(submission_id=strawberry.ID(item.submission_id), code=item.code, reason=item.reason) for item in plan.skipped],
    )


def record_summary_type(summary):
    return RecordSummary(written=summary.written, overwritten=summary.overwritten, kept=summary.kept,
                             added_students=summary.added_students, created_columns=summary.created_columns, skipped=summary.skipped,
                             updated_students=summary.updated_students)


@strawberry.input
class ReviewScanSheetInput:
    id: strawberry.ID
    answers: str | None = strawberry.field(description="Una lettera per domanda, '-' per la vuota; null torna alla lettura ottica.")


@strawberry.input
class ScanSheetLinkInput:
    submission_id: strawberry.ID | None = strawberry.field(default=None, description="Elaborato con lo stesso codice: lo stesso foglio letto di nuovo, i cui dati si sostituiscono.")
    new: bool = strawberry.field(default=False, description="Nuovo elaborato della variante del codice: per esempio una fotocopia data a un altro studente.")
    discard: bool = strawberry.field(default=False, description="Scarta il foglio: non alimenta nessun elaborato.")


@strawberry.input
class ConfirmScanSheetInput:
    id: strawberry.ID
    link: ScanSheetLinkInput | None = strawberry.field(default=None, description="Elaborato a cui appartiene il foglio; assente per lasciarlo invariato.")
    answers: str | None = strawberry.field(default=strawberry.UNSET, description="Risposte confermate; assenti per lasciarle invariate, null per tornare alla lettura ottica.")
    student: StudentChoiceInput | None = strawberry.field(default=None, description="Studente dell'elaborato; assente per lasciarlo invariato.")


def scan_summary_type(scan, total, review, errors, sheets=None):
    return ExamScan(
        id=strawberry.ID(scan.id), exam_id=strawberry.ID(scan.exam_id), filename=scan.filename, status=scan.status,
        table_id=strawberry.ID(scan.table_id) if scan.table_id else None, pages_total=scan.pages_total, pages_done=scan.pages_done, error=scan.error, created_at=scan.created_at,
        sheet_count=total, review_count=review, error_count=errors, sheets=sheets,
    )


def scan_student(row):
    return ScanStudent(row_id=strawberry.ID(row.id), matricola=row.matricola, last_name=row.last_name, first_name=row.first_name) if row else None


def sheet_types(data) -> list["ScanSheet"]:
    context = data.context
    sheets = []
    pages = {(sheet.scan_id, sheet.submission_id): sheet.page for sheet in data.sheets if sheet.submission_id}
    for sheet in data.sheets:
        variant = context.variant(sheet)
        submission = context.submission(sheet)
        link, answers_pending, student_pending = sheet_review(sheet, context)
        answers = submission.answers if submission is not None and submission.answers is not None else sheet.read_answers
        key = score = None
        if variant is not None:
            _, key, score = submission_score(data.exam, variant, data.copies, answers)
        issue = link_issue(sheet, context)
        choices = []
        if issue == "taken":
            for item in context.by_variant.get(variant.id, []):
                row = data.rows.get(item.row_id) if item.row_id else None
                name = f"{row.last_name} {row.first_name}".strip() if row else (f"{variant.last_name or ''} {variant.first_name or ''}".strip() if item.student_match == "personal" else "")
                choices.append(ScanSheetLinkChoice(submission_id=strawberry.ID(item.id), student=name, has_data=item.answers is not None or bool(item.points),
                                                   page=pages.get((sheet.scan_id, item.id))))
        sheets.append(ScanSheet(
            id=strawberry.ID(sheet.id), scan_id=strawberry.ID(sheet.scan_id), page=sheet.page, code=sheet.code, status=sheet_status(sheet, context),
            answers_to_review=answers_pending, student_to_confirm=student_pending,
            read_answers=sheet.read_answers, reviewed_answers=submission.answers if submission is not None and sheet.status == "reviewed" else None,
            answers=answers, key=key, score=None if score is None else format_decimal(score),
            last_name=variant.last_name if variant else None, first_name=variant.first_name if variant else None,
            matricola=variant.matricola if variant else None, personal=bool(variant and variant.first_name is not None),
            warnings=list(sheet.warnings or []), error=sheet.error,
            questions=[ScanQuestion(status=item["status"], levels=list(item["levels"]),
                                    suggestion=suggested_answer(item["levels"], data.exam.complement_correction) if item["status"] == "uncertain" else None)
                       for item in sheet.details or []],
            student=scan_student(data.rows.get(submission.row_id)) if submission is not None and submission.row_id else None,
            student_match=submission.student_match if submission is not None else None,
            match_margin=submission.match_margin if submission is not None else None,
            handwriting=ScanHandwriting(**{key: (sheet.handwriting.get(field) or {}).get("text", "") for key, field in
                                           (("last_name", "last_name"), ("first_name", "first_name"), ("matricola", "matricola"))})
            if sheet.handwriting else None,
            new_student=new_student_type(submission.new_student) if submission is not None else None,
            student_update=student_update_type(submission) if submission is not None else None,
            submission_id=strawberry.ID(submission.id) if submission is not None else None,
            link_issue=issue, link_choices=choices,
        ))
    return sheets


def scan_type(data):
    sheets = sheet_types(data)
    review = sum(1 for sheet in sheets if sheet.status == "review")
    errors = sum(1 for sheet in sheets if sheet.status == "error")
    return scan_summary_type(data.scan, len(sheets), review, errors, sheets)


@strawberry.type
class User:
    id: strawberry.ID
    name: str
    email: str

    @strawberry.field(description="Provider delle identità di accesso dell'utente.")
    async def providers(self, info: Info) -> list[str]:
        return await execute(info.context["store"].my_providers())


@strawberry.type
class ApiToken:
    id: strawberry.ID
    name: str
    read_only: bool
    created_at: datetime
    expires_at: datetime | None = strawberry.field(description="Assente se il token non scade.")
    last_used_at: datetime | None = strawberry.field(description="Approssimato all'ora.")


@strawberry.input
class CreateApiTokenInput:
    name: str
    read_only: bool = False
    expires_in_days: int | None = strawberry.field(default=None, description="Durata in giorni; senza giorni né ore il token non scade.")
    expires_in_hours: int | None = strawberry.field(default=None, description="Durata in ore, in alternativa ai giorni.")


@strawberry.type
class ApiTokenResult:
    token: ApiToken | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class CreatedApiToken:
    token: ApiToken | None = None
    secret: str | None = strawberry.field(default=None, description="Valore da usare come Bearer; restituito soltanto alla creazione.")
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type(description="Docente del corso; tutti i docenti hanno gli stessi permessi.")
class CourseTeacher:
    user_id: strawberry.ID
    name: str
    email: str
    providers: list[str] = strawberry.field(description="Provider delle identità di accesso del docente.")
    me: bool = strawberry.field(description="Vero per l'utente autenticato.")
    since: datetime


@strawberry.type(description="Invito monouso, non ancora usato né scaduto, a diventare docente del corso o a entrare in una condivisione.")
class CourseInvitation:
    id: strawberry.ID
    created_at: datetime
    expires_at: datetime
    created_by: str | None = strawberry.field(description="Nome di chi l'ha creato, se l'account esiste ancora.")


@strawberry.type
class CourseInvitationResult:
    invitation: CourseInvitation | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class CreatedCourseInvitation:
    invitation: CourseInvitation | None = None
    token: str | None = strawberry.field(default=None, description="Segreto dell'invito da inserire nel link; restituito soltanto alla creazione.")
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type(description="Corso di un invito, mostrato prima di accettarlo.")
class InvitationPreview:
    course: Course
    already_teacher: bool


def invitation_type(row):
    invitation, created_by = row
    return CourseInvitation(id=strawberry.ID(invitation.id), created_at=invitation.created_at, expires_at=invitation.expires_at, created_by=created_by)


@strawberry.type(description="Utente di una condivisione.")
class ShareMember:
    user_id: strawberry.ID
    name: str
    email: str
    since: datetime


@strawberry.type(description="Condivisione di una tabella con utenti che non sono docenti del corso: vedono soltanto le colonne "
                              "elencate e modificano soltanto le celle di quelle in scrittura.")
class TableShare:
    id: strawberry.ID
    table_id: strawberry.ID
    name: str
    read_columns: list[strawberry.ID] = strawberry.field(description="Colonne soltanto in lettura.")
    write_columns: list[strawberry.ID] = strawberry.field(description="Colonne in scrittura, che sono anche leggibili.")
    members: list[ShareMember]
    invitations: list[CourseInvitation] = strawberry.field(description="Inviti in attesa.")


@strawberry.type
class TableShareResult:
    share: TableShare | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type
class DeletedShareResult:
    id: strawberry.ID | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type(description="Tabella condivisa con l'utente, con il suo corso.")
class SharedTable:
    table: CourseTable
    course: Course


@strawberry.type
class SharedTableResult:
    table: SharedTable | None = None
    errors: list[FieldError] = strawberry.field(default_factory=list)


@strawberry.type(description="Tabella di un invito a una condivisione, mostrata prima di accettarlo.")
class ShareInvitationPreview:
    table: SharedTable
    already_member: bool
    teacher: bool = strawberry.field(description="L'utente è docente del corso: vede già tutta la tabella e non può accettare.")


@strawberry.input
class TableShareInput:
    name: str | None = strawberry.field(default=None, description="Facoltativo: alla creazione senza nome se ne usa uno generico, nella modifica resta quello attuale.")
    read_columns: list[strawberry.ID] = strawberry.field(default_factory=list, description="Colonne soltanto in lettura.")
    write_columns: list[strawberry.ID] = strawberry.field(default_factory=list, description="Colonne in scrittura; non anagrafiche né calcolate.")


def share_type(data) -> TableShare:
    return TableShare(
        id=strawberry.ID(data.share.id), table_id=strawberry.ID(data.share.table_id), name=data.share.name,
        read_columns=[strawberry.ID(item) for item in data.read_columns], write_columns=[strawberry.ID(item) for item in data.write_columns],
        members=[ShareMember(user_id=strawberry.ID(user.id), name=user.name, email=user.email, since=member.created_at) for member, user in data.members],
        invitations=[invitation_type(row) for row in data.invitations],
    )


def shared_table_type(pair) -> SharedTable:
    table, course = pair
    return SharedTable(table=table_type(table), course=course_type(course, shared=True))


SHARES_FROM_BROWSER = "Le condivisioni si gestiscono soltanto dall'interfaccia web."


def api_token_type(row):
    return ApiToken(id=strawberry.ID(row.id), name=row.name, read_only=row.read_only, created_at=row.created_at,
                    expires_at=row.expires_at, last_used_at=row.last_used_at)


def require_browser_session(info: Info, message: str = "I token API si gestiscono soltanto dall'interfaccia web."):
    # Un token non può crearne altri né cambiare chi accede a un corso: serve il login interattivo.
    if info.context.get("api_token") is not None:
        raise HandledError(message, extensions={"code": "SESSION_REQUIRED"})


TEACHERS_FROM_BROWSER = "I docenti e gli inviti del corso si gestiscono soltanto dall'interfaccia web."


@strawberry.type(description="Corso pubblicato nel portale.")
class PublicCourseSummary:
    id: strawberry.ID
    name: str
    academic_year: str
    degree_program: str | None


@strawberry.type(description="Materiali pubblicati di un compito; null se il docente non li ha pubblicati.")
class PublicExam:
    id: strawberry.ID
    title: str
    text_url: str | None
    solutions_url: str | None
    answers_url: str | None


@strawberry.type
class PublicTable:
    name: str
    date: Date | None
    location: str | None
    exams: list[PublicExam]


@strawberry.type(description="Ciò che i docenti hanno pubblicato di un corso.")
class PublicCourse:
    id: strawberry.ID
    name: str
    academic_year: str
    degree_program: str | None
    teacher_names: str | None
    tables: list[PublicTable]


@strawberry.type(description="Compito pubblicato, con il corso e la prova a cui appartiene.")
class PublicExamPage:
    course: PublicCourseSummary
    table_name: str
    date: Date | None
    exam: PublicExam


def public_exam_type(exam) -> PublicExam:
    return PublicExam(id=strawberry.ID(exam.id), title=exam.title,
                      text_url=f"/compiti/{exam.id}/testo.pdf" if exam.text else None,
                      solutions_url=f"/compiti/{exam.id}/soluzioni.pdf" if exam.solutions else None,
                      answers_url=f"/r/{exam.answers_token}" if exam.answers_token else None)


def public_summary_type(course) -> PublicCourseSummary:
    return PublicCourseSummary(id=strawberry.ID(course.id), name=course.name, academic_year=course.academic_year, degree_program=course.degree_program)


@strawberry.type(description="Unica parte dell'API disponibile senza accesso. Usa tipi propri: non aggiungervi campi dei tipi riservati.")
class Public:
    @strawberry.field(description="Corsi pubblicati, dal più recente.")
    async def courses(self, info: Info) -> list[PublicCourseSummary]:
        return [public_summary_type(course) for course in await execute(info.context["store"].portal_courses())]

    @strawberry.field(description="Null se il compito non esiste o non ha nulla di pubblicato.")
    async def exam(self, info: Info, id: strawberry.ID) -> PublicExamPage | None:
        found = await execute(info.context["store"].portal_exam_page(str(id)))
        if found is None:
            return None
        data, table, exam = found
        return PublicExamPage(course=public_summary_type(data.course), table_name=table.name, date=table.date, exam=public_exam_type(exam))

    @strawberry.field(description="Null se il corso non esiste o non è pubblicato.")
    async def course(self, info: Info, id: strawberry.ID) -> PublicCourse | None:
        data = await execute(info.context["store"].portal_course(str(id)))
        if data is None:
            return None
        return PublicCourse(id=strawberry.ID(data.course.id), name=data.course.name, academic_year=data.course.academic_year, degree_program=data.course.degree_program, teacher_names=data.course.teacher_names,
                            tables=[PublicTable(name=table.name, date=table.date, location=table.location,
                                                exams=[public_exam_type(exam) for exam in table.exams]) for table in data.tables])


@strawberry.type
class Query:
    @strawberry.field(description="Portale pubblico, disponibile anche senza accesso.")
    def public(self) -> Public:
        return Public()

    @strawberry.field
    def me(self, info: Info) -> User:
        user = info.context["user"]
        return User(id=strawberry.ID(user.id), name=user.name, email=user.email)

    @strawberry.field
    async def courses(self, info: Info) -> list[Course]:
        return [course_type(row) for row in await execute(info.context["store"].courses())]

    @strawberry.field(description="Note libere del corso, visibili soltanto ai docenti; stringa vuota se assenti.")
    async def course_notes(self, info: Info, course_id: strawberry.ID) -> str:
        return await execute(info.context["store"].course_notes(str(course_id)))

    @strawberry.field
    async def course_teachers(self, info: Info, course_id: strawberry.ID) -> list[CourseTeacher]:
        me = info.context["user"].id
        return [CourseTeacher(user_id=strawberry.ID(user.id), name=user.name, email=user.email, providers=providers, me=user.id == me, since=teacher.created_at)
                for teacher, user, providers in await execute(info.context["store"].course_teachers(str(course_id)))]

    @strawberry.field
    async def course_invitations(self, info: Info, course_id: strawberry.ID) -> list[CourseInvitation]:
        return [invitation_type(row) for row in await execute(info.context["store"].course_invitations(str(course_id)))]

    @strawberry.field(description="Corso a cui invita il link, per mostrarlo prima di accettare.")
    async def invitation_preview(self, info: Info, token: str) -> InvitationPreview:
        course, already = await execute(info.context["store"].invitation_course(token))
        return InvitationPreview(course=course_type(course), already_teacher=already)

    @strawberry.field
    async def course_tables(self, info: Info, course_id: strawberry.ID) -> list[CourseTable]:
        return [table_type(row) for row in await execute(info.context["store"].tables(str(course_id)))]

    @strawberry.field
    async def student_rows(self, info: Info, table_id: strawberry.ID) -> list[StudentRow]:
        return [student_type(pair) for pair in await execute(info.context["store"].rows(str(table_id)))]

    @strawberry.field
    async def table_columns(self, info: Info, table_id: strawberry.ID) -> list[TableColumn]:
        columns, access = await execute(info.context["store"].columns(str(table_id)))
        return [column_type(column, access) for column in columns]

    @strawberry.field(description="Altre prove dello stesso corso, con le colonne che formule e filtri della tabella possono usare; soltanto per i docenti.")
    async def linkable_tables(self, info: Info, table_id: strawberry.ID) -> list[LinkableTable]:
        return [LinkableTable(table=table_type(table), columns=[column_type(column) for column in columns])
                for table, columns in await execute(info.context["store"].linkable_columns(str(table_id)))]

    @strawberry.field(description="Condivisioni della tabella; soltanto per i docenti del corso.")
    async def table_shares(self, info: Info, table_id: strawberry.ID) -> list[TableShare]:
        return [share_type(data) for data in await execute(info.context["store"].table_shares(str(table_id)))]

    @strawberry.field(description="Tabelle condivise con l'utente, di corsi di cui non è docente.")
    async def shared_tables(self, info: Info) -> list[SharedTable]:
        return [shared_table_type(pair) for pair in await execute(info.context["store"].shared_tables())]

    @strawberry.field(description="Tabella a cui invita il link di una condivisione, per mostrarla prima di accettare.")
    async def share_invitation_preview(self, info: Info, token: str) -> ShareInvitationPreview:
        table, course, member, teacher = await execute(info.context["store"].share_invitation_preview(token))
        return ShareInvitationPreview(table=shared_table_type((table, course)), already_member=member, teacher=teacher)

    @strawberry.field(description="Funzioni disponibili nelle colonne calcolate. Un valore vuoto rende vuoto il risultato di ogni funzione.")
    def formula_functions(self) -> list[FormulaFunction]:
        return [FormulaFunction(key=item.key, label=item.label, description=item.description, min_args=item.min_args,
                                max_args=item.max_args, arg_labels=list(item.arg_labels), arg_types=[FormulaValueType(kind) for kind in item.arg_types],
                                result_type=FormulaValueType(item.result)) for item in formulas.FUNCTIONS]

    @strawberry.field(description="Valori che una formula darebbe nelle righe indicate (al massimo 20), senza salvarla. columnId: la colonna che si sta "
                                  "modificando; type: tipo del risultato (NUMBER, BOOLEAN o TEXT).")
    async def formula_preview(self, info: Info, table_id: strawberry.ID, formula: FormulaInput, row_ids: list[strawberry.ID],
                              column_id: strawberry.ID | None = None, type: FormulaValueType = FormulaValueType.NUMBER) -> FormulaPreview:
        if type.value not in formulas.TYPES:
            return FormulaPreview(values=[], error="Tipo del risultato non valido.")
        try:
            values, count = await info.context["store"].formula_preview(str(table_id), str(column_id) if column_id else None, formula_data(formula),
                                                                        [str(item) for item in row_ids], type.value)
        except InputError as error:
            if error.field != "formula":
                raise GraphQLError(str(error), extensions={"code": error.code, "field": error.field}) from None
            return FormulaPreview(values=[], error=str(error))
        return FormulaPreview(values=[FormulaPreviewValue(row_id=strawberry.ID(row_id), display=None if value is None else formulas.display_text(value))
                                      for row_id, value in values], error=None, match_count=count)

    @strawberry.field(description="Esercizi dell'archivio personale o, con courseId, del corso, dal più recente; la ricerca considera titolo, testi e risposte.")
    async def exercises(self, info: Info, search: str | None = None, kind: ExerciseKind | None = None,
                        course_id: strawberry.ID | None = None) -> list[ExerciseSummary]:
        rows = await execute(info.context["store"].exercises(search, kind.value if kind else None, str(course_id) if course_id else None))
        return [ExerciseSummary(id=strawberry.ID(ref.id), title=revision.title, kind=ExerciseKind(revision.kind), points=optional_decimal(revision.points),
                                updated_at=ref.updated_at, variant_count=len(revision.variants)) for ref, revision in rows]

    @strawberry.field
    async def exercise(self, info: Info, id: strawberry.ID) -> Exercise:
        return exercise_type(await execute(info.context["store"].exercise(str(id))))

    @strawberry.field(description="Storia visibile di un esercizio dell'archivio: la revisione attuale, i suoi antenati e le "
                                  "discendenti visibili, dalla più recente, con i compiti che usano ciascuna.")
    async def exercise_history(self, info: Info, id: strawberry.ID) -> list[ExerciseRevision]:
        _, nodes = await execute(info.context["store"].exercise_history(str(id)))
        return [revision_type(node) for node in nodes]

    @strawberry.field(description="Revisioni che un esercizio del compito può usare: quella attuale, i suoi antenati e le "
                                  "discendenti visibili, dalla più recente.")
    async def exam_exercise_revisions(self, info: Info, id: strawberry.ID) -> list[ExerciseRevision]:
        return [revision_type(node) for node in await execute(info.context["store"].exam_exercise_revisions(str(id)))]

    @strawberry.field(description="Compila in SVG una variante non ancora salvata, per l'anteprima.")
    async def exercise_preview(self, variant: ExerciseVariantInput) -> TypstPreview:
        return await preview_variant(variant)

    @strawberry.field(description="Vista predefinita, con tutte le colonne, seguita dalle viste salvate della tabella, comuni ai docenti; "
                                  "chi riceve una condivisione ha soltanto la predefinita.")
    async def table_views(self, info: Info, table_id: strawberry.ID) -> list[TableView]:
        return [view_type(view) for view in await execute(info.context["store"].views(str(table_id)))]

    @strawberry.field(description="Righe della tabella che soddisfano un filtro (formula sì/no), anche non salvato in una vista.")
    async def table_filter_rows(self, info: Info, table_id: strawberry.ID, filter: FormulaInput) -> list[strawberry.ID]:
        return [strawberry.ID(row_id) for row_id in await execute(filter_rows(info.context["store"], str(table_id), filter))]

    @strawberry.field(description="Compiti a risposta multipla del corso, dal più recente.")
    async def exams(self, info: Info, course_id: strawberry.ID) -> list[ExamSummary]:
        rows = await execute(info.context["store"].exams(str(course_id)))
        return [ExamSummary(id=strawberry.ID(exam.id), table_id=strawberry.ID(exam.table_id), title=exam.title, updated_at=exam.updated_at, exercise_count=exercises,
                            variant_count=variants, submission_count=submissions)
                for exam, exercises, variants, submissions in rows]

    @strawberry.field
    async def exam(self, info: Info, id: strawberry.ID) -> Exam:
        return exam_type(await execute(info.context["store"].exam(str(id))))

    @strawberry.field(description="Scansioni dei fogli compilati del compito, dalla più recente.")
    async def exam_scans(self, info: Info, exam_id: strawberry.ID) -> list[ExamScan]:
        return [scan_summary_type(*row) for row in await execute(info.context["store"].exam_scans(str(exam_id)))]

    @strawberry.field(description="Scansione con i fogli letti, le chiavi e i punteggi.")
    async def exam_scan(self, info: Info, id: strawberry.ID) -> ExamScan:
        return scan_type(await execute(info.context["store"].exam_scan(str(id))))

    @strawberry.field(description="Fogli di tutte le scansioni del compito, per l'elenco degli elaborati; quelli senza elaborato compresi.")
    async def exam_sheets(self, info: Info, exam_id: strawberry.ID) -> list[ScanSheet]:
        return sheet_types(await execute(info.context["store"].exam_sheets(str(exam_id))))

    @strawberry.field(description="Ritaglio JPEG della griglia del foglio, in base64; assente se non disponibile.")
    async def scan_sheet_image(self, info: Info, id: strawberry.ID) -> str | None:
        image = await execute(info.context["store"].scan_sheet_image(str(id)))
        return base64.b64encode(image).decode() if image else None

    @strawberry.field(description="Anteprima della registrazione dei risultati degli elaborati nella tabella del compito: valori per elaborato, "
                               "confronto con le celle esistenti ed elaborati esclusi. Senza columns propone le colonne.")
    async def exam_record_preview(self, info: Info, exam_id: strawberry.ID, columns: list[RecordColumnInput] | None = None) -> RecordPreview:
        return record_preview_type(await execute(info.context["store"].exam_record_preview(str(exam_id), record_choices(columns))))

    @strawberry.field(description="Ritaglio JPEG dell'intestazione del foglio con cognome, nome e matricola scritti a mano, in base64.")
    async def scan_sheet_header_image(self, info: Info, id: strawberry.ID) -> str | None:
        image = await execute(info.context["store"].scan_sheet_header_image(str(id)))
        return base64.b64encode(image).decode() if image else None

    @strawberry.field(description="Token API personali; disponibile soltanto con il login dal browser.")
    async def api_tokens(self, info: Info) -> list[ApiToken]:
        require_browser_session(info)
        return [api_token_type(row) for row in await execute(info.context["store"].api_tokens())]


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def preview_csv(self, input: PreviewCsvInput) -> CsvPreview:
        return preview_type(await read_csv(input))

    @strawberry.mutation(description="Anteprima del CSV caricato in una tabella esistente, con aggiunte e aggiornamenti; non salva nulla.")
    async def preview_csv_into_table(self, info: Info, table_id: strawberry.ID, input: PreviewCsvInput) -> CsvMergePreview:
        preview = await read_csv(input)
        summary = await execute(info.context["store"].preview_merge(str(table_id), preview))
        return CsvMergePreview(preview=preview_type(preview), merge=merge_type(summary))

    @strawberry.mutation(description="Aggiunge alla tabella le matricole nuove e le righe senza matricola, aggiorna l'anagrafica "
                                     "delle matricole presenti con i campi associati e lascia invariate le altre righe. Tutto o niente.")
    async def import_csv_into_table(self, info: Info, input: ImportCsvIntoTableInput) -> CsvMergeResult:
        preview = await read_csv(input.file)
        warnings = [CsvIssue(**vars(warning)) for warning in preview.warnings]
        if preview.errors:
            return CsvMergeResult(merge=None, errors=[CsvIssue(**vars(error)) for error in preview.errors], warnings=warnings)
        result = await mutate(info.context["store"].import_into_table(str(input.table_id), preview), MergeOutcome, "merge", merge_type)
        return CsvMergeResult(
            merge=result.merge,
            errors=[CsvIssue(row=None, field=error.field, message=error.message) for error in result.errors], warnings=warnings,
        )

    @strawberry.mutation
    async def import_csv_table(self, info: Info, input: ImportCsvInput) -> CsvImportResult:
        # Revalidate the file on save; never trust the client's earlier preview.
        preview = await read_csv(input.file)
        warnings = [CsvIssue(**vars(warning)) for warning in preview.warnings]
        if preview.errors:
            return CsvImportResult(table=None, imported_count=0, errors=[CsvIssue(**vars(error)) for error in preview.errors], warnings=warnings)
        table = input.table
        result = await mutate(info.context["store"].import_table(str(table.course_id), table.name, table.date, table.location, preview), TableResult, "table", table_type)
        return CsvImportResult(
            table=result.table, imported_count=len(preview.rows) if result.table else 0,
            errors=[CsvIssue(row=None, field=error.field, message=error.message) for error in result.errors], warnings=warnings,
        )

    @strawberry.mutation
    async def create_course(self, info: Info, input: CreateCourseInput) -> CourseResult:
        return await mutate(info.context["store"].create_course(input.name, input.academic_year, input.degree_program, input.teacher_names), CourseResult, "course", course_type)

    @strawberry.mutation(description="Modifica nome, anno accademico, corso di laurea ed elenco dei docenti; non cambia chi gestisce il corso.")
    async def update_course(self, info: Info, input: UpdateCourseInput) -> CourseResult:
        return await mutate(info.context["store"].update_course(str(input.id), input.name, input.academic_year, input.degree_program, input.teacher_names),
                            CourseResult, "course", course_type)

    @strawberry.mutation(description="Crea un invito monouso, valido 7 giorni, a diventare docente del corso; il segreto è restituito una sola volta.")
    async def create_course_invitation(self, info: Info, course_id: strawberry.ID) -> CreatedCourseInvitation:
        require_browser_session(info, TEACHERS_FROM_BROWSER)
        result = await mutate(info.context["store"].create_course_invitation(str(course_id)), CreatedCourseInvitation, "invitation", lambda pair: pair)
        if result.invitation is None:
            return result
        row, secret = result.invitation
        return CreatedCourseInvitation(invitation=invitation_type((row, info.context["user"].name)), token=secret)

    @strawberry.mutation
    async def revoke_course_invitation(self, info: Info, id: strawberry.ID) -> CourseInvitationResult:
        require_browser_session(info, TEACHERS_FROM_BROWSER)
        return await mutate(info.context["store"].revoke_course_invitation(str(id)), CourseInvitationResult, "invitation", lambda row: invitation_type((row, None)))

    @strawberry.mutation(description="Diventa docente del corso dell'invito, che viene consumato.")
    async def accept_course_invitation(self, info: Info, token: str) -> CourseResult:
        require_browser_session(info, TEACHERS_FROM_BROWSER)
        return await mutate(info.context["store"].accept_course_invitation(token), CourseResult, "course", course_type)

    @strawberry.mutation(description="Abbandona il corso; non consentito all'ultimo docente, che può soltanto eliminarlo.")
    async def leave_course(self, info: Info, course_id: strawberry.ID) -> CourseResult:
        require_browser_session(info, TEACHERS_FROM_BROWSER)
        return await mutate(info.context["store"].leave_course(str(course_id)), CourseResult, "course", course_type)

    @strawberry.mutation(description="Elimina il corso con tabelle, compiti ed esercizi del corso; consentito soltanto all'ultimo docente.")
    async def delete_course(self, info: Info, id: strawberry.ID) -> CourseResult:
        require_browser_session(info, TEACHERS_FROM_BROWSER)
        return await mutate(info.context["store"].delete_course(str(id)), CourseResult, "course", course_type)

    @strawberry.mutation(description="Sostituisce le note del corso; il testo non viene interpretato.")
    async def update_course_notes(self, info: Info, course_id: strawberry.ID, notes: str) -> CourseNotesResult:
        return await mutate(info.context["store"].update_course_notes(str(course_id), notes), CourseNotesResult, "notes", lambda value: value)

    @strawberry.mutation
    async def create_table(self, info: Info, input: CreateTableInput) -> TableResult:
        return await mutate(info.context["store"].create_table(str(input.course_id), input.name, input.date, input.location), TableResult, "table", table_type)

    @strawberry.mutation(description="Nome, data e luogo della prova.")
    async def update_table(self, info: Info, input: UpdateTableInput) -> TableResult:
        operation = info.context["store"].update_table(str(input.id), input.name, date=given(input.date), clear_date=input.date is None,
                                                       location=given(input.location), clear_location=input.location is None)
        return await mutate(operation, TableResult, "table", table_type)

    @strawberry.mutation(description="Elimina la prova con studenti, colonne, celle e viste, ma soltanto se non ha compiti (TABLE_HAS_EXAMS); le altre prove non cambiano.")
    async def delete_table(self, info: Info, id: strawberry.ID) -> TableResult:
        return await mutate(info.context["store"].delete_table(str(id)), TableResult, "table", table_type)

    @strawberry.mutation
    async def add_student(self, info: Info, input: AddStudentInput) -> StudentResult:
        return await mutate(info.context["store"].add_student(str(input.table_id), input.matricola, input.first_name, input.last_name), StudentResult, "row", student_type)

    @strawberry.mutation(description="Rimuove studenti da una tabella, con le loro celle, senza modificare le altre tabelle. Tutto o niente.")
    async def delete_students(self, info: Info, input: DeleteStudentsInput) -> DeleteStudentsResult:
        operation = info.context["store"].delete_students(str(input.table_id), [str(item) for item in input.row_ids])
        return await mutate(operation, DeleteStudentsResult, "deleted_ids", lambda ids: [strawberry.ID(item) for item in ids])

    @strawberry.mutation
    async def add_column(self, info: Info, input: AddColumnInput) -> ColumnResult:
        return await mutate(add_column(info.context["store"], input), ColumnResult, "column", column_type)

    @strawberry.mutation
    async def update_column(self, info: Info, input: UpdateColumnInput) -> ColumnResult:
        return await mutate(update_column(info.context["store"], input), ColumnResult, "column", column_type)

    @strawberry.mutation
    async def delete_column(self, info: Info, column_id: strawberry.ID) -> ColumnResult:
        return await mutate(info.context["store"].delete_column(str(column_id)), ColumnResult, "column", column_type)

    @strawberry.mutation(description="Imposta una cella a partire dal testo digitato; il testo vuoto svuota la cella.")
    async def set_cell(self, info: Info, input: SetCellInput) -> StudentResult:
        return await mutate(info.context["store"].set_cell(str(input.row_id), str(input.column_id), input.value), StudentResult, "row", student_type)

    @strawberry.mutation(description="Imposta lo stesso valore in una colonna su più righe; il testo vuoto svuota le celle. Esclusa la matricola. Tutto o niente.")
    async def set_cells(self, info: Info, input: SetCellsInput) -> StudentsResult:
        operation = info.context["store"].set_cells(str(input.table_id), str(input.column_id), [str(item) for item in input.row_ids], input.value)
        return await mutate(operation, StudentsResult, "rows", lambda pairs: [student_type(pair) for pair in pairs])

    @strawberry.mutation(description="Crea o sostituisce una vista della tabella, comune a tutti i docenti del corso.")
    async def save_table_view(self, info: Info, input: SaveViewInput) -> ViewResult:
        return await mutate(save_view(info.context["store"], input), ViewResult, "view", view_type)

    @strawberry.mutation
    async def save_exercise(self, info: Info, input: SaveExerciseInput) -> ExerciseResult:
        operation = info.context["store"].save_exercise(str(input.id) if input.id else None, input.title, variant_input(input.variants),
                                                        input.kind.value if input.kind else None, input.points,
                                                        str(input.course_id) if input.course_id else None)
        return await mutate(operation, ExerciseResult, "exercise", exercise_type)

    @strawberry.mutation(description="Collega l'esercizio agli esercizi di un corso o all'archivio personale: un nuovo riferimento alla stessa revisione, senza copiarla.")
    async def link_exercise(self, info: Info, input: LinkExerciseInput) -> ExerciseResult:
        operation = info.context["store"].link_exercise(str(input.id), str(input.course_id) if input.course_id else None)
        return await mutate(operation, ExerciseResult, "exercise", exercise_type)

    @strawberry.mutation(description="Fa usare all'esercizio un'altra revisione visibile dello stesso albero, più recente o precedente, senza crearne di nuove; "
                                     "gli altri riferimenti e i compiti non cambiano.")
    async def set_exercise_revision(self, info: Info, input: SetExerciseRevisionInput) -> ExerciseResult:
        operation = info.context["store"].set_exercise_revision(str(input.id), str(input.revision_id))
        return await mutate(operation, ExerciseResult, "exercise", exercise_type)

    @strawberry.mutation(description="Toglie l'esercizio dal suo contenitore (archivio personale o corso); le revisioni restano e i compiti che le usano non cambiano.")
    async def delete_exercise(self, info: Info, id: strawberry.ID) -> ExerciseResult:
        return await mutate(info.context["store"].delete_exercise(str(id)), ExerciseResult, "exercise", exercise_type)

    @strawberry.mutation(description="Elimina una vista della tabella, per tutti i docenti del corso.")
    async def delete_table_view(self, info: Info, view_id: strawberry.ID) -> ViewsResult:
        return await mutate(info.context["store"].delete_view(str(view_id)), ViewsResult, "views", lambda views: [view_type(view) for view in views])

    @strawberry.mutation(description="Crea una condivisione della tabella, senza utenti: si aggiungono con gli inviti.")
    async def create_table_share(self, info: Info, table_id: strawberry.ID, input: TableShareInput) -> TableShareResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        operation = info.context["store"].create_table_share(str(table_id), input.name, [str(item) for item in input.read_columns], [str(item) for item in input.write_columns])
        return await mutate(operation, TableShareResult, "share", share_type)

    @strawberry.mutation(description="Sostituisce nome e colonne della condivisione.")
    async def update_table_share(self, info: Info, id: strawberry.ID, input: TableShareInput) -> TableShareResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        operation = info.context["store"].update_table_share(str(id), input.name, [str(item) for item in input.read_columns], [str(item) for item in input.write_columns])
        return await mutate(operation, TableShareResult, "share", share_type)

    @strawberry.mutation(description="Elimina la condivisione con i suoi utenti e inviti.")
    async def delete_table_share(self, info: Info, id: strawberry.ID) -> DeletedShareResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        return await mutate(info.context["store"].delete_table_share(str(id)), DeletedShareResult, "id", lambda share: strawberry.ID(share.id))

    @strawberry.mutation(description="Crea un invito monouso, valido 7 giorni, a entrare nella condivisione; il segreto è restituito una sola volta.")
    async def create_share_invitation(self, info: Info, share_id: strawberry.ID) -> CreatedCourseInvitation:
        require_browser_session(info, SHARES_FROM_BROWSER)
        result = await mutate(info.context["store"].create_share_invitation(str(share_id)), CreatedCourseInvitation, "invitation", lambda pair: pair)
        if result.invitation is None:
            return result
        row, secret = result.invitation
        return CreatedCourseInvitation(invitation=invitation_type((row, info.context["user"].name)), token=secret)

    @strawberry.mutation
    async def revoke_share_invitation(self, info: Info, id: strawberry.ID) -> CourseInvitationResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        return await mutate(info.context["store"].revoke_share_invitation(str(id)), CourseInvitationResult, "invitation", lambda row: invitation_type((row, None)))

    @strawberry.mutation(description="Toglie un utente dalla condivisione.")
    async def remove_share_member(self, info: Info, share_id: strawberry.ID, user_id: strawberry.ID) -> TableShareResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        return await mutate(info.context["store"].remove_share_member(str(share_id), str(user_id)), TableShareResult, "share", share_type)

    @strawberry.mutation(description="Entra nella condivisione dell'invito, che viene consumato; non per i docenti del corso.")
    async def accept_share_invitation(self, info: Info, token: str) -> SharedTableResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        return await mutate(info.context["store"].accept_share_invitation(token), SharedTableResult, "table", shared_table_type)

    @strawberry.mutation(description="Esce da tutte le condivisioni della tabella.")
    async def leave_shared_table(self, info: Info, table_id: strawberry.ID) -> SharedTableResult:
        require_browser_session(info, SHARES_FROM_BROWSER)
        return await mutate(info.context["store"].leave_shared_table(str(table_id)), SharedTableResult, "table", shared_table_type)

    @strawberry.mutation
    async def create_exam(self, info: Info, input: CreateExamInput) -> ExamResult:
        return await mutate(info.context["store"].create_exam(str(input.table_id), input.title), ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Titolo e schema di punteggio; modificabili anche dopo la generazione dei codici.")
    async def update_exam(self, info: Info, input: UpdateExamInput) -> ExamResult:
        operation = info.context["store"].update_exam(str(input.id), input.title, input.points_correct, input.points_wrong, input.points_blank, input.header,
            duration=given(input.duration_minutes), clear_duration=input.duration_minutes is None,
            complement_correction=input.complement_correction, template=input.template.value if input.template else None,
            table_id=str(input.table_id) if input.table_id else None)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Crea, disattivato, il link pubblico con le risposte giuste, per stamparne il QR prima della prova; "
                                     "se esiste già non cambia.")
    async def create_exam_answers_link(self, info: Info, exam_id: strawberry.ID) -> ExamResult:
        return await mutate(info.context["store"].create_exam_answers_link(str(exam_id)), ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Elimina il link pubblico: il vecchio codice e il QR stampato non funzionano più; se ne può creare uno nuovo.")
    async def delete_exam_answers_link(self, info: Info, exam_id: strawberry.ID) -> ExamResult:
        return await mutate(info.context["store"].delete_exam_answers_link(str(exam_id)), ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Attiva o disattiva il link pubblico, senza login, che mostra le risposte giuste di un codice compito. "
                                     "Il codice del link resta sempre lo stesso; attivandolo viene creato, se manca. "
                                     "Richiede confirm come setExamPublication.")
    async def set_exam_answers_link(self, info: Info, exam_id: strawberry.ID, enabled: bool, confirm: bool = False) -> ExamResult:
        return await mutate(info.context["store"].set_exam_answers_link(str(exam_id), enabled, confirm), ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Che cosa del corso compare nel portale pubblico; assente per lasciarlo invariato.")
    async def set_course_publication(self, info: Info, course_id: strawberry.ID, published: bool) -> CourseResult:
        return await mutate(info.context["store"].set_course_publication(str(course_id), published), CourseResult, "course", course_type)

    @strawberry.mutation(description="Che cosa della prova compare nel portale pubblico; assente per lasciarlo invariato.")
    async def set_table_publication(self, info: Info, table_id: strawberry.ID, published: bool | None = None, location: bool | None = None) -> TableResult:
        return await mutate(info.context["store"].set_table_publication(str(table_id), published, location), TableResult, "table", table_type)

    @strawberry.mutation(description="Pubblica o nasconde testo e soluzioni del compito; assente per lasciarlo invariato. Se la prova non è certamente "
                                     "passata (senza data, oggi o in futuro) pubblicare fallisce con CONFIRMATION_REQUIRED finché confirm non è vero.")
    async def set_exam_publication(self, info: Info, exam_id: strawberry.ID, text: bool | None = None, solutions: bool | None = None,
                                   confirm: bool = False) -> ExamResult:
        return await mutate(info.context["store"].set_exam_publication(str(exam_id), text, solutions, confirm), ExamResult, "exam", exam_type)

    @strawberry.mutation
    async def delete_exam(self, info: Info, id: strawberry.ID) -> ExamResult:
        return await mutate(info.context["store"].delete_exam(str(id)), ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Aggiunge riferimenti alle revisioni attuali degli esercizi dell'archivio, senza copiarli; non consentito se il compito ha già codici.")
    async def add_exam_exercises(self, info: Info, input: AddExamExercisesInput) -> ExamResult:
        operation = info.context["store"].add_exam_exercises(str(input.exam_id), [str(item) for item in input.exercise_ids])
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Ordine fisso delle risposte e revisione usata. Con codici generati l'ordine fisso non cambia "
                                     "e la revisione deve avere stesso tipo, numero di varianti e di risposte per variante.")
    async def update_exam_exercise(self, info: Info, input: UpdateExamExerciseInput) -> ExamResult:
        operation = info.context["store"].update_exam_exercise(str(input.id), input.fixed_options, input.refresh,
                                                               str(input.revision_id) if input.revision_id else None)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Ritocca l'esercizio per questo compito: crea una revisione figlia usata soltanto dal compito; "
                                     "l'archivio non cambia. Con codici generati restano invariati tipo, numero di varianti e di risposte per variante.")
    async def revise_exam_exercise(self, info: Info, input: ReviseExamExerciseInput) -> ExamResult:
        operation = info.context["store"].revise_exam_exercise(str(input.id), input.title, variant_input(input.variants), input.points,
                                                               input.kind.value if input.kind else None)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation
    async def remove_exam_exercise(self, info: Info, id: strawberry.ID) -> ExamResult:
        return await mutate(info.context["store"].remove_exam_exercise(str(id)), ExamResult, "exam", exam_type)

    @strawberry.mutation
    async def reorder_exam_exercises(self, info: Info, input: ReorderExamExercisesInput) -> ExamResult:
        operation = info.context["store"].reorder_exam_exercises(str(input.exam_id), [str(item) for item in input.exercise_ids])
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Genera varianti del compito personali (per gli studenti della tabella del compito) o anonime, "
                                     "con i codici liberi più bassi da 101. Tutto o niente.")
    async def generate_exam_variants(self, info: Info, input: GenerateExamVariantsInput) -> GenerateExamVariantsResult:
        operation = info.context["store"].generate_exam_variants(str(input.exam_id), input.personal, input.count)
        result = await mutate(operation, GenerateExamVariantsResult, "exam", lambda generated: generated)
        return generated_type(result.exam) if result.exam is not None else result

    @strawberry.mutation(description="Elimina varianti in bozza (senza elaborati): quelle indicate, oppure tutte. Le varianti definitive, con elaborati, non si eliminano.")
    async def delete_exam_variants(self, info: Info, exam_id: strawberry.ID, variant_ids: list[strawberry.ID] | None = None) -> ExamResult:
        operation = info.context["store"].delete_exam_variants(str(exam_id), None if variant_ids is None else [str(item) for item in variant_ids])
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Rende definitive le varianti stampate senza elaborati: crea un elaborato senza dati per ciascuna.")
    async def create_variant_submissions(self, info: Info, exam_id: strawberry.ID) -> CreateSubmissionsResult:
        result = await mutate(info.context["store"].create_variant_submissions(str(exam_id)), CreateSubmissionsResult, "exam", lambda pair: pair)
        return CreateSubmissionsResult(exam=exam_type(result.exam[0]), created_count=result.exam[1]) if result.exam is not None else result

    @strawberry.mutation(description="Compito a variante unica: crea un elaborato per ogni studente della tabella del compito che non ne ha uno.")
    async def create_table_submissions(self, info: Info, exam_id: strawberry.ID) -> CreateSubmissionsResult:
        result = await mutate(info.context["store"].create_table_submissions(str(exam_id)), CreateSubmissionsResult, "exam", lambda pair: pair)
        return CreateSubmissionsResult(exam=exam_type(result.exam[0]), created_count=result.exam[1]) if result.exam is not None else result

    @strawberry.mutation(description="Aggiunge un elaborato senza dati della variante indicata; senza variante, della variante unica.")
    async def add_exam_submission(self, info: Info, exam_id: strawberry.ID, variant_id: strawberry.ID | None = None) -> ExamResult:
        operation = info.context["store"].add_exam_submission(str(exam_id), str(variant_id) if variant_id else None)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Inserimento a mano nell'elaborato: studente, risposte della risposta multipla, punti degli esercizi aperti.")
    async def update_exam_submission(self, info: Info, input: UpdateExamSubmissionInput) -> ExamResult:
        answers = UNCHANGED if input.answers is strawberry.UNSET else input.answers
        points = None if input.points is None else {str(item.exercise_id): item.value for item in input.points}
        operation = info.context["store"].update_exam_submission(str(input.id), student_choice(input.student) if input.student else None, answers, points)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Elimina elaborati: quelli con risposte o punti soltanto con withData.")
    async def delete_exam_submissions(self, info: Info, input: DeleteExamSubmissionsInput) -> ExamResult:
        operation = info.context["store"].delete_exam_submissions(str(input.exam_id), [str(item) for item in input.submission_ids], input.with_data)
        return await mutate(operation, ExamResult, "exam", exam_type)

    @strawberry.mutation(description="Conferma a mano le risposte di un foglio scansionato, o torna alla lettura ottica.")
    async def review_scan_sheet(self, info: Info, input: ReviewScanSheetInput) -> ExamScanResult:
        return await mutate(info.context["store"].review_scan_sheet(str(input.id), input.answers), ExamScanResult, "scan", scan_type)

    @strawberry.mutation(description="Conferma la revisione di un foglio scansionato in un'unica operazione: elaborato a cui appartiene, "
                                     "risposte e studente, scritti sull'elaborato. La tabella cambia con recordExamResults.")
    async def confirm_scan_sheet(self, info: Info, input: ConfirmScanSheetInput) -> ExamScanResult:
        student = student_choice(input.student) if input.student is not None else None
        link = (str(input.link.submission_id) if input.link.submission_id else None, input.link.new, input.link.discard) if input.link else None
        answers = UNCHANGED if input.answers is strawberry.UNSET else input.answers
        return await mutate(info.context["store"].confirm_scan_sheet(str(input.id), answers, student, link), ExamScanResult, "scan", scan_type)

    @strawberry.mutation(description="Sceglie a mano lo studente dell'elaborato di un foglio scansionato, o torna allo studente previsto o "
                                     "alla proposta del riconoscimento; gli altri elaborati non scelti a mano si riabbinano.")
    async def assign_scan_sheet_student(self, info: Info, input: AssignScanSheetStudentInput) -> ExamScanResult:
        operation = info.context["store"].assign_scan_sheet_student(
            str(input.id), str(input.row_id) if input.row_id else None, input.automatic, input.new,
            {"matricola": input.new_student.matricola, "last_name": input.new_student.last_name, "first_name": input.new_student.first_name}
            if input.new_student else None)
        return await mutate(operation, ExamScanResult, "scan", scan_type)

    @strawberry.mutation(description="Registra i risultati degli elaborati nella tabella del compito, in modo atomico: crea le nuove colonne, "
                                     "aggiunge gli studenti nuovi indicati e scrive le celle vuote; quelle con un valore diverso soltanto con overwrite.")
    async def record_exam_results(self, info: Info, input: RecordExamResultsInput) -> RecordResult:
        students = {str(item.submission_id): (item.matricola, item.last_name, item.first_name) for item in input.new_students}
        operation = info.context["store"].record_exam_results(str(input.exam_id), record_choices(input.columns), input.overwrite, students,
                                                              {str(item) for item in input.update_students})
        return await mutate(operation, RecordResult, "summary", record_summary_type)

    @strawberry.mutation(description="Elimina una scansione con i fogli letti; gli elaborati conservano i dati. Non durante l'elaborazione.")
    async def delete_exam_scan(self, info: Info, id: strawberry.ID) -> ExamScanResult:
        return await mutate(info.context["store"].delete_exam_scan(str(id)), ExamScanResult, "scan", scan_type)

    @strawberry.mutation(description="Crea un token API; il segreto è restituito una sola volta.")
    async def create_api_token(self, info: Info, input: CreateApiTokenInput) -> CreatedApiToken:
        require_browser_session(info)
        result = await mutate(info.context["store"].create_api_token(input.name, input.read_only, input.expires_in_days, input.expires_in_hours),
                              CreatedApiToken, "token", lambda pair: pair)
        if result.token is None:
            return result
        row, secret = result.token
        return CreatedApiToken(token=api_token_type(row), secret=secret)

    @strawberry.mutation
    async def revoke_api_token(self, info: Info, id: strawberry.ID) -> ApiTokenResult:
        require_browser_session(info)
        return await mutate(info.context["store"].revoke_api_token(str(id)), ApiTokenResult, "token", api_token_type)


schema = GradientSchema(query=Query, mutation=Mutation, extensions=[PublicOnly, ReadOnlyTokens])

if __name__ == "__main__":
    Path("schema.graphql").write_text(schema.as_str() + "\n", encoding="utf-8")
