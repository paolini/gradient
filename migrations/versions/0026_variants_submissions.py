"""Varianti del compito ed elaborati.

I codici compito diventano varianti del compito (exam_variants, codice facoltativo per l'unica
variante), con le coordinate delle caselle dell'ultima stampa che le comprende: la tabella delle
stampe non serve più. Gli elaborati (exam_submissions) sono i compiti degli studenti, con lo
studente effettivo e le risposte confermate: l'associazione con lo studente non sta più nei fogli
scansionati, che restano fonti collegate al loro elaborato.

Conversione dei dati esistenti (plan, provata senza database):
- ogni codice diventa una variante con lo stesso identificativo;
- ogni codice già stampato riceve un elaborato senza dati, come dopo una stampa finale; nei codici
  personali lo studente effettivo è quello previsto;
- ogni foglio scansionato con un codice del compito alimenta l'elaborato del suo codice, creato se
  manca: risposte confermate (riviste, oppure lette senza incertezze) e, nei codici anonimi, lo
  studente abbinato. Se più fogli hanno lo stesso codice prevale il più recente (scansione più
  recente, poi pagina successiva); gli altri restano da rivedere, senza elaborato."""
import json
from datetime import UTC, datetime
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}
PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")
DUPLICATE_WARNING = "Codice {code} già letto in un foglio più recente: scegliere a mano a quale elaborato appartiene questo foglio."
STUDENT_FIELDS = ("row_id", "student_match", "match_margin", "new_student", "student_update")


def loaded(value):
    """I JSON di MariaDB arrivano come testo."""
    return json.loads(value) if isinstance(value, str) else value


def clean(answers):
    return answers if answers and not any(letter in "*?" for letter in answers) else None


