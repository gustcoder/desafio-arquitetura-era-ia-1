"""Fluxos de chamada (requisito 6), com o provider no modo normal."""

from .conftest import TICKET, calls, read_sse, timed, wait_report


def test_f1_sincrono_em_ate_3s(client):
    r, elapsed = timed(lambda: client.post("/tickets/classification", json=TICKET))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}
    assert elapsed <= 3


def test_f4_sincrono(client):
    r = client.post("/tickets/extraction", json=TICKET)
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "order_number": "#481516", "product": None}


def test_f2_primeiro_trecho_em_ate_1_5s(client):
    status, events, total = read_sse(client, TICKET)
    assert status == 200
    chunks = [e for e in events if e[0] == "message"]
    first_at = chunks[0][2]
    assert first_at <= 1.5
    assert first_at < total / 2
    assert events[-1][:2] == ("end", {"ticket_id": "TK-00042"})


def test_f3_mes_inteiro_assincrono(client, admin):
    accepted, elapsed = timed(lambda: client.post("/reports/topics",
                                                  json={"start": "2026-08-01", "end": "2026-08-31"}))
    assert accepted.status_code == 202
    assert elapsed <= 1
    assert accepted.headers["location"].startswith("/reports/topics/status/")
    assert int(accepted.headers["retry-after"]) > 0

    _, status, _ = wait_report(client, {"start": "2026-08-01", "end": "2026-08-31"})
    assert status.status_code == 303, status.text
    report = client.get(status.headers["location"])
    assert report.status_code == 200
    assert report.json()["total_tickets"] == 5000
    assert sum(t["count"] for t in report.json()["topics"]) == 5000
    assert any(c["status"] == 200 for c in calls(admin, "topics"))


def test_f3_status_em_andamento(client):
    accepted = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-05"})
    status = client.get(accepted.headers["location"])
    assert status.status_code == 200
    assert status.json()["state"] in {"pending", "running"}


def test_f3_tarefa_inexistente(client):
    assert client.get("/reports/topics/status/naoexiste").status_code == 404
