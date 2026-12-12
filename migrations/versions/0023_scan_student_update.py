"""Dati anagrafici da aggiornare nella tabella per lo studente abbinato a un foglio anonimo.

Matricola, cognome e nome corretti a mano guardando l'intestazione (per esempio una matricola
mancante nella tabella), con la riga a cui si riferiscono; si applicano, su conferma, quando
si registrano i risultati."""
from alembic import op
import sqlalchemy as sa

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exam_scan_sheets", sa.Column("student_update", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("exam_scan_sheets", "student_update")
