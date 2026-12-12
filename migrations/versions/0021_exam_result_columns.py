"""Colonne della tabella usate nella registrazione dei risultati di un compito.

Il compito ricorda per ogni dato (codice, risposte, risposte attese, punteggio, esatte,
sbagliate, vuote) la colonna usata, per riproporla; la tabella non dipende dal compito."""
from alembic import op
import sqlalchemy as sa

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("result_columns", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("exams", "result_columns")
