"""Correzione con caselle complementari, attivabile per ogni compito."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("complement_correction", sa.Boolean(), server_default="1", nullable=False))


def downgrade():
    op.drop_column("exams", "complement_correction")
