"""Filtro delle righe nella vista personale.

Una formula sì/no, come quelle delle colonne calcolate: la vista mostra soltanto le righe in cui
dà sì. Assente nelle viste esistenti: nessun filtro."""
from alembic import op
import sqlalchemy as sa

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("table_views", sa.Column("row_filter", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("table_views", "row_filter")
