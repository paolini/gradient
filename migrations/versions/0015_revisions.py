"""Revisioni immutabili degli esercizi, contenitori e riferimenti.

Ogni esercizio d'archivio diventa una revisione radice con un riferimento, con lo stesso
identificativo, nel contenitore personale del proprietario. Ogni esercizio di un compito
diventa un riferimento a una revisione: quella d'archivio se il contenuto coincide, una sua
figlia se differisce, una radice se l'esercizio d'archivio non esiste più. L'identificativo
dell'esercizio del compito, usato dai codici, non cambia.

Il downgrade ricostruisce gli esercizi dai riferimenti personali e le copie dei compiti dalle
loro revisioni; la storia delle revisioni precedenti va persa."""
import uuid
from datetime import datetime, UTC
from decimal import Decimal

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}
MOMENT = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def content(kind, title, points, variants) -> tuple:
    """Contenuto confrontabile di un esercizio, indipendente dalla rappresentazione."""
    return (kind or "choice", title, Decimal(points).normalize() if points is not None else None, tuple(
        (variant["text"], tuple(variant.get("options") or ()), variant.get("correct"), variant.get("solution") or None)
        for variant in variants))


def normalized_variants(variants) -> list[dict]:
    return [{"text": variant["text"], "options": list(variant.get("options") or []), "correct": variant.get("correct"),
             "solution": variant.get("solution") or None} for variant in variants]


