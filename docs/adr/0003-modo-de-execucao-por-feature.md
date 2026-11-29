# 0003. Modo de execução de cada feature

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Na v1 as quatro features eram síncronas. A borda encerra com 504 qualquer requisição que fique
**30 s sem enviar nenhum byte** (`edge/nginx.conf:21`), e essa é a paciência que vale, porque é
a menor da cadeia.

Números do provider simulado (README do provider e medições do diagnóstico):

| modelo | primeiro token | velocidade |
|---|---|---|
| large | 0,8 s | 40 tokens/s |
| mini | 0,3 s | 150 tokens/s |

A decisão segue as três perguntas da árvore, nesta ordem:

1. **Alguém está esperando agora?** Se não, assíncrono.
2. **Cabe no orçamento de latência?** Se sim, síncrono.
3. **É consumível aos poucos?** Se sim, streaming. Se não, assíncrono.

## Opções consideradas

Para cada feature: síncrono, streaming (SSE) ou Asynchronous Request-Reply (202 + polling).

## Decisão

### F1 — Classificar ticket: **síncrono**

- **Alguém está esperando?** Sim: o cliente aguarda a confirmação na tela, na abertura do ticket.
- **Cabe no orçamento?** Sim. A saída é curta e de valores fixos (`{"category", "priority"}`,
  ~12 tokens): 0,8 s + ~0,3 s ≈ **1,1 s** medidos pela borda, contra o requisito de 3 s.
- Streaming não ajudaria: um JSON de duas chaves não é consumível aos poucos.
- **Teto:** 13 s na aplicação (`classification.TIMEOUT_S`). Cobre a cadeia inteira do gateway
  (até ~12 s com os dois providers travados, ADR 0004) e fica abaixo dos 15 s exigidos. Sem
  resposta, devolve **503** com o motivo.

### F2 — Sugerir resposta: **streaming (SSE)**

- **Alguém está esperando?** Sim: o atendente olha a tela.
- **Cabe no orçamento?** Não. A saída é longa (~600 tokens): **~16 s** até o texto completo
  (dor 2: tela parada por 15,96 s).
- **É consumível aos poucos?** Sim: o atendente começa a ler e editar assim que o texto
  aparece. O streaming muda a espera *percebida*: o primeiro trecho chega em ~0,8 a 1,1 s.
  Assíncrono seria errado aqui, porque obrigaria o atendente a ficar consultando um status
  para um texto que ele já poderia estar lendo.
- **Contrato:**
  - `200 text/event-stream`, com eventos `data: {"chunk"}` e depois `event: end`.
  - Qualquer falha depois do 200 vira `event: error` com `{"ticket_id", "message"}` dentro do
    próprio stream.
  - O header `X-Accel-Buffering: no` impede que o nginx da borda acumule os trechos (não
    alteramos a borda).
  - Teto de 15 s **sem trecho** (`suggestion.STREAM_IDLE_TIMEOUT_S`), abaixo dos 30 s de
    silêncio da borda.

### F3 — Relatório de temas: **assíncrono (Asynchronous Request-Reply)**

- **Alguém está esperando?** Não: quem pede é um painel interno, e ninguém fica olhando.
- Já seria assíncrono pela primeira pergunta, e os números confirmam:
  - o mês tem 5.000 tickets, 34 lotes de 150 (o contexto é de 8.000 tokens);
  - são ~10 s por lote, ~5,5 min em sequência;
  - não cabe em 30 s de borda nem em nenhuma conexão HTTP razoável.
- Streaming não serve: o relatório só faz sentido somado, e não é consumível aos poucos.
- O painel **não expõe callback**, então o padrão é polling:
  - `POST` responde `202` + `Location` + `Retry-After: 5`;
  - o status responde `200 {"state": "pending|running|failed", "progress", "reason"}`;
  - quando a tarefa chega a `done`, o status responde `303` para o resultado.
- **Lotes em paralelo** (8 por vez): o mês leva **~50 s** em vez de ~5,5 min. Os resultados
  são somados na ordem dos lotes, com o mesmo resultado da versão sequencial (o golden da v1
  continua passando).
- **Falha limitada:**
  - cada lote tem teto de 55 s, acima da cadeia do gateway (até 3 destinos × 15 s);
  - o primeiro lote que falha leva a tarefa a `failed`, com motivo, e cancela os lotes que
    ainda não começaram;
  - qualquer exceção inesperada também vira `failed`, então a tarefa nunca fica presa em
    `running`;
  - com os dois providers em `error_500`, a tarefa chega a `failed` em ~14 s (medido).
- **Estado em memória** (`report.ReportJobs`), sem fila nem worker em outro serviço.
  Sobreviver a reinício não é cobrado, e uma fila exigiria mais um serviço e um ADR sem
  requisito que o justifique. Consequência aceita: um reinício da aplicação perde as tarefas
  em andamento.

### F4 — Extrair dados do pedido: **síncrono**

- **Alguém está esperando?** Sim: a automação de troca e devolução precisa do resultado para
  seguir.
- **Cabe no orçamento?** Sim: saída curta (`{"order_number", "product"}`), ~1,1 s medidos.
- Mesmo teto da F1 (13 s) e mesmo erro explícito (503).
- Para uma automação sem revisão humana, um erro claro é melhor que uma resposta errada (ADR
  0004).

## Consequências

- **Fica melhor:** nenhuma feature depende mais da paciência da borda.
  - F1 e F4 respondem em ~1 s, ou erram de forma explícita em até 13 s.
  - F2 mostra texto em ~1 s.
  - F3 libera a conexão em milissegundos.
- **Fica pior:**
  - a F2 mantém uma conexão aberta por ~16 s por atendente;
  - a F3 passa a ter estado (tarefas em memória), três rotas e um contrato de polling que o
    painel precisa implementar.
- **Contrato:** a F2 e a F3 mudaram de forma, e não de conteúdo. A suíte da `main` monta o
  texto dos trechos e busca o relatório pelo 303, e compara com os mesmos goldens da
  `v1-coupled`.

## Evidência

- `tests/acceptance/test_flows.py`: F1 ≤ 3 s; primeiro trecho da F2 ≤ 1,5 s e antes da metade
  do tempo total; F3 com `202` ≤ 1 s, `303` e `total_tickets` = 5000.
- `tests/acceptance/test_resilience.py`:
  - `midstream_error` vira `event: error`;
  - F3 com os providers fora chega a `failed` em ≤ 60 s;
  - F1 com o primário travado responde em ≤ 15 s.
- README, seção **Fluxos**, com os `curl` exatos.
