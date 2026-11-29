"""Resiliência: fallback técnico, modelo fraco, timeout e falha no meio do stream."""

from .conftest import TICKET, calls, fail, read_sse, timed, wait_report

MAX_ATTEMPTS = 3   # por destino: 1 + 2 retries (declarado no README)


def test_f1_primario_em_500_usa_o_large_do_outro_provider(client, admin):
    fail(admin, "openai", "error_500")
    r = client.post("/tickets/classification", json=TICKET)
    assert r.status_code == 200
    assert r.json()["category"] == "delivery"
    attempts = [(c["model"], c["status"]) for c in calls(admin, "classify")]
    assert attempts == [("gpt-fake-large", 500)] * MAX_ATTEMPTS + [("claude-fake-large", 200)]


def test_f2_primario_em_500_usa_o_large_do_outro_provider(client, admin):
    fail(admin, "anthropic", "error_500")
    status, events, _ = read_sse(client, TICKET)
    assert status == 200
    assert events[-1][0] == "end"
    attempts = [(c["model"], c["status"]) for c in calls(admin, "suggest")]
    assert attempts == [("claude-fake-large", 500)] * MAX_ATTEMPTS + [("gpt-fake-large", 200)]


def test_f1_primario_travado_responde_em_ate_15s(client, admin):
    fail(admin, "openai", "timeout")
    r, elapsed = timed(lambda: client.post("/tickets/classification", json=TICKET))
    assert r.status_code == 200
    assert elapsed <= 15


def test_f1_dois_providers_travados_erro_explicito_em_ate_15s(client, admin):
    fail(admin, "openai", "timeout")
    fail(admin, "anthropic", "timeout")
    r, elapsed = timed(lambda: client.post("/tickets/classification", json=TICKET))
    assert r.status_code == 503
    assert "tempo limite" in r.json()["detail"]
    assert elapsed <= 15


def test_f2_falha_no_meio_do_stream_vira_evento_error(client, admin):
    fail(admin, "anthropic", "midstream_error")
    status, events, _ = read_sse(client, TICKET)
    assert status == 200
    assert any(e[0] == "message" for e in events)
    assert events[-1][:2] == ("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})


def large_down(admin):
    fail(admin, "openai", "error_500", "gpt-fake-large")
    fail(admin, "anthropic", "error_500", "claude-fake-large")


def test_sem_large_f1_responde_com_mini(client, admin):
    large_down(admin)
    r = client.post("/tickets/classification", json=TICKET)
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}
    assert calls(admin, "classify")[-1]["model"] == "gpt-fake-mini"


def test_sem_large_f2_responde_com_mini(client, admin):
    large_down(admin)
    status, events, _ = read_sse(client, TICKET)
    assert status == 200
    assert events[-1][0] == "end"
    assert calls(admin, "suggest")[-1]["model"] == "claude-fake-mini"


def test_sem_large_f3_conclui_com_mini(client, admin):
    large_down(admin)
    _, status, _ = wait_report(client, {"start": "2026-08-01", "end": "2026-08-01"})
    assert status.status_code == 303
    assert client.get(status.headers["location"]).json()["total_tickets"] == 137
    assert calls(admin, "topics")[-1]["model"] == "claude-fake-mini"


def test_sem_large_f4_falha_explicitamente(client, admin):
    large_down(admin)
    r = client.post("/tickets/extraction", json=TICKET)
    assert r.status_code == 503
    assert "order-extraction" in r.json()["detail"]
    assert not any("mini" in c["model"] for c in calls(admin, "extract"))


def test_f3_providers_fora_chega_a_failed_em_ate_60s(client, admin):
    fail(admin, "openai", "error_500")
    fail(admin, "anthropic", "error_500")
    _, status, elapsed = wait_report(client, {"start": "2026-08-01", "end": "2026-08-31"}, deadline_s=60)
    assert status.status_code == 200
    assert status.json()["state"] == "failed"
    assert status.json()["reason"]
    assert elapsed <= 60
