"""Adaptador do AI Gateway: o único componente que fala com modelos.

Usa o formato OpenAI (Chat Completions), que o gateway expõe para todas as capacidades,
autenticado com a chave virtual da aplicação.
"""

from openai import OpenAI

from .. import config
from ..ports import LLMGateway


class GatewayClient(LLMGateway):
    def __init__(self) -> None:
        # Retries e fallback são responsabilidade do gateway: o SDK não repete nada,
        # para que as tentativas não se multipliquem.
        self._client = OpenAI(base_url=config.GATEWAY_URL, api_key=config.GATEWAY_API_KEY,
                              timeout=config.GATEWAY_TIMEOUT_S, max_retries=0)

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