def plan(exercises: list[dict], exam_exercises: list[dict], new_id=lambda: str(uuid.uuid4()), now=None) -> dict:
    """Calcola, senza accesso al database, i record da creare.

    exercises: id, owner_id, title, kind, points, created_at, updated_at, variants (in ordine).
    exam_exercises: id, source_id, title, kind, points, variants, author_id (proprietario del
    corso, se esiste), created_at (momento da attribuire alla revisione)."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    containers, revisions, refs, exam_revisions = {}, [], [], {}
    archive = {}
    for exercise in exercises:
        container = containers.get(exercise["owner_id"])
        if container is None:
            container = containers[exercise["owner_id"]] = {"id": new_id(), "kind": "personal", "user_id": exercise["owner_id"], "created_at": now}
        root = {"id": new_id(), "parent_id": None, "author_id": exercise["owner_id"], "created_at": exercise["updated_at"],
                "kind": exercise["kind"] or "choice", "title": exercise["title"], "points": exercise["points"],
                "variants": normalized_variants(exercise["variants"])}
        revisions.append(root)
        refs.append({"id": exercise["id"], "container_id": container["id"], "revision_id": root["id"],
                     "created_at": exercise["created_at"], "updated_at": exercise["updated_at"]})
        archive[exercise["id"]] = root
    for item in exam_exercises:
        source = archive.get(item["source_id"]) if item["source_id"] else None
        mine = content(item["kind"], item["title"], item["points"], item["variants"])
        if source is not None and content(source["kind"], source["title"], source["points"], source["variants"]) == mine:
            exam_revisions[item["id"]] = source["id"]
            continue
        copy = {"id": new_id(), "parent_id": source["id"] if source else None, "author_id": item["author_id"],
                "created_at": item["created_at"], "kind": item["kind"] or "choice", "title": item["title"],
                "points": item["points"], "variants": normalized_variants(item["variants"])}
        revisions.append(copy)
        exam_revisions[item["id"]] = copy["id"]
    return {"containers": list(containers.values()), "revisions": revisions, "refs": refs, "exam_revisions": exam_revisions}


def upgrade():
    op.create_table(
        "revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("parent_id", sa.String(36), sa.ForeignKey("revisions.id", name="fk_revisions_parent_id_revisions"), nullable=True),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id", name="fk_revisions_author_id_users", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", MOMENT, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("points", sa.Numeric(10, 4), nullable=True),
        sa.Column("variants", sa.JSON(), nullable=False),
        **OPTIONS)
    op.create_index("ix_revisions_parent_id", "revisions", ["parent_id"])
    op.create_index("ix_revisions_author_id", "revisions", ["author_id"])
    op.create_table(
        "containers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_containers_user_id_users", ondelete="CASCADE"), nullable=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", name="fk_containers_course_id_courses", ondelete="CASCADE"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_containers_user_id"),
        sa.UniqueConstraint("course_id", name="uq_containers_course_id"),
        **OPTIONS)
    op.create_table(
        "container_refs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("container_id", sa.String(36), sa.ForeignKey("containers.id", name="fk_container_refs_container_id_containers", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_id", sa.String(36), sa.ForeignKey("revisions.id", name="fk_container_refs_revision_id_revisions"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        **OPTIONS)
    op.create_index("ix_container_refs_container_id", "container_refs", ["container_id"])
    op.create_index("ix_container_refs_revision_id", "container_refs", ["revision_id"])

    bind = op.get_bind()
    exercises_table = sa.table("exercises", sa.column("id"), sa.column("owner_id"), sa.column("title"), sa.column("kind"),
                               sa.column("points", sa.Numeric(10, 4)), sa.column("created_at"), sa.column("updated_at"))
    variants_table = sa.table("exercise_variants", sa.column("exercise_id"), sa.column("position"), sa.column("text"),
                              sa.column("options", sa.JSON()), sa.column("correct"), sa.column("solution"))
    items_table = sa.table("exam_exercises", sa.column("id"), sa.column("exam_id"), sa.column("source_id"), sa.column("title"),
                           sa.column("kind"), sa.column("points", sa.Numeric(10, 4)), sa.column("variants", sa.JSON()))
    exams_table = sa.table("exams", sa.column("id"), sa.column("course_id"), sa.column("updated_at"))
    courses_table = sa.table("courses", sa.column("id"), sa.column("owner_id"))

    variants: dict[str, list[dict]] = {}
    for row in bind.execute(sa.select(variants_table).order_by(variants_table.c.exercise_id, variants_table.c.position)).mappings():
        variants.setdefault(row["exercise_id"], []).append(dict(row))
    exercises = [{**row, "variants": variants.get(row["id"], [])} for row in bind.execute(sa.select(exercises_table)).mappings()]
    items = [dict(row) for row in bind.execute(
        sa.select(items_table, courses_table.c.owner_id.label("author_id"), exams_table.c.updated_at.label("created_at"))
        .join(exams_table, exams_table.c.id == items_table.c.exam_id)
        .join(courses_table, courses_table.c.id == exams_table.c.course_id)).mappings()]
    result = plan(exercises, items)

    revisions = sa.table("revisions", sa.column("id"), sa.column("parent_id"), sa.column("author_id"), sa.column("created_at"),
                         sa.column("kind"), sa.column("title"), sa.column("points", sa.Numeric(10, 4)), sa.column("variants", sa.JSON()))
    containers = sa.table("containers", sa.column("id"), sa.column("kind"), sa.column("user_id"), sa.column("created_at"))
    refs = sa.table("container_refs", sa.column("id"), sa.column("container_id"), sa.column("revision_id"), sa.column("created_at"), sa.column("updated_at"))
    if result["containers"]:
        bind.execute(containers.insert(), result["containers"])
    # Le radici prima delle figlie, per la chiave esterna parent_id.
    for revision_row in sorted(result["revisions"], key=lambda row: row["parent_id"] is not None):
        bind.execute(revisions.insert().values(**revision_row))
    if result["refs"]:
        bind.execute(refs.insert(), result["refs"])

    op.add_column("exam_exercises", sa.Column("revision_id", sa.String(36), nullable=True))
    items_update = sa.table("exam_exercises", sa.column("id"), sa.column("revision_id"))
    for item_id, revision_id in result["exam_revisions"].items():
        bind.execute(items_update.update().where(items_update.c.id == item_id).values(revision_id=revision_id))
    op.alter_column("exam_exercises", "revision_id", existing_type=sa.String(36), nullable=False)
    op.create_foreign_key("fk_exam_exercises_revision_id_revisions", "exam_exercises", "revisions", ["revision_id"], ["id"])
    op.create_index("ix_exam_exercises_revision_id", "exam_exercises", ["revision_id"])
    op.drop_constraint("fk_exam_exercises_source_id_exercises", "exam_exercises", type_="foreignkey")
    op.drop_index("ix_exam_exercises_source_id", table_name="exam_exercises")
    for column in ("source_id", "title", "kind", "points", "variants"):
        op.drop_column("exam_exercises", column)
    op.drop_table("exercise_variants")
    op.drop_table("exercises")


def downgrade():
    op.create_table(
        "exercises",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", name="fk_exercises_owner_id_users", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(16), server_default="choice", nullable=False),
        sa.Column("points", sa.Numeric(10, 4), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        **OPTIONS)
    op.create_index("ix_exercises_owner_id", "exercises", ["owner_id"])
    op.create_table(
        "exercise_variants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("exercise_id", sa.String(36), sa.ForeignKey("exercises.id", name="fk_exercise_variants_exercise_id_exercises", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("correct", sa.Integer(), nullable=True),
        sa.Column("solution", sa.Text(), nullable=True),
        **OPTIONS)
    op.create_index("ix_exercise_variants_exercise_id", "exercise_variants", ["exercise_id"])
    op.add_column("exam_exercises", sa.Column("source_id", sa.String(36), nullable=True))
    op.add_column("exam_exercises", sa.Column("title", sa.String(200), nullable=True))
    op.add_column("exam_exercises", sa.Column("kind", sa.String(16), server_default="choice", nullable=False))
    op.add_column("exam_exercises", sa.Column("points", sa.Numeric(10, 4), nullable=True))
    op.add_column("exam_exercises", sa.Column("variants", sa.JSON(), nullable=True))

    bind = op.get_bind()
    revisions = sa.table("revisions", sa.column("id"), sa.column("parent_id"), sa.column("kind"), sa.column("title"),
                         sa.column("points", sa.Numeric(10, 4)), sa.column("variants", sa.JSON()))
    containers = sa.table("containers", sa.column("id"), sa.column("kind"), sa.column("user_id"))
    refs = sa.table("container_refs", sa.column("id"), sa.column("container_id"), sa.column("revision_id"), sa.column("created_at"), sa.column("updated_at"))
    content_by_id = {row["id"]: dict(row) for row in bind.execute(sa.select(revisions)).mappings()}
    exercises = sa.table("exercises", sa.column("id"), sa.column("owner_id"), sa.column("title"), sa.column("kind"),
                         sa.column("points", sa.Numeric(10, 4)), sa.column("created_at"), sa.column("updated_at"))
    variants = sa.table("exercise_variants", sa.column("id"), sa.column("exercise_id"), sa.column("position"), sa.column("text"),
                        sa.column("options", sa.JSON()), sa.column("correct"), sa.column("solution"))
    personal = bind.execute(sa.select(refs.c.id, refs.c.revision_id, refs.c.created_at, refs.c.updated_at, containers.c.user_id)
                            .join(containers, containers.c.id == refs.c.container_id).where(containers.c.kind == "personal")).mappings().all()
    by_revision = {}
    for ref in personal:
        revision_row = content_by_id[ref["revision_id"]]
        by_revision.setdefault(ref["revision_id"], ref["id"])
        bind.execute(exercises.insert().values(id=ref["id"], owner_id=ref["user_id"], title=revision_row["title"], kind=revision_row["kind"],
                                               points=revision_row["points"], created_at=ref["created_at"], updated_at=ref["updated_at"]))
        for position, variant in enumerate(revision_row["variants"]):
            bind.execute(variants.insert().values(id=str(uuid.uuid4()), exercise_id=ref["id"], position=position, text=variant["text"],
                                                  options=variant["options"], correct=variant["correct"], solution=variant.get("solution")))
    items = sa.table("exam_exercises", sa.column("id"), sa.column("revision_id"), sa.column("source_id"), sa.column("title"),
                     sa.column("kind"), sa.column("points", sa.Numeric(10, 4)), sa.column("variants", sa.JSON()))
    for item in bind.execute(sa.select(items.c.id, items.c.revision_id)).mappings().all():
        revision_row = content_by_id[item["revision_id"]]
        # Origine: un riferimento personale alla stessa revisione o alla revisione padre.
        source = by_revision.get(revision_row["id"]) or by_revision.get(revision_row["parent_id"])
        bind.execute(items.update().where(items.c.id == item["id"]).values(
            source_id=source, title=revision_row["title"], kind=revision_row["kind"], points=revision_row["points"], variants=revision_row["variants"]))
    op.alter_column("exam_exercises", "title", existing_type=sa.String(200), nullable=False)
    op.alter_column("exam_exercises", "variants", existing_type=sa.JSON(), nullable=False)
    op.create_foreign_key("fk_exam_exercises_source_id_exercises", "exam_exercises", "exercises", ["source_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_exam_exercises_source_id", "exam_exercises", ["source_id"])
    op.drop_constraint("fk_exam_exercises_revision_id_revisions", "exam_exercises", type_="foreignkey")
    op.drop_index("ix_exam_exercises_revision_id", table_name="exam_exercises")
    op.drop_column("exam_exercises", "revision_id")
    op.drop_table("container_refs")
    op.drop_table("containers")
    op.drop_table("revisions")
