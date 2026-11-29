# 0004. Política de fallback: técnico para toda capacidade, modelo fraco decidido por feature

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Na v1, com um provider fora, metade do helpdesk parava (dor 3):

- **`error_500`:** 3 chamadas (2 retries do SDK) e um `500` para o cliente.
- **`timeout`:** 504 da borda aos 30 s, com a aplicação esperando até 600 s por tentativa.

Fatos do provider simulado que pesam na decisão:

- Os modelos **large** dos dois providers são equivalentes: mesma saída para a mesma entrada.
  Logo, trocar `gpt-fake-large` por `claude-fake-large` não muda a resposta.
- Os modelos **mini** são piores, e o quanto pioram depende da tarefa. Comparação feita direto
  no provider, nos 200 primeiros tickets de `data/tickets.jsonl`:

| tarefa | large × mini |
|---|---|
| `classify` | 0/200 divergem |
| `topics` | lote de 150 tickets idêntico (temas, contagens e exemplos) |
| `extract` | **60/200 divergem**: 31 com `order_number` errado (o mini pega o primeiro número de 6 dígitos, que pode ser a nota fiscal: TK-00002 → `#530720` em vez de `#605065`) e 37 sem o produto |
| `suggest` | o mini gera menos da metade do texto (1.066 contra 2.402 caracteres), com os mesmos parágrafos-base |

## Opções consideradas

1. Sem fallback: com o provider fora, a feature falha.
2. Fallback para mini em todas as features.
3. Fallback técnico (large equivalente no outro provider) em todas as features e, depois dele,
   modelo fraco **só onde uma resposta pior é melhor que nenhuma**, para quem consome a feature.

## Decisão

**Opção 3, implementada no gateway** (`router_settings.fallbacks` em `gateway/config.yaml`).

### Tentativas por destino

A política de retry é a mesma para todos os destinos, com retry limitado e backoff
exponencial:

| falha | tentativas no destino |
|---|---|
| transitória (`500`, `503`, `429`) | até **3** (1 + 2 retries). Backoff de 0,5 s × 2ⁿ + jitter, ou o `Retry-After` do provider (2 s no `429`) |
| timeout | **1**: o destino já consumiu o orçamento de latência, então a cadeia passa direto para o próximo |
| `400` e `401` | **1**: não é transitório |

O SDK da aplicação tem `max_retries=0`, e o cooldown do LiteLLM está desligado. Assim as
tentativas não se multiplicam, e o `/admin/calls` mostra exatamente o que está declarado.

### F1 — Classificar: **aceita mini**

- **Evidência:** o mini classifica igual ao large (0/200 divergências).
- **Para quem consome:** o cliente na abertura do ticket recebe a mesma resposta, só que de um
  modelo mais barato.
- Falhar aqui pararia a abertura de tickets sem nenhum ganho de qualidade.

### F2 — Sugerir resposta: **aceita mini** (decisão de produto, tomada com a pessoa responsável)

- **Evidência:** o mini gera um rascunho mais curto (1.066 contra 2.402 caracteres), mas
  coerente e do mesmo assunto.
- **Para quem consome:** o atendente **lê e edita** antes de enviar. Um rascunho mais curto
  ainda adianta o trabalho, e a revisão humana cobre a queda de qualidade.
- Sem sugestão, o atendente escreve do zero, que é o pior caso.

### F3 — Relatório de temas: **aceita mini**

- **Evidência:** para `topics`, o mini produz exatamente o mesmo resultado (lote de 150
  idêntico).
- **Para quem consome:** o painel interno recebe o mesmo relatório. Falhar só atrasaria um
  relatório que ninguém está esperando, e ainda gastaria de novo tudo o que já tinha sido
  processado.

### F4 — Extrair dados do pedido: **não aceita mini, falha explicitamente**

- **Evidência:** o mini erra o número do pedido em 31 de 200 tickets e perde o produto em 37.
  O erro é silencioso: `#530720` é um número válido, só que é o da nota fiscal.
- **Para quem consome:** a automação de troca e devolução **não tem revisão humana**. Um pedido
  errado gera uma troca errada, que custa frete, estoque e cliente.
- Um `503` explícito faz a automação reprogramar a tarefa ou encaminhá-la para uma pessoa.
  Aqui, uma resposta pior é **pior** que nenhuma.

## Consequências

- **Fica melhor:** com um provider fora, as 4 features continuam respondendo com qualidade
  igual. Sem nenhum large, 3 features degradam de forma consciente e a F4 para de forma
  explícita.
- **Fica pior:**
  - o pior caso de latência cresce com a cadeia: ~10 s na F1 com os dois large em `500`, e
    ~12 s com os dois providers travados;
  - cada falha do primário custa até 3 chamadas pagas (tokens de entrada) antes do fallback.
- **Vigiar:** o uso do destino `.weak` indica que os dois large estão fora, ou seja, um
  incidente.
- **Onde mora cada mecanismo:**
  - no gateway: timeout por destino, retry e fallback;
  - na aplicação: o teto de cada feature (13 s na F1 e na F4, 15 s sem trecho na F2, 55 s por
    lote na F3) e a tradução de "nenhum destino respondeu" em erro explícito (`503`,
    `event: error` ou `failed`).

## Evidência

`tests/acceptance/test_resilience.py`:

- **Primário em `error_500`:** `/admin/calls` mostra `gpt-fake-large` 500 ×3 e depois
  `claude-fake-large` 200 (F1). Na F2 é o espelho.
- **Os dois large em `error_500`:**
  - F1 responde com `gpt-fake-mini`;
  - F2 responde com `claude-fake-mini`;
  - F3 conclui com `claude-fake-mini`;
  - F4 responde `503`, sem nenhuma chamada a mini.
- **Primário travado (`timeout`):** a F1 responde via fallback em ~5 s.
