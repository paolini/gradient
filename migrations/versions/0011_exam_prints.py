"""Stampe dei compiti con le coordinate delle caselle, per la lettura ottica."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def upgrade():
    op.create_table("exam_prints",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_prints_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb"), nullable=False),
        sa.Column("code_ids", sa.JSON(), nullable=False),
        sa.Column("layout", sa.JSON(), nullable=False),
        **OPTIONS)
    op.create_index("ix_exam_prints_exam_id", "exam_prints", ["exam_id"])


def downgrade():
    op.drop_table("exam_prints")
