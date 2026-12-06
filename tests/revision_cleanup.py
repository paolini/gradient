"""Pulizia dei dati di prova: l'applicazione non elimina mai le revisioni, i test sì."""
from sqlalchemy import delete, select, update

from gradient.models import Container, Revision


async def delete_user_exercises(session, user_ids):
    """Elimina contenitori personali (con i riferimenti) e revisioni degli utenti indicati.

    Va eseguita dopo l'eliminazione dei corsi, che rimuove gli esercizi dei compiti."""
    await session.execute(delete(Container).where(Container.user_id.in_(user_ids)))
    await session.execute(update(Revision).where(Revision.parent_id.in_(select(Revision.id).where(Revision.author_id.in_(user_ids)))).values(parent_id=None)
                          .execution_options(synchronize_session=False))
    await session.execute(delete(Revision).where(Revision.author_id.in_(user_ids)).execution_options(synchronize_session=False))
