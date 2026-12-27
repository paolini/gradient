"""Che cosa si può chiedere a GraphQL senza aver fatto l'accesso: soltanto il campo public.

La regola è chiusa: un campo aggiunto allo schema resta riservato finché non sta sotto public."""
from graphql import DocumentNode, FieldNode, GraphQLError, OperationDefinitionNode, OperationType, parse
from starlette.requests import Request

PUBLIC_FIELD = "public"
# Chiunque può inviare queste richieste: bastano per le pagine del portale e impediscono query enormi.
MAX_BODY_BYTES = 4000
MAX_TOKENS = 100


def only_public(document: DocumentNode) -> bool:
    """Una sola query, senza frammenti con nome, che chiede soltanto il campo public, una volta."""
    if len(document.definitions) != 1:
        return False
    operation = document.definitions[0]
    if not isinstance(operation, OperationDefinitionNode) or operation.operation != OperationType.QUERY:
        return False
    selections = operation.selection_set.selections
    return len(selections) == 1 and isinstance(selections[0], FieldNode) and selections[0].name.value == PUBLIC_FIELD


async def is_public_request(request: Request) -> bool:
    if request.method != "POST":
        return False
    length = request.headers.get("content-length", "")
    if not (length.isascii() and length.isdigit() and int(length) <= MAX_BODY_BYTES):
        return False
    try:
        body = await request.json()
        query = body.get("query") if isinstance(body, dict) else None
        return isinstance(query, str) and only_public(parse(query, max_tokens=MAX_TOKENS))
    except (ValueError, RecursionError, GraphQLError):
        return False


async def allow_public(request: Request) -> None:
    """Dipendenza da risolvere prima di require_user, che altrimenti rifiuta chi non ha fatto l'accesso."""
    request.state.allow_anonymous = await is_public_request(request)
