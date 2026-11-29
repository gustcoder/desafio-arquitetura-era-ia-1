"""F3 — POST /reports/topics (v1: síncrono).

Usa um período de dois dias (274 tickets, dois lotes de 150), que cabe nos 30 s da borda
e fixa como os lotes são somados. O mês inteiro não cabe na v1: é a dor 1 do diagnóstico.
"""

from .conftest import golden


def test_relatorio_de_dois_dias(client):
    r = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-02"})
    assert r.status_code == 200
    body = r.json()
    assert body["total_tickets"] == 274
    assert sum(t["count"] for t in body["topics"]) == 274
    golden("report_2026-08-01_2026-08-02", body)


def test_periodo_sem_tickets(client):
    r = client.post("/reports/topics", json={"start": "2025-01-01", "end": "2025-01-31"})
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
