"""Elaborazioni delle scansioni dei compiti e fogli letti."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def upgrade():
    op.create_table("exam_scans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_scans_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("print_id", sa.String(36), sa.ForeignKey("exam_prints.id", name="fk_exam_scans_print_id_exam_prints", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("pages_total", sa.Integer(), nullable=True),
        sa.Column("pages_done", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb"), nullable=False),
        **OPTIONS)
    op.create_index("ix_exam_scans_exam_id", "exam_scans", ["exam_id"])
    op.create_table("exam_scan_sheets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scan_id", sa.String(36), sa.ForeignKey("exam_scans.id", name="fk_exam_scan_sheets_scan_id_exam_scans", ondelete="CASCADE"), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("code", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("read_answers", sa.String(200), nullable=True),
        sa.Column("reviewed_answers", sa.String(200), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("image", sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql", "mariadb"), nullable=True),
        sa.UniqueConstraint("scan_id", "page", name="uq_exam_scan_sheets_scan_page"),
        **OPTIONS)
    op.create_index("ix_exam_scan_sheets_scan_id", "exam_scan_sheets", ["scan_id"])


def downgrade():
    op.drop_table("exam_scan_sheets")
    op.drop_table("exam_scans")
