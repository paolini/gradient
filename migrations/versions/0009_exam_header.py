"""Intestazione Typst, data e tempo a disposizione facoltativi dei compiti, stampati in ogni foglio."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("header", sa.Text(), nullable=True))
    op.add_column("exams", sa.Column("date", sa.Date(), nullable=True))
    op.add_column("exams", sa.Column("duration_minutes", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("exams", "duration_minutes")
    op.drop_column("exams", "date")
    op.drop_column("exams", "header")
