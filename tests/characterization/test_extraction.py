"""F4 — POST /tickets/extraction."""

import pytest

from .conftest import TICKETS, golden

# Com e sem número de pedido, com nota fiscal antes do pedido, com e sem produto.
IDS = ["TK-00001", "TK-00002", "TK-00004", "TK-00006", "TK-00007", "TK-00015", "TK-00032"]


@pytest.mark.parametrize("ticket_id", IDS)
def test_extrai_dados_do_pedido(client, ticket_id):
    r = client.post("/tickets/extraction", json={"ticket_id": ticket_id, "text": TICKETS[ticket_id]})
    assert r.status_code == 200
    golden(f"extraction_{ticket_id}", r.json())


def test_nota_fiscal_nao_e_confundida_com_pedido(client):
    r = client.post("/tickets/extraction", json={"ticket_id": "TK-00002", "text": TICKETS["TK-00002"]})
    assert r.json()["order_number"] == "#605065"


def test_entrada_invalida(client):
    r = client.post("/tickets/extraction", json={"ticket_id": "TK-1", "text": ""})
    assert r.status_code == 422
    assert r.json()["detail"][0]["type"] == "string_too_short"
    assert r.json()["detail"][0]["loc"] == ["body", "text"]
