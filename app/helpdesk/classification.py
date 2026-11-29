import json

from fastapi import HTTPException

from .ports import LLMGateway
from .schemas import Classification, TicketInput

CAPABILITY = "ticket-classification"
# Síncrono (ADR 0003): o cliente espera na tela. Teto de 13 s, que cobre a cadeia inteira do
# gateway (~12 s no pior caso, com os dois providers travados) e fica abaixo dos 15 s exigidos.
TIMEOUT_S = 13
CATEGORIES = {"delivery", "payment", "exchange_return", "product_defect", "other"}
PRIORITIES = {"low", "medium", "high"}


def classify(ticket: TicketInput, gateway: LLMGateway) -> Classification:
    data = json.loads(gateway.complete(CAPABILITY, "classify", ticket.text, TIMEOUT_S))
    if data.get("category") not in CATEGORIES or data.get("priority") not in PRIORITIES:
        raise HTTPException(status_code=502, detail="Classificação fora dos valores permitidos")
    return Classification(ticket_id=ticket.ticket_id, **data)
