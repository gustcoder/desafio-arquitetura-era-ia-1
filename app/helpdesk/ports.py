"""Portas da aplicação: o que as features precisam do mundo externo, sem saber quem entrega."""

from typing import Protocol


class LLMGateway(Protocol):
    """Executa uma tarefa numa capacidade lógica e devolve o texto gerado.

    A capacidade é um nome lógico (ex.: "ticket-classification"); qual modelo, de qual
    provider, responde por ela é decisão da infraestrutura (o AI Gateway).
    """

    def complete(self, capability: str, task: str, content: str) -> str: ...
