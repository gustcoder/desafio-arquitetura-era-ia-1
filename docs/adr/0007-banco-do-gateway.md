# 0007. Adicionar o serviço `gateway-db` (Postgres) para as chaves virtuais do gateway

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

O requisito 5 exige pelo menos uma chave com orçamento e uma com limite de requisições, além
da chave do próprio gateway para a aplicação. No LiteLLM Proxy, chaves virtuais, orçamentos e
gasto acumulado por chave só existem com um banco Postgres (`database_url`). Sem banco, só
existe a master key, que não tem orçamento nem limite.

## Opções consideradas

1. Sem banco, só com a master key: não atende o requisito 5.
2. Postgres gerenciado fora do compose: viola "o avaliador sobe tudo localmente".
3. Postgres no compose, como serviço `gateway-db`, acessível só pelo gateway.

## Decisão

**Opção 3:** `postgres:16-alpine`, com healthcheck `pg_isready`. O gateway depende dele com
`service_healthy`. Não há porta publicada, e só o gateway conhece a credencial
(`GATEWAY_DB_PASSWORD`).

## Consequências

- **Fica melhor:** chaves, orçamentos e gasto persistem entre reinícios do gateway, inclusive
  na troca de modelo (ADR 0006).
- **Fica pior:**
  - mais um serviço;
  - a primeira subida do gateway leva mais tempo (migrações do esquema).
- **Persistência:** os dados ficam no volume anônimo do container. `docker compose down -v`
  zera chaves e gastos, e a próxima subida recria as chaves.

## Evidência

`docker compose ps` mostra `gateway-db` saudável, e
`curl -s localhost:4000/key/info?key=sk-roteiro-orcamento-0001 -H "Authorization: Bearer sk-gateway-master-0001"`
devolve a chave com `max_budget`.
