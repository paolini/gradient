from datetime import date as DateValue, datetime
from decimal import Decimal
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, MetaData, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMBLOB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


def new_id() -> str:
    return str(uuid4())


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    academic_year: Mapped[str] = mapped_column(String(9))
    degree_program: Mapped[str | None] = mapped_column(String(200))
    # Docenti dell'insegnamento come testo libero, indipendente dagli utenti in course_teachers.
    teacher_names: Mapped[str | None] = mapped_column(String(500))
    # Testo libero visibile soltanto ai docenti del corso (per ora, per esempio, le email dei tutor).
    notes: Mapped[str | None] = mapped_column(Text)
    # Portale pubblico: nome e anno del corso, con teacher_names. Senza published non si vede nulla del corso.
    published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class CourseTeacher(Base):
    """Docente del corso. Un solo ruolo: ogni docente gestisce tutto il corso, invita altri
    docenti e può abbandonarlo; soltanto l'ultimo docente può eliminare il corso. Un corso
    senza docenti è invisibile a tutti, in attesa di assegnazione esplicita."""
    __tablename__ = "course_teachers"

    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class CourseInvitation(Base):
    """Invito monouso a diventare docente del corso; si conserva soltanto l'hash del segreto."""
    __tablename__ = "course_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class CourseTable(Base):
    __tablename__ = "course_tables"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))

    date: Mapped[DateValue | None] = mapped_column(Date)
    location: Mapped[str | None] = mapped_column(String(200))
    # Portale pubblico: nome e data della prova; luogo. Senza published non si vede nulla dei suoi compiti.
    published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    location_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class StudentRow(Base):
    __tablename__ = "student_rows"
    __table_args__ = (UniqueConstraint("table_id", "matricola", name="uq_student_rows_table_matricola"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    table_id: Mapped[str] = mapped_column(ForeignKey("course_tables.id"), index=True)
    matricola: Mapped[str | None] = mapped_column(String(64, collation="utf8mb4_bin"))
    first_name: Mapped[str] = mapped_column(String(200), default="")
    last_name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str | None] = mapped_column(String(320))
    dsa: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    dis: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class User(Base):
    """Utente che accede; nome ed email sono quelli dell'ultimo login, con qualsiasi identità."""
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_login: Mapped[datetime] = mapped_column(DateTime)


class UserIdentity(Base):
    """Identità di accesso (provider/subject) di un utente; un utente può averne più d'una."""
    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_user_identities_provider_subject"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(255, collation="utf8mb4_bin"))
    # Email dell'ultimo login con questa identità; se verificata serve al collegamento automatico.
    email: Mapped[str] = mapped_column(String(320))
    email_verified: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_login: Mapped[datetime] = mapped_column(DateTime)


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Provider usato per aprire la sessione, mostrato nella barra superiore.
    provider: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class ApiToken(Base):
    """Token personale per l'accesso programmatico a GraphQL; si conserva solo l'hash."""
    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    read_only: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)


