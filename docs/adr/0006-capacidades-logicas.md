# 0006. A aplicação conhece capacidades lógicas, e o gateway mapeia para modelos físicos

- Status: aceita
- Data: 2026-11-29
- Nível: software

## Contexto

Na v1 cada feature carregava um nome de modelo físico (`config.CLASSIFICATION_MODEL =
"gpt-fake-large"`) e um provider fixo (`call_openai` ou `call_anthropic`). Trocar o modelo
exigiu mudar código e reconstruir a imagem (dor 4).

## Opções consideradas

1. **Nomes genéricos por tamanho** (`large`, `fast`). Simples, mas uma política só para todas
   as features. Não dá para ter fallback com mini na F1 e não ter na F4.
2. **Um nome lógico por capacidade de negócio**, com nome, cadeia de destinos e timeout
   próprios.
3. **Modelos físicos em variável de ambiente da aplicação.** Troca sem rebuild, mas ainda
   exige reiniciar a aplicação, e a aplicação continua conhecendo provider e modelo.

## Decisão

**Opção 2.** Cada feature declara uma constante `CAPABILITY` com o seu nome lógico e passa esse
nome como `model` ao gateway, pelo port `ports.LLMGateway`.

| capacidade lógica | feature | primário | fallback técnico | modelo fraco |
|---|---|---|---|---|
| `ticket-classification` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `openai/gpt-fake-mini` |
| `reply-suggestion` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| `topics-report` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| `order-extraction` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | — (falha explícita) |

- Os primários são os mesmos da v1, e é por isso que a suíte de caracterização passou sem
  mudança na `v2-decoupled`.
- No gateway, os destinos de cada capacidade são grupos `<capacidade>`,
  `<capacidade>.fallback` e `<capacidade>.weak`.
- O nome lógico diz **o que** a feature precisa, e não **quem** entrega.

## Consequências

- **Fica melhor:**
  - trocar o modelo físico de uma capacidade é editar o `model` do destino em
    `gateway/config.yaml` e rodar `docker compose restart gateway`;
  - cada capacidade tem timeout e política próprios.
- **Fica pior:** são 11 destinos declarados no gateway, em vez de 4 nomes de modelo.
- **Regra:** nenhum nome físico (`gpt-fake-*`, `claude-fake-*`) entra em `app/`.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` vazio.
- README, seção **Troca de modelo**: depois do `restart` do gateway, a próxima chamada aparece
  em `/admin/calls` com o novo modelo, e o `StartedAt` do container `app` não muda.
