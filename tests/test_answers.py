"""Pagina pubblica delle risposte giuste, senza database: lo Store è sostituito."""
import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient

from gradient.app import create_app
from gradient.services import PublicAnswers, Store


@pytest.fixture
def client(monkeypatch):
    calls = []

    async def fake(self, token, code):
        calls.append((token, code))
        if token != "bafimoreku":
            return None
        key = {101: "BDA", 102: ""}.get(code) if code is not None else None
        return PublicAnswers("Analisi <1>", "2026/27", "Scritto", date(2027, 1, 20), code, key)

    monkeypatch.setattr(Store, "public_answers", fake)
    with TestClient(create_app()) as test_client:
        test_client.calls = calls
        yield test_client


def test_key_without_login(client):
    page = client.get("/r/bafimoreku", params={"codice": " 101 "})
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store" and "noindex" in page.headers["x-robots-tag"]
    # Corso nella barra, senza link perché potrebbe non essere pubblicato; anno e data accanto al titolo.
    assert "<li><span>Analisi &lt;1&gt;</span></li>" in page.text and "2026/27 · 20.1.2027" in page.text
    assert "<th>1</th><th>2</th><th>3</th>" in page.text and "<td>B</td><td>D</td><td>A</td>" in page.text
    assert client.calls[-1] == ("bafimoreku", 101)


def test_messages(client):
    assert "non esiste" in client.get("/r/bafimoreku", params={"codice": "999"}).text
    assert "risposta multipla" in client.get("/r/bafimoreku", params={"codice": "102"}).text
    invalid = client.get("/r/bafimoreku", params={"codice": "1e3"})
    assert "è un numero" in invalid.text and client.calls[-1] == ("bafimoreku", None)
    assert "<table>" not in client.get("/r/bafimoreku").text
    assert client.get("/r/zuzuzuzuzu", params={"codice": "101"}).status_code == 404


def test_malformed_token_needs_no_database():
    store = Store.__new__(Store)
    for token in ("", "ABC234", "ab-234", "babababa", "babababababa", "cacacacaca", "bababa-aba"):
        assert asyncio.run(store.public_answers(token, 101)) is None
