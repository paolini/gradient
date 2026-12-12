"""Tabella collegata al compito e abbinamento dei fogli scansionati agli studenti.

exams.table_id indica la tabella della prova, i cui studenti sono i candidati per i fogli dei
codici anonimi; i compiti esistenti restano senza tabella. Ogni foglio conserva il ritaglio
dell'intestazione, il riconoscimento della scrittura e lo studente abbinato."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("exams", sa.Column("table_id", sa.String(36), nullable=True))
    op.create_index("ix_exams_table_id", "exams", ["table_id"])
    op.create_foreign_key("fk_exams_table_id_course_tables", "exams", "course_tables", ["table_id"], ["id"], ondelete="SET NULL")
    op.add_column("exam_scans", sa.Column("table_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_exam_scans_table_id_course_tables", "exam_scans", "course_tables", ["table_id"], ["id"], ondelete="SET NULL")
    op.add_column("exam_scan_sheets", sa.Column("header_image", sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql", "mariadb"), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("handwriting", sa.JSON(), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("student_row_id", sa.String(36), nullable=True))
    op.create_index("ix_exam_scan_sheets_student_row_id", "exam_scan_sheets", ["student_row_id"])
    op.create_foreign_key("fk_exam_scan_sheets_student_row_id_student_rows", "exam_scan_sheets", "student_rows", ["student_row_id"], ["id"], ondelete="SET NULL")
    op.add_column("exam_scan_sheets", sa.Column("student_match", sa.String(16), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("match_margin", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("exam_scan_sheets", "match_margin")
    op.drop_column("exam_scan_sheets", "student_match")
    op.drop_constraint("fk_exam_scan_sheets_student_row_id_student_rows", "exam_scan_sheets", type_="foreignkey")
    op.drop_index("ix_exam_scan_sheets_student_row_id", "exam_scan_sheets")
    op.drop_column("exam_scan_sheets", "student_row_id")
    op.drop_column("exam_scan_sheets", "handwriting")
    op.drop_column("exam_scan_sheets", "header_image")
    op.drop_constraint("fk_exam_scans_table_id_course_tables", "exam_scans", type_="foreignkey")
    op.drop_column("exam_scans", "table_id")
    op.drop_constraint("fk_exams_table_id_course_tables", "exams", type_="foreignkey")
    op.drop_index("ix_exams_table_id", "exams")
    op.drop_column("exams", "table_id")
