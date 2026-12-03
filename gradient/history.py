"""Storico delle modifiche e delle eliminazioni nelle tabelle dei corsi.

Prima di ogni flush si copia in `history` lo stato precedente dei record modificati o eliminati
tramite l'ORM. Le sessioni del Store vietano UPDATE e DELETE in blocco sui modelli tracciati,
che sfuggirebbero allo storico."""
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import event, inspect
from sqlalchemy.orm import ORMExecuteState, Session

from gradient.models import Cell, Course, CourseTable, HistoryEntry, StudentRow, TableColumn

TRACKED = (Course, CourseTable, StudentRow, TableColumn, Cell)


class HistorySession(Session):
    """Sessione sincrona sottostante alle AsyncSession di Gradient."""


def plain(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def previous_values(record) -> dict:
    """Valori prima delle modifiche non ancora scritte, senza caricare attributi dal database."""
    state = inspect(record)
    values = {}
    for attribute in state.mapper.column_attrs:
        history = state.attrs[attribute.key].history
        if history.deleted:
            value = history.deleted[0]
        elif history.unchanged:
            value = history.unchanged[0]
        else:
            value = state.dict.get(attribute.key)
        values[attribute.columns[0].name] = plain(value)
    return values


def location(session: Session, record, values: dict) -> tuple[str | None, str | None]:
    """Corso e tabella del record; le letture passano per la mappa delle identità se possibile."""
    if isinstance(record, Course):
        return values["id"], None
    if isinstance(record, CourseTable):
        return values["course_id"], values["id"]
    if isinstance(record, Cell):
        row = session.get(StudentRow, values["row_id"])
        table_id = row.table_id if row is not None else None
    else:
        table_id = values["table_id"]
    table = session.get(CourseTable, table_id) if table_id else None
    return (table.course_id if table is not None else None), table_id


@event.listens_for(HistorySession, "before_flush")
def record_history(session: Session, flush_context, instances):
    entries = []
    created_at = datetime.now(UTC).replace(tzinfo=None)
    with session.no_autoflush:
        for action, records in (("update", list(session.dirty)), ("delete", list(session.deleted))):
            for record in records:
                if not isinstance(record, TRACKED):
                    continue
                if action == "update" and (record in session.deleted or not session.is_modified(record, include_collections=False)):
                    continue
                values = previous_values(record)
                key = f"{values['row_id']}:{values['column_id']}" if isinstance(record, Cell) else values["id"]
                course_id, table_id = location(session, record, values)
                entries.append(HistoryEntry(
                    created_at=created_at, user_id=session.info.get("user_id"), action=action,
                    source=record.__tablename__, record_id=key, course_id=course_id, table_id=table_id, data=values,
                ))
    session.add_all(entries)


@event.listens_for(HistorySession, "do_orm_execute")
def forbid_bulk_changes(state: ORMExecuteState):
    if not state.session.info.get("history") or not (state.is_update or state.is_delete):
        return
    mapper = state.bind_mapper
    if mapper is not None and issubclass(mapper.class_, TRACKED):
        raise RuntimeError(f"UPDATE o DELETE in blocco su {mapper.class_.__tablename__}: lo storico non lo registrerebbe.")
