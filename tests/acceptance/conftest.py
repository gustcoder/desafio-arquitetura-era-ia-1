"""Suíte de aceitação da main: percorre os critérios de aceite pela borda, provocando falhas
pelo provider simulado e conferindo o efeito em /admin/calls.

Roda contra o compose no ar. EDGE_URL, PROVIDER_URL e GATEWAY_URL podem ser trocadas.
"""

import json
import os
import time

import httpx
import pytest

EDGE_URL = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:4000")

TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}


@pytest.fixture(scope="session")
def admin():
    with httpx.Client(base_url=PROVIDER_URL, timeout=10) as c:
        yield c


@pytest.fixture(autouse=True)
def provider_normal(admin):
    admin.post("/admin/reset").raise_for_status()
    yield
    admin.post("/admin/reset").raise_for_status()


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=EDGE_URL, timeout=120) as c:
        yield c


def fail(admin, provider: str, mode: str, model: str | None = None) -> None:
    body = {"provider": provider, "mode": mode}
    if model:
        body["model"] = model
    admin.post("/admin/failures", json=body).raise_for_status()


def calls(admin, task: str | None = None) -> list[dict]:
    """Chamadas registradas no provider, da mais antiga para a mais recente.

    `task` filtra por tarefa: um relatório pedido por outro teste pode continuar chamando o
    provider em segundo plano.
    """
    registered = reversed(admin.get("/admin/calls", params={"last": 5000}).json())
    return [c for c in registered if task is None or c["task"] == task]


def timed(fn):
    start = time.monotonic()
    result = fn()
    return result, time.monotonic() - start


def read_sse(client, body) -> tuple[int, list[tuple[str, dict, float]], float]:
    """(status, [(evento, dados, segundos desde o envio)], tempo total)."""
    start = time.monotonic()
    events, event = [], "message"
    with client.stream("POST", "/tickets/reply-suggestion", json=body) as r:
        status = r.status_code
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                events.append((event, json.loads(line[len("data: "):]), time.monotonic() - start))
                event = "message"
    return status, events, time.monotonic() - start


def wait_report(client, period: dict, deadline_s: float = 180):
    """Pede o relatório e acompanha o status. Devolve (resposta do POST, último status, segundos)."""
    start = time.monotonic()
    accepted = client.post("/reports/topics", json=period)
    assert accepted.status_code == 202, accepted.text
    status_url = accepted.headers["location"]
    while time.monotonic() - start < deadline_s:
        status = client.get(status_url)
        if status.status_code == 303 or status.json().get("state") == "failed":
            return accepted, status, time.monotonic() - start
        time.sleep(1)
    raise AssertionError("relatório não chegou a done nem a failed a tempo")
