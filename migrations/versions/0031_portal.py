"""Portale pubblico: ciò che i docenti scelgono di pubblicare di corsi, prove e compiti.

Tutto parte non pubblicato. Le risposte giuste per codice restano governate da exams.answers_enabled."""
from alembic import op
import sqlalchemy as sa

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

COLUMNS = (("courses", "published"), ("courses", "teachers_published"), ("course_tables", "published"), ("course_tables", "location_published"),
           ("exams", "text_published"), ("exams", "solutions_published"))


def upgrade() -> None:
    for table, column in COLUMNS:
        op.add_column(table, sa.Column(column, sa.Boolean(), nullable=False, server_default="0"))


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column)
