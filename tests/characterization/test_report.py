"""F3 — POST /reports/topics.

Na main a F3 passou a Asynchronous Request-Reply (ADR 0003): 202 + polling do status + 303
para o resultado. O relatório obtido é exatamente o fixado na v1-coupled.
"""

import time

from .conftest import golden


def wait_report(client, body, deadline_s=120):
    r = client.post("/reports/topics", json=body)
    assert r.status_code == 202
    status_url = r.headers["location"]
    assert int(r.headers["retry-after"]) > 0
    start = time.monotonic()
    while time.monotonic() - start < deadline_s:
        s = client.get(status_url)
        if s.status_code == 303:
            return client.get(s.headers["location"])
        assert s.status_code == 200
        assert s.json()["state"] in {"pending", "running"}, s.json()
        time.sleep(1)
    raise AssertionError("relatório não ficou pronto a tempo")


def test_relatorio_de_dois_dias(client):
    r = wait_report(client, {"start": "2026-08-01", "end": "2026-08-02"})
    assert r.status_code == 200
    body = r.json()
    assert body["total_tickets"] == 274
    assert sum(t["count"] for t in body["topics"]) == 274
    golden("report_2026-08-01_2026-08-02", body)


def test_periodo_sem_tickets(client):
    r = wait_report(client, {"start": "2025-01-01", "end": "2025-01-31"})
    assert r.status_code == 200
    assert r.json() == {"start": "2025-01-01", "end": "2025-01-31", "total_tickets": 0, "topics": []}


def test_data_inicial_posterior_a_final(client):
    r = client.post("/reports/topics", json={"start": "2026-08-10", "end": "2026-08-01"})
    assert r.status_code == 422
    assert r.json() == {"detail": "A data inicial é posterior à data final"}


def test_data_em_formato_invalido(client):
    r = client.post("/reports/topics", json={"start": "01/08/2026", "end": "2026-08-31"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "start"]
