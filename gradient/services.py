import hashlib
import re
import secrets
from decimal import Decimal
from fractions import Fraction
from datetime import date as DateValue
from uuid import UUID

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from gradient.cells import (
    format_date, parse_date,
    BUILTIN_KINDS, BUILTIN_NAMES, CUSTOM_KINDS, GRADE_DECIMALS, GRADE_PATTERN, MODIFIERS, NUMBER_KINDS, STATE_ABBREVIATION_MAX, STATE_WORD_MAX,
    TEXT_KINDS, TEXT_MAX, CellError, GradeScale,
    format_grade, grade_violation, parse_decimal, parse_flag, parse_grade, parse_number, parse_text,
)
from gradient.changes import touch
from gradient.database import Database
from gradient.handwriting import Candidate, match_sheets
from gradient import formulas
from gradient.formulas import FormulaError, formula_of
from gradient.recording import (
    FIELD_KINDS, FIELD_NAMES as FIELD_LABELS, FIELDS as RECORD_FIELDS, ColumnChoice, Entry, EntryValue, RecordPlan,
    RecordSummary, Skipped, StudentChange, compatible, current_text, new_column_scale, proposed_name, same_value, sheet_values,
)
from gradient.models import (
    ApiToken, Cell, Container, ContainerRef, Course, CourseInvitation, CourseTable, CourseTeacher, Exam, ExamExercise, ExamScan, ExamScanSheet, ExamSubmission, ExamVariant, Revision,
    StudentRow, TableColumn, TableShare, TableShareColumn, TableShareInvitation, TableShareMember, TableView, User, UserIdentity, new_id,
)
from gradient.csv_import import ImportedStudent, Preview
from gradient.revisions import (
    COURSE, PERSONAL, accessible_containers, ancestors, descendants, is_visible, roots, same_content, layout_fits, teaching_courses, visible_revisions,
)
from gradient.exams import CHOICE, FIRST_CODE, LETTERS, MAX_CODES_PER_EXAM, OPEN, OPEN_TEMPLATES, ExerciseCopy, answer_key, choice_items, copy_of, generate_layouts

# Prove in ordine di data; in fondo, per nome, quelle senza data.
BY_DATE = (CourseTable.date.is_(None), CourseTable.date, CourseTable.name, CourseTable.id)
DEFAULT_SORT = [{"column": "last_name", "descending": False}, {"column": "first_name", "descending": False}]


MAX_VARIANTS = 20
MIN_OPTIONS, MAX_OPTIONS = 2, 10
MAX_TYPST_TEXT = 20000
MAX_TYPST_OPTION = 5000
MAX_TOKEN_DAYS = 3650
API_TOKEN_PREFIX = "gradient_"
MAX_EXAM_EXERCISES = 100
MAX_ANONYMOUS_CODES = 500
MAX_EXAM_MINUTES = 1440
INVITATION_DAYS = 7
MAX_PENDING_INVITATIONS = 20
MAX_COURSE_NOTES = 10000
# Codice del link pubblico con le risposte: sillabe consonante-vocale minuscole, facili da digitare
# sul cellulare senza cambiare tastiera e da dettare (niente c, g, h, k, q, dalla grafia incerta all'ascolto).
ANSWERS_CONSONANTS = "bdflmnprstvz"
ANSWERS_VOWELS = "aeiou"
ANSWERS_SYLLABLES = 5
ANSWERS_TOKEN_PATTERN = re.compile(f"(?:[{ANSWERS_CONSONANTS}][{ANSWERS_VOWELS}]){{{ANSWERS_SYLLABLES}}}")
DEFAULT_POINTS = (Decimal(1), Decimal(0), Decimal(0))
# Modelli di stampa: a4 risposta multipla, gli altri a esercizi aperti.
EXAM_TEMPLATES = ("a4", *OPEN_TEMPLATES)


def exercise_kind(value: str) -> str:
    if value not in (CHOICE, OPEN):
        raise InputError("kind", "Tipo di esercizio non valido: choice oppure open.")
    return value


# Valore di un campo da lasciare invariato, distinto da None.
UNCHANGED = object()


@dataclass
class FieldChange:
    field: str
    old_value: str | None
    new_value: str | None


@dataclass
class StudentUpdate:
    matricola: str
    last_name: str
    first_name: str
    changes: list[FieldChange]


@dataclass
class MergeSummary:
    """Effetto del caricamento di un CSV in una tabella esistente."""
    added_count: int
    updated_count: int
    unchanged_count: int
    absent_count: int
    updates: list[StudentUpdate]


# Campi anagrafici aggiornati dal CSV per le matricole già presenti, se associati a una colonna.
MERGE_FIELDS = ("last_name", "first_name", "email", "dsa", "dis")


def merge_value(value) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value or None


@dataclass
class ExamItem:
    """Esercizio del compito con il contenuto della revisione a cui punta."""
    id: str
    position: int
    fixed_options: bool
    revision_id: str
    title: str
    kind: str
    points: Decimal | None
    variants: list[dict]
    # Riferimento dell'archivio personale con lo stesso esercizio (stesso albero), se c'è.
    source_id: str | None = None
    # Riferimento degli esercizi del corso del compito con lo stesso esercizio, se c'è.
    course_source_id: str | None = None
    # Revisioni discendenti visibili, proposte per aggiornare il compito.
    newer_count: int = 0


@dataclass
class ArchiveExercise:
    """Esercizio di un contenitore: il riferimento, la sua revisione e il corso del contenitore
    (None per l'archivio personale)."""
    ref: ContainerRef
    revision: Revision
    course_id: str | None


@dataclass
class HistoryNode:
    revision: Revision
    exams: list[Exam]
    author: str | None = None


@dataclass
class ExamData:
    exam: Exam
    # Prova del compito, con la data.
    table: CourseTable
    exercises: list[ExamItem]
    variants: list[ExamVariant]
    submissions: list[ExamSubmission]
    # Studenti effettivi degli elaborati, per identificativo della riga.
    rows: dict[str, StudentRow] = field(default_factory=dict)
    # Foglio scansionato che alimenta ogni elaborato: elaborato → (foglio, scansione, pagina).
    sources: dict[str, tuple[str, str, int]] = field(default_factory=dict)


@dataclass
class GeneratedVariants:
    data: ExamData
    created: int
    warnings: list[str]


@dataclass
class PublicAnswers:
    """Ciò che mostra il link pubblico: compito e, se il codice esiste, la sua chiave."""
    course: str
    academic_year: str
    title: str
    date: DateValue | None
    code: int | None
    key: str | None = None


@dataclass
class PortalExam:
    """Materiali pubblicati di un compito; answers_token soltanto se il link delle risposte è attivo."""
    id: str
    title: str
    text: bool
    solutions: bool
    answers_token: str | None


@dataclass
class PortalTable:
    name: str
    date: DateValue | None
    location: str | None
    exams: list[PortalExam]


@dataclass
class PortalCourse:
    course: Course
    tables: list[PortalTable]


@dataclass
class PortalExercise:
    id: str
    title: str
    kind: str
    variants: list
    fixed_options: bool
    points: Decimal | None


@dataclass
class PortalDocument:
    course: Course
    table: CourseTable
    exam: Exam
    exercises: list[PortalExercise]


# Stati di una scansione non ancora terminata.
SCAN_BUSY = ("queued", "running")


@dataclass
class ScanData:
    """Elaborazione con i suoi fogli (oppure, senza elaborazione, i fogli di tutte le scansioni del
    compito) e i dati del compito per chiavi, punteggi, elaborati e studenti."""
    scan: ExamScan | None
    sheets: list[ExamScanSheet]
    exam: Exam
    context: "SheetContext"
    copies: dict[str, ExerciseCopy]
    # Studenti effettivi degli elaborati, per identificativo della riga.
    rows: dict[str, StudentRow]


@dataclass
class ScanJob:
    """Scansione appena registrata con quanto serve a elaborarla in background."""
    scan: ExamScan
    layout: dict[int, list[dict]]
    complement: bool
    # Codici anonimi: soltanto i loro fogli passano dal riconoscimento della scrittura.
    anonymous_codes: set[int]
    candidates: list[Candidate]


@dataclass
class View:
    id: str | None  # None per la vista predefinita, mai memorizzata e senza nome
    name: str
    column_order: list[str]
    hidden_columns: list[str]
    row_sort: list[dict]
    uncolored_columns: list[str] = field(default_factory=list)
    row_filter: dict | None = None  # formula sì/no: si mostrano le righe in cui dà sì
    matching_rows: list[str] | None = None  # righe che soddisfano il filtro, calcolate alla lettura


@dataclass
class ComputedCell:
    """Valore di una colonna calcolata in una riga, non memorizzato, o data di una colonna data."""
    column_id: str
    value: object  # Fraction, bool, str o date


# Campi anagrafici della riga per ciascun tipo di colonna.
BUILTIN_FIELDS = {"matricola": "matricola", "last_name": "last_name", "first_name": "first_name", "email": "email", "dsa": "dsa", "dis": "dis"}


@dataclass
class ShareData:
    share: TableShare
    read_columns: list[str]  # soltanto in lettura
    write_columns: list[str]
    members: list[tuple[TableShareMember, User]]
    invitations: list[tuple[TableShareInvitation, str | None]]  # con il nome di chi l'ha creato


@dataclass
class SharedRow:
    """Riga come la vede chi riceve una condivisione: i campi anagrafici non leggibili sono None."""
    id: str
    table_id: str
    matricola: str | None
    first_name: str | None
    last_name: str | None
    email: str | None
    dsa: bool | None
    dis: bool | None


@dataclass
class TableAccess:
    """Accesso dell'utente a una tabella: i docenti del corso hanno tutto; chi riceve condivisioni
    ha l'unione dei loro permessi. columns sono tutte le colonne della tabella, anche quelle nascoste,
    che servono per valutare le colonne calcolate."""
    table: CourseTable
    teacher: bool
    columns: list[TableColumn]
    readable: frozenset[str] = frozenset()
    writable: frozenset[str] = frozenset()

    def visible(self) -> list[TableColumn]:
        """Colonne che l'utente vede."""
        return self.columns if self.teacher else [column for column in self.columns if column.id in self.readable]

    def can_read(self, column_id: str) -> bool:
        return self.teacher or column_id in self.readable

    def can_write(self, column: TableColumn) -> bool:
        """Celle modificabili: per i docenti decidono poi tipo e formula, per gli altri la condivisione."""
        if self.teacher:
            return True
        return column.id in self.writable and column.kind not in BUILTIN_KINDS and not formula_of(column)

    def column_access(self, column: TableColumn) -> str:
        if formula_of(column) or not self.can_write(column):
            return "read"
        return "write"

    def rows(self, pairs: list) -> list:
        """Righe e celle ridotte alle colonne leggibili; le calcolate sono già valutate su tutti i dati."""
        if self.teacher:
            return pairs
        hidden = {BUILTIN_FIELDS[column.kind] for column in self.columns if column.kind in BUILTIN_KINDS and column.id not in self.readable}
        result = []
        for row, cells in pairs:
            values = {name: None if name in hidden else getattr(row, name) for name in BUILTIN_FIELDS.values()}
            result.append((SharedRow(row.id, row.table_id, **values), [cell for cell in cells if cell.column_id in self.readable]))
        return result


def with_formula(config: dict | None, formula: dict | None) -> dict | None:
    """Configurazione con la formula, se la colonna è calcolata."""
    if formula is None:
        return config
    return {**(config or {}), "formula": formula}


def builtin_columns(table_id: str) -> list[TableColumn]:
    return [
        TableColumn(id=new_id(), table_id=table_id, position=position, kind=kind, name=BUILTIN_NAMES[kind], config=None)
        for position, kind in enumerate(BUILTIN_KINDS)
    ]


def now() -> datetime:
    # Le colonne DateTime sono senza fuso orario: si memorizza l'ora UTC.
    return datetime.now(UTC).replace(tzinfo=None)


def digest(token: str) -> str:
    """Hash dei segreti (sessioni e token API): nel database non si salvano in chiaro."""
    return hashlib.sha256(token.encode()).hexdigest()


def duplicate_key(error: IntegrityError) -> bool:
    return bool(error.orig.args) and error.orig.args[0] == 1062


class InputError(Exception):
    def __init__(self, field: str, message: str, code: str = "INVALID_INPUT"):
        super().__init__(message)
        self.field = field
        self.code = code


def text(value: str, field: str, maximum: int = 200, required: bool = True) -> str:
    value = value.strip()
    if required and not value:
        raise InputError(field, "Il campo è obbligatorio.")
    if len(value) > maximum:
        raise InputError(field, f"Inserire al massimo {maximum} caratteri.")
    return value


