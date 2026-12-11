"""Note del corso, riservate ai docenti."""
from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("courses", sa.Column("notes", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("courses", "notes")
