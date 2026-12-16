"""Avvisi in tempo reale delle modifiche, inviati al browser con Server-Sent Events.

Un avviso dice soltanto che una tabella o un compito è cambiato (argomento `table:{id}` o
`exam:{id}`), senza dati: il client rilegge con le solite query GraphQL, che applicano i controlli
di accesso. Così un avviso non rivela nulla che il destinatario non possa già leggere, e un avviso
perso (riconnessione, scheda nascosta) non lascia dati vecchi, perché alla riconnessione si rilegge.

Gli avvisi si raccolgono e si distribuiscono in gradient/changes.py."""
import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from gradient.auth import require_user
from gradient.changes import HEARTBEAT_SECONDS, RECHECK_SECONDS, Subscription, broker, client_id
from gradient.services import InputError, Store

router = APIRouter()


async def event_stream(request: Request, subscription: Subscription, authorized: Callable[[], Awaitable[bool]],
                       heartbeat: float = HEARTBEAT_SECONDS, recheck: float = RECHECK_SECONDS) -> AsyncIterator[str]:
    """Un evento `change` a ogni cambiamento, un commento ogni `heartbeat` secondi per i proxy, e
    ogni `recheck` secondi un nuovo controllo di sessione e accesso: se non valgono più lo stream
    finisce, e la riconnessione automatica del browser riceve l'errore."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + recheck
    yield "retry: 5000\n\n"
    while True:
        try:
            await asyncio.wait_for(subscription.changed.wait(), timeout=min(heartbeat, max(deadline - loop.time(), 0.01)))
        except TimeoutError:
            pass
        if await request.is_disconnected():
            return
        if loop.time() >= deadline:
            if not await authorized():
                return
            deadline = loop.time() + recheck
        if subscription.changed.is_set():
            subscription.changed.clear()
            yield "event: change\ndata: {}\n\n"
        else:
            yield ": attivo\n\n"


def events_response(request: Request, topic: str, client: str | None, authorized: Callable[[], Awaitable[bool]]):
    async def stream():
        with broker.subscribe(topic, client) as subscription:
            async for chunk in event_stream(request, subscription, authorized):
                yield chunk
    # X-Accel-Buffering: i proxy come nginx non trattengono gli eventi nel buffer.
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def check_event_origin(request: Request):
    # GET senza effetti: basta rifiutare le origini estranee, se il browser le dichiara.
    origin = request.headers.get("origin")
    if origin and origin != request.app.state.settings.auth_base_url.rstrip("/"):
        raise HTTPException(403, "Origine non consentita.")


async def still_allowed(request: Request, check: Callable[[Store], Awaitable[None]]) -> bool:
    try:
        user = await require_user(request)
        await check(Store(request.app.state.store.database, user.id))
    except (HTTPException, InputError):
        return False
    return True


async def open_events(request: Request, user, topic: str, check: Callable[[Store], Awaitable[None]], client: str | None):
    check_event_origin(request)
    try:
        await check(Store(request.app.state.store.database, user.id))
    except InputError as error:
        raise HTTPException(404, str(error)) from None
    return events_response(request, topic, client_id(client), lambda: still_allowed(request, check))


@router.get("/events/tables/{table_id}", include_in_schema=False)
async def table_events(table_id: str, request: Request, client: str | None = None, user=Depends(require_user)):
    """Avvisi delle modifiche a una tabella, per i docenti del corso e gli utenti con cui è condivisa."""
    return await open_events(request, user, f"table:{table_id}", lambda store: store.check_table_access(table_id), client)


@router.get("/events/exams/{exam_id}", include_in_schema=False)
async def exam_events(exam_id: str, request: Request, client: str | None = None, user=Depends(require_user)):
    """Avvisi delle modifiche a un compito (elaborati, varianti, scansioni), per i docenti del corso."""
    return await open_events(request, user, f"exam:{exam_id}", lambda store: store.check_exam_access(exam_id), client)