def identifier(value: str, field: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise InputError(field, "Identificatore non valido.") from None


async def user_providers(session, user_ids) -> dict[str, list[str]]:
    """Provider delle identità di accesso di ciascun utente, in ordine di primo accesso."""
    result: dict[str, list[str]] = {}
    if user_ids:
        for user_id, provider in await session.execute(
                select(UserIdentity.user_id, UserIdentity.provider).where(UserIdentity.user_id.in_(user_ids))
                .order_by(UserIdentity.created_at, UserIdentity.provider)):
            if provider not in result.setdefault(user_id, []):
                result[user_id].append(provider)
    return result


class Store:
    def __init__(self, database: Database, user_id: str | None = None, client: str | None = None):
        self.database = database
        self.user_id = user_id
        # Sessioni con storico delle modifiche alle tabelle dei corsi, attribuite all'utente.
        self.sessions = database.sessions_for(user_id, client)

    async def courses(self):
        async with self.sessions() as session:
            return list(await session.scalars(select(Course).where(Course.id.in_(teaching_courses(self.user_id))).order_by(Course.academic_year.desc(), Course.name, Course.id)))

    async def tables(self, course_id: str):
        course_id = identifier(course_id, "courseId")
        async with self.sessions() as session:
            await self.require(session, Course, course_id, "courseId")
            return list(await session.scalars(select(CourseTable).where(CourseTable.course_id == course_id).order_by(*BY_DATE)))

    async def rows(self, table_id: str):
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            access = await self.table_access(session, table_id, "tableId")
            rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id).order_by(StudentRow.last_name, StudentRow.first_name, StudentRow.id)))
            cells = await session.scalars(select(Cell).join(StudentRow, Cell.row_id == StudentRow.id).where(StudentRow.table_id == table_id))
            by_row: dict[str, list[Cell]] = {}
            for cell in cells:
                by_row.setdefault(cell.row_id, []).append(cell)
            return access.rows(await self.with_computed(session, table_id, [(row, by_row.get(row.id, [])) for row in rows]))

    async def with_computed(self, session, table_id: str, pairs: list) -> list:
        """Aggiunge alle celle di ogni riga i valori delle colonne calcolate, che non si memorizzano, e
        interpreta le celle delle colonne data, memorizzate come testo ISO."""
        columns = await self.load_columns(session, table_id)
        dates = {column.id: column for column in columns if column.kind == "date"}
        if not dates and not any(formula_of(column) for column in columns):
            return pairs
        links = await self.links(session, table_id, columns)
        result = []
        for row, cells in pairs:
            values = formulas.row_values(columns, cells, row, links=links)
            shown = [ComputedCell(cell.column_id, formulas.cell_value(dates[cell.column_id], cell, row)) if cell.column_id in dates else cell
                     for cell in cells]
            result.append((row, shown + [ComputedCell(column_id, value) for column_id, value in values.items()]))
        return result

    async def formula_preview(self, table_id: str, column_id: str | None, formula: dict, row_ids: list[str],
                              expected: str = formulas.NUMBER) -> tuple[list[tuple[str, object]], int | None]:
        """Valori che la formula darebbe nelle righe indicate, senza salvarla, per l'editor; per una
        formula sì/no anche il numero di righe della tabella in cui dà sì (quelle che un filtro mostra)."""
        table_id = identifier(table_id, "tableId")
        column_id = identifier(column_id, "columnId") if column_id else None
        ids = list(dict.fromkeys(identifier(row_id, "rowIds") for row_id in row_ids))[:20]
        async with self.sessions() as session:
            access = await self.table_access(session, table_id, "tableId")
            columns = access.columns
            # Chi riceve una condivisione non modifica colonne: soltanto il filtro, con le colonne che vede.
            if column_id is not None and (not access.teacher or column_id not in {column.id for column in columns}):
                raise InputError("columnId", "La colonna non appartiene alla tabella.", "NOT_FOUND")
            tree = self.checked_formula(formula, column_id, await self.usable_columns(session, access), expected)
            rows, cells = await self.table_rows(session, table_id)
            links = await self.links(session, table_id, columns, [tree])
        target = column_id or "anteprima"
        values = {row.id: formulas.row_values(columns, cells.get(row.id, []), row, {target: tree}, links).get(target) for row in rows}
        count = sum(1 for value in values.values() if value is True) if expected == formulas.BOOLEAN else None
        return [(row_id, values[row_id]) for row_id in ids if row_id in values], count

    async def table_rows(self, session, table_id: str) -> tuple[list[StudentRow], dict[str, list[Cell]]]:
        rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id)))
        cells: dict[str, list[Cell]] = {}
        for cell in await session.scalars(select(Cell).join(StudentRow, Cell.row_id == StudentRow.id).where(StudentRow.table_id == table_id)):
            cells.setdefault(cell.row_id, []).append(cell)
        return rows, cells

    async def columns(self, table_id: str) -> tuple[list[TableColumn], TableAccess]:
        """Colonne che l'utente vede, con il suo accesso alla tabella."""
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            access = await self.table_access(session, table_id, "tableId")
            await self.describe(session, table_id, access.visible())
            return access.visible(), access

    async def linkable_columns(self, table_id: str) -> list[tuple[CourseTable, list[TableColumn]]]:
        """Le altre prove del corso con le loro colonne, che le formule della prova possono usare; soltanto
        per i docenti."""
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            table = await self.require(session, CourseTable, table_id, "tableId")
            others = list(await session.scalars(select(CourseTable).where(CourseTable.course_id == table.course_id, CourseTable.id != table_id)
                                                .order_by(*BY_DATE)))
            columns = await self.course_columns(session, table_id)
            await self.describe(session, table_id, columns)
            return [(other, [column for column in columns if column.table_id == other.id]) for other in others]

    @staticmethod
    async def course_columns(session, table_id: str) -> list[TableColumn]:
        """Colonne di tutte le prove del corso della tabella, per le formule che ne usano più di una."""
        course = select(CourseTable.course_id).where(CourseTable.id == table_id).scalar_subquery()
        return list(await session.scalars(select(TableColumn).join(CourseTable, CourseTable.id == TableColumn.table_id)
                                          .where(CourseTable.course_id == course).order_by(TableColumn.table_id, TableColumn.position, TableColumn.id)))

    async def usable_columns(self, session, access: TableAccess) -> list[TableColumn]:
        """Colonne ammesse in una nuova formula: per i docenti anche quelle delle altre prove del corso,
        per chi riceve una condivisione soltanto quelle che vede."""
        return await self.course_columns(session, access.table.id) if access.teacher else access.visible()

    async def links(self, session, table_id: str, columns: list[TableColumn], trees: list[dict] | None = None) -> formulas.Links | None:
        """Dati delle altre prove che servono alle formule della tabella e a trees; None se non ne usano."""
        own = {column.id for column in columns}
        used = [formula for column in columns if (formula := formula_of(column))] + (trees or [])
        if all(formulas.references(tree) <= own for tree in used):
            return None
        course_columns = await self.course_columns(session, table_id)
        tables = {}
        for other_id in formulas.linked_tables(columns, course_columns, trees or []):
            rows, cells = await self.table_rows(session, other_id)
            tables[other_id] = ([column for column in course_columns if column.table_id == other_id], [(row, cells.get(row.id, [])) for row in rows])
        return formulas.Links(tables)

    async def describe(self, session, table_id: str, columns: list[TableColumn]):
        """Indica nelle colonne voto calcolate i modificatori e gli stati che la formula può riportare."""
        computed = [column for column in columns if column.kind == "grade" and formula_of(column)]
        if computed:
            by_id = {column.id: column for column in await self.course_columns(session, table_id)}
            for column in computed:
                column.passed_scale = formulas.passed_scale(formula_of(column), by_id)

    async def users_of(self, session, table_id: str, column_ids: set[str]) -> list[str]:
        """Colonne calcolate di altre prove che usano direttamente le colonne, come «Prova › Colonna»."""
        return [await self.full_name(session, column) for column in await self.course_columns(session, table_id)
                if column.table_id != table_id and (formula := formula_of(column)) and formulas.references(formula) & column_ids]

    @staticmethod
    async def full_name(session, column: TableColumn) -> str:
        table = await session.get(CourseTable, column.table_id)
        return f"«{table.name} › {column.name}»"

    async def load_columns(self, session, table_id: str) -> list[TableColumn]:
        return list(await session.scalars(select(TableColumn).where(TableColumn.table_id == table_id).order_by(TableColumn.position, TableColumn.id)))

    async def require(self, session, model, entity_id: str, field: str):
        entity = await session.get(model, entity_id)
        if entity is not None and model in (StudentRow, TableColumn):
            table = await session.get(CourseTable, entity.table_id)
            course = await session.get(Course, table.course_id) if table else None
        else:
            course = entity if model is Course else await session.get(Course, entity.course_id) if entity else None
        if course is None or not self.user_id or await session.get(CourseTeacher, (course.id, self.user_id)) is None:
            raise InputError(field, "Elemento non trovato.", "NOT_FOUND")
        return entity

    async def check_table_access(self, table_id: str):
        """Per gli avvisi in tempo reale: la tabella è leggibile dall'utente (docente o condivisione)."""
        async with self.sessions() as session:
            await self.table_access(session, identifier(table_id, "tableId"), "tableId")

    async def check_exam_access(self, exam_id: str):
        """Per gli avvisi in tempo reale: l'utente è docente del corso del compito."""
        async with self.sessions() as session:
            await self.require_exam(session, exam_id)

    async def table_access(self, session, table_id: str, field: str) -> TableAccess:
        """Accesso alla tabella per le sole operazioni aperte alle condivisioni (lettura,
        filtro delle righe, scrittura delle celle). Tutte le altre restano riservate ai docenti tramite require."""
        table = await session.get(CourseTable, table_id)
        if table is None or not self.user_id:
            raise InputError(field, "Elemento non trovato.", "NOT_FOUND")
        columns = await self.load_columns(session, table_id)
        if await session.get(CourseTeacher, (table.course_id, self.user_id)) is not None:
            return TableAccess(table, True, columns)
        shares = list(await session.scalars(select(TableShare.id).join(TableShareMember, TableShareMember.share_id == TableShare.id)
                                            .where(TableShare.table_id == table_id, TableShareMember.user_id == self.user_id)))
        if not shares:
            raise InputError(field, "Elemento non trovato.", "NOT_FOUND")
        granted: dict[str, bool] = {}
        for column_id, write in await session.execute(select(TableShareColumn.column_id, TableShareColumn.write).where(TableShareColumn.share_id.in_(shares))):
            granted[column_id] = granted.get(column_id, False) or bool(write)
        return TableAccess(table, False, columns, frozenset(granted), frozenset(column_id for column_id, write in granted.items() if write))

    async def cell_target(self, session, access: TableAccess, column_id: str) -> TableColumn:
        """Colonna della tabella in cui l'utente può scrivere celle."""
        column = next((item for item in access.columns if item.id == column_id), None)
        if column is None or not access.can_read(column.id):
            raise InputError("columnId", "La colonna non appartiene alla tabella.", "NOT_FOUND")
        if not access.can_write(column):
            raise InputError("columnId", "La colonna è condivisa soltanto in lettura.", "READ_ONLY")
        return column

    @staticmethod
    def course_values(name: str, academic_year: str, degree_program: str | None, teacher_names: str | None) -> dict:
        """Proprietà del corso controllate, con i testi facoltativi vuoti come mancanti."""
        name = text(name, "name")
        year = academic_year.strip()
        match = re.fullmatch(r"([0-9]{4})/([0-9]{2}|[0-9]{4})", year)
        if not match:
            raise InputError("academicYear", "Usare il formato 2026/27 o 2026/2027.")
        start = int(match[1])
        if start < 1000 or start >= 9999 or match[2] not in (str(start + 1), str(start + 1)[-2:]):
            raise InputError("academicYear", "L'anno accademico deve comprendere due anni consecutivi.")
        return {"name": name, "academic_year": f"{start}/{start + 1}",
                "degree_program": text(degree_program or "", "degreeProgram", required=False) or None,
                "teacher_names": text(teacher_names or "", "teacherNames", 500, required=False) or None}

    async def create_course(self, name: str, academic_year: str, degree_program: str | None = None, teacher_names: str | None = None):
        values = self.course_values(name, academic_year, degree_program, teacher_names)
        self.require_user()
        course = Course(id=new_id(), **values)
        async with self.sessions.begin() as session:
            session.add(course)
            await session.flush()
            # Chi crea il corso ne è il primo docente.
            session.add(CourseTeacher(course_id=course.id, user_id=self.user_id, created_at=now()))
        return course

    async def update_course(self, course_id: str, name: str, academic_year: str, degree_program: str | None, teacher_names: str | None) -> Course:
        """Sostituisce tutte le proprietà del corso."""
        course_id = identifier(course_id, "id")
        values = self.course_values(name, academic_year, degree_program, teacher_names)
        async with self.sessions.begin() as session:
            course = await self.require(session, Course, course_id, "id")
            for key, value in values.items():
                setattr(course, key, value)
        return course

    async def course_notes(self, course_id: str) -> str:
        course_id = identifier(course_id, "courseId")
        async with self.sessions() as session:
            course = await self.require(session, Course, course_id, "courseId")
            return course.notes or ""

    async def update_course_notes(self, course_id: str, notes: str) -> str:
        """Testo libero, salvato com'è senza interpretarlo; un testo vuoto cancella le note."""
        course_id = identifier(course_id, "courseId")
        notes = notes.replace("\r\n", "\n")
        if len(notes) > MAX_COURSE_NOTES:
            raise InputError("notes", f"Inserire al massimo {MAX_COURSE_NOTES} caratteri.")
        async with self.sessions.begin() as session:
            course = await self.require(session, Course, course_id, "courseId")
            value = notes if notes.strip() else None
            if course.notes != value:
                course.notes = value
        return value or ""

    # Docenti del corso e inviti

    async def course_teachers(self, course_id: str) -> list[tuple[CourseTeacher, User, list[str]]]:
        """Docenti del corso con i provider delle loro identità di accesso."""
        course_id = identifier(course_id, "courseId")
        async with self.sessions() as session:
            await self.require(session, Course, course_id, "courseId")
            rows = [tuple(row) for row in await session.execute(
                select(CourseTeacher, User).join(User, User.id == CourseTeacher.user_id)
                .where(CourseTeacher.course_id == course_id).order_by(CourseTeacher.created_at, User.name, User.id))]
            providers = await user_providers(session, [user.id for _, user in rows])
            return [(teacher, user, providers.get(user.id, [])) for teacher, user in rows]

    async def my_providers(self) -> list[str]:
        async with self.sessions() as session:
            return (await user_providers(session, [self.user_id])).get(self.user_id, [])

    async def course_invitations(self, course_id: str) -> list[tuple[CourseInvitation, str | None]]:
        """Inviti non ancora usati e non scaduti, con il nome di chi li ha creati."""
        course_id = identifier(course_id, "courseId")
        async with self.sessions() as session:
            await self.require(session, Course, course_id, "courseId")
            return [tuple(row) for row in await session.execute(
                select(CourseInvitation, User.name).outerjoin(User, User.id == CourseInvitation.created_by)
                .where(CourseInvitation.course_id == course_id, CourseInvitation.expires_at > now())
                .order_by(CourseInvitation.created_at.desc(), CourseInvitation.id))]

    async def create_course_invitation(self, course_id: str) -> tuple[CourseInvitation, str]:
        """Restituisce l'invito e il segreto in chiaro, mostrato una sola volta e mai salvato."""
        course_id = identifier(course_id, "courseId")
        async with self.sessions.begin() as session:
            await self.require(session, Course, course_id, "courseId")
            return await self.add_invitation(session, CourseInvitation.course_id, course_id, "courseId", "per corso")

    async def add_invitation(self, session, owner, owner_id: str, field: str, scope: str) -> tuple:
        """Invito monouso valido INVITATION_DAYS giorni per il corso o la condivisione indicati da
        owner (CourseInvitation.course_id o TableShareInvitation.share_id); restituisce l'invito e il
        segreto in chiaro, mostrato una sola volta e mai salvato."""
        model = owner.class_
        secret = secrets.token_urlsafe(32)
        created = now()
        pending = await session.scalar(select(func.count()).select_from(model).where(owner == owner_id, model.expires_at > created))
        if pending >= MAX_PENDING_INVITATIONS:
            raise InputError(field, f"Al massimo {MAX_PENDING_INVITATIONS} inviti in attesa {scope}: revocarne qualcuno.")
        # Gli inviti scaduti non servono più.
        await session.execute(delete(model).where(owner == owner_id, model.expires_at <= created))
        invitation = model(id=new_id(), token_hash=digest(secret), created_by=self.user_id, created_at=created,
                           expires_at=created + timedelta(days=INVITATION_DAYS), **{owner.key: owner_id})
        session.add(invitation)
        return invitation, secret

    @staticmethod
    async def find_token(session, model, token: str):
        """Invito valido (non usato né scaduto) con il segreto indicato."""
        invitation = await session.scalar(select(model).where(model.token_hash == digest(token.strip())))
        if invitation is None or invitation.expires_at <= now():
            raise InputError("token", "Invito non valido, già usato o scaduto: chiederne uno nuovo.", "NOT_FOUND")
        return invitation

    async def revoke_course_invitation(self, invitation_id: str) -> CourseInvitation:
        async with self.sessions.begin() as session:
            invitation = await session.get(CourseInvitation, identifier(invitation_id, "id"))
            if invitation is None:
                raise InputError("id", "Invito non trovato.", "NOT_FOUND")
            await self.require(session, Course, invitation.course_id, "id")
            await session.delete(invitation)
        return invitation

    async def find_invitation(self, session, token: str) -> CourseInvitation:
        return await self.find_token(session, CourseInvitation, token)

    async def invitation_course(self, token: str) -> tuple[Course, bool]:
        """Corso dell'invito, per mostrarlo prima di accettare, e se l'utente ne è già docente."""
        self.require_user()
        async with self.sessions() as session:
            invitation = await self.find_invitation(session, token)
            course = await session.get(Course, invitation.course_id)
            return course, await session.get(CourseTeacher, (course.id, self.user_id)) is not None

    async def accept_course_invitation(self, token: str) -> Course:
        """Rende l'utente docente del corso e consuma l'invito; chi è già docente non lo consuma."""
        self.require_user()
        async with self.sessions.begin() as session:
            invitation = await self.find_invitation(session, token)
            course = await session.get(Course, invitation.course_id)
            if await session.get(CourseTeacher, (course.id, self.user_id)) is None:
                session.add(CourseTeacher(course_id=course.id, user_id=self.user_id, created_at=now()))
                await session.delete(invitation)
        return course

    async def teacher_count(self, session, course_id: str) -> int:
        return await session.scalar(select(func.count()).select_from(CourseTeacher).where(CourseTeacher.course_id == course_id))

    async def leave_course(self, course_id: str) -> Course:
        """Il docente abbandona il corso; l'ultimo docente non può, può soltanto eliminarlo."""
        course_id = identifier(course_id, "courseId")
        async with self.sessions.begin() as session:
            course = await self.require(session, Course, course_id, "courseId")
            # Il blocco della riga del corso serializza abbandoni concorrenti degli ultimi due docenti.
            await session.execute(select(Course.id).where(Course.id == course_id).with_for_update())
            if await self.teacher_count(session, course_id) <= 1:
                raise InputError("courseId", "Sei l'unico docente del corso: puoi eliminarlo, ma non abbandonarlo.", "LAST_TEACHER")
            await session.delete(await session.get(CourseTeacher, (course_id, self.user_id)))
        return course

    async def delete_course(self, course_id: str) -> Course:
        """Elimina il corso con tabelle, compiti, scansioni, esercizi del corso e inviti, ma
        soltanto se l'utente ne è l'ultimo docente. Le revisioni degli esercizi restano."""
        course_id = identifier(course_id, "id")
        async with self.sessions.begin() as session:
            course = await self.require(session, Course, course_id, "id")
            await session.execute(select(Course.id).where(Course.id == course_id).with_for_update())
            if await self.teacher_count(session, course_id) > 1:
                raise InputError("id", "Il corso ha altri docenti: può eliminarlo soltanto l'ultimo docente rimasto.", "OTHER_TEACHERS")
            # I compiti prima delle loro prove; varianti, elaborati e scansioni si eliminano in cascata.
            await self.delete_all(session, await session.scalars(select(Exam).where(Exam.course_id == course_id)))
            for table in list(await session.scalars(select(CourseTable).where(CourseTable.course_id == course_id))):
                await self.delete_table_records(session, table)
            await session.flush()
            # Contenitore del corso, docenti e inviti si eliminano in cascata nel database.
            await session.delete(course)
        return course

    async def create_table(self, course_id: str, name: str, date: DateValue | None = None, location: str | None = None):
        course_id = identifier(course_id, "courseId")
        table = CourseTable(
            id=new_id(), course_id=course_id, name=text(name, "name"), date=date,
            location=text(location or "", "location", required=False) or None,
        )
        async with self.sessions.begin() as session:
            await self.require(session, Course, course_id, "courseId")
            session.add(table)
            for column in builtin_columns(table.id):
                session.add(column)
        return table

    async def update_table(self, table_id: str, name: str, date: DateValue | None = None, clear_date: bool = False,
                           location: str | None = None, clear_location: bool = False) -> CourseTable:
        """Nome, data e luogo della prova; la data vale per tutti i suoi compiti."""
        table_id = identifier(table_id, "id")
        name = text(name, "name")
        if location is not None:
            location = text(location, "location", required=False) or None
            clear_location = clear_location or location is None
        async with self.sessions.begin() as session:
            table = await self.require(session, CourseTable, table_id, "id")
            table.name = name
            if date is not None or clear_date:
                table.date = date
            if location is not None or clear_location:
                table.location = location
            # Le pagine dei compiti mostrano nome e data della prova.
            for exam_id in await session.scalars(select(Exam.id).where(Exam.table_id == table_id)):
                touch(session, f"exam:{exam_id}")
        return table

    async def add_student(self, table_id: str, matricola: str | None, first_name: str, last_name: str):
        table_id = identifier(table_id, "tableId")
        row = StudentRow(
            table_id=table_id,
            matricola=text(matricola or "", "matricola", 64, required=False) or None,
            first_name=text(first_name, "firstName", required=False),
            last_name=text(last_name, "lastName", required=False),
        )
        try:
            async with self.sessions.begin() as session:
                await self.require(session, CourseTable, table_id, "tableId")
                session.add(row)
                await session.flush()
                [pair] = await self.with_computed(session, table_id, [(row, [])])
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("matricola", "Matricola già presente in questa tabella.", "DUPLICATE_MATRICOLA") from None
            raise
        return pair

    async def import_table(self, course_id: str, name: str, date: DateValue | None, location: str | None, preview: Preview):
        if preview.errors or not preview.rows:
            raise InputError("file", "Il CSV contiene errori o non contiene studenti.")
        course_id = identifier(course_id, "courseId")
        table = CourseTable(
            id=new_id(), course_id=course_id, name=text(name, "name"), date=date,
            location=text(location or "", "location", required=False) or None,
        )
        async with self.sessions.begin() as session:
            await self.require(session, Course, course_id, "courseId")
            session.add(table)
            await session.flush()
            session.add_all(builtin_columns(table.id))
            session.add_all([
                StudentRow(
                    table_id=table.id, matricola=row.matricola,
                    first_name=row.first_name, last_name=row.last_name,
                    email=row.email, dsa=row.dsa, dis=row.dis,
                ) for row in preview.rows
            ])
        return table

    async def plan_merge(self, session, table_id: str, preview: Preview) -> tuple[list[ImportedStudent], list[tuple[StudentRow, dict]], MergeSummary]:
        """Confronta il CSV con le righe della tabella tramite la matricola.

        Le matricole nuove e le righe senza matricola diventano nuove righe; per le matricole
        già presenti si aggiornano soltanto i campi anagrafici associati a una colonna del CSV.
        Le righe della tabella assenti dal CSV restano invariate."""
        rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id)))
        by_matricola = {row.matricola: row for row in rows if row.matricola is not None}
        mapped = [name for name in MERGE_FIELDS if getattr(preview.mapping, name) is not None]
        added, updates, matched, summaries = [], [], set(), []
        unchanged = 0
        for student in preview.rows:
            row = by_matricola.get(student.matricola) if student.matricola else None
            if row is None:
                added.append(student)
                continue
            matched.add(row.id)
            changes = {name: getattr(student, name) for name in mapped if (getattr(row, name) or None) != (getattr(student, name) or None)}
            if not changes:
                unchanged += 1
                continue
            updates.append((row, changes))
            summaries.append(StudentUpdate(row.matricola, row.last_name, row.first_name, [
                FieldChange(name, merge_value(getattr(row, name)), merge_value(value)) for name, value in changes.items()
            ]))
        summary = MergeSummary(len(added), len(updates), unchanged, len(rows) - len(matched), summaries)
        return added, updates, summary

    async def preview_merge(self, table_id: str, preview: Preview) -> MergeSummary | None:
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            await self.require(session, CourseTable, table_id, "tableId")
            if preview.errors:
                return None
            return (await self.plan_merge(session, table_id, preview))[2]

    async def import_into_table(self, table_id: str, preview: Preview) -> MergeSummary:
        """Aggiunge e aggiorna gli studenti del CSV nella tabella in una sola transazione."""
        if preview.errors or not preview.rows:
            raise InputError("file", "Il CSV contiene errori o non contiene studenti.")
        table_id = identifier(table_id, "tableId")
        try:
            async with self.sessions.begin() as session:
                await self.require(session, CourseTable, table_id, "tableId")
                added, updates, summary = await self.plan_merge(session, table_id, preview)
                # Modifiche tramite l'ORM, così lo storico registra lo stato precedente di ogni riga.
                for row, changes in updates:
                    for name, value in changes.items():
                        setattr(row, name, value if name in ("dsa", "dis") else value or (None if name == "email" else ""))
                session.add_all([
                    StudentRow(
                        table_id=table_id, matricola=student.matricola,
                        first_name=student.first_name, last_name=student.last_name,
                        email=student.email, dsa=student.dsa, dis=student.dis,
                    ) for student in added
                ])
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("matricola", "La tabella è stata modificata durante l'importazione. Ripetere l'anteprima.", "DUPLICATE_MATRICOLA") from None
            raise
        return summary

    # Colonne

    def grade_scale(self, data: dict | None) -> GradeScale:
        data = data or {}
        try:
            maximum = parse_decimal(data["maximum"], "Il massimo") if data.get("maximum") not in (None, "") else None
            threshold = parse_decimal(data["pass_threshold"], "La sufficienza") if data.get("pass_threshold") not in (None, "") else None
        except CellError as error:
            raise InputError("grade", str(error)) from None
        if maximum is not None and maximum <= 0:
            raise InputError("grade", "Il massimo deve essere maggiore di zero.")
        modifiers = data.get("modifiers") or []
        if any(modifier not in MODIFIERS for modifier in modifiers):
            raise InputError("grade", "Sono ammessi soltanto i modificatori +, -, L, R e C.")
        return GradeScale(maximum, bool(data.get("allow_above_maximum")), bool(data.get("allow_negative")), threshold, list(modifiers),
                          self.grade_states(data.get("states") or []))

    @staticmethod
    def grade_states(items: list[dict]) -> list[tuple[str, str]]:
        """Stati di una colonna voto: parola e abbreviazione non vuote, che non si leggono come voti,
        tutte diverse fra loro senza distinguere maiuscole e minuscole."""
        states, seen = [], set()
        for item in items:
            word, abbreviation = (item.get("word") or "").strip(), (item.get("abbreviation") or "").strip()
            if not word or not abbreviation:
                raise InputError("grade", "Ogni stato richiede la parola e l'abbreviazione.")
            if len(word) > STATE_WORD_MAX or len(abbreviation) > STATE_ABBREVIATION_MAX:
                raise InputError("grade", f"La parola di uno stato ha al massimo {STATE_WORD_MAX} caratteri, l'abbreviazione {STATE_ABBREVIATION_MAX}.")
            for value in {word.casefold(), abbreviation.casefold()}:
                if GRADE_PATTERN.fullmatch(value):
                    raise InputError("grade", f"«{value}» si leggerebbe come un voto: non può indicare uno stato.")
                if value in seen:
                    raise InputError("grade", f"«{value}» indica già un altro stato.")
                seen.add(value)
            states.append((word, abbreviation))
        return states

    async def add_column(self, table_id: str, kind: str, name: str, grade: dict | None = None, formula: dict | None = None):
        """formula: albero di valutazione per una colonna calcolata (soltanto voto o numero)."""
        table_id = identifier(table_id, "tableId")
        if kind not in CUSTOM_KINDS:
            raise InputError("kind", "Tipo di colonna non valido.")
        if formula is not None and kind not in formulas.COMPUTED_KINDS:
            raise InputError("formula", "Soltanto le colonne voto, numero e flag possono essere calcolate.")
        name = text(name, "name", 100)
        config = self.grade_scale(grade).to_json() if kind == "grade" else None
        if formula is not None and config and config.get("states"):
            raise InputError("grade", "Una colonna calcolata non ha stati propri: riporta quelli delle colonne che copia.")
        try:
            async with self.sessions.begin() as session:
                await self.require(session, CourseTable, table_id, "tableId")
                if formula is not None:
                    tree = self.checked_formula(formula, None, await self.course_columns(session, table_id), formulas.COMPUTED_KINDS[kind])
                    config = {**(config or {}), "formula": tree}
                last = await session.scalar(select(func.max(TableColumn.position)).where(TableColumn.table_id == table_id))
                column = TableColumn(id=new_id(), table_id=table_id, position=(last if last is not None else -1) + 1, kind=kind, name=name, config=config)
                session.add(column)
                await session.flush()
                await self.describe(session, table_id, [column])
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("name", "Esiste già una colonna con questo nome.", "DUPLICATE_NAME") from None
            raise
        return column

    @staticmethod
    def checked_formula(formula: dict, column_id: str | None, columns: list[TableColumn], expected: str) -> dict:
        try:
            return formulas.validate(formula, column_id, columns, expected)
        except FormulaError as error:
            raise InputError("formula", str(error)) from None

    async def update_column(self, column_id: str, name: str | None = None, grade: dict | None = None, kind: str | None = None,
                            formula: dict | None = None, confirm: bool = False):
        column_id = identifier(column_id, "columnId")
        try:
            async with self.sessions.begin() as session:
                column = await self.require(session, TableColumn, column_id, "columnId")
                if name is not None:
                    column.name = text(name, "name", 100)
                if kind is not None and kind != column.kind:
                    await self.change_kind(session, column, kind, confirm)
                if grade is not None:
                    if column.kind != "grade":
                        raise InputError("grade", "La scala si configura soltanto nelle colonne voto.")
                    scale = self.grade_scale(grade)
                    if scale.states and formula_of(column):
                        raise InputError("grade", "Una colonna calcolata non ha stati propri: riporta quelli delle colonne che copia.")
                    cells = list(await session.scalars(select(Cell).where(Cell.column_id == column_id)))
                    invalid = [cell for cell in cells if cell.grade_base is not None and grade_violation(cell.grade_base, cell.grade_modifier, scale)]
                    if invalid:
                        raise InputError("grade", f"{len(invalid)} voti già inseriti non rispettano la nuova configurazione.", "INVALID_EXISTING_VALUES")
                    used = sorted({cell.text_value for cell in cells if cell.text_value is not None} - scale.words)
                    if used:
                        raise InputError("grade", "Stati ancora usati nelle celle: " + ", ".join(f"«{word}»" for word in used) + ".", "INVALID_EXISTING_VALUES")
                    column.config = with_formula(scale.to_json(), formula_of(column))
                if formula is not None:
                    if not formula_of(column):
                        raise InputError("formula", "Una colonna diventa calcolata soltanto alla creazione.")
                    tree = self.checked_formula(formula, column.id, await self.course_columns(session, column.table_id), formulas.COMPUTED_KINDS[column.kind])
                    column.config = with_formula(column.config, tree)
                await session.flush()
                await self.describe(session, column.table_id, [column])
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("name", "Esiste già una colonna con questo nome.", "DUPLICATE_NAME") from None
            raise
        return column

    async def change_kind(self, session, column: TableColumn, kind: str, confirm: bool):
        """Testo e codice hanno le stesse celle; voto e numero lo stesso valore decimale: fra questi il
        cambio non tocca le celle (da voto a numero soltanto senza modificatori, la scala si perde; da
        numero a voto senza massimo né sufficienza, con i negativi ammessi se ce ne sono). Fra i due
        gruppi le celle si riscrivono: un numero diventa il testo con il punto decimale e il modificatore
        (28+), una colonna calcolata diventa il suo risultato, fissato; un testo diventa un numero se
        si legge come tale, altrimenti la cella si svuota. Se la conversione perde qualcosa, cioè non
        si può annullare con quella inversa, serve confirm."""
        if kind in TEXT_KINDS and column.kind in TEXT_KINDS:
            column.kind = kind
            return
        if kind in NUMBER_KINDS and column.kind in NUMBER_KINDS:
            cells = list(await session.scalars(select(Cell).where(Cell.column_id == column.id)))
            if kind == "number":
                modified = sum(1 for cell in cells if cell.grade_modifier)
                if modified:
                    raise InputError("kind", f"{modified} voti hanno un modificatore, che un numero non ammette.", "INVALID_EXISTING_VALUES")
                states = [cell for cell in cells if cell.text_value is not None]
                if states and not confirm:
                    raise InputError("kind", f"La conversione non si può annullare: {len(states)} celle hanno uno stato "
                                     f"(per esempio «{states[0].text_value}»), che un numero non ammette, e si cancellano.", "CONFIRMATION_REQUIRED")
                for cell in states:
                    await session.delete(cell)
                column.config = with_formula(None, formula_of(column))
            else:
                scale = GradeScale(allow_negative=any(cell.grade_base is not None and cell.grade_base < 0 for cell in cells)).to_json()
                column.config = with_formula(scale, formula_of(column))
            column.kind = kind
            return
        if kind in TEXT_KINDS and column.kind in NUMBER_KINDS:
            losses = await self.number_to_text(session, column)
        elif kind in NUMBER_KINDS and column.kind in TEXT_KINDS:
            fixed = await self.fix_text_results(session, column)
            losses = fixed + await self.text_to_number(session, column, kind)
        elif kind == "date" and column.kind in TEXT_KINDS:
            fixed = await self.fix_text_results(session, column)
            losses = fixed + await self.text_to_date(session, column)
        elif kind in TEXT_KINDS and column.kind == "date":
            for cell in await session.scalars(select(Cell).where(Cell.column_id == column.id)):
                cell.text_value = format_date(DateValue.fromisoformat(cell.text_value))
            losses = []
        else:
            raise InputError("kind", "Il tipo di una colonna si cambia soltanto fra testo, codice, voto e numero, o fra testo, codice e data.")
        column.kind = kind
        columns = await self.course_columns(session, column.table_id)
        for user in formulas.dependents(column.id, columns):
            try:
                formulas.validate(formula_of(user), user.id, columns, formulas.COMPUTED_KINDS[user.kind])
            except FormulaError as error:
                name = f"«{user.name}»" if user.table_id == column.table_id else await self.full_name(session, user)
                raise InputError("kind", f"La colonna calcolata {name} non accetterebbe più la colonna: {error}", "IN_USE") from None
        if losses and not confirm:
            raise InputError("kind", "La conversione non si può annullare: " + "; ".join(losses) + ".", "CONFIRMATION_REQUIRED")

    async def number_to_text(self, session, column: TableColumn) -> list[str]:
        """Riscrive le celle di una colonna voto o numero (o ne fissa il risultato, se calcolata) come
        testo; restituisce ciò che si perde."""
        losses = []
        formula = formula_of(column)
        if formula:
            rows, cells = await self.table_rows(session, column.table_id)
            columns = await self.load_columns(session, column.table_id)
            links = await self.links(session, column.table_id, columns)
            rounded = 0
            for row in rows:
                value = formulas.row_values(columns, cells.get(row.id, []), row, links=links).get(column.id)
                if value is None:
                    continue
                if isinstance(value, Fraction):
                    rounded += Fraction(formulas.to_decimal(value, GRADE_DECIMALS)) != value
                session.add(Cell(row_id=row.id, column_id=column.id, text_value=formulas.to_text(value)))
            losses.append("la formula si elimina e restano i valori calcolati ora")
            if rounded:
                losses.append(f"{rounded} valori sono arrotondati a {GRADE_DECIMALS} decimali")
            values = []
        else:
            # Le celle con uno stato hanno già la parola nel testo.
            values = [cell for cell in await session.scalars(select(Cell).where(Cell.column_id == column.id)) if cell.grade_base is not None]
            for cell in values:
                cell.text_value = formulas.plain(cell.grade_base) + (cell.grade_modifier or "")
                cell.grade_base, cell.grade_modifier = None, ""
        if column.kind == "grade":
            scale = GradeScale.from_json(column.config)
            used = {cell.text_value[-1] for cell in values if cell.text_value[-1] in MODIFIERS}
            negative = any(cell.text_value.startswith("-") for cell in values)
            lost = [what for what, gone in (
                ("stati", bool(scale.states)),
                ("massimo", scale.maximum is not None), ("sufficienza", scale.pass_threshold is not None),
                ("valori sopra il massimo ammessi", scale.allow_above_maximum),
                ("negativi ammessi", scale.allow_negative and not negative),
                ("modificatori ammessi", bool(set(scale.modifiers) - used)),
            ) if gone]
            if lost:
                losses.append("si perde la scala del voto (" + ", ".join(lost) + ")")
        column.config = None
        return losses

    async def fix_text_results(self, session, column: TableColumn) -> list[str]:
        """Una colonna testo calcolata diventa una colonna con i risultati di ora nelle celle."""
        if not formula_of(column):
            return []
        rows, cells = await self.table_rows(session, column.table_id)
        columns = await self.load_columns(session, column.table_id)
        links = await self.links(session, column.table_id, columns)
        for row in rows:
            value = formulas.row_values(columns, cells.get(row.id, []), row, links=links).get(column.id)
            if value is not None:
                session.add(Cell(row_id=row.id, column_id=column.id, text_value=value[:TEXT_MAX]))
        column.config = None
        await session.flush()
        return ["la formula si elimina e restano i valori calcolati ora"]

    @staticmethod
    async def text_to_number(session, column: TableColumn, kind: str) -> list[str]:
        """Riscrive come numeri le celle di una colonna testo o codice; quelle che non si leggono come
        voto o numero si svuotano. Restituisce ciò che si perde."""
        permissive = GradeScale(allow_negative=True, modifiers=list(MODIFIERS))
        invalid, changed, negative, used = [], [], False, set()
        for cell in list(await session.scalars(select(Cell).where(Cell.column_id == column.id))):
            text = cell.text_value or ""
            try:
                if kind == "grade":
                    base, modifier = parse_grade(text, permissive) or (None, "")
                else:
                    base, modifier = parse_number(text), ""
            except CellError:
                base = None
            if base is None:
                invalid.append(text)
                await session.delete(cell)
                continue
            if formulas.plain(base) + modifier != text:
                changed.append((text, formulas.plain(base) + modifier))
            negative = negative or base < 0
            if modifier:
                used.add(modifier)
            cell.text_value, cell.grade_base, cell.grade_modifier = None, base, modifier
        losses = []
        if invalid:
            what = "voti" if kind == "grade" else "numeri"
            losses.append(f"{len(invalid)} valori non sono {what} validi e si cancellano (per esempio «{invalid[0]}»)")
        if changed:
            losses.append(f"{len(changed)} valori cambiano scrittura (per esempio «{changed[0][0]}» diventa «{changed[0][1]}»)")
        column.config = GradeScale(allow_negative=negative, modifiers=[item for item in MODIFIERS if item in used]).to_json() if kind == "grade" else None
        return losses

    @staticmethod
    async def text_to_date(session, column: TableColumn) -> list[str]:
        """Riscrive come date le celle di una colonna testo o codice; le altre si svuotano. Restituisce
        ciò che si perde."""
        invalid, changed = [], []
        for cell in list(await session.scalars(select(Cell).where(Cell.column_id == column.id))):
            text = cell.text_value or ""
            try:
                value = parse_date(text)
            except CellError:
                value = None
            if value is None:
                invalid.append(text)
                await session.delete(cell)
                continue
            if format_date(value) != text:
                changed.append((text, format_date(value)))
            cell.text_value = value.isoformat()
        losses = []
        if invalid:
            losses.append(f"{len(invalid)} valori non sono date valide e si cancellano (per esempio «{invalid[0]}»)")
        if changed:
            losses.append(f"{len(changed)} valori cambiano scrittura (per esempio «{changed[0][0]}» diventa «{changed[0][1]}»)")
        column.config = None
        return losses

    async def delete_column(self, column_id: str):
        column_id = identifier(column_id, "columnId")
        async with self.sessions.begin() as session:
            column = await self.require(session, TableColumn, column_id, "columnId")
            if column.kind in BUILTIN_KINDS:
                raise InputError("columnId", "Le colonne anagrafiche non possono essere eliminate; è possibile nasconderle.")
            users = [f"«{item.name}»" for item in formulas.dependents(column.id, await self.load_columns(session, column.table_id))]
            users += await self.users_of(session, column.table_id, {column.id})
            if users:
                names = ", ".join(users)
                raise InputError("columnId", f"La colonna è usata dalle colonne calcolate {names}: modificarne prima la formula.", "IN_USE")
            # Righe già in memoria: lo storico vi trova la tabella di ogni cella senza altre letture.
            rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == column.table_id)))
            await self.delete_all(session, await session.scalars(select(Cell).where(Cell.column_id == column_id)))
            await session.delete(column)
        return column

    async def delete_table(self, table_id: str):
        """Elimina la prova con righe, celle, colonne e viste, ma soltanto se non ha compiti, per non
        perdere per sbaglio scansioni ed elaborati; le altre prove non cambiano."""
        table_id = identifier(table_id, "id")
        async with self.sessions.begin() as session:
            table = await self.require(session, CourseTable, table_id, "id")
            # Il blocco della riga esclude un compito creato nel frattempo.
            await session.execute(select(CourseTable.id).where(CourseTable.id == table_id).with_for_update())
            if await session.scalar(select(func.count()).select_from(Exam).where(Exam.table_id == table_id)):
                raise InputError("id", "La prova ha dei compiti: eliminarli prima di eliminare la prova.", "TABLE_HAS_EXAMS")
            users = await self.users_of(session, table_id, {column.id for column in await self.load_columns(session, table_id)})
            if users:
                raise InputError("id", f"La prova è usata dalle colonne calcolate {', '.join(users)}: modificarne prima la formula.", "IN_USE")
            await self.delete_table_records(session, table)
        return table

    async def delete_table_records(self, session, table: CourseTable):
        table_id = table.id
        rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id)))
        await self.delete_all(session, await session.scalars(select(Cell).join(StudentRow, Cell.row_id == StudentRow.id).where(StudentRow.table_id == table_id)))
        await self.delete_all(session, rows)
        await self.delete_all(session, await session.scalars(select(TableColumn).where(TableColumn.table_id == table_id)))
        # Le viste non contengono dati e non entrano nello storico.
        await session.execute(delete(TableView).where(TableView.table_id == table_id))
        await session.delete(table)

    @staticmethod
    async def delete_all(session, records):
        """Elimina tramite l'ORM, così lo storico registra ogni record, e scrive subito:
        le eliminazioni successive dipendono da queste per le chiavi esterne."""
        for record in list(records):
            await session.delete(record)
        await session.flush()

    # Rimozione di studenti

    async def delete_students(self, table_id: str, row_ids: list[str]) -> list[str]:
        """Rimuove le righe dalla tabella insieme alle loro celle; le altre tabelle non cambiano.

        L'operazione è atomica: se una riga non appartiene alla tabella non si rimuove nulla.
        Una lista vuota non ha effetti, ma la tabella deve comunque essere accessibile."""
        table_id = identifier(table_id, "tableId")
        ids = list(dict.fromkeys(identifier(row_id, "rowIds") for row_id in row_ids))
        async with self.sessions.begin() as session:
            await self.require(session, CourseTable, table_id, "tableId")
            if not ids:
                return []
            found = set(await session.scalars(select(StudentRow.id).where(StudentRow.table_id == table_id, StudentRow.id.in_(ids))))
            if len(found) != len(ids):
                raise InputError("rowIds", "Alcuni studenti non sono più presenti nella tabella. Ricaricare la pagina.", "NOT_FOUND")
            rows = list(await session.scalars(select(StudentRow).where(StudentRow.id.in_(ids))))
            await self.delete_all(session, await session.scalars(select(Cell).where(Cell.row_id.in_(ids))))
            await self.delete_all(session, rows)
        return ids

    # Celle

    async def set_cell(self, row_id: str, column_id: str, value: str):
        row_id = identifier(row_id, "rowId")
        column_id = identifier(column_id, "columnId")
        try:
            async with self.sessions.begin() as session:
                row = await session.get(StudentRow, row_id)
                if row is None:
                    raise InputError("rowId", "Elemento non trovato.", "NOT_FOUND")
                access = await self.table_access(session, row.table_id, "rowId")
                column = await self.cell_target(session, access, column_id)
                try:
                    if column.kind in BUILTIN_KINDS:
                        self.set_builtin(row, column.kind, value)
                    else:
                        await self.set_custom(session, row_id, column, value)
                except CellError as error:
                    raise InputError("value", str(error)) from None
                await session.flush()
                cells = list(await session.scalars(select(Cell).where(Cell.row_id == row_id)))
                [pair] = access.rows(await self.with_computed(session, row.table_id, [(row, cells)]))
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("value", "Matricola già presente in questa tabella.", "DUPLICATE_MATRICOLA") from None
            raise
        return pair

    async def set_cells(self, table_id: str, column_id: str, row_ids: list[str], value: str):
        """Imposta lo stesso valore in una colonna su più righe; il testo vuoto svuota le celle.

        L'operazione è atomica e passa dall'ORM, così lo storico registra ogni cella modificata.
        La matricola è esclusa: deve restare distinta tra le righe."""
        table_id = identifier(table_id, "tableId")
        column_id = identifier(column_id, "columnId")
        ids = list(dict.fromkeys(identifier(row_id, "rowIds") for row_id in row_ids))
        async with self.sessions.begin() as session:
            access = await self.table_access(session, table_id, "tableId")
            column = await self.cell_target(session, access, column_id)
            if column.kind == "matricola":
                raise InputError("columnId", "La matricola non si può impostare su più righe insieme.")
            if not ids:
                return []
            rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id, StudentRow.id.in_(ids))))
            if len(rows) != len(ids):
                raise InputError("rowIds", "Alcuni studenti non sono più presenti nella tabella. Ricaricare la pagina.", "NOT_FOUND")
            try:
                for row in rows:
                    if column.kind in BUILTIN_KINDS:
                        self.set_builtin(row, column.kind, value)
                    else:
                        await self.set_custom(session, row.id, column, value)
            except CellError as error:
                raise InputError("value", str(error)) from None
            await session.flush()
            cells: dict[str, list[Cell]] = {row.id: [] for row in rows}
            for cell in await session.scalars(select(Cell).where(Cell.row_id.in_(ids))):
                cells[cell.row_id].append(cell)
            return access.rows(await self.with_computed(session, table_id, [(row, cells[row.id]) for row in rows]))

    @staticmethod
    def set_builtin(row: StudentRow, kind: str, value: str):
        if kind == "matricola":
            row.matricola = parse_text(value, 64)
        elif kind in ("first_name", "last_name"):
            setattr(row, kind, parse_text(value, 200) or "")
        elif kind == "email":
            row.email = parse_text(value, 320)
        else:
            setattr(row, kind, parse_flag(value, allow_empty=False))

    @staticmethod
    async def set_custom(session, row_id: str, column: TableColumn, value: str):
        if formula_of(column):
            raise CellError("La colonna è calcolata: si modifica la formula, non le celle.")
        cell = await session.get(Cell, (row_id, column.id))
        values: dict = {"flag": None, "grade_base": None, "grade_modifier": "", "text_value": None}
        if column.kind == "flag":
            values["flag"] = parse_flag(value)
            empty = values["flag"] is None
        elif column.kind == "grade":
            scale = GradeScale.from_json(column.config)
            state = scale.state(value)
            grade = None if state else parse_grade(value, scale)
            empty = grade is None and state is None
            if state:
                values["text_value"] = state  # lo stato sostituisce il voto e vale come vuoto
            elif grade:
                values["grade_base"], values["grade_modifier"] = grade
        elif column.kind == "number":
            values["grade_base"] = parse_number(value)
            empty = values["grade_base"] is None
        elif column.kind == "date":
            day = parse_date(value)
            values["text_value"] = day.isoformat() if day else None
            empty = day is None
        else:
            values["text_value"] = parse_text(value)
            empty = values["text_value"] is None
        if empty:
            # La cella vuota non esiste.
            if cell is not None:
                await session.delete(cell)
            return
        if cell is None:
            session.add(Cell(row_id=row_id, column_id=column.id, **values))
        else:
            for key, item in values.items():
                setattr(cell, key, item)

    # Viste

    async def views(self, table_id: str) -> list[View]:
        """La vista predefinita, non memorizzata, seguita per i docenti dalle viste salvate della tabella.
        Chi riceve una condivisione usa soltanto la predefinita."""
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            access = await self.table_access(session, table_id, "tableId")
            saved = await self.saved_views(session, table_id) if access.teacher else []
            return await self.all_views(session, table_id, access, saved)

    async def all_views(self, session, table_id: str, access: TableAccess, saved: list[TableView]) -> list[View]:
        columns = access.visible()
        usable = await self.usable_columns(session, access) if any(view.row_filter for view in saved) else columns
        return await self.with_matches(session, table_id, access.columns, [self.effective_view(columns, view, usable) for view in (None, *saved)])

    async def filter_rows(self, table_id: str, row_filter: dict) -> list[str]:
        """Righe che soddisfano un filtro non salvato; il filtro usa soltanto le colonne che l'utente vede."""
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            access = await self.table_access(session, table_id, "tableId")
            tree = self.checked_formula(row_filter, None, await self.usable_columns(session, access), formulas.BOOLEAN)
            rows, cells = await self.table_rows(session, table_id)
            links = await self.links(session, table_id, access.columns, [tree])
            return [row.id for row in rows if formulas.matches(tree, access.columns, cells.get(row.id, []), row, links)]

    async def with_matches(self, session, table_id: str, columns: list[TableColumn], views: list[View]) -> list[View]:
        """Calcola sul server le righe che soddisfano il filtro di ogni vista. columns sono tutte le
        colonne della tabella, anche quelle che l'utente non vede, per le colonne calcolate."""
        if any(view.row_filter for view in views):
            rows, cells = await self.table_rows(session, table_id)
            links = await self.links(session, table_id, columns, [view.row_filter for view in views if view.row_filter])
            for view in views:
                if view.row_filter:
                    view.matching_rows = [row.id for row in rows if formulas.matches(view.row_filter, columns, cells.get(row.id, []), row, links)]
        return views

    @staticmethod
    async def saved_views(session, table_id: str) -> list[TableView]:
        return list(await session.scalars(select(TableView).where(TableView.table_id == table_id).order_by(TableView.name, TableView.id)))

    @staticmethod
    def effective_view(columns: list[TableColumn], saved: TableView | None, usable: list[TableColumn] | None = None) -> View:
        """Unisce la vista salvata con le colonne attuali: le nuove colonne vanno in fondo. usable sono le
        colonne che il filtro può usare, anche di altre prove."""
        ids = [column.id for column in columns]
        known = set(ids)
        order = [column_id for column_id in (saved.column_order if saved else []) if column_id in known]
        order += [column_id for column_id in ids if column_id not in order]
        hidden = [column_id for column_id in (saved.hidden_columns if saved else []) if column_id in known]
        uncolored = [column_id for column_id in ((saved.uncolored_columns or []) if saved else []) if column_id in known]
        if saved:
            sort = [item for item in saved.row_sort if item.get("column") in known]
        else:
            kinds = {column.kind: column.id for column in columns if column.kind in BUILTIN_KINDS}
            sort = [{"column": kinds[item["column"]], "descending": item["descending"]} for item in DEFAULT_SORT if item["column"] in kinds]
        row_filter = None
        if saved and saved.row_filter:
            # Un filtro che non vale più, per esempio perché usa una colonna eliminata, si ignora.
            try:
                row_filter = formulas.validate(saved.row_filter, None, usable or columns, formulas.BOOLEAN)
            except FormulaError:
                row_filter = None
        return View(saved.id if saved else None, saved.name if saved else "", order, hidden, sort, uncolored, row_filter)

    async def save_view(self, table_id: str, view_id: str | None, name: str, column_order: list[str], hidden_columns: list[str], row_sort: list[dict],
                        uncolored_columns: list[str] | None = None, row_filter: dict | None = None) -> View:
        """Crea (view_id assente) o sostituisce una vista della tabella; soltanto per i docenti."""
        table_id = identifier(table_id, "tableId")
        name = text(name, "name", 100)
        column_order = [identifier(item, "columnOrder") for item in column_order]
        hidden_columns = [identifier(item, "hiddenColumns") for item in hidden_columns]
        uncolored_columns = [identifier(item, "uncoloredColumns") for item in uncolored_columns or []]
        row_sort = [{"column": identifier(item["column"], "rowSort"), "descending": bool(item["descending"])} for item in row_sort]
        try:
            async with self.sessions.begin() as session:
                await self.require(session, CourseTable, table_id, "tableId")
                columns = await self.load_columns(session, table_id)
                known = {column.id for column in columns}
                if set(column_order) - known or set(hidden_columns) - known or set(uncolored_columns) - known or {item["column"] for item in row_sort} - known:
                    raise InputError("columnOrder", "La vista contiene colonne che non appartengono alla tabella.", "NOT_FOUND")
                if len(set(column_order)) != len(column_order):
                    raise InputError("columnOrder", "Colonne ripetute nell'ordine.")
                if len({item["column"] for item in row_sort}) != len(row_sort):
                    raise InputError("rowSort", "Colonne ripetute nei criteri di ordinamento.")
                if view_id is None:
                    view = TableView(id=new_id(), table_id=table_id)
                    session.add(view)
                else:
                    view = await self.require_view(session, view_id)
                    if view.table_id != table_id:
                        raise InputError("viewId", "Vista non trovata.", "NOT_FOUND")
                view.name, view.column_order, view.hidden_columns, view.row_sort = name, column_order, sorted(set(hidden_columns)), row_sort
                view.uncolored_columns = sorted(set(uncolored_columns))
                usable = columns if row_filter is None else await self.course_columns(session, table_id)
                view.row_filter = None if row_filter is None else self.checked_formula(row_filter, None, usable, formulas.BOOLEAN)
                await session.flush()
                [result] = await self.with_matches(session, table_id, columns, [self.effective_view(columns, view, usable)])
                return result
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("name", "Esiste già una vista con questo nome.", "DUPLICATE_NAME") from None
            raise

    async def require_view(self, session, view_id: str) -> TableView:
        view = await session.get(TableView, identifier(view_id, "viewId"))
        if view is None:
            raise InputError("viewId", "Vista non trovata.", "NOT_FOUND")
        await self.require(session, CourseTable, view.table_id, "viewId")
        return view

    async def delete_view(self, view_id: str) -> list[View]:
        """Elimina la vista per tutti i docenti e restituisce quelle rimaste."""
        async with self.sessions.begin() as session:
            view = await self.require_view(session, view_id)
            table_id = view.table_id
            await session.delete(view)
            await session.flush()
            access = await self.table_access(session, table_id, "viewId")
            return await self.all_views(session, table_id, access, await self.saved_views(session, table_id))

    # Condivisione delle tabelle

    async def table_shares(self, table_id: str) -> list[ShareData]:
        """Condivisioni della tabella con colonne, utenti e inviti in attesa; soltanto per i docenti."""
        table_id = identifier(table_id, "tableId")
        async with self.sessions() as session:
            await self.require(session, CourseTable, table_id, "tableId")
            shares = list(await session.scalars(select(TableShare).where(TableShare.table_id == table_id).order_by(TableShare.created_at, TableShare.id)))
            return [await self.share_data(session, share) for share in shares]

    async def share_data(self, session, share: TableShare) -> ShareData:
        columns = [tuple(row) for row in await session.execute(
            select(TableShareColumn.column_id, TableShareColumn.write).join(TableColumn, TableColumn.id == TableShareColumn.column_id)
            .where(TableShareColumn.share_id == share.id).order_by(TableColumn.position, TableColumn.id))]
        members = [tuple(row) for row in await session.execute(
            select(TableShareMember, User).join(User, User.id == TableShareMember.user_id)
            .where(TableShareMember.share_id == share.id).order_by(TableShareMember.created_at, User.name, User.id))]
        invitations = [tuple(row) for row in await session.execute(
            select(TableShareInvitation, User.name).outerjoin(User, User.id == TableShareInvitation.created_by)
            .where(TableShareInvitation.share_id == share.id, TableShareInvitation.expires_at > now())
            .order_by(TableShareInvitation.created_at.desc(), TableShareInvitation.id))]
        return ShareData(share, [column_id for column_id, write in columns if not write], [column_id for column_id, write in columns if write],
                         members, invitations)

    @staticmethod
    def share_grants(columns: list[TableColumn], read_columns: list[str], write_columns: list[str]) -> dict[str, bool]:
        """Colonne della condivisione: la scrittura comprende la lettura; anagrafiche e calcolate soltanto in lettura."""
        by_id = {column.id: column for column in columns}
        grants: dict[str, bool] = {}
        for field, items, write in (("readColumns", read_columns, False), ("writeColumns", write_columns, True)):
            for item in items:
                column = by_id.get(identifier(item, field))
                if column is None:
                    raise InputError(field, "La colonna non appartiene alla tabella.", "NOT_FOUND")
                if write and column.kind in BUILTIN_KINDS:
                    raise InputError(field, f"«{column.name}» è anagrafica: si condivide soltanto in lettura.")
                if write and formula_of(column):
                    raise InputError(field, f"«{column.name}» è calcolata: si condivide soltanto in lettura.")
                grants[column.id] = grants.get(column.id, False) or write
        return grants


    async def create_table_share(self, table_id: str, name: str | None, read_columns: list[str], write_columns: list[str]) -> ShareData:
        table_id = identifier(table_id, "tableId")
        async with self.sessions.begin() as session:
            await self.require(session, CourseTable, table_id, "tableId")
            grants = self.share_grants(await self.load_columns(session, table_id), read_columns, write_columns)
            count = await session.scalar(select(func.count()).select_from(TableShare).where(TableShare.table_id == table_id))
            share = TableShare(id=new_id(), table_id=table_id, name=text(name or "", "name", 100, required=False) or f"Condivisione {count + 1}", created_at=now())
            session.add(share)
            await session.flush()
            session.add_all(TableShareColumn(share_id=share.id, column_id=column_id, write=write) for column_id, write in grants.items())
            await session.flush()
            return await self.share_data(session, share)

    async def require_share(self, session, share_id: str, field: str = "id") -> TableShare:
        share = await session.get(TableShare, identifier(share_id, field))
        if share is None:
            raise InputError(field, "Condivisione non trovata.", "NOT_FOUND")
        await self.require(session, CourseTable, share.table_id, field)
        return share

    async def update_table_share(self, share_id: str, name: str | None, read_columns: list[str], write_columns: list[str]) -> ShareData:
        """Sostituisce nome e colonne della condivisione; senza nome resta quello attuale."""
        async with self.sessions.begin() as session:
            share = await self.require_share(session, share_id)
            grants = self.share_grants(await self.load_columns(session, share.table_id), read_columns, write_columns)
            share.name = text(name or "", "name", 100, required=False) or share.name
            await session.execute(delete(TableShareColumn).where(TableShareColumn.share_id == share.id))
            touch(session, f"table:{share.table_id}")
            session.add_all(TableShareColumn(share_id=share.id, column_id=column_id, write=write) for column_id, write in grants.items())
            await session.flush()
            return await self.share_data(session, share)

    async def delete_table_share(self, share_id: str) -> TableShare:
        """Elimina la condivisione con utenti e inviti."""
        async with self.sessions.begin() as session:
            share = await self.require_share(session, share_id)
            await session.delete(share)
        return share

    async def create_share_invitation(self, share_id: str) -> tuple[TableShareInvitation, str]:
        async with self.sessions.begin() as session:
            share = await self.require_share(session, share_id, "shareId")
            return await self.add_invitation(session, TableShareInvitation.share_id, share.id, "shareId", "per condivisione")

    async def revoke_share_invitation(self, invitation_id: str) -> TableShareInvitation:
        async with self.sessions.begin() as session:
            invitation = await session.get(TableShareInvitation, identifier(invitation_id, "id"))
            if invitation is None:
                raise InputError("id", "Invito non trovato.", "NOT_FOUND")
            await self.require_share(session, invitation.share_id)
            await session.delete(invitation)
        return invitation

    async def remove_share_member(self, share_id: str, user_id: str) -> ShareData:
        async with self.sessions.begin() as session:
            share = await self.require_share(session, share_id, "shareId")
            member = await session.get(TableShareMember, (share.id, identifier(user_id, "userId")))
            if member is None:
                raise InputError("userId", "L'utente non fa parte della condivisione.", "NOT_FOUND")
            await session.delete(member)
            await session.flush()
            return await self.share_data(session, share)

    async def shared_tables(self) -> list[tuple[CourseTable, Course]]:
        """Tabelle condivise con l'utente, esclusi i corsi di cui è docente."""
        self.require_user()
        shared = select(TableShare.table_id).join(TableShareMember, TableShareMember.share_id == TableShare.id).where(TableShareMember.user_id == self.user_id)
        async with self.sessions() as session:
            return [tuple(row) for row in await session.execute(
                select(CourseTable, Course).join(Course, Course.id == CourseTable.course_id)
                .where(CourseTable.id.in_(shared), Course.id.not_in(teaching_courses(self.user_id)))
                .order_by(Course.academic_year.desc(), Course.name, CourseTable.name, CourseTable.id))]

    async def share_invitation(self, session, token: str) -> tuple[TableShareInvitation, CourseTable, Course]:
        invitation = await self.find_token(session, TableShareInvitation, token)
        share = await session.get(TableShare, invitation.share_id)
        table = await session.get(CourseTable, share.table_id)
        return invitation, table, await session.get(Course, table.course_id)

    async def share_invitation_preview(self, token: str) -> tuple[CourseTable, Course, bool, bool]:
        """Tabella e corso dell'invito, se l'utente vi accede già e se è docente del corso."""
        self.require_user()
        async with self.sessions() as session:
            invitation, table, course = await self.share_invitation(session, token)
            member = await session.get(TableShareMember, (invitation.share_id, self.user_id)) is not None
            return table, course, member, await session.get(CourseTeacher, (course.id, self.user_id)) is not None

    async def accept_share_invitation(self, token: str) -> tuple[CourseTable, Course]:
        """Aggiunge l'utente alla condivisione e consuma l'invito; i docenti del corso non lo accettano."""
        self.require_user()
        async with self.sessions.begin() as session:
            invitation, table, course = await self.share_invitation(session, token)
            if await session.get(CourseTeacher, (course.id, self.user_id)) is not None:
                raise InputError("token", "Sei docente del corso: vedi già tutta la tabella.", "ALREADY_TEACHER")
            if await session.get(TableShareMember, (invitation.share_id, self.user_id)) is None:
                session.add(TableShareMember(share_id=invitation.share_id, user_id=self.user_id, created_at=now()))
                await session.delete(invitation)
        return table, course

    async def leave_shared_table(self, table_id: str) -> tuple[CourseTable, Course]:
        """L'utente esce da tutte le condivisioni della tabella."""
        table_id = identifier(table_id, "tableId")
        self.require_user()
        async with self.sessions.begin() as session:
            members = list(await session.scalars(select(TableShareMember).join(TableShare, TableShare.id == TableShareMember.share_id)
                                                 .where(TableShare.table_id == table_id, TableShareMember.user_id == self.user_id)))
            if not members:
                raise InputError("tableId", "Elemento non trovato.", "NOT_FOUND")
            for member in members:
                await session.delete(member)
            table = await session.get(CourseTable, table_id)
            return table, await session.get(Course, table.course_id)

    # Archivio degli esercizi

    def require_user(self):
        if not self.user_id:
            raise InputError("user", "L'operazione richiede un utente autenticato.", "NOT_FOUND")

    async def require_ref(self, session, ref_id: str, field: str = "id") -> ContainerRef:
        """Riferimento di un contenitore a cui l'utente accede."""
        self.require_user()
        ref = await session.get(ContainerRef, identifier(ref_id, field))
        if ref is None or not await session.scalar(
                select(func.count()).where(Container.id == ref.container_id, Container.id.in_(accessible_containers(self.user_id)))):
            raise InputError(field, "Esercizio non trovato.", "NOT_FOUND")
        return ref

    async def personal_container(self, session, create: bool = False) -> Container | None:
        container = await session.scalar(select(Container).where(Container.kind == PERSONAL, Container.user_id == self.user_id))
        if container is None and create:
            container = Container(id=new_id(), kind=PERSONAL, user_id=self.user_id, created_at=now())
            session.add(container)
            await session.flush()
        return container

    async def require_teaching(self, session, course_id: str, field: str = "courseId") -> str:
        """Corso in cui l'utente insegna, che dà accesso ai suoi esercizi."""
        self.require_user()
        course_id = identifier(course_id, field)
        if not await session.scalar(select(func.count()).where(Course.id == course_id, Course.id.in_(teaching_courses(self.user_id)))):
            raise InputError(field, "Corso non trovato.", "NOT_FOUND")
        return course_id

    async def container_for(self, session, course_id: str | None, create: bool = False, field: str = "courseId") -> Container | None:
        """Contenitore degli esercizi del corso indicato, oppure l'archivio personale se course_id è None."""
        if course_id is None:
            return await self.personal_container(session, create)
        course_id = await self.require_teaching(session, course_id, field)
        container = await session.scalar(select(Container).where(Container.kind == COURSE, Container.course_id == course_id))
        if container is None and create:
            container = Container(id=new_id(), kind=COURSE, course_id=course_id, created_at=now())
            session.add(container)
            await session.flush()
        return container

    async def archive_exercise(self, session, ref: ContainerRef, revision: Revision | None = None) -> ArchiveExercise:
        container = await session.get(Container, ref.container_id)
        return ArchiveExercise(ref, revision or await session.get(Revision, ref.revision_id), container.course_id if container.kind == COURSE else None)

    async def exercises(self, search: str | None = None, kind: str | None = None, course_id: str | None = None) -> list[tuple[ContainerRef, Revision]]:
        """Esercizi di un contenitore, con le loro revisioni: l'archivio personale oppure, con
        course_id, gli esercizi del corso, accessibili a chi vi insegna."""
        self.require_user()
        async with self.sessions() as session:
            container = await self.container_for(session, course_id)
            if container is None:
                return []
            query = (select(ContainerRef, Revision).join(Revision, Revision.id == ContainerRef.revision_id)
                     .where(ContainerRef.container_id == container.id)
                     .order_by(ContainerRef.updated_at.desc(), ContainerRef.id))
            if kind is not None:
                query = query.where(Revision.kind == exercise_kind(kind))
            for word in (search or "").split()[:10]:
                pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                # I valori estratti dal JSON hanno una collazione binaria: si confrontano in minuscolo.
                query = query.where(or_(Revision.title.like(pattern), *(
                    func.lower(func.json_unquote(func.json_extract(Revision.variants, path))).like(pattern.lower())
                    for path in ("$[*].text", "$[*].options", "$[*].solution"))))
            return [(ref, revision) for ref, revision in await session.execute(query)]

    async def exercise(self, ref_id: str) -> ArchiveExercise:
        async with self.sessions() as session:
            return await self.archive_exercise(session, await self.require_ref(session, ref_id))

    @staticmethod
    def validate_variants(variants: list[dict], kind: str = CHOICE) -> list[dict]:
        if not variants:
            raise InputError("variants", "Un esercizio deve avere almeno una variante.")
        if len(variants) > MAX_VARIANTS:
            raise InputError("variants", f"Al massimo {MAX_VARIANTS} varianti per esercizio.")
        cleaned = []
        for index, variant in enumerate(variants):
            prefix = f"variants.{index}"
            body = variant["text"].strip()
            if not body:
                raise InputError(f"{prefix}.text", f"Variante {index + 1}: il testo è obbligatorio.")
            if len(body) > MAX_TYPST_TEXT:
                raise InputError(f"{prefix}.text", f"Variante {index + 1}: al massimo {MAX_TYPST_TEXT} caratteri.")
            if kind == OPEN:
                if variant.get("options"):
                    raise InputError(f"{prefix}.options", f"Variante {index + 1}: gli esercizi a risposta aperta non hanno risposte da scegliere.")
                solution = (variant.get("solution") or "").strip()
                if len(solution) > MAX_TYPST_TEXT:
                    raise InputError(f"{prefix}.solution", f"Variante {index + 1}: la soluzione supera {MAX_TYPST_TEXT} caratteri.")
                cleaned.append({"text": body, "options": [], "correct": None, "solution": solution or None})
                continue
            options = [option.strip() for option in variant["options"]]
            if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
                raise InputError(f"{prefix}.options", f"Variante {index + 1}: servono da {MIN_OPTIONS} a {MAX_OPTIONS} risposte.")
            for position, option in enumerate(options):
                if not option:
                    raise InputError(f"{prefix}.options.{position}", f"Variante {index + 1}: la risposta {chr(65 + position)} è vuota.")
                if len(option) > MAX_TYPST_OPTION:
                    raise InputError(f"{prefix}.options.{position}", f"Variante {index + 1}: la risposta {chr(65 + position)} supera {MAX_TYPST_OPTION} caratteri.")
            correct = variant["correct"]
            if not isinstance(correct, int) or not 0 <= correct < len(options):
                raise InputError(f"{prefix}.correct", f"Variante {index + 1}: indicare la risposta corretta.")
            cleaned.append({"text": body, "options": options, "correct": correct, "solution": None})
        return cleaned

    def exercise_content(self, title: str, variants: list[dict], kind: str, points: str | None) -> tuple[str, list[dict], Decimal | None]:
        """Contenuto validato di un esercizio del tipo dato."""
        title = text(title, "title")
        cleaned = self.validate_variants(variants, kind)
        value = None
        if points not in (None, ""):
            if kind != OPEN:
                raise InputError("points", "Il punteggio massimo si indica soltanto negli esercizi a risposta aperta.")
            value = self.points(points, "points")
            if value <= 0:
                raise InputError("points", "Il punteggio massimo deve essere maggiore di zero.")
        return title, cleaned, value

    def child_revision(self, parent: Revision | None, kind: str, title: str, points: Decimal | None, variants: list[dict]) -> Revision:
        return Revision(id=new_id(), parent_id=parent.id if parent else None, author_id=self.user_id,
                        created_at=datetime.now(UTC).replace(tzinfo=None), kind=kind, title=title, points=points, variants=variants)

    async def save_exercise(self, ref_id: str | None, title: str, variants: list[dict], kind: str | None = None,
                            points: str | None = None, course_id: str | None = None) -> ArchiveExercise:
        """Crea un esercizio (revisione radice e riferimento nell'archivio personale o, con
        course_id, negli esercizi del corso) oppure lo modifica: una revisione figlia su cui si
        sposta soltanto questo riferimento. Il tipo può cambiare in una nuova revisione; salvare
        senza cambiare nulla non crea revisioni."""
        self.require_user()
        kind = exercise_kind(kind) if kind is not None else None
        async with self.sessions.begin() as session:
            if ref_id is None:
                title, cleaned, value = self.exercise_content(title, variants, kind or CHOICE, points)
                container = await self.container_for(session, course_id, create=True)
                revision = self.child_revision(None, kind or CHOICE, title, value, cleaned)
                created = now()
                ref = ContainerRef(id=new_id(), container_id=container.id, revision_id=revision.id, created_at=created, updated_at=created)
                # La revisione prima del riferimento: senza relationship l'ordine non è garantito.
                session.add(revision)
                await session.flush()
                session.add(ref)
                await session.flush()
                return await self.archive_exercise(session, ref, revision)
            if course_id is not None:
                raise InputError("courseId", "Il contenitore si sceglie alla creazione; per usare l'esercizio altrove collegarlo.")
            ref = await self.require_ref(session, ref_id)
            current = await session.get(Revision, ref.revision_id)
            kind = kind or current.kind
            title, cleaned, value = self.exercise_content(title, variants, kind, points)
            if same_content(current, kind, title, value, cleaned):
                return await self.archive_exercise(session, ref, current)
            revision = self.child_revision(current, kind, title, value, cleaned)
            session.add(revision)
            await session.flush()
            ref.revision_id, ref.updated_at = revision.id, now()
            return await self.archive_exercise(session, ref, revision)

    async def link_exercise(self, ref_id: str, course_id: str | None) -> ArchiveExercise:
        """Collega l'esercizio a un altro contenitore (gli esercizi di un corso oppure, senza
        course_id, l'archivio personale): un nuovo riferimento alla stessa revisione, senza copie.
        Un esercizio (un albero) compare al più una volta per contenitore."""
        async with self.sessions.begin() as session:
            ref = await self.require_ref(session, ref_id)
            target = await self.container_for(session, course_id, create=True)
            present = list(await session.scalars(select(ContainerRef.revision_id).where(ContainerRef.container_id == target.id)))
            tree = await roots(session, {ref.revision_id, *present})
            if tree[ref.revision_id] in {tree[revision_id] for revision_id in present}:
                where = "negli esercizi del corso" if course_id else "nel tuo archivio"
                raise InputError("courseId", f"L'esercizio è già {where}.", "DUPLICATE_EXERCISE")
            created = now()
            linked = ContainerRef(id=new_id(), container_id=target.id, revision_id=ref.revision_id, created_at=created, updated_at=created)
            session.add(linked)
            await session.flush()
            return await self.archive_exercise(session, linked)

    async def set_exercise_revision(self, ref_id: str, revision_id: str) -> ArchiveExercise:
        """Sposta il riferimento su un'altra revisione visibile dello stesso esercizio (albero), per
        esempio una più recente ricavata in un compito, oppure una precedente; non crea revisioni."""
        async with self.sessions.begin() as session:
            ref = await self.require_ref(session, ref_id)
            revision_id = identifier(revision_id, "revisionId")
            tree = await roots(session, {ref.revision_id, revision_id})
            if not await is_visible(session, self.user_id, revision_id) or tree.get(revision_id) != tree[ref.revision_id]:
                raise InputError("revisionId", "Revisione non trovata.", "NOT_FOUND")
            if ref.revision_id != revision_id:
                ref.revision_id, ref.updated_at = revision_id, now()
                await session.flush()
            return await self.archive_exercise(session, ref)

    async def delete_exercise(self, ref_id: str) -> ArchiveExercise:
        """Toglie il riferimento dal suo contenitore: le revisioni restano, e i compiti che le usano non cambiano."""
        async with self.sessions.begin() as session:
            ref = await self.require_ref(session, ref_id)
            item = await self.archive_exercise(session, ref)
            await session.delete(ref)
        return item

    async def exercise_history(self, ref_id: str) -> tuple[ContainerRef, list[HistoryNode]]:
        """Albero visibile attorno al riferimento: la revisione, i suoi antenati e le discendenti
        visibili, ciascuna con i compiti visibili che la usano, dalla più recente."""
        async with self.sessions() as session:
            ref = await self.require_ref(session, ref_id)
            visible = visible_revisions(self.user_id)
            up = ancestors(ref.revision_id)
            down = descendants(ref.revision_id)
            ids = set(await session.scalars(select(up.c.id))) | set(await session.scalars(
                select(down.c.id).where(down.c.id.in_(select(visible.c.id)))))
            revisions = list(await session.scalars(select(Revision).where(Revision.id.in_(ids)).order_by(Revision.created_at.desc(), Revision.id)))
            return ref, await self.describe_revisions(session, revisions)

    async def describe_revisions(self, session, revisions: list[Revision]) -> list[HistoryNode]:
        """Revisioni (già visibili) con autore e compiti visibili che le usano."""
        ids = [revision.id for revision in revisions]
        usage: dict[str, list[Exam]] = {}
        for revision_id, exam in await session.execute(
                select(ExamExercise.revision_id, Exam).join(Exam, Exam.id == ExamExercise.exam_id)
                .where(ExamExercise.revision_id.in_(ids), Exam.course_id.in_(teaching_courses(self.user_id)))
                .order_by(Exam.created_at.desc(), Exam.id)):
            if all(exam.id != known.id for known in usage.get(revision_id, [])):
                usage.setdefault(revision_id, []).append(exam)
        authors = dict((await session.execute(select(User.id, User.name).where(User.id.in_({revision.author_id for revision in revisions} - {None})))).all())
        return [HistoryNode(revision, usage.get(revision.id, []), authors.get(revision.author_id)) for revision in revisions]

    # Token API personali

    async def api_tokens(self):
        self.require_user()
        async with self.sessions() as session:
            return list(await session.scalars(select(ApiToken).where(ApiToken.user_id == self.user_id).order_by(ApiToken.created_at.desc(), ApiToken.id)))

    async def create_api_token(self, name: str, read_only: bool, expires_in_days: int | None, expires_in_hours: int | None = None):
        """Restituisce il token e il segreto in chiaro, mostrato una sola volta e mai salvato."""
        self.require_user()
        name = text(name, "name", 100)
        if expires_in_days is not None and not 1 <= expires_in_days <= MAX_TOKEN_DAYS:
            raise InputError("expiresInDays", f"La durata deve essere fra 1 e {MAX_TOKEN_DAYS} giorni.")
        if expires_in_hours is not None:
            if expires_in_days is not None:
                raise InputError("expiresInHours", "Indicare la durata in ore oppure in giorni, non entrambe.")
            if not 1 <= expires_in_hours <= MAX_TOKEN_DAYS * 24:
                raise InputError("expiresInHours", f"La durata deve essere fra 1 e {MAX_TOKEN_DAYS * 24} ore.")
        lifetime = timedelta(days=expires_in_days or 0, hours=expires_in_hours or 0)
        secret = API_TOKEN_PREFIX + secrets.token_urlsafe(32)
        created = now()
        token = ApiToken(id=new_id(), user_id=self.user_id, name=name, read_only=read_only, created_at=created,
                         token_hash=digest(secret),
                         expires_at=created + lifetime if lifetime else None)
        async with self.sessions.begin() as session:
            session.add(token)
        return token, secret

    async def revoke_api_token(self, token_id: str):
        self.require_user()
        async with self.sessions.begin() as session:
            token = await session.get(ApiToken, identifier(token_id, "id"))
            if token is None or token.user_id != self.user_id:
                raise InputError("id", "Token non trovato.", "NOT_FOUND")
            await session.delete(token)
        return token

    # Compiti a risposta multipla

    async def require_exam(self, session, exam_id: str, field: str = "examId") -> Exam:
        return await self.require(session, Exam, identifier(exam_id, field), field)

    async def require_exam_exercise(self, session, item_id: str) -> tuple[Exam, ExamExercise]:
        item = await session.get(ExamExercise, identifier(item_id, "id"))
        if item is None:
            raise InputError("id", "Esercizio del compito non trovato.", "NOT_FOUND")
        return await self.require_exam(session, item.exam_id, "id"), item

    @staticmethod
    async def variants_in_use(session, exam_id: str) -> set[str]:
        """Varianti con almeno un elaborato: non si eliminano e fissano la struttura del compito."""
        return set(await session.scalars(select(ExamSubmission.variant_id).where(ExamSubmission.exam_id == exam_id).distinct()))

    @staticmethod
    async def release_variants(session, exam: Exam, field: str = "examId"):
        """Prima di cambiare la struttura del compito (esercizi aggiunti, tolti, riordinati, ordine
        fisso delle risposte): con varianti in uso rifiuta, perché i
        fogli distribuiti resterebbero incoerenti; altrimenti elimina le varianti, tutte inutilizzate,
        che si possono rigenerare (l'interfaccia avvisa prima)."""
        if await Store.variants_in_use(session, exam.id):
            raise InputError(field, "Il compito ha elaborati: non si possono aggiungere, togliere o riordinare esercizi, né cambiare il tipo, "
                             "il numero di varianti o di risposte degli esercizi. Eliminare prima gli elaborati.", "EXAM_LOCKED")
        await session.execute(delete(ExamVariant).where(ExamVariant.exam_id == exam.id))
        touch(session, f"exam:{exam.id}")

    @staticmethod
    async def ensure_compatible(session, exam: Exam, item: ExamExercise, current: Revision, kind: str, variants: list[dict], field: str):
        """Un esercizio del compito passa a una revisione con altri contenuti: le varianti del compito
        conservano per ogni esercizio l'indice della variante e la permutazione delle risposte, mentre
        chiave, punteggi e risposte pubbliche si ricavano dalla revisione. Restano le varianti per cui
        la revisione va bene (layout_fits); le altre si eliminano se inutilizzate, e con elaborati la
        modifica si rifiuta."""
        broken = [variant for variant in await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam.id))
                  if not layout_fits(variant.layout, item.id, kind != current.kind, variants)]
        if not broken:
            return
        used = await Store.variants_in_use(session, exam.id)
        if any(variant.id in used for variant in broken):
            raise InputError(field, "La modifica non va bene per le varianti del compito con elaborati: si possono cambiare testi e risposta giusta "
                             "e aggiungere varianti in fondo, ma non cambiare il tipo, togliere varianti usate dai fogli o cambiarne il numero di risposte.",
                             "EXAM_LOCKED")
        for variant in broken:
            await session.delete(variant)
        await session.flush()

    async def exam_items(self, session, exam_id: str) -> list[ExamItem]:
        """Esercizi del compito con il contenuto delle loro revisioni e i riferimenti dello stesso
        albero, se ci sono (i più recenti), nell'archivio personale e negli esercizi del corso."""
        rows = list(await session.execute(select(ExamExercise, Revision).join(Revision, Revision.id == ExamExercise.revision_id)
                                          .where(ExamExercise.exam_id == exam_id).order_by(ExamExercise.position, ExamExercise.id)))
        exam = await session.get(Exam, exam_id)

        async def refs(condition):
            if not rows or not self.user_id:
                return []
            return list(await session.execute(select(ContainerRef.id, ContainerRef.revision_id).join(Container, Container.id == ContainerRef.container_id)
                                              .where(condition).order_by(ContainerRef.updated_at, ContainerRef.id)))
        personal = await refs((Container.kind == PERSONAL) & (Container.user_id == self.user_id))
        course = await refs((Container.kind == COURSE) & (Container.course_id == exam.course_id))
        tree = await roots(session, {revision.id for _, revision in rows} | {revision_id for _, revision_id in personal + course})
        sources = {tree[revision_id]: ref_id for ref_id, revision_id in personal}
        course_sources = {tree[revision_id]: ref_id for ref_id, revision_id in course}
        return [ExamItem(item.id, item.position, item.fixed_options, revision.id, revision.title, revision.kind, revision.points,
                         revision.variants, sources.get(tree.get(revision.id)), course_sources.get(tree.get(revision.id)),
                         len(await self.newer_revisions(session, revision.id)))
                for item, revision in rows]

    async def load_exam(self, session, exam: Exam) -> ExamData:
        variants = list(await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam.id)
                                              .order_by(ExamVariant.code.is_(None), ExamVariant.code).options(defer(ExamVariant.bubbles))))
        submissions = list(await session.scalars(select(ExamSubmission).where(ExamSubmission.exam_id == exam.id)
                                                 .order_by(ExamSubmission.created_at, ExamSubmission.id)))
        row_ids = {item.row_id for item in submissions if item.row_id}
        rows = {row.id: row for row in await session.scalars(select(StudentRow).where(StudentRow.id.in_(row_ids)))} if row_ids else {}
        sources = {}
        if submissions:
            query = (select(ExamScanSheet.submission_id, ExamScanSheet.id, ExamScanSheet.scan_id, ExamScanSheet.page)
                     .join(ExamScan, ExamScan.id == ExamScanSheet.scan_id).where(ExamScan.exam_id == exam.id, ExamScanSheet.submission_id.is_not(None)))
            sources = {submission_id: (sheet_id, scan_id, page) for submission_id, sheet_id, scan_id, page in await session.execute(query)}
        return ExamData(exam, await session.get(CourseTable, exam.table_id), await self.exam_items(session, exam.id), variants, submissions, rows, sources)

    async def exams(self, course_id: str):
        course_id = identifier(course_id, "courseId")
        exercises = select(func.count()).where(ExamExercise.exam_id == Exam.id).correlate(Exam).scalar_subquery()
        variants = select(func.count()).where(ExamVariant.exam_id == Exam.id).correlate(Exam).scalar_subquery()
        submissions = select(func.count()).where(ExamSubmission.exam_id == Exam.id).correlate(Exam).scalar_subquery()
        async with self.sessions() as session:
            await self.require(session, Course, course_id, "courseId")
            query = select(Exam, exercises, variants, submissions).where(Exam.course_id == course_id).order_by(Exam.created_at.desc(), Exam.id)
            return [tuple(row) for row in await session.execute(query)]

    async def exam(self, exam_id: str) -> ExamData:
        async with self.sessions() as session:
            return await self.load_exam(session, await self.require_exam(session, exam_id, "id"))

    async def create_exam(self, table_id: str, title: str) -> ExamData:
        """Nuovo compito della prova, che può non avere ancora studenti."""
        table_id = identifier(table_id, "tableId")
        title = text(title, "title")
        created = now()
        correct, wrong, blank = DEFAULT_POINTS
        async with self.sessions.begin() as session:
            table = await self.require(session, CourseTable, table_id, "tableId")
            exam = Exam(id=new_id(), course_id=table.course_id, table_id=table.id, title=title, points_correct=correct,
                        points_wrong=wrong, points_blank=blank, complement_correction=True, answers_enabled=False, created_at=created, updated_at=created)
            session.add(exam)
        return ExamData(exam, table, [], [], [])

    @staticmethod
    def points(value: str, field: str) -> Decimal:
        try:
            return parse_decimal(value, "Il punteggio")
        except CellError as error:
            raise InputError(field, str(error)) from None

    async def update_exam(self, exam_id: str, title: str, points_correct: str, points_wrong: str, points_blank: str,
                          header: str | None = None,
                          duration: int | None = None, clear_duration: bool = False,
                          complement_correction: bool | None = None, template: str | None = None,
                          table_id: str | None = None) -> ExamData:
        title = text(title, "title")
        if template is not None and template not in EXAM_TEMPLATES:
            raise InputError("template", "Modello di stampa non valido.")
        if header is not None:
            header = text(header, "header", MAX_TYPST_TEXT, required=False)
        if duration is not None and not 1 <= duration <= MAX_EXAM_MINUTES:
            raise InputError("durationMinutes", f"Il tempo a disposizione deve essere fra 1 e {MAX_EXAM_MINUTES} minuti.")
        values = (self.points(points_correct, "pointsCorrect"), self.points(points_wrong, "pointsWrong"), self.points(points_blank, "pointsBlank"))
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id, "id")
            exam.title = title
            exam.points_correct, exam.points_wrong, exam.points_blank = values
            if header is not None:
                exam.header = header or None
            if duration is not None or clear_duration:
                exam.duration_minutes = duration
            if complement_correction is not None:
                exam.complement_correction = complement_correction
            if template is not None:
                exam.template = template
            if table_id is not None:
                table = await session.get(CourseTable, identifier(table_id, "tableId"))
                if table is None or table.course_id != exam.course_id:
                    raise InputError("tableId", "Prova non trovata nel corso del compito.", "NOT_FOUND")
                exam.table_id = table.id
            exam.updated_at = now()
            return await self.load_exam(session, exam)

    async def delete_exam(self, exam_id: str) -> ExamData:
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id, "id")
            data = await self.load_exam(session, exam)
            await session.delete(exam)
        return data

    async def add_exam_exercises(self, exam_id: str, exercise_ids: list[str]) -> ExamData:
        """Aggiunge in fondo al compito, nell'ordine dato, riferimenti alle revisioni degli esercizi
        scelti dall'archivio: non si copia nulla. Un esercizio (un albero) compare al più una volta."""
        self.require_user()
        ids = [identifier(item, "exerciseIds") for item in exercise_ids]
        if not ids:
            raise InputError("exerciseIds", "Scegliere almeno un esercizio.")
        if len(set(ids)) != len(ids):
            raise InputError("exerciseIds", "Esercizi ripetuti nella scelta.")
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.release_variants(session, exam)
            present = list(await session.scalars(select(ExamExercise).where(ExamExercise.exam_id == exam.id)))
            if len(present) + len(ids) > MAX_EXAM_EXERCISES:
                raise InputError("exerciseIds", f"Al massimo {MAX_EXAM_EXERCISES} esercizi per compito.")
            refs = [await self.require_ref(session, ref_id, "exerciseIds") for ref_id in ids]
            tree = await roots(session, {ref.revision_id for ref in refs} | {item.revision_id for item in present})
            chosen = [tree[ref.revision_id] for ref in refs]
            if len(set(chosen)) != len(chosen) or set(chosen) & {tree[item.revision_id] for item in present}:
                raise InputError("exerciseIds", "Alcuni esercizi sono già nel compito.", "DUPLICATE_EXERCISE")
            position = max((item.position for item in present), default=-1) + 1
            for offset, ref in enumerate(refs):
                session.add(ExamExercise(id=new_id(), exam_id=exam.id, position=position + offset, revision_id=ref.revision_id, fixed_options=False))
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def newer_revisions(self, session, revision_id: str) -> list[Revision]:
        """Discendenti visibili di una revisione, dalla più recente: le versioni proposte per aggiornare un compito."""
        visible = visible_revisions(self.user_id)
        down = descendants(revision_id)
        return list(await session.scalars(select(Revision).where(Revision.id.in_(select(down.c.id)), Revision.id.in_(select(visible.c.id)))
                                          .order_by(Revision.created_at.desc(), Revision.id)))

    async def exam_exercise_revisions(self, item_id: str) -> list[HistoryNode]:
        """Versioni proposte per l'esercizio del compito: la revisione in uso, i suoi antenati e le
        discendenti visibili, dalla più recente; si può scegliere una qualunque di queste."""
        async with self.sessions() as session:
            _, item = await self.require_exam_exercise(session, item_id)
            up = ancestors(item.revision_id)
            newer = await self.newer_revisions(session, item.revision_id)
            older = list(await session.scalars(select(Revision).where(Revision.id.in_(select(up.c.id)))))
            revisions = sorted(newer + older, key=lambda revision: (revision.created_at, revision.id), reverse=True)
            return await self.describe_revisions(session, revisions)

    async def update_exam_exercise(self, item_id: str, fixed_options: bool | None = None, refresh: bool = False,
                                   revision_id: str | None = None) -> ExamData:
        """Cambia l'ordine fisso delle risposte o la revisione usata dal compito: revision_id
        sceglie una revisione visibile dello stesso esercizio, refresh la discendente visibile più recente."""
        async with self.sessions.begin() as session:
            exam, item = await self.require_exam_exercise(session, item_id)
            if fixed_options is not None and fixed_options != item.fixed_options:
                await self.release_variants(session, exam)
                item.fixed_options = fixed_options
            current = await session.get(Revision, item.revision_id)
            target = None
            if revision_id is not None:
                revision_id = identifier(revision_id, "revisionId")
                tree = await roots(session, {item.revision_id, revision_id})
                if not await is_visible(session, self.user_id, revision_id) or tree.get(revision_id) != tree[item.revision_id]:
                    raise InputError("revisionId", "Revisione non trovata.", "NOT_FOUND")
                target = await session.get(Revision, revision_id)
            elif refresh:
                newer = await self.newer_revisions(session, item.revision_id)
                if not newer:
                    raise InputError("id", "Non ci sono versioni più recenti di questo esercizio.", "NOT_FOUND")
                target = newer[0]
            if target is not None:
                await self.ensure_compatible(session, exam, item, current, target.kind, target.variants, "revisionId" if revision_id else "id")
                item.revision_id = target.id
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def revise_exam_exercise(self, item_id: str, title: str, variants: list[dict], points: str | None = None,
                                   kind: str | None = None) -> ExamData:
        """Ritocco per il compito: una revisione figlia su cui si sposta soltanto il riferimento del
        compito, visibile soltanto a chi vede il compito e non a chi vede l'esercizio di partenza.
        Anche il tipo può cambiare, ma non con varianti in uso (vedi ensure_compatible)."""
        kind = exercise_kind(kind) if kind is not None else None
        async with self.sessions.begin() as session:
            exam, item = await self.require_exam_exercise(session, item_id)
            current = await session.get(Revision, item.revision_id)
            kind = kind or current.kind
            title, cleaned, value = self.exercise_content(title, variants, kind, points)
            await self.ensure_compatible(session, exam, item, current, kind, cleaned, "variants")
            if not same_content(current, kind, title, value, cleaned):
                revision = self.child_revision(current, kind, title, value, cleaned)
                session.add(revision)
                await session.flush()
                item.revision_id = revision.id
                exam.updated_at = now()
                await session.flush()
            return await self.load_exam(session, exam)

    async def remove_exam_exercise(self, item_id: str) -> ExamData:
        async with self.sessions.begin() as session:
            exam, item = await self.require_exam_exercise(session, item_id)
            await self.release_variants(session, exam)
            await session.delete(item)
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def reorder_exam_exercises(self, exam_id: str, item_ids: list[str]) -> ExamData:
        """Ordine di presentazione nel compito; nei fogli gli esercizi vengono comunque permutati."""
        ids = [identifier(item, "exerciseIds") for item in item_ids]
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            items = {item.id: item for item in await session.scalars(select(ExamExercise).where(ExamExercise.exam_id == exam.id))}
            if sorted(ids) != sorted(items):
                raise InputError("exerciseIds", "L'ordine deve contenere tutti gli esercizi del compito. Ricaricare la pagina.", "NOT_FOUND")
            if [item_id for item_id, _ in sorted(items.items(), key=lambda pair: (pair[1].position, pair[0]))] != ids:
                await self.release_variants(session, exam)
            for position, item_id in enumerate(ids):
                items[item_id].position = position
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    # Varianti del compito

    async def generate_exam_variants(self, exam_id: str, personal: bool, count: int | None) -> GeneratedVariants:
        """Genera varianti personalizzate (una per studente della tabella collegata al compito) oppure count
        varianti anonime. Gli studenti che hanno già una variante personalizzata non ne ricevono un'altra.
        I codici sono i più bassi liberi da 101: quelli delle varianti eliminate si riassegnano."""
        if personal == (count is not None):
            raise InputError("count", "Indicare varianti personalizzate oppure il numero di varianti anonime.")
        if count is not None and not 1 <= count <= MAX_ANONYMOUS_CODES:
            raise InputError("count", f"Il numero di varianti deve essere fra 1 e {MAX_ANONYMOUS_CODES}.")
        warnings: list[str] = []
        try:
            async with self.sessions.begin() as session:
                exam = await self.require_exam(session, exam_id)
                exercises = await self.exam_items(session, exam.id)
                if not exercises:
                    raise InputError("examId", "Il compito non contiene esercizi.")
                single = await session.scalar(select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.code.is_(None)))
                if single is not None:
                    if single.id in await self.variants_in_use(session, exam.id):
                        raise InputError("examId", "Il compito ha già elaborati della variante unica, senza codice: non si possono generare varianti con codice.", "EXAM_LOCKED")
                    await session.delete(single)
                    await session.flush()
                students: list[StudentRow | None]
                if personal:
                    rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == exam.table_id).order_by(StudentRow.last_name, StudentRow.first_name, StudentRow.id)))
                    if not rows:
                        raise InputError("tableId", "La prova non contiene studenti.")
                    done = set(await session.scalars(select(ExamVariant.row_id).where(ExamVariant.exam_id == exam.id, ExamVariant.row_id.is_not(None))))
                    students = [row for row in rows if row.id not in done]
                    if len(students) < len(rows):
                        warnings.append(f"{len(rows) - len(students)} studenti avevano già una variante e sono stati saltati.")
                    if not students:
                        raise InputError("tableId", "Tutti gli studenti della prova hanno già una variante.", "NOTHING_TO_GENERATE")
                    missing = sum(1 for row in students if not row.matricola)
                    if missing:
                        warnings.append(f"{missing} studenti senza matricola: la variante è associata soltanto al nome.")
                else:
                    students = [None] * count
                used = set(await session.scalars(select(ExamVariant.code).where(ExamVariant.exam_id == exam.id, ExamVariant.code.is_not(None))))
                if len(used) + len(students) > MAX_CODES_PER_EXAM:
                    raise InputError("count", f"Al massimo {MAX_CODES_PER_EXAM} varianti per compito.")
                codes, candidate = [], FIRST_CODE
                while len(codes) < len(students):
                    if candidate not in used:
                        codes.append(candidate)
                    candidate += 1
                copies = [copy_of(item) for item in exercises]
                created = now()
                for code, student, layout in zip(codes, students, generate_layouts(copies, len(students))):
                    session.add(ExamVariant(
                        id=new_id(), exam_id=exam.id, code=code, layout=layout, created_at=created,
                        row_id=student.id if student else None, matricola=student.matricola if student else None,
                        first_name=student.first_name if student else None, last_name=student.last_name if student else None,
                    ))
                exam.updated_at = created
                await session.flush()
                return GeneratedVariants(await self.load_exam(session, exam), len(students), warnings)
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("examId", "Varianti generate contemporaneamente da un'altra richiesta: riprovare.", "CONFLICT") from None
            raise

    async def delete_exam_variants(self, exam_id: str, variant_ids: list[str] | None = None) -> ExamData:
        """Elimina varianti inutilizzate: quelle indicate, oppure tutte. Le varianti in uso (con
        elaborati) non si eliminano: prima vanno eliminati i loro elaborati."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_not_reading(session, exam)
            used = await self.variants_in_use(session, exam.id)
            query = select(ExamVariant).where(ExamVariant.exam_id == exam.id)
            if variant_ids is not None:
                ids = {identifier(item, "variantIds") for item in variant_ids}
                variants = list(await session.scalars(query.where(ExamVariant.id.in_(ids))))
                if len(variants) != len(ids):
                    raise InputError("variantIds", "Variante non trovata nel compito.", "NOT_FOUND")
                busy = sorted(variant.code for variant in variants if variant.id in used and variant.code is not None)
                if busy or any(variant.id in used for variant in variants):
                    listed = ", ".join(str(code) for code in busy[:10])
                    raise InputError("variantIds", f"Varianti definitive, con elaborati: {listed or 'variante unica'}. Eliminare prima gli elaborati.", "IN_USE")
            else:
                variants = [variant for variant in await session.scalars(query) if variant.id not in used]
            for variant in variants:
                await session.delete(variant)
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def exam_print(self, exam_id: str) -> tuple[Course, ExamData]:
        """Dati per la stampa: il compito con le sue varianti e il corso. I controlli che
        dipendono dal modello di stampa (codici obbligatori, tipi di esercizio) sono in printing."""
        async with self.sessions() as session:
            exam = await self.require_exam(session, exam_id, "id")
            data = await self.load_exam(session, exam)
            return await session.get(Course, exam.course_id), data

    @staticmethod
    def same_bubbles(old: list[dict] | None, new: list[dict] | None) -> bool:
        """Coordinate uguali a meno di un centesimo di millimetro: i fogli si leggono allo stesso modo."""
        if old is None or new is None:
            return old is None and new is None
        if len(old) != len(new):
            return False
        for first, second in zip(old, new):
            if {key: value for key, value in first.items() if key not in ("x", "y")} != {key: value for key, value in second.items() if key not in ("x", "y")}:
                return False
            if abs(first["x"] - second["x"]) > 0.01 or abs(first["y"] - second["y"]) > 0.01:
                return False
        return True

    @staticmethod
    def new_submission(variant: ExamVariant, created: datetime) -> ExamSubmission:
        """Elaborato senza dati della variante; nei codici personalizzati lo studente è quello previsto."""
        personal = variant.first_name is not None
        return ExamSubmission(id=new_id(), exam_id=variant.exam_id, variant_id=variant.id, row_id=variant.row_id if personal else None,
                              student_match="personal" if personal else None, created_at=created, updated_at=created)

    async def add_variant_submissions(self, session, exam: Exam, variants: list[ExamVariant]) -> int:
        """Un elaborato senza dati per ogni variante con codice che non ne ha; poi i fogli scansionati
        rimasti senza elaborato si ricollegano."""
        used = await self.variants_in_use(session, exam.id)
        created = now()
        added = 0
        for variant in variants:
            if variant.code is not None and variant.id not in used:
                session.add(self.new_submission(variant, created))
                added += 1
        await session.flush()
        if added:
            await self.link_pending_sheets(session, exam)
        return added

    async def save_exam_print(self, exam_id: str, variant_ids: list[str], bubbles: list[dict],
                              single_layout: list[dict] | None = None) -> None:
        """Registra una stampa appena prodotta: le coordinate delle caselle delle varianti stampate.

        Le varianti senza elaborati (non definitive) prendono le nuove coordinate; quelle definitive si
        ristampano soltanto se le coordinate sono identiche, perché i fogli già distribuiti si leggono
        con quelle. single_layout: stampa senza varianti di un modello a esercizi aperti, che crea la variante unica
        senza codice."""
        by_code: dict[int | None, list[dict]] = {}
        for bubble in bubbles:
            by_code.setdefault(bubble["code"], []).append({key: value for key, value in bubble.items() if key != "code"})
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id, "id")
            printed = now()
            if single_layout is not None:
                if await session.scalar(select(func.count()).select_from(ExamVariant).where(ExamVariant.exam_id == exam.id)):
                    raise InputError("id", "Le varianti del compito sono cambiate durante la stampa: riprovare.", "CONFLICT")
                session.add(ExamVariant(id=new_id(), exam_id=exam.id, code=None, layout=single_layout, printed_at=printed, created_at=printed))
                return
            variants = list(await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.id.in_(variant_ids))))
            if len(variants) != len(set(variant_ids)):
                raise InputError("id", "Le varianti del compito sono cambiate durante la stampa: riprovare.", "CONFLICT")
            used = await self.variants_in_use(session, exam.id)
            changed = sorted(variant.code for variant in variants if variant.id in used and variant.code is not None
                             and variant.bubbles is not None and not self.same_bubbles(variant.bubbles, by_code.get(variant.code)))
            if changed:
                listed = ", ".join(str(code) for code in changed[:10]) + ("…" if len(changed) > 10 else "")
                raise InputError("id", f"Le caselle non sarebbero nella stessa posizione dei fogli già distribuiti (codici {listed}): "
                                 "il titolo, le istruzioni o il numero di domande sono cambiati. Ristampare soltanto le varianti in bozza, "
                                 "oppure ripristinare il compito com'era.", "LAYOUT_CHANGED")
            for variant in variants:
                if variant.id not in used or variant.bubbles is None:
                    variant.bubbles = by_code.get(variant.code)
                variant.printed_at = printed

    # Elaborati

    @staticmethod
    def has_data(submission: ExamSubmission) -> bool:
        return submission.answers is not None or bool(submission.points)

    async def require_submission(self, session, submission_id: str, field: str = "id") -> tuple[Exam, ExamSubmission]:
        submission = await session.get(ExamSubmission, identifier(submission_id, field))
        if submission is None:
            raise InputError(field, "Elaborato non trovato.", "NOT_FOUND")
        return await self.require_exam(session, submission.exam_id, field), submission

    @staticmethod
    async def ensure_not_reading(session, exam: Exam, field: str = "examId"):
        """Elaborati, revisione dei fogli e registrazione restano fermi mentre una scansione del compito
        è in lettura: la lettura collega i fogli agli elaborati e al termine abbina gli studenti
        di tutto il compito, e una modifica nel frattempo si sovrapporrebbe."""
        if await session.scalar(select(ExamScan.id).where(ExamScan.exam_id == exam.id, ExamScan.status.in_(SCAN_BUSY)).limit(1)):
            raise InputError(field, "Una scansione del compito è in lettura: attendere la fine per modificare gli elaborati.", "BUSY")

    @staticmethod
    async def single_variant(session, exam: Exam, items: list[ExamItem], create: bool) -> ExamVariant:
        """Variante unica senza codice: esercizi nell'ordine del compito, prima variante di ciascuno,
        risposte nell'ordine scritto. Non esiste se il compito ha varianti con codice."""
        variants = list(await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam.id)))
        if any(variant.code is not None for variant in variants):
            raise InputError("variantId", "Il compito ha varianti con codice: scegliere il codice dell'elaborato.", "VARIANT_REQUIRED")
        if variants:
            return variants[0]
        if not create or not items:
            raise InputError("examId", "Il compito non contiene esercizi.")
        variant = ExamVariant(id=new_id(), exam_id=exam.id, code=None, created_at=now(),
                              layout=[{"exercise": item.id, "variant": 0, "options": list(range(len(item.variants[0]["options"])))} for item in items])
        session.add(variant)
        await session.flush()
        return variant

    async def create_variant_submissions(self, exam_id: str) -> tuple[ExamData, int]:
        """Rende definitive le varianti stampate senza elaborati: un elaborato senza dati per ciascuna,
        in attesa della consegna. Le varianti mai stampate restano in bozza."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_not_reading(session, exam)
            variants = list(await session.scalars(select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.printed_at.is_not(None))))
            added = await self.add_variant_submissions(session, exam, variants)
            return await self.load_exam(session, exam), added

    async def create_table_submissions(self, exam_id: str) -> tuple[ExamData, int]:
        """Compito a variante unica: un elaborato per ogni studente della tabella del compito che non
        ne ha già uno, con lo studente scelto."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_not_reading(session, exam)
            variant = await self.single_variant(session, exam, await self.exam_items(session, exam.id), create=True)
            done = set(await session.scalars(select(ExamSubmission.row_id).where(ExamSubmission.exam_id == exam.id, ExamSubmission.row_id.is_not(None))))
            rows = [row for row in await session.scalars(select(StudentRow).where(StudentRow.table_id == exam.table_id)) if row.id not in done]
            created = now()
            for row in rows:
                session.add(ExamSubmission(id=new_id(), exam_id=exam.id, variant_id=variant.id, row_id=row.id, student_match="manual",
                                           created_at=created, updated_at=created))
            exam.updated_at = created
            await session.flush()
            return await self.load_exam(session, exam), len(rows)

    async def add_exam_submission(self, exam_id: str, variant_id: str | None) -> ExamData:
        """Elaborato senza dati, per esempio di una fotocopia o di uno studente non previsto; senza
        variante, l'elaborato della variante unica (creata se il compito non ha varianti)."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_not_reading(session, exam)
            if variant_id is not None:
                variant = await session.get(ExamVariant, identifier(variant_id, "variantId"))
                if variant is None or variant.exam_id != exam.id:
                    raise InputError("variantId", "Variante non trovata nel compito.", "NOT_FOUND")
                # Senza stampa non ci sono fogli né coordinate per leggerli: un codice sbagliato si nota subito.
                if variant.printed_at is None:
                    raise InputError("variantId", f"La variante {variant.code} non è ancora stata stampata: scarica prima il suo PDF.", "NOT_PRINTED")
            else:
                variant = await self.single_variant(session, exam, await self.exam_items(session, exam.id), create=True)
            created = now()
            session.add(ExamSubmission(id=new_id(), exam_id=exam.id, variant_id=variant.id, created_at=created, updated_at=created))
            exam.updated_at = created
            await session.flush()
            return await self.load_exam(session, exam)

    async def variant_questions(self, session, exam: Exam, variant: ExamVariant) -> tuple[list[dict], dict[str, ExamItem]]:
        items = {item.id: item for item in await self.exam_items(session, exam.id)}
        return choice_items(variant.layout, {item_id: copy_of(item) for item_id, item in items.items()}), items

    async def checked_answers(self, session, exam: Exam, variant: ExamVariant, answers: str) -> str:
        """Risposte di un elaborato: una lettera valida per domanda a risposta multipla, '-' per la vuota."""
        questions, items = await self.variant_questions(session, exam, variant)
        if not questions:
            raise InputError("answers", "Il compito non ha domande a risposta multipla.")
        answers = answers.strip().upper()
        if len(answers) != len(questions):
            raise InputError("answers", f"Indicare {len(questions)} risposte, una per domanda ('-' per la vuota).")
        for position, (letter, item) in enumerate(zip(answers, questions), start=1):
            options = len(items[item["exercise"]].variants[item["variant"]]["options"])
            if letter != "-" and letter not in LETTERS[:options]:
                raise InputError("answers", f"Domanda {position}: risposta «{letter}» non valida (da A a {LETTERS[options - 1]}, oppure -).")
        return answers

    async def checked_points(self, session, exam: Exam, points: dict[str, str]) -> dict[str, str]:
        """Punti degli esercizi aperti: voti con i modificatori +, - e L, entro il punteggio massimo
        dell'esercizio se indicato; un valore vuoto toglie i punti."""
        items = {item.id: item for item in await self.exam_items(session, exam.id)}
        result = {}
        for exercise_id, value in points.items():
            item = items.get(exercise_id)
            if item is None or item.kind != OPEN:
                raise InputError("points", "Esercizio aperto non trovato nel compito.", "NOT_FOUND")
            try:
                grade = parse_grade(value, GradeScale(maximum=item.points, modifiers=["+", "-", "L"]))
            except CellError as error:
                raise InputError("points", f"«{item.title}»: {error}") from None
            if grade is not None:
                result[exercise_id] = format_grade(*grade)
        return result

    async def update_exam_submission(self, submission_id: str, student: tuple | None = None, answers=UNCHANGED,
                                     points: dict[str, str] | None = None) -> ExamData:
        """Inserimento a mano: studente (come in confirm_scan_sheet), risposte della risposta multipla
        (None le toglie) e punti degli esercizi aperti (sostituiti per gli esercizi indicati)."""
        async with self.sessions.begin() as session:
            exam, submission = await self.require_submission(session, submission_id)
            await self.ensure_not_reading(session, exam, "id")
            variant = await session.get(ExamVariant, submission.variant_id)
            if answers is not UNCHANGED:
                submission.answers = None if answers is None else await self.checked_answers(session, exam, variant, answers)
            if points is not None:
                current = dict(submission.points or {})
                checked = await self.checked_points(session, exam, points)
                for exercise_id in points:
                    current.pop(exercise_id, None)
                current.update(checked)
                submission.points = current or None
            if student is not None:
                await self.apply_submission_student(session, exam, submission, variant, *student)
            submission.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def delete_exam_submissions(self, exam_id: str, submission_ids: list[str], with_data: bool = False) -> ExamData:
        """Elimina elaborati: liberamente quelli senza dati (fogli avanzati o di assenti, distrutti),
        quelli con dati soltanto con with_data. I fogli scansionati collegati restano, da ricollegare."""
        ids = {identifier(item, "submissionIds") for item in submission_ids}
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_not_reading(session, exam)
            submissions = list(await session.scalars(select(ExamSubmission).where(ExamSubmission.exam_id == exam.id, ExamSubmission.id.in_(ids))))
            if len(submissions) != len(ids):
                raise InputError("submissionIds", "Elaborato non trovato nel compito.", "NOT_FOUND")
            full = sum(1 for item in submissions if self.has_data(item))
            if full and not with_data:
                raise InputError("withData", f"{full} elaborati hanno risposte o punti: confermare per eliminarli.", "HAS_DATA")
            linked = list(await session.scalars(select(ExamScanSheet).where(ExamScanSheet.submission_id.in_(ids))))
            for sheet in linked:
                sheet.submission_id = None
            for item in submissions:
                await session.delete(item)
            exam.updated_at = now()
            await session.flush()
            return await self.load_exam(session, exam)

    async def apply_submission_student(self, session, exam: Exam, submission: ExamSubmission, variant: ExamVariant,
                                       row_id: str | None, automatic: bool, new: bool, new_student: dict | None, update=UNCHANGED):
        """Studente effettivo dell'elaborato: row_id (None: nessuno), oppure automatic (lo studente
        previsto dei codici personalizzati, o la proposta del riconoscimento), oppure new (studente assente
        dalla tabella, con i dati corretti in new_student). update: dati anagrafici da aggiornare nella
        riga, applicati alla registrazione. Gli altri elaborati non scelti a mano si riabbinano."""
        if new and new_student is not None:
            new_student = {
                "matricola": text(new_student.get("matricola") or "", "matricola", 64, required=False) or None,
                "last_name": text(new_student.get("last_name") or "", "lastName", required=False),
                "first_name": text(new_student.get("first_name") or "", "firstName", required=False),
            }
        if not new:
            submission.new_student = None
        if automatic or new:
            submission.student_update = None
        if automatic:
            personal = variant.first_name is not None
            submission.row_id = variant.row_id if personal else None
            submission.student_match = "personal" if personal else None
            submission.match_margin = None
        elif new:
            submission.row_id, submission.student_match, submission.match_margin = None, "new", None
            if new_student is not None:
                submission.new_student = new_student
        else:
            if row_id is not None:
                row = await session.get(StudentRow, identifier(row_id, "rowId"))
                if row is None or row.table_id != exam.table_id:
                    raise InputError("rowId", "Studente non trovato nella tabella del compito.", "NOT_FOUND")
                other = await session.scalar(select(ExamSubmission).where(
                    ExamSubmission.exam_id == exam.id, ExamSubmission.id != submission.id,
                    ExamSubmission.row_id == row.id, ExamSubmission.student_match == "manual"))
                if other is not None:
                    raise InputError("rowId", f"Studente già scelto per un altro elaborato{await self.submission_label(session, other)}.", "CONFLICT")
                row_id = row.id
            submission.row_id, submission.student_match, submission.match_margin = row_id, "manual", None
            if row_id is None or update is None:
                submission.student_update = None
            elif update is UNCHANGED:
                if submission.student_update and submission.student_update.get("row_id") != row_id:
                    submission.student_update = None
            else:
                matricola = text(update.get("matricola") or "", "matricola", 64, required=False) or None
                if matricola is not None:
                    other = await session.scalar(select(StudentRow).where(
                        StudentRow.table_id == exam.table_id, StudentRow.matricola == matricola, StudentRow.id != row_id))
                    if other is not None:
                        raise InputError("update", f"La matricola {matricola} è già di {other.last_name} {other.first_name} nella tabella.", "DUPLICATE_MATRICOLA")
                submission.student_update = {
                    "row_id": row_id, "matricola": matricola,
                    "last_name": text(update.get("last_name") or "", "lastName", required=False),
                    "first_name": text(update.get("first_name") or "", "firstName", required=False),
                }
        submission.updated_at = now()
        await session.flush()
        await self.match_exam(session, exam)

    @staticmethod
    async def submission_label(session, submission: ExamSubmission) -> str:
        code = await session.scalar(select(ExamVariant.code).where(ExamVariant.id == submission.variant_id))
        return f" (codice {code})" if code is not None else ""

    # Link pubblico con le risposte giuste

    @staticmethod
    async def ensure_answers_token(session, exam: Exam):
        """Crea il codice del link, se manca; una volta creato non cambia più."""
        if exam.answers_token is not None:
            return
        for _ in range(20):
            token = "".join(secrets.choice(ANSWERS_CONSONANTS) + secrets.choice(ANSWERS_VOWELS) for _ in range(ANSWERS_SYLLABLES))
            if not await session.scalar(select(func.count()).select_from(Exam).where(Exam.answers_token == token)):
                break
        else:
            raise InputError("examId", "Impossibile generare un codice libero: riprovare.")
        exam.answers_token = token

    async def create_exam_answers_link(self, exam_id: str) -> ExamData:
        """Crea il link pubblico disattivato, per esempio per stamparne il QR prima della prova;
        se esiste già lo lascia com'è."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            await self.ensure_answers_token(session, exam)
            return await self.load_exam(session, exam)

    async def delete_exam_answers_link(self, exam_id: str) -> ExamData:
        """Elimina il link: il vecchio codice, e il QR stampato, non funzionano più; se ne può creare uno nuovo."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            exam.answers_token = None
            exam.answers_enabled = False
            return await self.load_exam(session, exam)

    async def set_exam_answers_link(self, exam_id: str, enabled: bool, confirm: bool = False) -> ExamData:
        """Attiva o disattiva il link pubblico senza cambiarne il codice; attivandolo lo crea, se manca."""
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            if enabled and not exam.answers_enabled:
                await self.confirm_publication(session, exam, confirm)
            if enabled:
                await self.ensure_answers_token(session, exam)
            exam.answers_enabled = enabled
            return await self.load_exam(session, exam)

    # Portale pubblico

    @staticmethod
    async def confirm_publication(session, exam: Exam, confirm: bool):
        """Testo, soluzioni e risposte si pubblicano senza conferma soltanto se la prova è certamente
        passata: ha una data, precedente a oggi. In UTC, che in Italia non è mai in anticipo sulla data locale."""
        if confirm:
            return
        date = (await session.get(CourseTable, exam.table_id)).date
        today = now().date()
        if date is not None and date < today:
            return
        reason = ("La prova non ha una data" if date is None else f"La prova è in data {format_date(date)}")
        raise InputError("confirm", f"{reason}: potrebbe non essere ancora conclusa. Pubblicare lo stesso?", "CONFIRMATION_REQUIRED")

    async def set_course_publication(self, course_id: str, published: bool) -> Course:
        async with self.sessions.begin() as session:
            course = await self.require(session, Course, identifier(course_id, "courseId"), "courseId")
            course.published = published
        return course

    async def set_table_publication(self, table_id: str, published: bool | None, location: bool | None) -> CourseTable:
        async with self.sessions.begin() as session:
            table = await self.require(session, CourseTable, identifier(table_id, "tableId"), "tableId")
            if published is not None:
                table.published = published
            if location is not None:
                table.location_published = location
        return table

    async def set_exam_publication(self, exam_id: str, text: bool | None, solutions: bool | None, confirm: bool) -> ExamData:
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id)
            if (text and not exam.text_published) or (solutions and not exam.solutions_published):
                await self.confirm_publication(session, exam, confirm)
            if text is not None:
                exam.text_published = text
            if solutions is not None:
                exam.solutions_published = solutions
            return await self.load_exam(session, exam)

    async def portal_courses(self) -> list[Course]:
        """Corsi pubblicati, senza utente, dal più recente."""
        async with self.sessions() as session:
            return list(await session.scalars(select(Course).where(Course.published.is_(True))
                                              .order_by(Course.academic_year.desc(), Course.name, Course.id)))

    async def portal_course(self, course_id: str) -> PortalCourse | None:
        """Ciò che è pubblicato di un corso, senza utente; None se il corso non esiste o non è pubblicato."""
        async with self.sessions() as session:
            course = await session.get(Course, course_id)
            if course is None or not course.published:
                return None
            exams: dict[str, list[PortalExam]] = {}
            for exam, exercises in await session.execute(
                    select(Exam, select(func.count()).where(ExamExercise.exam_id == Exam.id).correlate(Exam).scalar_subquery())
                    .where(Exam.course_id == course.id).order_by(Exam.created_at, Exam.id)):
                item = PortalExam(exam.id, exam.title, exam.text_published and exercises > 0, exam.solutions_published and exercises > 0,
                                  exam.answers_token if exam.answers_enabled else None)
                if item.text or item.solutions or item.answers_token:
                    exams.setdefault(exam.table_id, []).append(item)
            tables = await session.scalars(select(CourseTable).where(CourseTable.course_id == course.id, CourseTable.published.is_(True))
                                           .order_by(*BY_DATE))
            return PortalCourse(course, [
                PortalTable(table.name, table.date, table.location if table.location_published else None, exams.get(table.id, [])) for table in tables])

    async def portal_exam_page(self, exam_id: str) -> tuple[PortalCourse, PortalTable, PortalExam] | None:
        """Corso, prova e materiali di un compito, con le stesse regole della pagina del corso."""
        async with self.sessions() as session:
            exam = await session.get(Exam, exam_id)
            course_id = exam.course_id if exam else None
        data = await self.portal_course(course_id) if course_id else None
        return next(((data, table, item) for table in data.tables for item in table.exams if item.id == exam_id), None) if data else None

    async def portal_exam(self, exam_id: str, solutions: bool) -> PortalDocument | None:
        """Esercizi di un compito di cui è pubblicato il testo, o le soluzioni; None se non lo è, o se
        non lo sono la prova o il corso."""
        async with self.sessions() as session:
            row = (await session.execute(select(Exam, CourseTable, Course).join(CourseTable, CourseTable.id == Exam.table_id)
                                         .join(Course, Course.id == Exam.course_id)
                                         .where(Exam.id == exam_id, Course.published.is_(True), CourseTable.published.is_(True),
                                                (Exam.solutions_published if solutions else Exam.text_published).is_(True)))).first()
            if row is None:
                return None
            exam, table, course = row
            items = await session.execute(select(ExamExercise, Revision).join(Revision, Revision.id == ExamExercise.revision_id)
                                          .where(ExamExercise.exam_id == exam.id).order_by(ExamExercise.position, ExamExercise.id))
            return PortalDocument(course, table, exam, [
                PortalExercise(item.id, revision.title, revision.kind, revision.variants, item.fixed_options, revision.points) for item, revision in items])

    async def public_answers(self, token: str, code: int | None) -> PublicAnswers | None:
        """Risposte giuste di un codice compito tramite il link pubblico, senza utente.
        None se il link non esiste o è disattivato, senza distinguere i due casi;
        non restituisce dati degli studenti."""
        token = token.strip().lower()
        if not ANSWERS_TOKEN_PATTERN.fullmatch(token):
            return None
        async with self.sessions() as session:
            row = (await session.execute(select(Exam, Course, CourseTable.date).join(Course, Course.id == Exam.course_id)
                                         .join(CourseTable, CourseTable.id == Exam.table_id)
                                         .where(Exam.answers_token == token, Exam.answers_enabled.is_(True)))).first()
            if row is None:
                return None
            exam, course, date = row
            result = PublicAnswers(course.name, course.academic_year, exam.title, date, code)
            if code is None:
                return result
            variant = await session.scalar(select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.code == code))
            if variant is None:
                return result
            items = await session.execute(select(ExamExercise, Revision.variants, Revision.kind)
                                          .join(Revision, Revision.id == ExamExercise.revision_id).where(ExamExercise.exam_id == exam.id))
            copies = {item.id: ExerciseCopy(item.id, variants, item.fixed_options, kind) for item, variants, kind in items}
            result.key = answer_key(variant.layout, copies)
            return result

    # Lettura ottica delle scansioni

    async def require_scan(self, session, scan_id: str) -> tuple[Exam, ExamScan]:
        scan = await session.get(ExamScan, identifier(scan_id, "id"))
        if scan is None:
            raise InputError("id", "Scansione non trovata.", "NOT_FOUND")
        return await self.require_exam(session, scan.exam_id, "id"), scan

    async def create_exam_scan(self, exam_id: str, filename: str) -> "ScanJob":
        """Registra una scansione da elaborare con le coordinate delle varianti stampate e,
        se il compito ha una tabella, gli studenti candidati per i codici anonimi."""
        filename = (filename.strip() or "scansione.pdf")[:255]
        async with self.sessions.begin() as session:
            exam = await self.require_exam(session, exam_id, "id")
            variants = list(await session.scalars(select(ExamVariant).where(
                ExamVariant.exam_id == exam.id, ExamVariant.code.is_not(None), ExamVariant.bubbles.is_not(None))))
            if not variants:
                raise InputError("id", "Il compito non è mai stato stampato: scaricare il PDF prima di leggere le scansioni.", "NOT_PRINTED")
            scan = ExamScan(id=new_id(), exam_id=exam.id, table_id=exam.table_id, filename=filename,
                            status="queued", pages_done=0, created_at=now())
            session.add(scan)
            candidates = await self.scan_candidates(session, exam.table_id)
        layout = {variant.code: [{"code": variant.code, **bubble} for bubble in variant.bubbles] for variant in variants}
        anonymous = {variant.code for variant in variants if variant.first_name is None}
        return ScanJob(scan, layout, exam.complement_correction, anonymous, candidates)

    @staticmethod
    async def scan_candidates(session, table_id: str) -> list[Candidate]:
        rows = await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id))
        return [Candidate(row.id, row.matricola, row.last_name, row.first_name) for row in rows]

    @staticmethod
    async def match_exam(session, exam: Exam):
        """Abbina agli studenti della tabella del compito gli elaborati anonimi dei fogli riconosciuti
        e non scelti a mano; gli studenti scelti a mano non si propongono ad altri elaborati."""
        rows = list(await session.execute(
            select(ExamScanSheet.id, ExamScanSheet.handwriting, ExamSubmission)
            .join(ExamSubmission, ExamSubmission.id == ExamScanSheet.submission_id)
            .join(ExamVariant, ExamVariant.id == ExamSubmission.variant_id)
            .where(ExamSubmission.exam_id == exam.id, ExamVariant.first_name.is_(None), ExamScanSheet.handwriting.is_not(None))))
        taken = set(await session.scalars(select(ExamSubmission.row_id).where(
            ExamSubmission.exam_id == exam.id, ExamSubmission.student_match == "manual", ExamSubmission.row_id.is_not(None))))
        pending = {sheet_id: handwriting for sheet_id, handwriting, submission in rows if submission.student_match not in ("manual", "new", "personal")}
        if not pending:
            return
        matches = match_sheets(pending, await Store.scan_candidates(session, exam.table_id), taken)
        for sheet_id, _, submission in rows:
            if sheet_id in matches:
                match = matches[sheet_id]
                submission.row_id, submission.match_margin = match.row_id, match.margin
                submission.student_match = "auto" if match.automatic else "review" if match.row_id else None

    async def save_sheet_handwriting(self, sheet_id: str, handwriting: dict):
        async with self.sessions.begin() as session:
            sheet = await session.get(ExamScanSheet, sheet_id)
            if sheet is not None:
                sheet.handwriting = handwriting

    async def finish_scan_matching(self, scan_id: str):
        async with self.sessions.begin() as session:
            scan = await session.get(ExamScan, scan_id)
            if scan is not None:
                await self.match_exam(session, await session.get(Exam, scan.exam_id))

    @staticmethod
    def sheet_answers(sheet: ExamScanSheet) -> str | None:
        """Risposte lette senza incertezze di un foglio letto bene: le si scrive sull'elaborato senza conferma."""
        answers = sheet.read_answers
        if sheet.status != "ok" or not answers or any(letter in "*?" for letter in answers):
            return None
        return answers

    async def link_sheet(self, session, exam_id: str, sheet: ExamScanSheet) -> bool:
        """Collega il foglio all'elaborato senza dati del suo codice, non alimentato da altri fogli, e
        con una lettura sicura ne scrive le risposte. Restano da scegliere a mano i fogli con un codice
        non del compito, di una variante inutilizzata o il cui elaborato ha già dati o un altro foglio."""
        if sheet.code is None or sheet.status in ("error", "discarded") or sheet.submission_id is not None:
            return False
        variant = await session.scalar(select(ExamVariant).where(ExamVariant.exam_id == exam_id, ExamVariant.code == sheet.code))
        if variant is None:
            return False
        submissions = list(await session.scalars(select(ExamSubmission).where(ExamSubmission.variant_id == variant.id)
                                                 .order_by(ExamSubmission.created_at, ExamSubmission.id)))
        fed = set(await session.scalars(select(ExamScanSheet.submission_id).where(
            ExamScanSheet.submission_id.in_([item.id for item in submissions])))) if submissions else set()
        free = [item for item in submissions if not self.has_data(item) and item.id not in fed]
        if not free:
            return False
        target = free[0]
        sheet.submission_id = target.id
        target.answers = self.sheet_answers(sheet)
        target.updated_at = now()
        return True

    async def link_scan_sheet(self, sheet_id: str):
        """Durante l'elaborazione: collega il foglio appena letto, se possibile."""
        async with self.sessions.begin() as session:
            sheet = await session.get(ExamScanSheet, sheet_id)
            if sheet is not None:
                scan = await session.get(ExamScan, sheet.scan_id)
                await self.link_sheet(session, scan.exam_id, sheet)

    async def link_pending_sheets(self, session, exam: Exam):
        """Ricollega i fogli delle scansioni del compito rimasti senza elaborato, nell'ordine di lettura."""
        sheets = list(await session.scalars(
            select(ExamScanSheet).join(ExamScan, ExamScan.id == ExamScanSheet.scan_id)
            .where(ExamScan.exam_id == exam.id, ExamScanSheet.submission_id.is_(None), ExamScanSheet.code.is_not(None),
                   ExamScanSheet.status.not_in(("error", "discarded")))
            .order_by(ExamScan.created_at, ExamScanSheet.page).options(defer(ExamScanSheet.image), defer(ExamScanSheet.header_image))))
        linked = False
        for sheet in sheets:
            linked = await self.link_sheet(session, exam.id, sheet) or linked
            await session.flush()
        if linked:
            await self.match_exam(session, exam)

    async def confirm_scan_sheet(self, sheet_id: str, answers, student: tuple | None, link: tuple | None = None) -> ScanData:
        """Revisione di un foglio in un'unica transazione: elaborato a cui appartiene (link: submission_id
        di un elaborato con lo stesso codice, i cui dati si sostituiscono, oppure new per un nuovo
        elaborato della variante, oppure discard per scartare il foglio), risposte (UNCHANGED per
        lasciarle, None per tornare alla lettura ottica) e studente (None per lasciarlo; altrimenti
        row_id, automatic, new, new_student, update come in apply_submission_student). Risposte e
        studente si scrivono sull'elaborato del foglio."""
        async with self.sessions.begin() as session:
            sheet = await session.get(ExamScanSheet, identifier(sheet_id, "id"))
            if sheet is None:
                raise InputError("id", "Foglio non trovato.", "NOT_FOUND")
            exam, scan = await self.require_scan(session, sheet.scan_id)
            await self.ensure_not_reading(session, exam, "id")
            if link is not None:
                await self.apply_sheet_link(session, exam, sheet, *link)
                if sheet.status == "discarded":
                    await session.flush()
                    return await self.load_scan(session, exam, scan)
            submission = await session.get(ExamSubmission, sheet.submission_id) if sheet.submission_id else None
            if submission is None and (answers is not UNCHANGED or student is not None):
                raise InputError("link", "Scegliere prima a quale elaborato appartiene il foglio.", "LINK_REQUIRED")
            if submission is not None:
                variant = await session.get(ExamVariant, submission.variant_id)
                if answers is None:
                    sheet.status = "review" if sheet.warnings or not self.clean_reading(sheet) else "ok"
                    submission.answers = self.sheet_answers(sheet)
                elif answers is not UNCHANGED:
                    submission.answers = await self.checked_answers(session, exam, variant, answers)
                    sheet.status = "reviewed"
                if student is not None:
                    await self.apply_submission_student(session, exam, submission, variant, *student)
                    if sheet.status in ("ok", "review") and submission.answers is not None:
                        sheet.status = "reviewed"
                submission.updated_at = now()
            await session.flush()
            return await self.load_scan(session, exam, scan)

    @staticmethod
    def clean_reading(sheet: ExamScanSheet) -> bool:
        return bool(sheet.read_answers) and not any(letter in "*?" for letter in sheet.read_answers)

    async def apply_sheet_link(self, session, exam: Exam, sheet: ExamScanSheet, submission_id: str | None, new: bool, discard: bool):
        if discard:
            sheet.status, sheet.submission_id = "discarded", None
            return
        if sheet.status == "discarded":
            sheet.status = "review" if sheet.warnings or not self.clean_reading(sheet) else "ok"
        variant = await session.scalar(select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.code == sheet.code)) if sheet.code is not None else None
        if variant is None:
            raise InputError("link", "Il codice del foglio non è una variante del compito: si può soltanto scartare.", "NOT_FOUND")
        if new:
            target = self.new_submission(variant, now())
            session.add(target)
            await session.flush()
        elif submission_id is not None:
            target = await session.get(ExamSubmission, identifier(submission_id, "link"))
            if target is None or target.variant_id != variant.id:
                raise InputError("link", "Elaborato non trovato fra quelli del codice del foglio.", "NOT_FOUND")
            # Lo stesso foglio letto di nuovo: i fogli che alimentavano l'elaborato si scartano.
            for other in await session.scalars(select(ExamScanSheet).where(ExamScanSheet.submission_id == target.id, ExamScanSheet.id != sheet.id)):
                other.submission_id, other.status = None, "discarded"
        else:
            return
        sheet.submission_id = target.id
        target.answers = self.sheet_answers(sheet)
        target.updated_at = now()
        await session.flush()
        await self.match_exam(session, exam)

    # Registrazione dei risultati nella tabella

    async def exam_record_plan(self, session, exam: Exam, choices: list[ColumnChoice] | None) -> RecordPlan:
        """Valori da registrare per ogni elaborato con risposte, confrontati con le celle esistenti, ed
        elaborati esclusi. Senza choices propone le colonne dell'ultima registrazione o nuove colonne."""
        table_id = exam.table_id
        columns = {column.id: column for column in await session.scalars(select(TableColumn).where(TableColumn.table_id == table_id))}
        taken_names = {column.name.casefold() for column in columns.values()}
        if choices is None:
            remembered = exam.result_columns or {}
            choices = []
            for name, kind, label in RECORD_FIELDS:
                column = columns.get(remembered.get(name) or "")
                if column is not None and compatible(kind, column.kind) and not formula_of(column):
                    choices.append(ColumnChoice(name, column_id=column.id))
                else:
                    new_name = proposed_name(label, exam.title, taken_names)
                    taken_names.add(new_name.casefold())
                    choices.append(ColumnChoice(name, new_name=new_name))
        else:
            seen, names = set(), set()
            for choice in choices:
                if choice.field not in FIELD_KINDS or choice.field in seen:
                    raise InputError("columns", "Dato da registrare non valido o ripetuto.")
                seen.add(choice.field)
                if choice.column_id:
                    column = columns.get(choice.column_id)
                    if column is None or not compatible(FIELD_KINDS[choice.field], column.kind) or formula_of(column):
                        kind = {"code": "codice o testo", "number": "numero o voto"}.get(FIELD_KINDS[choice.field], "voto")
                        raise InputError("columns", f"{FIELD_LABELS[choice.field]}: scegliere una colonna {kind} della tabella del compito.", "NOT_FOUND")
                    if choice.column_id in names:
                        raise InputError("columns", "La stessa colonna è scelta per due dati.")
                    names.add(choice.column_id)
                    choice.new_name = None
                elif choice.new_name is not None:
                    choice.new_name = text(choice.new_name, "columns", 100)
                    if choice.new_name.casefold() in taken_names or choice.new_name.casefold() in names:
                        raise InputError("columns", f"Esiste già una colonna «{choice.new_name}».", "DUPLICATE_NAME")
                    names.add(choice.new_name.casefold())
        choices = [choice for choice in choices if choice.column_id or choice.new_name]

        data = await self.load_exam(session, exam)
        copies = {item.id: copy_of(item) for item in data.exercises}
        variants = {variant.id: variant for variant in data.variants}
        handwriting = {}
        fed = [sheet_id for sheet_id, _, _ in data.sources.values()]
        if fed:
            handwriting = {submission_id: reading for submission_id, reading in await session.execute(
                select(ExamScanSheet.submission_id, ExamScanSheet.handwriting).where(ExamScanSheet.id.in_(fed)))}
        rows = list(await session.scalars(select(StudentRow).where(StudentRow.table_id == table_id)))
        by_id = {row.id: row for row in rows}
        by_matricola = {row.matricola: row for row in rows if row.matricola}
        entries: list[Entry] = []
        skipped: list[Skipped] = []
        for submission in data.submissions:
            variant = variants[submission.variant_id]

            def skip(reason: str):
                skipped.append(Skipped(submission.id, variant.code, reason))
            if submission.answers is None:
                if submission.id in data.sources:
                    skip("Da rivedere: risposte incerte.")
                continue
            answers, key, score = submission_score(exam, variant, copies, submission.answers)
            if score is None or key is None:
                skip("Le risposte non corrispondono alle domande del compito.")
                continue
            if submission.student_match == "personal":
                row = by_id.get(submission.row_id) or (by_matricola.get(variant.matricola) if variant.matricola else None)
                student = (row.id, row.matricola, row.last_name, row.first_name) if row else (None, variant.matricola, variant.last_name or "", variant.first_name or "")
            elif submission.student_match == "new" and submission.new_student:
                given = submission.new_student
                student = (None, given.get("matricola"), given.get("last_name") or "", given.get("first_name") or "")
            elif submission.student_match == "new":
                reading = handwriting.get(submission.id) or {}
                read = {name: (reading.get(name) or {}).get("text", "") for name in ("last_name", "first_name", "matricola")}
                matricola = "".join(char for char in read["matricola"] if char.isdigit()) or None
                student = (None, matricola, read["last_name"].strip(), read["first_name"].strip())
            elif submission.student_match in ("auto", "manual") and submission.row_id in by_id:
                row = by_id[submission.row_id]
                student = (row.id, row.matricola, row.last_name, row.first_name)
            elif submission.student_match == "review":
                skip("Da rivedere: studente da confermare.")
                continue
            elif submission.row_id:
                skip("Lo studente scelto non è nella tabella del compito.")
                continue
            elif submission.student_match is None:
                skip("Da rivedere: studente da scegliere.")
                continue
            else:
                skip("Nessuno studente scelto.")
                continue
            entry = Entry(submission.id, variant.code, *student)
            update = submission.student_update
            if entry.row_id and update and update.get("row_id") == entry.row_id:
                row = by_id[entry.row_id]
                entry.changes = [StudentChange(name, getattr(row, name), update.get(name)) for name in ("matricola", "last_name", "first_name")
                                 if (update.get(name) or None) != (getattr(row, name) or None)]
            values = sheet_values(variant.code, answers, key, score)
            # La variante unica non ha codice: il dato non si registra (status same).
            entry.values = [EntryValue(choice.field, values[choice.field], None, "new" if values[choice.field] else "same") for choice in choices]
            entries.append(entry)

        # Più elaborati per lo stesso studente: nessuno si registra.
        codes: dict[str, list[str]] = {}
        for entry in entries:
            if entry.row_id:
                codes.setdefault(entry.row_id, []).append(str(entry.code) if entry.code is not None else "senza codice")
        kept = []
        for entry in entries:
            if entry.row_id and len(codes[entry.row_id]) > 1:
                skipped.append(Skipped(entry.submission_id, entry.code, f"Lo stesso studente è in più elaborati (codici {', '.join(codes[entry.row_id])})."))
            else:
                kept.append(entry)
        entries = kept

        existing = [choice.column_id for choice in choices if choice.column_id]
        row_ids = [entry.row_id for entry in entries if entry.row_id]
        cells = {(cell.row_id, cell.column_id): cell for cell in await session.scalars(
            select(Cell).where(Cell.column_id.in_(existing), Cell.row_id.in_(row_ids)))} if existing and row_ids else {}
        for entry in entries:
            for item, choice in zip(entry.values, choices):
                if choice.column_id and entry.row_id and item.value:
                    cell = cells.get((entry.row_id, choice.column_id))
                    kind = FIELD_KINDS[choice.field]
                    item.current = current_text(kind, cell)
                    item.status = "new" if cell is None else "same" if same_value(kind, cell, item.value) else "different"
        skipped.sort(key=lambda item: (item.code is None, item.code or 0))
        return RecordPlan(table_id, choices, entries, skipped)

    async def exam_record_preview(self, exam_id: str, choices: list[ColumnChoice] | None) -> RecordPlan:
        async with self.sessions() as session:
            exam = await self.require_exam(session, exam_id)
            return await self.exam_record_plan(session, exam, choices)

    async def record_exam_results(self, exam_id: str, choices: list[ColumnChoice], overwrite: bool,
                                  new_students: dict[str, tuple[str | None, str, str]], update_students: set[str] | None = None) -> RecordSummary:
        """Registra nella tabella del compito, in modo atomico e tramite l'ORM (storico), i valori
        degli elaborati: crea le nuove colonne, aggiunge gli studenti nuovi confermati
        (new_students: elaborato → matricola, cognome, nome) e scrive le celle. Le celle con un valore
        diverso si sovrascrivono soltanto con overwrite. update_students: elaborati i cui dati
        anagrafici indicati si applicano alla riga della tabella."""
        summary = RecordSummary()
        update_students = update_students or set()
        try:
            async with self.sessions.begin() as session:
                exam = await self.require_exam(session, exam_id)
                await self.ensure_not_reading(session, exam)
                plan = await self.exam_record_plan(session, exam, choices)
                summary.skipped = len(plan.skipped)
                last = await session.scalar(select(func.max(TableColumn.position)).where(TableColumn.table_id == plan.table_id))
                position = (last if last is not None else -1) + 1
                # Domande a risposta multipla: la lunghezza della chiave, uguale per tutte le varianti.
                data = await self.load_exam(session, exam)
                copies = {item.id: copy_of(item) for item in data.exercises}
                questions = max((len(answer_key(variant.layout, copies)) for variant in data.variants), default=0)
                targets: dict[str, TableColumn] = {}
                for choice in plan.columns:
                    if choice.column_id:
                        targets[choice.field] = await session.get(TableColumn, choice.column_id)
                    else:
                        kind = FIELD_KINDS[choice.field]
                        config = None
                        if kind == "grade":
                            config = new_column_scale(questions, (exam.points_correct, exam.points_wrong, exam.points_blank)).to_json()
                        column = TableColumn(id=new_id(), table_id=plan.table_id, position=position, kind=kind, name=choice.new_name, config=config)
                        position += 1
                        session.add(column)
                        targets[choice.field] = column
                        summary.created_columns += 1
                await session.flush()
                for entry in plan.entries:
                    label = f"Codice {entry.code}" if entry.code is not None else f"{entry.last_name} {entry.first_name}".strip() or "Elaborato"
                    if entry.row_id is None:
                        if entry.submission_id not in new_students:
                            summary.skipped += 1
                            continue
                        matricola, last_name, first_name = new_students[entry.submission_id]
                        row = StudentRow(id=new_id(), table_id=plan.table_id,
                                         matricola=text(matricola or "", "newStudents", 64, required=False) or None,
                                         last_name=text(last_name, "newStudents", 200, required=False),
                                         first_name=text(first_name, "newStudents", 200, required=False))
                        session.add(row)
                        await session.flush()
                        entry.row_id = row.id
                        summary.added_students += 1
                        # L'elaborato dello studente nuovo resta collegato alla riga aggiunta:
                        # alle registrazioni successive non si ripropone.
                        submission = await session.get(ExamSubmission, entry.submission_id)
                        if submission is not None and submission.student_match in ("new", "personal"):
                            submission.row_id, submission.new_student = row.id, None
                            submission.student_match = "manual" if submission.student_match == "new" else "personal"
                    elif entry.changes and entry.submission_id in update_students:
                        row = await session.get(StudentRow, entry.row_id)
                        for change in entry.changes:
                            if change.field == "matricola" and change.value is not None:
                                other = await session.scalar(select(StudentRow).where(
                                    StudentRow.table_id == plan.table_id, StudentRow.matricola == change.value, StudentRow.id != row.id))
                                if other is not None:
                                    raise InputError("updateStudents", f"{label}: la matricola {change.value} è già di {other.last_name} {other.first_name} nella tabella.", "DUPLICATE_MATRICOLA")
                            setattr(row, change.field, change.value if change.field == "matricola" else change.value or "")
                        await session.flush()
                        summary.updated_students += 1
                    for item in entry.values:
                        if item.status == "same":
                            continue
                        if item.status == "different" and not overwrite:
                            summary.kept += 1
                            continue
                        try:
                            await self.set_custom(session, entry.row_id, targets[item.field], item.value)
                        except CellError as error:
                            raise InputError("columns", f"{label}, colonna «{targets[item.field].name}»: {error}") from None
                        summary.written += 1
                        summary.overwritten += item.status == "different"
                exam.result_columns = {choice.field: targets[choice.field].id for choice in plan.columns}
        except IntegrityError as error:
            if duplicate_key(error):
                raise InputError("newStudents", "Uno studente nuovo ha una matricola già presente nella tabella: sceglierlo come studente dell'elaborato.", "DUPLICATE_MATRICOLA") from None
            raise
        return summary

    async def scan_sheet_header_image(self, sheet_id: str) -> bytes | None:
        async with self.sessions() as session:
            sheet = await session.get(ExamScanSheet, identifier(sheet_id, "id"))
            if sheet is None:
                raise InputError("id", "Foglio non trovato.", "NOT_FOUND")
            await self.require_scan(session, sheet.scan_id)
            return sheet.header_image

    async def exam_scans(self, exam_id: str) -> list[tuple[ExamScan, int, int, int]]:
        """Scansioni del compito, dalla più recente, con il numero di fogli, da rivedere e illeggibili."""
        async with self.sessions() as session:
            exam = await self.require_exam(session, exam_id)
            scans = list(await session.scalars(select(ExamScan).where(ExamScan.exam_id == exam.id).order_by(ExamScan.created_at.desc())))
            context = await self.sheet_context(session, exam)
            counts = {}
            for sheet in await session.scalars(select(ExamScanSheet).where(ExamScanSheet.scan_id.in_([scan.id for scan in scans])).options(
                    defer(ExamScanSheet.image), defer(ExamScanSheet.header_image), defer(ExamScanSheet.details))):
                status = sheet_status(sheet, context)
                total, review, errors = counts.get(sheet.scan_id, (0, 0, 0))
                counts[sheet.scan_id] = (total + 1, review + (status == "review"), errors + (status == "error"))
        return [(scan, *counts.get(scan.id, (0, 0, 0))) for scan in scans]

    async def sheet_context(self, session, exam: Exam) -> "SheetContext":
        variants = {variant.code: variant for variant in await session.scalars(
            select(ExamVariant).where(ExamVariant.exam_id == exam.id, ExamVariant.code.is_not(None)).options(defer(ExamVariant.bubbles)))}
        submissions = {item.id: item for item in await session.scalars(select(ExamSubmission).where(ExamSubmission.exam_id == exam.id))}
        by_variant: dict[str, list[ExamSubmission]] = {}
        for item in submissions.values():
            by_variant.setdefault(item.variant_id, []).append(item)
        processing = frozenset(await session.scalars(select(ExamScan.id).where(ExamScan.exam_id == exam.id, ExamScan.status.in_(SCAN_BUSY))))
        return SheetContext(exam.table_id, variants, submissions, by_variant, processing)

    async def load_scan(self, session, exam: Exam, scan: ExamScan) -> ScanData:
        sheets = list(await session.scalars(select(ExamScanSheet).where(ExamScanSheet.scan_id == scan.id)
                                            .order_by(ExamScanSheet.page).options(defer(ExamScanSheet.image), defer(ExamScanSheet.header_image))))
        return await self.sheet_data(session, exam, scan, sheets)

    async def exam_sheets(self, exam_id: str) -> ScanData:
        """Fogli di tutte le scansioni del compito, dalla scansione meno recente, per l'elenco degli elaborati."""
        async with self.sessions() as session:
            exam = await self.require_exam(session, exam_id)
            sheets = list(await session.scalars(
                select(ExamScanSheet).join(ExamScan, ExamScan.id == ExamScanSheet.scan_id).where(ExamScan.exam_id == exam.id)
                .order_by(ExamScan.created_at, ExamScan.id, ExamScanSheet.page).options(defer(ExamScanSheet.image), defer(ExamScanSheet.header_image))))
            return await self.sheet_data(session, exam, None, sheets)

    async def sheet_data(self, session, exam: Exam, scan: ExamScan | None, sheets: list[ExamScanSheet]) -> ScanData:
        context = await self.sheet_context(session, exam)
        copies = {item.id: copy_of(item) for item in await self.exam_items(session, exam.id)}
        row_ids = {item.row_id for item in context.submissions.values() if item.row_id}
        rows = {row.id: row for row in await session.scalars(select(StudentRow).where(StudentRow.id.in_(row_ids)))} if row_ids else {}
        return ScanData(scan, sheets, exam, context, copies, rows)

    async def exam_scan(self, scan_id: str) -> ScanData:
        async with self.sessions() as session:
            exam, scan = await self.require_scan(session, scan_id)
            return await self.load_scan(session, exam, scan)

    async def scan_sheet_image(self, sheet_id: str) -> bytes | None:
        async with self.sessions() as session:
            sheet = await session.get(ExamScanSheet, identifier(sheet_id, "id"))
            if sheet is None:
                raise InputError("id", "Foglio non trovato.", "NOT_FOUND")
            await self.require_scan(session, sheet.scan_id)
            return sheet.image

    async def review_scan_sheet(self, sheet_id: str, answers: str | None) -> ScanData:
        """Conferma a mano le risposte di un foglio (una lettera per domanda, '-' per la vuota);
        None annulla la revisione e torna alla lettura ottica."""
        return await self.confirm_scan_sheet(sheet_id, answers, None)

    async def assign_scan_sheet_student(self, sheet_id: str, row_id: str | None, automatic: bool = False, new: bool = False,
                                        new_student: dict | None = None) -> ScanData:
        """Sceglie a mano lo studente dell'elaborato del foglio (None: nessuno), oppure con automatic
        torna allo studente previsto o alla proposta del riconoscimento, oppure con new lo segna come
        studente assente dalla tabella, con i dati corretti in new_student."""
        return await self.confirm_scan_sheet(sheet_id, UNCHANGED, (row_id, automatic, new, new_student))

    async def delete_exam_scan(self, scan_id: str) -> ScanData:
        """Elimina la scansione con i fogli letti; gli elaborati conservano i dati già confermati."""
        async with self.sessions.begin() as session:
            exam, scan = await self.require_scan(session, scan_id)
            if scan.status in SCAN_BUSY:
                raise InputError("id", "La scansione è in elaborazione: attendere la fine.", "BUSY")
            data = await self.load_scan(session, exam, scan)
            await session.delete(scan)
        return data


