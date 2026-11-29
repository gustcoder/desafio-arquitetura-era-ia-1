"""Adaptador do AI Gateway: o único componente que fala com modelos.

Usa o formato OpenAI (Chat Completions), que o gateway expõe para todas as capacidades,
autenticado com a chave virtual da aplicação.
"""

from collections.abc import Iterator

import openai
from openai import OpenAI

from ..ports import GatewayError, LLMGateway

MAX_OUTPUT_TOKENS = 2000


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str) -> None:
        # Retries e fallback são do gateway (ADR 0004): o SDK não repete nada, para que as
        # tentativas não se multipliquem. O timeout é passado a cada chamada.
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)

    def complete(self, capability: str, task: str, content: str, timeout_s: float) -> str:
        try:
            response = self._client.chat.completions.create(
                model=capability, max_tokens=MAX_OUTPUT_TOKENS, timeout=timeout_s,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            )
        except openai.OpenAIError as error:
            raise GatewayError(describe(capability, error)) from error
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str, timeout_s: float) -> Iterator[str]:
        try:
            chunks = self._client.chat.completions.create(
                model=capability, max_tokens=MAX_OUTPUT_TOKENS, timeout=timeout_s, stream=True,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            )
            for chunk in chunks:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except openai.OpenAIError as error:
            raise GatewayError(describe(capability, error)) from error


def describe(capability: str, error: openai.OpenAIError) -> str:
    """Motivo legível, sem detalhes internos do gateway (providers, modelos físicos)."""
    # 408: o gateway esgotou o timeout de todos os destinos da cadeia.
    if isinstance(error, openai.APITimeoutError) or getattr(error, "status_code", None) == 408:
        return f"A capacidade {capability} não respondeu dentro do tempo limite"
    if isinstance(error, openai.RateLimitError):
        return f"A capacidade {capability} foi recusada pelo gateway (orçamento ou limite de requisições)"
    if isinstance(error, openai.APIStatusError):
        return f"Nenhum modelo disponível para a capacidade {capability} (gateway respondeu {error.status_code})"
    if isinstance(error, openai.APIConnectionError):
        return f"Gateway inacessível para a capacidade {capability}"
    return f"A geração na capacidade {capability} foi interrompida"
