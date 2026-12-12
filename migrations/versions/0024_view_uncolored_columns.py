"""Colonne voto senza colori nella vista personale.

I voti si colorano secondo sufficienza e massimo della colonna; la vista elenca le colonne in cui
il colore è disattivato. Assente nelle viste esistenti: tutte le colonne colorate."""
from alembic import op
import sqlalchemy as sa

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("table_views", sa.Column("uncolored_columns", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("table_views", "uncolored_columns")
