"""F2 — POST /tickets/reply-suggestion (v1: síncrono, resposta JSON com o texto inteiro)."""

from .conftest import TICKETS, golden


def test_sugere_resposta(client):
    r = client.post("/tickets/reply-suggestion", json={"ticket_id": "TK-00002", "text": TICKETS["TK-00002"]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert set(body) == {"ticket_id", "suggestion"}
    golden("suggestion_TK-00002", body)


def test_entrada_invalida(client):
    r = client.post("/tickets/reply-suggestion", json={"text": "Meu pedido não chegou"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "ticket_id"]
