"""Esercizi a risposta aperta e modello di stampa del compito."""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exercises", sa.Column("kind", sa.String(16), server_default="choice", nullable=False))
    op.add_column("exercises", sa.Column("points", sa.Numeric(10, 4), nullable=True))
    op.add_column("exercise_variants", sa.Column("solution", sa.Text(), nullable=True))
    op.alter_column("exercise_variants", "correct", existing_type=sa.Integer(), nullable=True)
    op.add_column("exam_exercises", sa.Column("kind", sa.String(16), server_default="choice", nullable=False))
    op.add_column("exam_exercises", sa.Column("points", sa.Numeric(10, 4), nullable=True))
    op.add_column("exams", sa.Column("template", sa.String(16), server_default="a4", nullable=False))


def downgrade():
    op.drop_column("exams", "template")
    op.drop_column("exam_exercises", "points")
    op.drop_column("exam_exercises", "kind")
    op.execute("DELETE FROM exercise_variants WHERE correct IS NULL")
    op.alter_column("exercise_variants", "correct", existing_type=sa.Integer(), nullable=False)
    op.drop_column("exercise_variants", "solution")
    op.drop_column("exercises", "points")
    op.drop_column("exercises", "kind")
