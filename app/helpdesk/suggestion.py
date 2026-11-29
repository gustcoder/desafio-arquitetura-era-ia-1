"""F2: sugestão de resposta, entregue em streaming (Server-Sent Events, ADR 0003)."""

import json
from collections.abc import Iterator

from .ports import GatewayError, LLMGateway
from .schemas import TicketInput

CAPABILITY = "reply-suggestion"
# Tempo máximo sem receber nenhum trecho. Cobre a cadeia do gateway antes do primeiro trecho
# (~12 s no pior caso) e fica abaixo dos 30 s de silêncio que a borda tolera.
STREAM_IDLE_TIMEOUT_S = 15
INTERRUPTED = "A geração foi interrompida"


def events(ticket: TicketInput, gateway: LLMGateway) -> Iterator[str]:
    """Eventos SSE: `data: {"chunk"}` a cada trecho, e então `event: end` ou `event: error`."""
    try:
        for chunk in gateway.stream(CAPABILITY, "suggest", ticket.text, STREAM_IDLE_TIMEOUT_S):
            yield sse({"chunk": chunk})
    except GatewayError:
        yield sse({"ticket_id": ticket.ticket_id, "message": INTERRUPTED}, event="error")
        return
    yield sse({"ticket_id": ticket.ticket_id}, event="end")


def sse(data: dict, event: str | None = None) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"
