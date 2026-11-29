"""Governança: recusas por orçamento e por limite de requisições acontecem no gateway, antes
do provider (o número de chamadas em /admin/calls não aumenta)."""

import httpx

from .conftest import GATEWAY_URL, calls


def ask(key: str) -> httpx.Response:
    return httpx.post(f"{GATEWAY_URL}/chat/completions", timeout=30,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"model": "ticket-classification",
                            "messages": [{"role": "user", "content": "TASK: classify\nPedido não chegou"}]})


def refused_until(key: str, kind: str, admin, tries: int) -> None:
    for _ in range(tries):
        before = len(calls(admin, "classify"))
        r = ask(key)
        if r.status_code == 429:
            assert kind in r.text
            assert len(calls(admin, "classify")) == before, "a requisição recusada chegou ao provider"
            return
        assert r.status_code == 200
    raise AssertionError(f"nenhuma recusa por {kind} em {tries} tentativas")


def test_recusa_por_orcamento(admin):
    refused_until("sk-roteiro-orcamento-0001", "budget", admin, tries=3)


def test_recusa_por_limite_de_requisicoes(admin):
    refused_until("sk-roteiro-limite-0001", "Rate limit", admin, tries=4)


def test_chave_da_app_nao_acessa_destinos_internos():
    r = httpx.post(f"{GATEWAY_URL}/chat/completions", timeout=30,
                   headers={"Authorization": "Bearer sk-helpdesk-app-0001"},
                   json={"model": "ticket-classification.weak",
                         "messages": [{"role": "user", "content": "TASK: classify\nx"}]})
    assert r.status_code in {401, 403}
