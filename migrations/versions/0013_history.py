"""Storico delle modifiche e delle eliminazioni nelle tabelle dei corsi."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def upgrade():
    op.create_table("history",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb"), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("record_id", sa.String(80), nullable=False),
        sa.Column("course_id", sa.String(36), nullable=True),
        sa.Column("table_id", sa.String(36), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        **OPTIONS)
    for column in ("created_at", "user_id", "record_id", "course_id", "table_id"):
        op.create_index(f"ix_history_{column}", "history", [column])


def downgrade():
    op.drop_table("history")
