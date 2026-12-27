"""Senza accesso GraphQL risponde soltanto al campo public; non serve il database."""
import asyncio

import pytest
from fastapi.testclient import TestClient
from graphql import parse

from gradient.app import create_app
from gradient.config import Settings
from gradient.public_access import only_public
from gradient.schema import schema

PUBLIC = "{ public { __typename } }"
RESERVED = [
    "{ me { id } }",
    "{ courses { id } }",
    "{ public { __typename } me { id } }",
    "{ public: me { id } }",
    "{ public: courses { id } }",
    "{ a: public { __typename } b: public { __typename } }",
    "{ ... { me { id } } }",
    "{ ... on Query { public { __typename } me { id } } }",
    "query { ...F } fragment F on Query { me { id } }",
    "{ public { __typename } } fragment F on Query { me { id } }",
    "query A { public { __typename } } query B { me { id } }",
    "mutation { deleteCourse(id: \"x\") { errors { code } } }",
    "mutation { public: deleteCourse(id: \"x\") { errors { code } } }",
    "{ __schema { types { name } } }",
    "{ __type(name: \"Course\") { name } }",
]


@pytest.fixture
def client():
    with TestClient(create_app(Settings(_env_file=None, db_password="unused")), headers={"X-Gradient-Request": "1"}) as client:
        yield client


def test_public_field_without_login(client):
    result = client.post("/graphql", json={"query": PUBLIC})
    assert result.status_code == 200 and result.json() == {"data": {"public": {"__typename": "Public"}}}
    # Anche rinominato resta lo stesso campo.
    assert client.post("/graphql", json={"query": "{ x: public { __typename } }"}).status_code == 200
    assert client.post("/graphql", json={"query": PUBLIC}, headers={"X-Gradient-Request": "0"}).status_code == 403
    assert client.post("/graphql", json={"query": PUBLIC}, headers={"Origin": "https://example.invalid"}).status_code == 403


@pytest.mark.parametrize("query", RESERVED)
def test_everything_else_needs_login(client, query):
    assert client.post("/graphql", json={"query": query}).status_code == 401
    assert not only_public(parse(query))
    # Lo schema rifiuta anche da solo, se la richiesta superasse l'endpoint.
    result = asyncio.run(schema.execute(query, context_value={"store": None, "user": None, "api_token": None}))
    assert result.data is None and result.errors


def test_schema_blocks_before_execution():
    result = asyncio.run(schema.execute("{ courses { id } }", context_value={"store": None, "user": None, "api_token": None}))
    assert result.errors[0].extensions == {"code": "UNAUTHENTICATED"}


def test_unusual_requests_need_login(client):
    json = {"Content-Type": "application/json"}
    for content in (b"", b"{", b"[]", b"null", b'{"query": 1}', b'{"query": "{"}', b'[{"query": "{ public { __typename } }"}]', b"\xff"):
        assert client.post("/graphql", content=content, headers=json).status_code == 401, content
    many = "{ public { " + " ".join(f"a{index}: __typename" for index in range(60)) + " } }"
    assert client.post("/graphql", json={"query": many}).status_code == 401
    assert client.post("/graphql", json={"query": PUBLIC, "variables": {"x": "y" * 5000}}).status_code == 401
    assert client.post("/graphql", content=iter([b'{"query": "{ public { __typename } }"}']), headers=json).status_code == 401
    assert client.get("/graphql", params={"query": PUBLIC}).status_code == 401
    # Un token API sbagliato non diventa una richiesta anonima.
    assert client.post("/graphql", json={"query": PUBLIC}, headers={"Authorization": "Bearer gradient_sbagliato" + "x" * 200}).status_code == 401


def test_public_types_do_not_reach_reserved_types():
    """Dal campo public si raggiungono soltanto tipi propri e scalari."""
    seen, queue = set(), ["Public"]
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        for field in getattr(schema._schema.type_map[name], "fields", {}).values():
            kind = field.type
            while hasattr(kind, "of_type"):
                kind = kind.of_type
            queue.append(kind.name)
    assert seen == {"Public", "PublicCourseSummary", "PublicCourse", "PublicTable", "PublicExam", "PublicExamPage", "ID", "String", "Date"}
