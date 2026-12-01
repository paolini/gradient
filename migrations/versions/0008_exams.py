"""Compiti a risposta multipla: esercizi copiati e codici compito."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def upgrade():
    op.create_table("exams",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", name="fk_exams_course_id_courses", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("points_correct", sa.Numeric(10, 4), nullable=False),
        sa.Column("points_wrong", sa.Numeric(10, 4), nullable=False),
        sa.Column("points_blank", sa.Numeric(10, 4), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        **OPTIONS)
    op.create_index("ix_exams_course_id", "exams", ["course_id"])
    op.create_table("exam_exercises",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_exercises_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("exercises.id", name="fk_exam_exercises_source_id_exercises", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("variants", sa.JSON(), nullable=False),
        sa.Column("fixed_options", sa.Boolean(), server_default="0", nullable=False),
        **OPTIONS)
    op.create_index("ix_exam_exercises_exam_id", "exam_exercises", ["exam_id"])
    op.create_index("ix_exam_exercises_source_id", "exam_exercises", ["source_id"])
    op.create_table("exam_codes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_codes_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.Integer(), nullable=False),
        sa.Column("row_id", sa.String(36), sa.ForeignKey("student_rows.id", name="fk_exam_codes_row_id_student_rows", ondelete="SET NULL"), nullable=True),
        sa.Column("matricola", sa.String(64, collation="utf8mb4_bin"), nullable=True),
        sa.Column("first_name", sa.String(200), nullable=True),
        sa.Column("last_name", sa.String(200), nullable=True),
        sa.Column("layout", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("exam_id", "code", name="uq_exam_codes_exam_code"),
        **OPTIONS)
    op.create_index("ix_exam_codes_exam_id", "exam_codes", ["exam_id"])
    op.create_index("ix_exam_codes_row_id", "exam_codes", ["row_id"])


def downgrade():
    op.drop_table("exam_codes")
    op.drop_table("exam_exercises")
    op.drop_table("exams")