@dataclass
class SheetContext:
    """Varianti per codice ed elaborati del compito, per lo stato dei fogli scansionati."""
    table_id: str | None
    variants: dict[int, ExamVariant]
    submissions: dict[str, ExamSubmission]
    by_variant: dict[str, list[ExamSubmission]]
    # Scansioni in coda o in lettura: i loro fogli non sono ancora da rivedere, perché abbinamento
    # degli studenti e controllo dei duplicati avvengono al termine della lettura.
    processing: frozenset[str] = frozenset()

    def submission(self, sheet: ExamScanSheet) -> ExamSubmission | None:
        return self.submissions.get(sheet.submission_id) if sheet.submission_id else None

    def variant(self, sheet: ExamScanSheet) -> ExamVariant | None:
        return self.variants.get(sheet.code) if sheet.code is not None else None


def link_issue(sheet: ExamScanSheet, context: SheetContext) -> str | None:
    """Perché il foglio non alimenta nessun elaborato: unknown (codice non del compito), unused
    (variante inutilizzata), taken (l'elaborato del codice ha già dati o un altro foglio)."""
    if sheet.submission_id or sheet.code is None or sheet.status in ("error", "discarded"):
        return None
    variant = context.variant(sheet)
    if variant is None:
        return "unknown"
    return "taken" if context.by_variant.get(variant.id) else "unused"


