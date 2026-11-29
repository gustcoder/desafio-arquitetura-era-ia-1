import json

from fastapi import HTTPException

from .ports import LLMGateway
from .schemas import Classification, TicketInput

CAPABILITY = "ticket-classification"
CATEGORIES = {"delivery", "payment", "exchange_return", "product_defect", "other"}
PRIORITIES = {"low", "medium", "high"}


def classify(ticket: TicketInput, gateway: LLMGateway) -> Classification:
    data = json.loads(gateway.complete(CAPABILITY, "classify", ticket.text))
    if data.get("category") not in CATEGORIES or data.get("priority") not in PRIORITIES:
        raise HTTPException(status_code=502, detail="Classificação fora dos valores permitidos")
    return Classification(ticket_id=ticket.ticket_id, **data)
