"""F2 — POST /tickets/reply-suggestion.

Na main a F2 passou a streaming (ADR 0003): o contrato mudou de forma, não de conteúdo.
O texto montado a partir dos trechos é exatamente o `suggestion` fixado na v1-coupled.
"""

import json

from .conftest import TICKETS, golden


def read_sse(response) -> list[tuple[str, dict]]:
    events, event = [], "message"
    for line in response.iter_lines():
        if line.startswith("event: "):
            event = line[len("event: "):]
        elif line.startswith("data: "):
            events.append((event, json.loads(line[len("data: "):])))
            event = "message"
    return events


def test_sugere_resposta(client):
    body = {"ticket_id": "TK-00002", "text": TICKETS["TK-00002"]}
    with client.stream("POST", "/tickets/reply-suggestion", json=body) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = read_sse(r)
    chunks = [data["chunk"] for event, data in events if event == "message"]
    assert len(chunks) > 1
    assert events[-1] == ("end", {"ticket_id": "TK-00002"})
    golden("suggestion_TK-00002", {"ticket_id": "TK-00002", "suggestion": "".join(chunks)})


def test_entrada_invalida(client):
    r = client.post("/tickets/reply-suggestion", json={"text": "Meu pedido não chegou"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "ticket_id"]
