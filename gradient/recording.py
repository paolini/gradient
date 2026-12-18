"""Registrazione dei risultati degli elaborati nella tabella del compito.

La registrazione copia valori nella tabella, che resta indipendente dal compito: codice, risposte,
risposte attese (colonne codice, o testo), punteggio (colonna voto) e numero di risposte esatte, sbagliate
e vuote (colonne numero, o voto). Per ogni dato il docente sceglie una colonna esistente, una nuova colonna o nessuna. Le
celle vuote si scrivono; quelle con un valore diverso soltanto con la conferma di sovrascriverle.
Qui stanno i dati e i confronti, senza accesso al database (vedi Store.exam_record_plan)."""
from dataclasses import dataclass, field
from decimal import Decimal

from gradient.cells import NUMBER_KINDS, TEXT_KINDS, GradeScale, format_decimal

# (dato, tipo di colonna, nome proposto)
FIELDS = (
    ("code", "code", "Codice"),
    ("answers", "code", "Risposte"),
    ("key", "code", "Risposte attese"),
    ("score", "grade", "Punteggio"),
    ("correct", "number", "Esatte"),
    ("wrong", "number", "Sbagliate"),
    ("blank", "number", "Vuote"),
)
FIELD_KINDS = {name: kind for name, kind, _ in FIELDS}
FIELD_NAMES = {name: label for name, _, label in FIELDS}


def compatible(field_kind: str, column_kind: str) -> bool:
    """Una colonna esistente accoglie il dato se è del suo tipo; codice e testo si equivalgono, e i
    conteggi (numero) si scrivono anche in colonne voto."""
    if column_kind == field_kind or (field_kind in TEXT_KINDS and column_kind in TEXT_KINDS):
        return True
    return field_kind == "number" and column_kind in NUMBER_KINDS


def sheet_values(code: int | None, answers: str, key: str, score: Decimal) -> dict[str, str]:
    """Valori da registrare per un elaborato con risposte complete ('-' vuota)."""
    correct = sum(1 for given, right in zip(answers, key) if given == right)
    blank = answers.count("-")
    return {
        "code": "" if code is None else str(code), "answers": answers, "key": key, "score": format_decimal(score),
        "correct": str(correct), "wrong": str(len(answers) - correct - blank), "blank": str(blank),
    }


def proposed_name(label: str, exam_title: str, taken: set[str]) -> str:
    """Nome della nuova colonna: quello proposto, o con il titolo del compito se è già usato
    (i nomi sono unici nella tabella senza distinguere maiuscole e minuscole)."""
    for name in (label, f"{label} ({exam_title})"[:100]):
        if name.casefold() not in taken:
            return name
    number = 2
    while f"{label} ({exam_title}) {number}"[:100].casefold() in taken:
        number += 1
    return f"{label} ({exam_title}) {number}"[:100]


def new_column_scale(questions: int, points: tuple[Decimal, Decimal, Decimal]) -> GradeScale:
    """Scala della nuova colonna voto del punteggio: fino a domande × punteggio massimo, negativo se
    lo schema lo consente. I conteggi vanno in colonne numero, senza scala."""
    best = max(points)
    return GradeScale(maximum=best * questions if best > 0 and questions else None, allow_negative=min(points) < 0)


def same_value(kind: str, current, value: str) -> bool:
    """current: cella esistente (o None); value: valore da scrivere già formattato."""
    if current is None:
        return False
    if kind in TEXT_KINDS:
        return current.text_value == value
    return current.grade_base is not None and current.grade_modifier == "" and current.grade_base == Decimal(value)


def current_text(kind: str, current) -> str | None:
    if current is None:
        return None
    if kind in TEXT_KINDS:
        return current.text_value
    if current.grade_base is None:
        return current.text_value  # stato di una colonna voto, come «ritirato»
    return format_decimal(current.grade_base) + current.grade_modifier


@dataclass
class ColumnChoice:
    field: str
    column_id: str | None = None  # colonna esistente
    new_name: str | None = None   # nuova colonna


@dataclass
class EntryValue:
    field: str
    value: str
    current: str | None
    # new (cella vuota), same (valore uguale), different (da confermare)
    status: str


@dataclass
class StudentChange:
    field: str  # matricola, last_name, first_name
    current: str | None
    value: str | None


@dataclass
class Entry:
    submission_id: str
    code: int | None
    row_id: str | None  # None: studente nuovo
    matricola: str | None
    last_name: str
    first_name: str
    values: list[EntryValue] = field(default_factory=list)
    # Dati anagrafici da aggiornare nella riga, indicati sull'elaborato.
    changes: list[StudentChange] = field(default_factory=list)


@dataclass
class Skipped:
    submission_id: str
    code: int | None
    reason: str


@dataclass
class RecordPlan:
    table_id: str
    columns: list[ColumnChoice]
    entries: list[Entry]
    skipped: list[Skipped]


@dataclass
class RecordSummary:
    written: int = 0
    overwritten: int = 0
    kept: int = 0
    added_students: int = 0
    created_columns: int = 0
    skipped: int = 0
    updated_students: int = 0
