# 0005. Governança: uma chave virtual por consumidor, com orçamento e limite de requisições

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Na v1 as chaves dos providers ficavam no ambiente da aplicação (`env_file: .env`), e nada
limitava gasto nem volume: um relatório abandonado consumiu ~US$ 0,85 sem ninguém perceber
(dor 1). O ADR 0001 fixou o teto corporativo, e este ADR decide **como** aplicá-lo.

## Opções consideradas

1. Controlar gasto e volume dentro da aplicação (contadores próprios).
2. Chaves virtuais do gateway, cada uma com `max_budget` e/ou `rpm_limit`, verificadas
   **antes** de a requisição chegar ao provider.

## Decisão

**Opção 2.**

- **Chaves:** criadas automaticamente na subida, a partir de `gateway/keys.json`, por
  `gateway/bootstrap_keys.py`. O processo é idempotente: num reinício, as chaves que já existem
  são reaplicadas.

| chave (alias) | uso | modelos permitidos | orçamento | limite |
|---|---|---|---|---|
| `helpdesk-app` (valor em `HELPDESK_GATEWAY_KEY`) | a aplicação | só os 4 nomes lógicos | US$ 50 / 30 dias (ADR 0001) | 600 req/min |
| `roteiro-orcamento` (`sk-roteiro-orcamento-0001`) | demonstração de orçamento | `ticket-classification` | US$ 0,0001 | — |
| `roteiro-limite` (`sk-roteiro-limite-0001`) | demonstração de limite | `ticket-classification` | — | 2 req/min |

- **Escopo:** a chave da aplicação **não** acessa os destinos internos (`.fallback`, `.weak`).
  Ela pede capacidades, e a cadeia é decisão do gateway.
- **Preços:** os preços por token do README do provider estão declarados em `model_info`. Sem
  eles o LiteLLM calcularia custo zero e nenhum orçamento estouraria.
- **Recusas:** o gateway devolve `429`, com `budget_exceeded` para orçamento e `Rate limit
  exceeded` para limite, **sem chamar o provider**.
- **Chaves de roteiro separadas:** demonstrar o estouro na chave da aplicação pararia o
  helpdesk. As chaves `roteiro-*` têm o mesmo mecanismo, com limites pequenos.

## Consequências

- **Fica melhor:**
  - gasto e volume têm limite aplicado num único ponto, antes do custo;
  - cada novo consumidor ganha a sua chave e o seu teto.
- **Fica pior:**
  - o gateway passa a precisar de banco (ADR 0007);
  - ao estourar, a aplicação recebe `429`, que ela traduz em erro explícito (`503` com
    "recusada pelo gateway (orçamento ou limite de requisições)").
- **Vigiar:** o gasto acumulado da chave `helpdesk-app` (`GET /key/info`).

## Evidência

- Roteiro de governança do README.
- `tests/acceptance/test_governance.py`: a recusa por orçamento e a recusa por limite
  acontecem sem nenhuma chamada nova em `/admin/calls`, e a chave da app recebe `401/403` ao
  pedir um destino interno.
