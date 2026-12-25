"""Ogni compito appartiene a una prova, cioè a una tabella del corso, che ne ha l'unica data.

Conversione dei dati esistenti (plan, provata senza database):
- un compito senza tabella riceve una prova nuova con il suo titolo e la sua data;
- se soltanto il compito ha la data, questa passa alla sua prova;
- se le date di compito e tabella sono diverse, o due compiti di una tabella senza data hanno date
  diverse, la migrazione si interrompe prima di modificare qualsiasi cosa ed elenca i casi: li
  risolve il docente, nella versione precedente di Gradient."""
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

FOREIGN_KEY = "fk_exams_table_id_course_tables"
BUILTIN = (("matricola", "Matricola"), ("last_name", "Cognome"), ("first_name", "Nome"), ("email", "Email"), ("dsa", "DSA"), ("dis", "DIS"))


def plan(exams, tables, new_id=lambda: str(uuid4())):
    """exams: id, course_id, title, date, table_id; tables: id, name, date.
    Restituisce tabelle da creare, tabella di ogni compito scollegato, date da assegnare e conflitti."""
    known = {table["id"]: table for table in tables}
    created, links, wanted = [], {}, {}
    for exam in exams:
        if exam["table_id"] is None:
            table = {"id": new_id(), "course_id": exam["course_id"], "name": exam["title"], "date": exam["date"]}
            created.append(table)
            links[exam["id"]] = table["id"]
        elif exam["date"] is not None:
            wanted.setdefault(exam["table_id"], []).append(exam)
    dates, conflicts = {}, []
    for table_id, items in wanted.items():
        table = known[table_id]
        if len({item["date"] for item in items} | ({table["date"]} - {None})) > 1:
            conflicts.append((table, items))
        elif table["date"] is None:
            dates[table_id] = items[0]["date"]
    return created, links, dates, conflicts


def day(value) -> str:
    return f"{value.day}.{value.month}.{value.year}" if value else "senza data"


def describe(conflicts) -> str:
    lines = [f"- tabella «{table['name']}» ({table['id']}), {day(table['date'])}: "
             + ", ".join(f"compito «{item['title']}» {day(item['date'])}" for item in items) for table, items in conflicts]
    return ("Migrazione 0030 interrotta, nessuna modifica: date diverse fra tabelle e compiti collegati. "
            "Correggere le date dei compiti con la versione precedente e ripetere.\n" + "\n".join(lines))


def upgrade() -> None:
    connection = op.get_bind()
    exams = [dict(row) for row in connection.execute(sa.text(
        "SELECT id, course_id, title, date, table_id FROM exams ORDER BY created_at, id")).mappings()]
    tables = [dict(row) for row in connection.execute(sa.text("SELECT id, name, date FROM course_tables")).mappings()]
    created, links, dates, conflicts = plan(exams, tables)
    if conflicts:
        raise RuntimeError(describe(conflicts))
    for table in created:
        connection.execute(sa.text("INSERT INTO course_tables (id, course_id, name, date) VALUES (:id, :course_id, :name, :date)"), table)
        for position, (kind, name) in enumerate(BUILTIN):
            connection.execute(sa.text("INSERT INTO table_columns (id, table_id, position, kind, name, config) VALUES (:id, :table_id, :position, :kind, :name, NULL)"),
                               {"id": str(uuid4()), "table_id": table["id"], "position": position, "kind": kind, "name": name})
    for exam_id, table_id in links.items():
        connection.execute(sa.text("UPDATE exams SET table_id = :table_id WHERE id = :id"), {"table_id": table_id, "id": exam_id})
    for table_id, date in dates.items():
        connection.execute(sa.text("UPDATE course_tables SET date = :date WHERE id = :id"), {"date": date, "id": table_id})
    op.drop_constraint(FOREIGN_KEY, "exams", type_="foreignkey")
    op.alter_column("exams", "table_id", existing_type=sa.String(36), nullable=False)
    # Senza ON DELETE: una prova con compiti non si elimina.
    op.create_foreign_key(FOREIGN_KEY, "exams", "course_tables", ["table_id"], ["id"])
    op.drop_column("exams", "date")


def downgrade() -> None:
    """Le prove create per i compiti senza tabella restano."""
    op.add_column("exams", sa.Column("date", sa.Date(), nullable=True))
    op.execute("UPDATE exams SET date = (SELECT t.date FROM course_tables t WHERE t.id = exams.table_id)")
    op.drop_constraint(FOREIGN_KEY, "exams", type_="foreignkey")
    op.alter_column("exams", "table_id", existing_type=sa.String(36), nullable=True)
    op.create_foreign_key(FOREIGN_KEY, "exams", "course_tables", ["table_id"], ["id"], ondelete="SET NULL")
