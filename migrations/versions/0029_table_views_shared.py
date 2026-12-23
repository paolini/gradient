"""Viste comuni ai docenti del corso.

Le viste con nome non sono più personali: appartengono alla tabella. Quelle dei docenti si conservano,
con il nome dell'utente se più docenti usavano lo stesso nome; «Predefinita», che si salvava da sola,
diventa «Vista di <utente>», perché ora la vista predefinita non si salva. Le viste di chi non è
docente del corso si eliminano: chi riceve una condivisione usa soltanto la vista predefinita."""
import unicodedata
from collections import Counter

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

LENGTH = 100


def key(name: str) -> str:
    """Confronto dei nomi come nel database: senza distinguere maiuscole, accenti e spazi in fondo."""
    return "".join(char for char in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(char)).rstrip()


def plan(views: list[dict]) -> dict[str, str]:
    """Nuovo nome di ogni vista conservata; views: id, table_id, name e nome dell'utente (user), in ordine."""
    wanted = {view["id"]: f"Vista di {view['user']}"[:LENGTH] if key(view["name"]) == "predefinita" else view["name"] for view in views}
    counts = Counter((view["table_id"], key(wanted[view["id"]])) for view in views)
    # I nomi senza conflitti restano com'erano e non si danno ad altre viste.
    taken = {item for item, count in counts.items() if count == 1}
    names = {}
    for view in views:
        table_id, name = view["table_id"], wanted[view["id"]]
        if counts[table_id, key(name)] > 1:
            base, suffix, number = name, f" ({view['user']})", 1
            name = base[:max(1, LENGTH - len(suffix))] + suffix if len(suffix) < LENGTH else base
            while (table_id, key(name)) in taken:
                number += 1
                tail = f" ({view['user']} {number})"[-LENGTH + 1:]
                name = base[:LENGTH - len(tail)] + tail
            taken.add((table_id, key(name)))
        names[view["id"]] = name
    return names


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text(
        "DELETE FROM table_views WHERE NOT EXISTS (SELECT 1 FROM course_tables t JOIN course_teachers c ON c.course_id = t.course_id "
        "WHERE t.id = table_views.table_id AND c.user_id = table_views.user_id)"))
    views = [dict(row) for row in connection.execute(sa.text(
        "SELECT v.id, v.table_id, v.name, u.name AS user FROM table_views v JOIN users u ON u.id = v.user_id ORDER BY v.table_id, u.name, v.id")).mappings()]
    names = plan(views)
    op.drop_constraint("fk_table_views_user_id_users", "table_views", type_="foreignkey")
    op.drop_constraint("uq_table_views_user_id", "table_views", type_="unique")
    op.drop_column("table_views", "user_id")
    op.drop_column("table_views", "last_used")
    for view in views:
        if names[view["id"]] != view["name"]:
            connection.execute(sa.text("UPDATE table_views SET name = :name WHERE id = :id"), {"name": names[view["id"]], "id": view["id"]})
    op.create_unique_constraint("uq_table_views_table_id", "table_views", ["table_id", "name"])


def downgrade() -> None:
    """Le viste passano al docente da più tempo nel corso; quelle dei corsi senza docenti si eliminano."""
    connection = op.get_bind()
    op.add_column("table_views", sa.Column("user_id", sa.String(36), nullable=True))
    op.add_column("table_views", sa.Column("last_used", DATETIME(fsp=6), nullable=True))
    connection.execute(sa.text(
        "UPDATE table_views SET last_used = UTC_TIMESTAMP(6), user_id = (SELECT c.user_id FROM course_teachers c JOIN course_tables t ON t.course_id = c.course_id "
        "WHERE t.id = table_views.table_id ORDER BY c.created_at, c.user_id LIMIT 1)"))
    connection.execute(sa.text("DELETE FROM table_views WHERE user_id IS NULL"))
    op.drop_constraint("uq_table_views_table_id", "table_views", type_="unique")
    op.alter_column("table_views", "user_id", existing_type=sa.String(36), nullable=False)
    op.alter_column("table_views", "last_used", existing_type=DATETIME(fsp=6), nullable=False)
    op.create_unique_constraint("uq_table_views_user_id", "table_views", ["user_id", "table_id", "name"])
    op.create_foreign_key("fk_table_views_user_id_users", "table_views", "users", ["user_id"], ["id"], ondelete="CASCADE")
