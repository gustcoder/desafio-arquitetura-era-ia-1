import json
import re

from fastapi import HTTPException

from .ports import LLMGateway
from .schemas import OrderData, TicketInput

CAPABILITY = "order-extraction"
# Síncrono (ADR 0003): mesmo teto da F1 (13 s), abaixo dos 15 s exigidos.
TIMEOUT_S = 13
ORDER_FORMAT = re.compile(r"^#\d{6}$")


def extract(ticket: TicketInput, gateway: LLMGateway) -> OrderData:
    data = json.loads(gateway.complete(CAPABILITY, "extract", ticket.text, TIMEOUT_S))
    order_number = data.get("order_number")
    if order_number is not None and not ORDER_FORMAT.match(order_number):
        raise HTTPException(status_code=502, detail="Número de pedido em formato inválido")
    return OrderData(ticket_id=ticket.ticket_id, order_number=order_number, product=data.get("product"))
