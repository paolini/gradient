"""Revisioni degli esercizi: visibilità e relazioni negli alberi, calcolate con query ricorsive.

Un utente vede una revisione se è raggiungibile salendo da un riferimento visibile: un
riferimento di un contenitore a cui accede o un esercizio di un compito che può vedere.
Tutte le letture di revisioni devono passare da visible_revisions, così ciò che non è
visibile non trapela, nemmeno nei conteggi."""
from sqlalchemy import literal, or_, select, union

from gradient.models import Container, ContainerRef, CourseTeacher, Exam, ExamExercise, Revision

PERSONAL, COURSE, PUBLIC = "personal", "course", "public"


def teaching_courses(user_id: str | None):
    """Corsi di cui l'utente è docente, che danno accesso agli esercizi del corso e dei suoi compiti."""
    return select(CourseTeacher.course_id).where(CourseTeacher.user_id == user_id)


def accessible_containers(user_id: str | None):
    """Contenitori a cui l'utente accede: il proprio personale e quelli dei corsi in cui insegna.
    Il contenitore pubblico non è ancora in uso."""
    return select(Container.id).where(or_(
        (Container.kind == PERSONAL) & (Container.user_id == user_id),
        (Container.kind == COURSE) & Container.course_id.in_(teaching_courses(user_id)),
    ))


def visible_revisions(user_id: str | None):
    """CTE con la colonna id delle revisioni visibili all'utente."""
    starts = union(
        select(ContainerRef.revision_id.label("id")).where(ContainerRef.container_id.in_(accessible_containers(user_id))),
        select(ExamExercise.revision_id.label("id")).join(Exam, Exam.id == ExamExercise.exam_id).where(Exam.course_id.in_(teaching_courses(user_id))),
    ).subquery("starts")
    seeds = select(starts.c.id).cte("visible_revisions", recursive=True)
    parents = select(Revision.parent_id.label("id")).join(seeds, Revision.id == seeds.c.id).where(Revision.parent_id.is_not(None))
    return seeds.union(parents)


def descendants(revision_id: str):
    """CTE con le discendenti della revisione, esclusa la revisione stessa; da filtrare per visibilità."""
    tree = select(Revision.id).where(Revision.parent_id == revision_id).cte("descendants", recursive=True)
    return tree.union_all(select(Revision.id).join(tree, Revision.parent_id == tree.c.id))


def ancestors(revision_id: str):
    """CTE con la revisione e tutti i suoi antenati (sempre visibili se lo è la revisione)."""
    chain = select(Revision.id, Revision.parent_id).where(Revision.id == revision_id).cte("ancestors", recursive=True)
    return chain.union_all(select(Revision.id, Revision.parent_id).join(chain, Revision.id == chain.c.parent_id))


async def roots(session, revision_ids: set[str]) -> dict[str, str]:
    """Radice dell'albero di ciascuna revisione."""
    if not revision_ids:
        return {}
    up = select(Revision.id.label("start"), Revision.id, Revision.parent_id).where(Revision.id.in_(revision_ids)).cte("up", recursive=True)
    up = up.union_all(select(up.c.start, Revision.id, Revision.parent_id).join(up, Revision.id == up.c.parent_id))
    return {start: root for start, root in await session.execute(select(up.c.start, up.c.id).where(up.c.parent_id.is_(None)))}


async def is_visible(session, user_id: str | None, revision_id: str) -> bool:
    visible = visible_revisions(user_id)
    return bool(await session.scalar(select(literal(1)).select_from(visible).where(visible.c.id == revision_id).limit(1)))


def same_content(revision: Revision, kind: str, title: str, points, variants: list[dict]) -> bool:
    """Vero se salvare questi dati non cambierebbe la revisione: in tal caso non se ne crea una nuova."""
    def normalized(items):
        return [(item["text"], list(item.get("options") or []), item.get("correct"), item.get("solution") or None) for item in items]
    return (revision.kind, revision.title, revision.points, normalized(revision.variants)) == (kind, title, points, normalized(variants))


def layout_fits(layout: list[dict], exercise_id: str, kind_changed: bool, variants: list[dict]) -> bool:
    """Vero se una variante del compito (layout) resta valida quando l'esercizio exercise_id passa a
    queste varianti: per ogni sua posizione con l'esercizio, il tipo è lo stesso, la variante usata
    esiste ancora e ha lo stesso numero di risposte. Testi e risposta giusta possono cambiare, e si
    possono aggiungere varianti che le varianti del compito già generate non usano."""
    for item in layout:
        if item["exercise"] != exercise_id:
            continue
        if kind_changed or item["variant"] >= len(variants) or len(variants[item["variant"]].get("options") or []) != len(item["options"]):
            return False
    return True