class TableColumn(Base):
    """Definizione di una colonna, comune a tutti gli utenti della tabella."""
    __tablename__ = "table_columns"
    __table_args__ = (UniqueConstraint("table_id", "name", name="uq_table_columns_table_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    table_id: Mapped[str] = mapped_column(ForeignKey("course_tables.id", ondelete="CASCADE"), index=True)
    # Ordine predefinito (di creazione); l'ordine visualizzato dipende dalla vista dell'utente.
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict | None] = mapped_column(JSON)
    # Non memorizzato: modificatori e stati dei voti che la formula riporta interi (Store.describe).
    passed_scale: ClassVar[tuple[list, list]] = ([], [])


class Cell(Base):
    """Valore presente di una cella: la cella vuota non viene memorizzata."""
    __tablename__ = "cells"
    __table_args__ = (CheckConstraint(
        "(flag IS NOT NULL) + (grade_base IS NOT NULL) + (text_value IS NOT NULL) = 1"
        " AND (grade_modifier = '' OR grade_base IS NOT NULL)",
        name="ck_cells_one_value",
    ),)

    row_id: Mapped[str] = mapped_column(ForeignKey("student_rows.id", ondelete="CASCADE"), primary_key=True)
    column_id: Mapped[str] = mapped_column(ForeignKey("table_columns.id", ondelete="CASCADE"), primary_key=True, index=True)
    flag: Mapped[bool | None] = mapped_column(Boolean)
    grade_base: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    grade_modifier: Mapped[str] = mapped_column(String(8), default="", server_default="")
    text_value: Mapped[str | None] = mapped_column(String(1000))


class TableView(Base):
    """Vista con nome della tabella, comune a tutti i docenti del corso: ordine e visibilità delle colonne,
    ordinamento e filtro delle righe, colonne voto senza colori."""
    __tablename__ = "table_views"
    __table_args__ = (UniqueConstraint("table_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    table_id: Mapped[str] = mapped_column(ForeignKey("course_tables.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    column_order: Mapped[list] = mapped_column(JSON)
    hidden_columns: Mapped[list] = mapped_column(JSON)
    row_sort: Mapped[list] = mapped_column(JSON)
    # Colonne voto in cui la vista non colora i voti; None nelle viste salvate prima (nessuna).
    uncolored_columns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Filtro delle righe: formula sì/no (vedi gradient/formulas.py); None senza filtro.
    row_filter: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TableShare(Base):
    """Condivisione di una tabella con utenti che non sono docenti del corso: ciascuno vede
    soltanto le colonne elencate e ne modifica le celle soltanto se sono in scrittura. Una
    tabella può avere più condivisioni; un utente presente in più d'una ha l'unione dei permessi."""
    __tablename__ = "table_shares"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    table_id: Mapped[str] = mapped_column(ForeignKey("course_tables.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class TableShareMember(Base):
    __tablename__ = "table_share_members"

    share_id: Mapped[str] = mapped_column(ForeignKey("table_shares.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class TableShareColumn(Base):
    """Colonna visibile nella condivisione; write consente di modificarne le celle."""
    __tablename__ = "table_share_columns"

    share_id: Mapped[str] = mapped_column(ForeignKey("table_shares.id", ondelete="CASCADE"), primary_key=True)
    column_id: Mapped[str] = mapped_column(ForeignKey("table_columns.id", ondelete="CASCADE"), primary_key=True, index=True)
    write: Mapped[bool] = mapped_column(Boolean)


class TableShareInvitation(Base):
    """Invito monouso a entrare in una condivisione; si conserva soltanto l'hash del segreto."""
    __tablename__ = "table_share_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    share_id: Mapped[str] = mapped_column(ForeignKey("table_shares.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Revision(Base):
    """Contenuto immutabile di un esercizio. Modificare un esercizio crea una revisione figlia:
    le revisioni formano alberi tramite parent_id e non vengono mai modificate né eliminate."""
    __tablename__ = "revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # Revisione da cui è stata ottenuta modificandola; assente nelle radici.
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("revisions.id"), index=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb"))
    # choice (risposta multipla) oppure open (risposta aperta).
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    # Punteggio massimo, soltanto per gli esercizi a risposta aperta; facoltativo.
    points: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    # [{"text": ..., "options": [...], "correct": n, "solution": ...}]; negli esercizi aperti
    # options è vuoto e correct è null, negli altri solution è null.
    variants: Mapped[list] = mapped_column(JSON)


class Container(Base):
    """Archivio di esercizi con un criterio di accesso: personal (il suo utente), course (il
    proprietario del corso, in seguito i docenti) o public (tutti; non ancora usato)."""
    __tablename__ = "containers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    course_id: Mapped[str | None] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ContainerRef(Base):
    """Riferimento a una revisione dentro un contenitore, come un ramo di git: è una voce
    dell'archivio. Modificare l'esercizio sposta soltanto questo riferimento."""
    __tablename__ = "container_refs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    container_id: Mapped[str] = mapped_column(ForeignKey("containers.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class Exam(Base):
    """Compito di una prova del corso: la data è quella della prova (CourseTable)."""
    __tablename__ = "exams"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # Schema di punteggio unico per tutti gli esercizi del compito.
    points_correct: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    points_wrong: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    points_blank: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    # Intestazione in Typst stampata in ogni foglio, per esempio le istruzioni.
    header: Mapped[str | None] = mapped_column(Text)
    # Tempo a disposizione in minuti, stampato prima della griglia delle risposte.
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    # Lettura ottica: annerire le altre caselle corregge la risposta, annerirle tutte la annulla.
    complement_correction: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Modello di stampa: a4 (risposta multipla, un foglio A4) oppure uno di quelli a esercizi aperti (OPEN_TEMPLATES in exams.py).
    template: Mapped[str] = mapped_column(String(16), default="a4", server_default="a4")
    # Codice del link pubblico con le risposte giuste (/r/{codice}); assente finché il docente non crea il link.
    # In chiaro: il docente deve poterlo rivedere, dettare e stampare come codice QR. Non cambia mai.
    answers_token: Mapped[str | None] = mapped_column(String(16), unique=True)
    # Il link mostra le risposte soltanto se attivo; disattivandolo il codice resta lo stesso.
    answers_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Portale pubblico: testo degli esercizi e soluzioni; le risposte per codice seguono answers_enabled.
    text_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    solutions_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Prova del compito, dello stesso corso: i suoi studenti sono i candidati per i fogli dei codici
    # anonimi. Una prova con compiti non si elimina.
    table_id: Mapped[str] = mapped_column(ForeignKey("course_tables.id"), index=True)
    # Colonne della tabella usate nell'ultima registrazione dei risultati, per dato (code, answers,
    # key, score, correct, wrong, blank): si ripropongono alla successiva. La tabella non ne dipende.
    result_columns: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class ExamExercise(Base):
    """Esercizio del compito: riferimento a una revisione nel contenitore del corso del compito.
    L'identificativo resta stabile perché i codici compito vi fanno riferimento."""
    __tablename__ = "exam_exercises"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id"), index=True)
    # Le risposte restano nell'ordine scritto, per esempio con «nessuna delle precedenti».
    fixed_options: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class ExamVariant(Base):
    """Variante del compito: composizione stampata (ordine degli esercizi, variante di ciascuno,
    ordine delle risposte), con un codice; il codice è vuoto soltanto se la variante è l'unica.

    Lo stato si ricava dagli elaborati: senza elaborati è inutilizzata (si ristampa, si elimina e
    il codice si riassegna), con elaborati è in uso."""
    __tablename__ = "exam_variants"
    __table_args__ = (UniqueConstraint("exam_id", "code", name="uq_exam_variants_exam_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    code: Mapped[int | None] = mapped_column(Integer)
    # Studente previsto dei codici personalizzati: riga d'origine e dati copiati e stampati, che non cambiano.
    row_id: Mapped[str | None] = mapped_column(ForeignKey("student_rows.id", ondelete="SET NULL"), index=True)
    matricola: Mapped[str | None] = mapped_column(String(64, collation="utf8mb4_bin"))
    first_name: Mapped[str | None] = mapped_column(String(200))
    last_name: Mapped[str | None] = mapped_column(String(200))
    # Per ogni posizione del foglio: {"exercise": id, "variant": n, "options": [indici originali]}.
    layout: Mapped[list] = mapped_column(JSON)
    # Caselle come sono finite sulla carta nell'ultima stampa (kind, question/option o digit/value, x, y
    # in mm), per la lettura ottica; assenti se mai stampata o per i modelli senza caselle.
    bubbles: Mapped[list | None] = mapped_column(JSON)
    printed_at: Mapped[datetime | None] = mapped_column(DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb"))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ExamSubmission(Base):
    """Elaborato: il compito di uno studente, con la sua variante. Si crea senza dati (stampa
    finale, a mano) e si riempie dalla scansione o a mano. È l'unico punto in cui si associa lo
    studente al compito; i fogli scansionati sono soltanto fonti."""
    __tablename__ = "exam_submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    # In cascata soltanto per l'eliminazione del compito: una variante in uso non si elimina (Store).
    variant_id: Mapped[str] = mapped_column(ForeignKey("exam_variants.id", ondelete="CASCADE"), index=True)
    # Studente effettivo: riga della tabella del compito.
    row_id: Mapped[str | None] = mapped_column(ForeignKey("student_rows.id", ondelete="SET NULL"), index=True)
    # Origine: personal (studente previsto del codice personale), auto (riconosciuto), review (proposta
    # da confermare), manual (scelto a mano), new (studente assente dalla tabella); None da identificare.
    student_match: Mapped[str | None] = mapped_column(String(16))
    # Scarto in log-probabilità tra il migliore e il secondo candidato del riconoscimento.
    match_margin: Mapped[float | None] = mapped_column(Float)
    # Studente nuovo (student_match = new): matricola, last_name, first_name corretti a mano;
    # assente per usare la lettura della scrittura del foglio.
    new_student: Mapped[dict | None] = mapped_column(JSON)
    # Studente della tabella: row_id, matricola, last_name, first_name da aggiornare nella riga
    # quando si registrano i risultati; vale soltanto se row_id è ancora lo studente dell'elaborato.
    student_update: Mapped[dict | None] = mapped_column(JSON)
    # Risposte confermate della risposta multipla: una lettera per domanda, '-' vuota; None senza dati.
    answers: Mapped[str | None] = mapped_column(String(200))
    # Punti degli esercizi aperti, per identificativo dell'esercizio del compito: voti come «7+».
    points: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class ExamScan(Base):
    """Elaborazione di un PDF scansionato con i fogli compilati di un compito.

    Il PDF serve soltanto durante l'elaborazione, in background: restano i fogli letti."""
    __tablename__ = "exam_scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    # Tabella i cui studenti sono stati candidati nel riconoscimento della scrittura.
    table_id: Mapped[str | None] = mapped_column(ForeignKey("course_tables.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255))
    # queued, running, done, failed, interrupted
    status: Mapped[str] = mapped_column(String(16))
    pages_total: Mapped[int | None] = mapped_column(Integer)
    pages_done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb"))


class ExamScanSheet(Base):
    """Foglio letto da una scansione: una fonte dei dati degli elaborati. Conserva lettura, ritagli e
    riconoscimento della scrittura; la conferma, automatica nei casi sicuri, scrive sull'elaborato."""
    __tablename__ = "exam_scan_sheets"
    __table_args__ = (UniqueConstraint("scan_id", "page", name="uq_exam_scan_sheets_scan_page"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    scan_id: Mapped[str] = mapped_column(ForeignKey("exam_scans.id", ondelete="CASCADE"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    code: Mapped[int | None] = mapped_column(Integer)
    # ok, review (lettura incerta o elaborato da scegliere), reviewed (confermato a mano),
    # error (pagina non leggibile), discarded (scartato: non alimenta nessun elaborato)
    status: Mapped[str] = mapped_column(String(16))
    # Una lettera per domanda, '-' vuota o annullata, '*' multipla, '?' incerta.
    read_answers: Mapped[str | None] = mapped_column(String(200))
    # Per domanda: stato e livelli di annerimento normalizzati.
    details: Mapped[list | None] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(500))
    # Ritaglio JPEG della zona con griglia e codice (o della pagina, se illeggibile).
    image: Mapped[bytes | None] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql", "mariadb"))
    # Ritaglio JPEG dell'intestazione con cognome, nome e matricola scritti a mano.
    header_image: Mapped[bytes | None] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql", "mariadb"))
    # Riconoscimento della scrittura (codici anonimi): per campo, lettura libera e log-probabilità
    # dei valori della tabella valutati. Assente se il servizio non è configurato o non ha risposto.
    handwriting: Mapped[dict | None] = mapped_column(JSON)
    # Elaborato alimentato dal foglio; assente se il codice non è del compito, se l'elaborato del
    # codice ha già dati o se la variante è inutilizzata, finché non si sceglie a mano.
    submission_id: Mapped[str | None] = mapped_column(ForeignKey("exam_submissions.id", ondelete="SET NULL"), index=True)


class HistoryEntry(Base):
    """Stato precedente di un record modificato o eliminato nelle tabelle dei corsi.

    Le voci non hanno chiavi esterne: devono sopravvivere ai record, alle tabelle e ai corsi eliminati."""
    __tablename__ = "history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb"), index=True)
    # Utente autenticato che ha eseguito l'operazione; vuoto per operazioni senza utente.
    user_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # update oppure delete
    action: Mapped[str] = mapped_column(String(16))
    # Tabella MariaDB del record: courses, course_tables, student_rows, table_columns, cells.
    source: Mapped[str] = mapped_column(String(64))
    # Chiave primaria del record; per le celle «row_id:column_id».
    record_id: Mapped[str] = mapped_column(String(80), index=True)
    course_id: Mapped[str | None] = mapped_column(String(36), index=True)
    table_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Tutti i campi del record prima della modifica o dell'eliminazione.
    data: Mapped[dict] = mapped_column(JSON)