def sheet_review(sheet: ExamScanSheet, context: SheetContext) -> tuple[bool, bool, bool]:
    """Che cosa resta da rivedere in un foglio: l'elaborato a cui appartiene, le risposte (lettura
    incerta non ancora confermata) e, nei codici anonimi con una tabella, lo studente. Nulla
    finché la scansione del foglio è in lettura."""
    if sheet.scan_id in context.processing:
        return False, False, False
    submission = context.submission(sheet)
    variant = context.variant(sheet)
    link = link_issue(sheet, context) is not None
    answers = submission is not None and submission.answers is None
    student = (submission is not None and variant is not None and variant.first_name is None and context.table_id is not None
               and submission.student_match in (None, "review"))
    return link, answers, student


def sheet_status(sheet: ExamScanSheet, context: SheetContext) -> str:
    """Stato unico del foglio per chi rivede la scansione: processing (scansione ancora in lettura),
    error, discarded, review, reviewed (rivisto a mano), ok."""
    if sheet.scan_id in context.processing:
        return "processing"
    if sheet.status in ("error", "discarded"):
        return sheet.status
    if any(sheet_review(sheet, context)):
        return "review"
    submission = context.submission(sheet)
    return "reviewed" if sheet.status == "reviewed" or (submission and submission.student_match in ("manual", "new")) else "ok"


def submission_score(exam: Exam, variant: ExamVariant, copies: dict[str, ExerciseCopy], answers: str | None
                     ) -> tuple[str | None, str | None, Decimal | None]:
    """Risposte, chiave e punteggio di un elaborato secondo lo schema del compito; il punteggio manca
    se mancano le risposte o se restano risposte multiple o incerte."""
    key = answer_key(variant.layout, copies)
    if answers is None or len(answers) != len(key) or any(letter in "*?" for letter in answers):
        return answers, key, None
    score = sum((exam.points_blank if given == "-" else exam.points_correct if given == right else exam.points_wrong
                 for given, right in zip(answers, key)), Decimal(0))
    return answers, key, score
