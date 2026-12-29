"""Nomi dei docenti del corso come testo libero, indipendente dagli utenti che lo gestiscono, mostrato
nel portale pubblico al posto dei nomi degli utenti e dell'opzione teachers_published.

Dove i nomi degli utenti erano pubblicati diventano il testo iniziale, così il portale non cambia."""
from alembic import op
import sqlalchemy as sa

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("courses", sa.Column("teacher_names", sa.String(500), nullable=True))
    connection = op.get_bind()
    names: dict[str, list[str]] = {}
    for course_id, name in connection.execute(sa.text(
            "SELECT c.id, u.name FROM courses c JOIN course_teachers t ON t.course_id = c.id JOIN users u ON u.id = t.user_id "
            "WHERE c.teachers_published = 1 ORDER BY c.id, t.created_at, u.name, u.id")):
        # Senza un nome dal provider, users.name è l'email, che non si pubblicava.
        if "@" not in name:
            names.setdefault(course_id, []).append(name)
    for course_id, values in names.items():
        connection.execute(sa.text("UPDATE courses SET teacher_names = :names WHERE id = :id"), {"names": ", ".join(values)[:500], "id": course_id})
    op.drop_column("courses", "teachers_published")


def downgrade() -> None:
    op.add_column("courses", sa.Column("teachers_published", sa.Boolean(), nullable=False, server_default="0"))
    op.execute("UPDATE courses SET teachers_published = 1 WHERE teacher_names IS NOT NULL")
    op.drop_column("courses", "teacher_names")
