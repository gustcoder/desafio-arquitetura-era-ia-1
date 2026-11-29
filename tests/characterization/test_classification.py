"""F1 — POST /tickets/classification."""

import pytest

from .conftest import TICKETS, golden

IDS = ["TK-00001", "TK-00002", "TK-00003", "TK-00004", "TK-00011", "TK-00012", "TK-00015", "TK-00024"]


@pytest.mark.parametrize("ticket_id", IDS)
def test_classifica_ticket(client, ticket_id):
    r = client.post("/tickets/classification", json={"ticket_id": ticket_id, "text": TICKETS[ticket_id]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    golden(f"classification_{ticket_id}", r.json())


def test_exemplo_do_enunciado(client):
    r = client.post("/tickets/classification", json={
        "ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}


@pytest.mark.parametrize("body", [{"ticket_id": "TK-1"}, {"ticket_id": "", "text": "x"}, {"text": "x"}])
def test_entrada_invalida(client, body):
    r = client.post("/tickets/classification", json=body)
    assert r.status_code == 422
    assert r.json()["detail"][0]["type"] in {"missing", "string_too_short"}
