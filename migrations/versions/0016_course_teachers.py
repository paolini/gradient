"""Docenti del corso e inviti.

Il proprietario di ogni corso diventa il suo primo docente; la colonna owner_id viene rimossa.
I corsi senza proprietario restano senza docenti, quindi invisibili. Il downgrade assegna a
ogni corso il docente aggiunto per primo e perde gli altri docenti e gli inviti."""
from datetime import datetime, UTC

from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "course_teachers",
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", name="fk_course_teachers_course_id_courses", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_course_teachers_user_id_users", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("course_id", "user_id", name="pk_course_teachers"),
    )
    op.create_index("ix_course_teachers_user_id", "course_teachers", ["user_id"])
    op.create_table(
        "course_invitations",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", name="fk_course_invitations_course_id_courses", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", name="fk_course_invitations_created_by_users", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_course_invitations"),
        sa.UniqueConstraint("token_hash", name="uq_course_invitations_token_hash"),
    )
    op.create_index("ix_course_invitations_course_id", "course_invitations", ["course_id"])
    op.create_index("ix_course_invitations_created_by", "course_invitations", ["created_by"])
    now = datetime.now(UTC).replace(tzinfo=None)
    op.get_bind().execute(sa.text(
        "INSERT INTO course_teachers (course_id, user_id, created_at) SELECT id, owner_id, :now FROM courses WHERE owner_id IS NOT NULL"
    ), {"now": now})
    op.drop_constraint("fk_courses_owner_id_users", "courses", type_="foreignkey")
    op.drop_index("ix_courses_owner_id", table_name="courses")
    op.drop_column("courses", "owner_id")


def downgrade() -> None:
    op.add_column("courses", sa.Column("owner_id", sa.String(36), nullable=True))
    op.create_index("ix_courses_owner_id", "courses", ["owner_id"])
    op.create_foreign_key("fk_courses_owner_id_users", "courses", "users", ["owner_id"], ["id"])
    op.get_bind().execute(sa.text(
        "UPDATE courses SET owner_id = (SELECT t.user_id FROM course_teachers t WHERE t.course_id = courses.id"
        " ORDER BY t.created_at, t.user_id LIMIT 1)"
    ))
    op.drop_table("course_invitations")
    op.drop_table("course_teachers")
