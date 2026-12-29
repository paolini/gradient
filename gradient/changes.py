"""Raccolta e distribuzione degli avvisi di modifica per gli aggiornamenti in tempo reale
(vedi gradient/events.py).

Gli argomenti (`table:{id}`, `exam:{id}`) si raccolgono prima di ogni flush dagli oggetti ORM
nuovi, modificati o eliminati nella sessione e si pubblicano soltanto al commit; le modifiche in
blocco li segnano con touch. Prima del commit si aggiungono le tabelle dello stesso corso le cui colonne
calcolate usano, anche indirettamente, una tabella modificata. Il distributore è in memoria: basta con un solo processo Uvicorn;
con più processi servirebbe un canale comune (per esempio Redis)."""
import asyncio
import re
from contextlib import contextmanager

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from gradient.formulas import formula_of, references
from gradient.history import HistorySession
from gradient.models import (Cell, CourseTable, Exam, ExamExercise, ExamScan, ExamScanSheet, ExamSubmission, ExamVariant, StudentRow,
                             TableColumn, TableShare, TableShareColumn, TableShareMember, TableView)

# Identificativo della scheda del browser, inviato con le richieste GraphQL e con la connessione
# degli avvisi: una scheda non riceve gli avvisi delle proprie modifiche, già applicate dalla risposta.
CLIENT_HEADER = "x-gradient-client"
CLIENT_PATTERN = re.compile(r"[A-Za-z0-9-]{8,64}")
HEARTBEAT_SECONDS = 25.0
RECHECK_SECONDS = 60.0


def client_id(value: str | None) -> str | None:
    return value if value and CLIENT_PATTERN.fullmatch(value) else None


class Subscription:
    def __init__(self, client: str | None):
        self.client = client
        self.changed = asyncio.Event()


class Broker:
    """Iscritti per argomento. Gli avvisi si accorpano: un iscritto sa soltanto che c'è stato un cambiamento."""

    def __init__(self):
        self.topics: dict[str, set[Subscription]] = {}

    @contextmanager
    def subscribe(self, topic: str, client: str | None):
        subscription = Subscription(client)
        self.topics.setdefault(topic, set()).add(subscription)
        try:
            yield subscription
        finally:
            subscribers = self.topics.get(topic)
            if subscribers is not None:
                subscribers.discard(subscription)
                if not subscribers:
                    del self.topics[topic]

    def publish(self, topics, origin: str | None = None):
        for topic in topics:
            for subscription in self.topics.get(topic, ()):
                if origin is None or subscription.client != origin:
                    subscription.changed.set()


broker = Broker()


def touch(session, topic: str):
    """Segna un argomento da pubblicare al commit, per le modifiche che sfuggono agli eventi ORM."""
    sync = getattr(session, "sync_session", session)
    sync.info.setdefault("events", set()).add(topic)


def topic_of(session: Session, record, rows: dict[str, str | None]) -> str | None:
    """rows: argomento già trovato per riga, perché le celle di un flush sono spesso molte."""
    if isinstance(record, CourseTable):
        return f"table:{record.id}"
    if isinstance(record, (StudentRow, TableColumn, TableShare, TableView)):
        return f"table:{record.table_id}"
    if isinstance(record, Cell):
        if record.row_id not in rows:
            row = session.get(StudentRow, record.row_id)
            rows[record.row_id] = f"table:{row.table_id}" if row is not None else None
        return rows[record.row_id]
    if isinstance(record, (TableShareMember, TableShareColumn)):
        share = session.get(TableShare, record.share_id)
        return f"table:{share.table_id}" if share is not None else None
    if isinstance(record, Exam):
        return f"exam:{record.id}"
    if isinstance(record, (ExamVariant, ExamSubmission, ExamScan, ExamExercise)):
        return f"exam:{record.exam_id}"
    if isinstance(record, ExamScanSheet):
        scan = session.get(ExamScan, record.scan_id)
        return f"exam:{scan.exam_id}" if scan is not None else None
    return None


@event.listens_for(HistorySession, "before_flush")
def collect_topics(session: Session, flush_context, instances):
    topics = session.info.setdefault("events", set())
    # session.dirty si ricalcola a ogni accesso: una volta sola, per le importazioni con molte celle.
    dirty = [record for record in session.dirty if session.is_modified(record, include_collections=False)]
    rows: dict[str, str | None] = {}
    with session.no_autoflush:
        # Le righe nuove prima delle celle: non sono ancora nel database, ma ne danno la tabella.
        for record in session.new:
            if isinstance(record, StudentRow) and record.id:
                rows[record.id] = f"table:{record.table_id}"
        for record in [*session.new, *dirty, *session.deleted]:
            topic = topic_of(session, record, rows)
            if topic is not None:
                topics.add(topic)


def dependent_tables(session: Session, changed: set[str]) -> set[str]:
    """Tabelle le cui formule usano, anche attraverso altre tabelle, quelle modificate."""
    courses = select(CourseTable.course_id).where(CourseTable.id.in_(changed))
    columns = session.execute(select(TableColumn.id, TableColumn.table_id, TableColumn.config)
                              .join(CourseTable, CourseTable.id == TableColumn.table_id).where(CourseTable.course_id.in_(courses))).all()
    owner = {column.id: column.table_id for column in columns}
    uses = {(column.table_id, owner.get(used)) for column in columns if (formula := formula_of(column)) for used in references(formula)}
    found = set(changed)
    while more := {table_id for table_id, used in uses if used in found} - found:
        found |= more
    return found - changed


@event.listens_for(HistorySession, "before_commit")
def add_dependents(session: Session):
    session.flush()  # gli argomenti dell'ultimo flush si raccolgono prima di cercare chi ne dipende
    topics = session.info.get("events")
    changed = {topic.removeprefix("table:") for topic in topics or () if topic.startswith("table:")}
    if changed:
        topics.update(f"table:{table_id}" for table_id in dependent_tables(session, changed))


@event.listens_for(HistorySession, "after_commit")
def publish_topics(session: Session):
    topics = session.info.pop("events", None)
    if topics:
        broker.publish(topics, session.info.get("client"))


@event.listens_for(HistorySession, "after_rollback")
def discard_topics(session: Session):
    session.info.pop("events", None)
