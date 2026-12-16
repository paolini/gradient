"""Avvisi in tempo reale: distributore e stream, senza database."""
import asyncio

from gradient.changes import Broker, client_id
from gradient.events import event_stream


def test_client_id():
    assert client_id("a1b2c3d4-e5f6") == "a1b2c3d4-e5f6"
    assert client_id(None) is None and client_id("corto") is None and client_id("x" * 65) is None and client_id("con spazi qui") is None


def test_broker_skips_origin_and_unsubscribes():
    broker = Broker()
    with broker.subscribe("table:1", "scheda-uno") as first, broker.subscribe("table:1", "scheda-due") as second, \
            broker.subscribe("table:2", None) as other:
        broker.publish({"table:1"}, "scheda-uno")
        assert not first.changed.is_set() and second.changed.is_set() and not other.changed.is_set()
        broker.publish({"table:1"})
        assert first.changed.is_set()
    assert broker.topics == {}


class FakeRequest:
    def __init__(self):
        self.disconnected = False

    async def is_disconnected(self):
        return self.disconnected


def test_event_stream():
    async def scenario():
        broker = Broker()
        request = FakeRequest()
        allowed = [True]

        async def authorized():
            return allowed[0]

        with broker.subscribe("exam:1", None) as subscription:
            stream = event_stream(request, subscription, authorized, heartbeat=0.05, recheck=0.2)
            assert await anext(stream) == "retry: 5000\n\n"
            # Senza cambiamenti, un commento per i proxy.
            assert await anext(stream) == ": attivo\n\n"
            # Più cambiamenti ravvicinati diventano un solo evento.
            broker.publish({"exam:1"})
            broker.publish({"exam:1"})
            assert await anext(stream) == "event: change\ndata: {}\n\n"
            assert await anext(stream) == ": attivo\n\n"
            # Al controllo periodico l'accesso non c'è più: lo stream finisce.
            allowed[0] = False
            chunks = [chunk async for chunk in stream]
            assert all(chunk == ": attivo\n\n" for chunk in chunks)

            stream = event_stream(request, subscription, authorized, heartbeat=0.05)
            await anext(stream)
            request.disconnected = True
            assert [chunk async for chunk in stream] == []

    asyncio.run(scenario())
