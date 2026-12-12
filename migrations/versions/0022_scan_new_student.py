"""Dati dello studente nuovo di un foglio anonimo, corretti a mano.

Matricola, cognome e nome di uno studente assente dalla tabella (student_match = new),
partendo dalla lettura della scrittura; si usano quando si registrano i risultati."""
from alembic import op
import sqlalchemy as sa

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exam_scan_sheets", sa.Column("new_student", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("exam_scan_sheets", "new_student")