def plan(codes, prints, scans, sheets, new_id=lambda: str(uuid4()), now=None):
    """Varianti, elaborati e aggiornamenti dei fogli a partire da codici, stampe, scansioni e fogli
    (dizionari con le colonne delle vecchie tabelle, JSON già decodificati)."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    latest = {}
    for record in sorted(prints, key=lambda item: item["created_at"]):
        for code_id in record["code_ids"]:
            latest[code_id] = record
    variants, submissions, by_variant = [], [], {}
    by_code = {}

    def submission_for(variant):
        if variant["id"] not in by_variant:
            personal = variant["first_name"] is not None
            submission = {
                "id": new_id(), "exam_id": variant["exam_id"], "variant_id": variant["id"],
                "row_id": variant["row_id"] if personal else None, "student_match": "personal" if personal else None,
                "match_margin": None, "new_student": None, "student_update": None, "answers": None, "points": None,
                "created_at": now, "updated_at": now,
            }
            submissions.append(submission)
            by_variant[variant["id"]] = submission
        return by_variant[variant["id"]]

    for code in codes:
        record = latest.get(code["id"])
        variant = {key: code[key] for key in ("id", "exam_id", "code", "row_id", "matricola", "first_name", "last_name", "layout", "created_at")}
        variant["bubbles"] = record["layout"].get(str(code["code"])) if record else None
        variant["printed_at"] = record["created_at"] if record else None
        variants.append(variant)
        by_code[(code["exam_id"], code["code"])] = variant
        if record is not None:
            submission_for(variant)

    exams = {scan["id"]: scan["exam_id"] for scan in scans}
    created = {scan["id"]: scan["created_at"] for scan in scans}
    updates = {}
    owner = {}  # elaborato → foglio che lo alimenta
    for sheet in sorted(sheets, key=lambda item: (created[item["scan_id"]], item["page"])):
        variant = by_code.get((exams[sheet["scan_id"]], sheet["code"])) if sheet["code"] is not None else None
        reviewed = sheet["reviewed_answers"] is not None or sheet["student_match"] in ("manual", "new")
        if variant is None:
            updates[sheet["id"]] = {"submission_id": None, "status": "reviewed" if reviewed and sheet["status"] == "review" else sheet["status"], "warning": None}
            continue
        submission = submission_for(variant)
        previous = owner.get(submission["id"])
        if previous is not None:
            updates[previous["id"]] = {"submission_id": None, "status": "review", "warning": DUPLICATE_WARNING.format(code=previous["code"])}
        owner[submission["id"]] = sheet
        submission["answers"] = sheet["reviewed_answers"] or clean(sheet["read_answers"])
        if variant["first_name"] is None:
            submission.update({name: sheet[name if name != "row_id" else "student_row_id"] for name in STUDENT_FIELDS})
        else:
            submission.update({"row_id": variant["row_id"], "student_match": "personal", "match_margin": None, "new_student": None, "student_update": None})
        status = sheet["status"]
        if reviewed and status in ("ok", "review"):
            status = "reviewed"
        updates[sheet["id"]] = {"submission_id": submission["id"], "status": status, "warning": None}
    return {"variants": variants, "submissions": submissions, "sheets": updates}


def upgrade():
    op.create_table("exam_variants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_variants_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.Integer(), nullable=True),
        sa.Column("row_id", sa.String(36), sa.ForeignKey("student_rows.id", name="fk_exam_variants_row_id_student_rows", ondelete="SET NULL"), nullable=True),
        sa.Column("matricola", sa.String(64, collation="utf8mb4_bin"), nullable=True),
        sa.Column("first_name", sa.String(200), nullable=True),
        sa.Column("last_name", sa.String(200), nullable=True),
        sa.Column("layout", sa.JSON(), nullable=False),
        sa.Column("bubbles", sa.JSON(), nullable=True),
        sa.Column("printed_at", PRECISE, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("exam_id", "code", name="uq_exam_variants_exam_code"),
        **OPTIONS)
    op.create_index("ix_exam_variants_exam_id", "exam_variants", ["exam_id"])
    op.create_index("ix_exam_variants_row_id", "exam_variants", ["row_id"])
    op.create_table("exam_submissions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_submissions_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", sa.String(36), sa.ForeignKey("exam_variants.id", name="fk_exam_submissions_variant_id_exam_variants", ondelete="CASCADE"), nullable=False),
        sa.Column("row_id", sa.String(36), sa.ForeignKey("student_rows.id", name="fk_exam_submissions_row_id_student_rows", ondelete="SET NULL"), nullable=True),
        sa.Column("student_match", sa.String(16), nullable=True),
        sa.Column("match_margin", sa.Float(), nullable=True),
        sa.Column("new_student", sa.JSON(), nullable=True),
        sa.Column("student_update", sa.JSON(), nullable=True),
        sa.Column("answers", sa.String(200), nullable=True),
        sa.Column("points", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        **OPTIONS)
    op.create_index("ix_exam_submissions_exam_id", "exam_submissions", ["exam_id"])
    op.create_index("ix_exam_submissions_variant_id", "exam_submissions", ["variant_id"])
    op.create_index("ix_exam_submissions_row_id", "exam_submissions", ["row_id"])
    op.add_column("exam_scan_sheets", sa.Column("submission_id", sa.String(36), nullable=True))
    op.create_index("ix_exam_scan_sheets_submission_id", "exam_scan_sheets", ["submission_id"])
    op.create_foreign_key("fk_exam_scan_sheets_submission_id_exam_submissions", "exam_scan_sheets", "exam_submissions",
                          ["submission_id"], ["id"], ondelete="SET NULL")

    bind = op.get_bind()
    rows = lambda query: [dict(row._mapping) for row in bind.execute(sa.text(query))]
    codes = rows("SELECT id, exam_id, code, row_id, matricola, first_name, last_name, layout, created_at FROM exam_codes")
    for code in codes:
        code["layout"] = loaded(code["layout"])
    prints = rows("SELECT id, exam_id, created_at, code_ids, layout FROM exam_prints")
    for record in prints:
        record["code_ids"], record["layout"] = loaded(record["code_ids"]), loaded(record["layout"])
    scans = rows("SELECT id, exam_id, created_at FROM exam_scans")
    sheets = rows("SELECT id, scan_id, page, code, status, read_answers, reviewed_answers, student_row_id, student_match,"
                  " match_margin, new_student, student_update, warnings FROM exam_scan_sheets")
    for sheet in sheets:
        for name in ("new_student", "student_update", "warnings"):
            sheet[name] = loaded(sheet[name])
    result = plan(codes, prints, scans, sheets)

    variants = sa.table("exam_variants", *(sa.column(name) for name in ("id", "exam_id", "code", "row_id", "matricola", "first_name", "last_name", "created_at", "printed_at")),
                        sa.column("layout", sa.JSON()), sa.column("bubbles", sa.JSON()))
    submissions = sa.table("exam_submissions", *(sa.column(name) for name in ("id", "exam_id", "variant_id", "row_id", "student_match", "match_margin", "answers", "created_at", "updated_at")),
                           sa.column("new_student", sa.JSON()), sa.column("student_update", sa.JSON()), sa.column("points", sa.JSON()))
    if result["variants"]:
        op.bulk_insert(variants, result["variants"])
    if result["submissions"]:
        op.bulk_insert(submissions, result["submissions"])
    sheet_table = sa.table("exam_scan_sheets", sa.column("id"), sa.column("submission_id"), sa.column("status"), sa.column("warnings", sa.JSON()))
    warnings = {sheet["id"]: sheet["warnings"] or [] for sheet in sheets}
    for sheet_id, update in result["sheets"].items():
        values = {"submission_id": update["submission_id"], "status": update["status"]}
        if update["warning"]:
            values["warnings"] = [*warnings[sheet_id], update["warning"]]
        bind.execute(sheet_table.update().where(sheet_table.c.id == sheet_id).values(**values))

    op.drop_constraint("fk_exam_scan_sheets_student_row_id_student_rows", "exam_scan_sheets", type_="foreignkey")
    op.drop_index("ix_exam_scan_sheets_student_row_id", "exam_scan_sheets")
    for name in ("student_row_id", "student_match", "match_margin", "new_student", "student_update", "reviewed_answers"):
        op.drop_column("exam_scan_sheets", name)
    op.drop_constraint("fk_exam_scans_print_id_exam_prints", "exam_scans", type_="foreignkey")
    op.drop_column("exam_scans", "print_id")
    op.drop_table("exam_prints")
    op.drop_table("exam_codes")


def downgrade():
    """Ripristina codici, stampe e studenti dei fogli dai dati nuovi. Le varianti senza codice e gli
    elaborati senza foglio (inseriti a mano) non hanno un corrispondente e si perdono."""
    op.create_table("exam_codes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_codes_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.Integer(), nullable=False),
        sa.Column("row_id", sa.String(36), sa.ForeignKey("student_rows.id", name="fk_exam_codes_row_id_student_rows", ondelete="SET NULL"), nullable=True),
        sa.Column("matricola", sa.String(64, collation="utf8mb4_bin"), nullable=True),
        sa.Column("first_name", sa.String(200), nullable=True),
        sa.Column("last_name", sa.String(200), nullable=True),
        sa.Column("layout", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("exam_id", "code", name="uq_exam_codes_exam_code"),
        **OPTIONS)
    op.create_index("ix_exam_codes_exam_id", "exam_codes", ["exam_id"])
    op.create_index("ix_exam_codes_row_id", "exam_codes", ["row_id"])
    op.create_table("exam_prints",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exam_id", sa.String(36), sa.ForeignKey("exams.id", name="fk_exam_prints_exam_id_exams", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", PRECISE, nullable=False),
        sa.Column("code_ids", sa.JSON(), nullable=False),
        sa.Column("layout", sa.JSON(), nullable=False),
        **OPTIONS)
    op.create_index("ix_exam_prints_exam_id", "exam_prints", ["exam_id"])
    op.add_column("exam_scans", sa.Column("print_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_exam_scans_print_id_exam_prints", "exam_scans", "exam_prints", ["print_id"], ["id"], ondelete="SET NULL")
    op.add_column("exam_scan_sheets", sa.Column("reviewed_answers", sa.String(200), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("student_update", sa.JSON(), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("new_student", sa.JSON(), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("match_margin", sa.Float(), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("student_match", sa.String(16), nullable=True))
    op.add_column("exam_scan_sheets", sa.Column("student_row_id", sa.String(36), nullable=True))
    op.create_index("ix_exam_scan_sheets_student_row_id", "exam_scan_sheets", ["student_row_id"])
    op.create_foreign_key("fk_exam_scan_sheets_student_row_id_student_rows", "exam_scan_sheets", "student_rows", ["student_row_id"], ["id"], ondelete="SET NULL")

    bind = op.get_bind()
    bind.execute(sa.text("INSERT INTO exam_codes (id, exam_id, code, row_id, matricola, first_name, last_name, layout, created_at)"
                         " SELECT id, exam_id, code, row_id, matricola, first_name, last_name, layout, created_at FROM exam_variants WHERE code IS NOT NULL"))
    printed: dict[str, dict] = {}
    for row in bind.execute(sa.text("SELECT id, exam_id, code, bubbles, printed_at FROM exam_variants WHERE code IS NOT NULL AND bubbles IS NOT NULL")):
        record = printed.setdefault(row.exam_id, {"id": str(uuid4()), "exam_id": row.exam_id, "created_at": row.printed_at, "code_ids": [], "layout": {}})
        record["code_ids"].append(row.id)
        record["layout"][str(row.code)] = loaded(row.bubbles)
        record["created_at"] = max(record["created_at"], row.printed_at)
    if printed:
        op.bulk_insert(sa.table("exam_prints", sa.column("id"), sa.column("exam_id"), sa.column("created_at"),
                                sa.column("code_ids", sa.JSON()), sa.column("layout", sa.JSON())), list(printed.values()))
    bind.execute(sa.text(
        "UPDATE exam_scan_sheets s JOIN exam_submissions e ON e.id = s.submission_id JOIN exam_variants v ON v.id = e.variant_id"
        " SET s.reviewed_answers = CASE WHEN s.status = 'reviewed' THEN e.answers ELSE NULL END,"
        " s.student_row_id = CASE WHEN v.first_name IS NULL THEN e.row_id ELSE NULL END,"
        " s.student_match = CASE WHEN v.first_name IS NULL THEN e.student_match ELSE NULL END,"
        " s.match_margin = e.match_margin, s.new_student = e.new_student, s.student_update = e.student_update"))
    bind.execute(sa.text("UPDATE exam_scan_sheets SET status = 'review' WHERE status = 'discarded'"))

    op.drop_constraint("fk_exam_scan_sheets_submission_id_exam_submissions", "exam_scan_sheets", type_="foreignkey")
    op.drop_index("ix_exam_scan_sheets_submission_id", "exam_scan_sheets")
    op.drop_column("exam_scan_sheets", "submission_id")
    op.drop_table("exam_submissions")
    op.drop_table("exam_variants")
