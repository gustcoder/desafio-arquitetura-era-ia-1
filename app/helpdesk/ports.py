"""Portas da aplicação: o que as features precisam do mundo externo, sem saber quem entrega."""

from collections.abc import Iterator
from datetime import date
from typing import Protocol


class GatewayError(Exception):
    """A capacidade não entregou: todos os destinos da cadeia falharam, a chamada foi recusada
    (orçamento, limite) ou o tempo acabou. A mensagem é segura para mostrar ao cliente."""


class LLMGateway(Protocol):
    """Executa uma tarefa numa capacidade lógica.

    A capacidade é um nome lógico (ex.: "ticket-classification"); qual modelo, de qual
    provider, responde por ela é decisão da infraestrutura (o AI Gateway). `timeout_s` é o
    orçamento de latência de quem chama. Falhas viram GatewayError.
    """

    def complete(self, capability: str, task: str, content: str, timeout_s: float) -> str: ...

    def stream(self, capability: str, task: str, content: str, timeout_s: float) -> Iterator[str]:
        """Devolve o texto em trechos, à medida que é gerado. `timeout_s` vale entre trechos."""
        ...


class TicketSource(Protocol):
    """Fonte dos tickets do helpdesk, cada um com `id`, `created_at`, `customer_id` e `text`."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
