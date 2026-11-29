"""Adaptador do AI Gateway: o único componente que fala com modelos.

Usa o formato OpenAI (Chat Completions), que o gateway expõe para todas as capacidades,
autenticado com a chave virtual da aplicação.
"""

from openai import OpenAI

from ..ports import LLMGateway

MAX_OUTPUT_TOKENS = 2000


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str, timeout_s: float) -> None:
        # Retries e fallback são responsabilidade do gateway: o SDK não repete nada,
        # para que as tentativas não se multipliquem.
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s, max_retries=0)

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
