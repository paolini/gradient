import logging
from contextlib import asynccontextmanager

from anyio import to_thread

import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.exc import SQLAlchemyError

from gradient.auth import router, require_user, check_origin, database_error_handler
from strawberry.fastapi import GraphQLRouter

from gradient.changes import CLIENT_HEADER, client_id
from gradient.config import Settings
from gradient.events import router as events_router
from gradient.database import Database
from gradient.printing import router as printing_router
from gradient.answers import router as answers_router
from gradient.portal import router as portal_router
from gradient.public_access import allow_public
from gradient.table_pdf import router as table_pdf_router
from gradient import scanning
from gradient.schema import schema
from gradient.services import Store
from gradient.typst_render import worker as typst_worker


class GradientGraphQLRouter(GraphQLRouter):
    """GraphiQL invia l'intestazione richiesta da check_origin, introspezione compresa."""

    @property
    def graphql_ide_html(self) -> str:
        return super().graphql_ide_html.replace(
            "const defaultHeaders = {};",
            'const defaultHeaders = {"X-Gradient-Request": "1"};', 1)


class FrontendFiles(StaticFiles):
    """Frontend statico: index.html si riconvalida a ogni visita, così dopo un aggiornamento il
    browser carica subito i nuovi asset, che hanno un hash nel nome e restano in cache."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        database = Database(settings)
        app.state.settings = settings
        app.state.store = Store(database)
        try:
            await scanning.interrupt_pending(database)
        except SQLAlchemyError:
            # Il backend parte anche senza database; le scansioni rimaste a metà si segnalano al prossimo avvio.
            logging.getLogger(__name__).warning("Impossibile verificare le scansioni interrotte: database non raggiungibile.")
        try:
            yield
        finally:
            await scanning.cancel_running()
            await database.close()
            await to_thread.run_sync(typst_worker.close)

    application = FastAPI(title="Gradient", lifespan=lifespan)

    application.add_middleware(SessionMiddleware,
        secret_key=settings.auth_secret.get_secret_value() if settings.auth_secret else secrets.token_urlsafe(32),
        session_cookie="gradient_oauth", max_age=600, same_site="lax",
        https_only=settings.auth_base_url.startswith("https://"))
    application.include_router(router)
    application.add_exception_handler(SQLAlchemyError, database_error_handler)

    async def context(request: Request, _=Depends(allow_public), user=Depends(require_user)):
        # Senza accesso user è None: lo schema ammette soltanto il campo public (PublicOnly).
        api_token = getattr(request.state, "api_token", None)
        if request.method == "POST" and api_token is None:
            check_origin(request)
        client = client_id(request.headers.get(CLIENT_HEADER))
        return {"store": Store(request.app.state.store.database, user.id if user else None, client), "user": user, "api_token": api_token}

    @application.get("/healthz", include_in_schema=False)
    async def health():
        # Liveness del processo: non apre connessioni e non esegue migrazioni.
        return {"status": "ok"}

    application.include_router(printing_router)
    # Pagina pubblica delle risposte giuste: senza login, soltanto se il docente ha attivato il link.
    application.include_router(answers_router)
    # PDF del portale pubblico: senza login, soltanto ciò che i docenti hanno pubblicato.
    application.include_router(portal_router)
    application.include_router(scanning.router)
    application.include_router(events_router)
    application.include_router(table_pdf_router)
    application.include_router(GradientGraphQLRouter(schema, context_getter=context, allow_queries_via_get=False), prefix="/graphql")
    frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if frontend.is_dir():
        # Pagine del portale: le disegna il frontend, con i dati del campo GraphQL public.
        @application.get("/corsi", include_in_schema=False)
        @application.get("/corsi/{path:path}", include_in_schema=False)
        @application.get("/compiti/{path}/testo", include_in_schema=False)
        @application.get("/compiti/{path}/soluzioni", include_in_schema=False)
        async def portal_page(path: str = ""):
            return FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"})

        application.mount("/", FrontendFiles(directory=frontend, html=True), name="frontend")
    return application


app = create_app()
