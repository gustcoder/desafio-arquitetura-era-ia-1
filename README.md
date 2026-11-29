# 🚀 Desafio MBA Engenharia de Software com IA - Full Cycle

![Status](https://img.shields.io/badge/Status-Concluido-green?style=for-the-badge&logo=github)
![IA](https://img.shields.io/badge/Focus-AI%20Engineering-blueviolet?style=for-the-badge&logo=openai)
![FullCycle](https://img.shields.io/badge/School-FullCycle-yellow?style=for-the-badge)

# Helpdesk com IA: da integração frágil à arquitetura resiliente

Fork do desafio do módulo **Arquitetura na Era da IA**
([enunciado original](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1)).

| marco | conteúdo |
|---|---|
| tag `v1-coupled` | aplicação como recebida + suíte de caracterização |
| tag `v2-decoupled` | aplicação refatorada atrás do AI Gateway, mesmo comportamento |
| `main` | versão final: governança, resiliência e modo de execução por feature |

## Visão geral

A aplicação não conhece provider, modelo físico nem credencial.

- Cada feature pede uma **capacidade lógica** (`ticket-classification`, `reply-suggestion`,
  `topics-report`, `order-extraction`) a um **AI Gateway self-hosted** (LiteLLM Proxy), com uma
  chave virtual própria.
- O gateway concentra o resto: modelo físico, credenciais, orçamentos, limites, timeout, retry
  e fallback. Por isso, trocar um modelo é editar `gateway/config.yaml` e reiniciar só o
  gateway.
- Cada feature roda no modo que o seu contrato pede: F1 e F4 síncronas, F2 em streaming e F3
  assíncrona.

**Quando um provider cai:**

- O gateway repete as falhas transitórias no primário (até 3 tentativas, com backoff) e passa
  para o **large equivalente no outro provider**, que dá a mesma resposta.
- Se os dois large caírem, F1, F2 e F3 respondem com um mini. A F4 **falha explicitamente**
  (`503`), porque um número de pedido errado numa automação sem revisão humana custa mais que
  nenhuma resposta.
- Nenhuma feature pendura a borda:
  - as síncronas respondem ou erram em até 13 s;
  - a F2 envia `event: error`;
  - a F3 chega a `failed` com motivo.

## Diagnóstico da v1

Medido na tag `v1-coupled`, sempre **pela borda** (`localhost:8000`) e conferido em
`localhost:8090/admin/calls`, com `POST /admin/reset` antes de cada cenário.

### Dor 1: o relatório do mês não chega

```bash
curl -s -w '\nstatus=%{http_code} total=%{time_total}s\n' -X POST localhost:8000/reports/topics \
  -H 'Content-Type: application/json' -d '{"start":"2026-08-01","end":"2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=5000"   # repetido nos minutos seguintes
```

**Observado:**

- `504` da borda em **30,03 s**. Nesse momento, o provider tinha recebido 4 chamadas `topics`.
- A aplicação continuou trabalhando: fez as **34 chamadas** (lotes de 150, ~10 s cada) até
  **5 min 23 s** depois.
- O custo foi de 222 mil tokens de entrada, **~US$ 0,85**, por um relatório que ninguém
  recebeu.

**Causa:**

- `app/helpdesk/main.py:30-32`: a rota é síncrona.
- `app/helpdesk/report.py:15-18`: os lotes rodam em sequência, 34 × ~10 s ≈ 340 s, contra os
  30 s de `proxy_read_timeout` (`edge/nginx.conf:21`).
- Nada interrompe o laço quando o cliente desiste.

### Dor 2: o atendente espera ~16 s olhando uma tela parada

```bash
curl -sN -o /dev/null -w 'status=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s\n' \
  -X POST localhost:8000/tickets/reply-suggestion -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

**Observado:**

- `ttfb=15.96s total=15.96s`: o primeiro byte chega junto com o último.
- `/admin/calls` registra 1 chamada `suggest` com `stream: false`, ~600 tokens a 40 tokens/s.

**Causa:**

- `app/helpdesk/llm.py:21`: `messages.create(...)` sem `stream=True`.
- `suggestion.py:6` e `main.py:20-22` devolvem um JSON único no fim.

### Dor 3: com um provider fora do ar ou travado, parte do helpdesk para

```bash
curl -s -X POST localhost:8090/admin/failures -H 'Content-Type: application/json' \
  -d '{"provider":"openai","mode":"timeout"}'          # depois: "mode":"error_500"
curl -s -w '\nstatus=%{http_code} total=%{time_total}s\n' -X POST localhost:8000/tickets/classification \
  -H 'Content-Type: application/json' -d '{"ticket_id": "TK-00042", "text": "Meu pedido não chegou"}'
curl -s "localhost:8090/admin/calls?last=10"
```

**Observado:**

- **`timeout`:** F1 e F4 dão `504` da borda aos **30,0 s**, e a chamada fica aberta no provider.
- **`error_500`:** a F1 dá `500` em 1,2 s, depois de **3 chamadas** ao `gpt-fake-large` (os 2
  retries automáticos do SDK).
- Não existe outro destino: F1 e F4 dependem só da OpenAI, F2 e F3 só da Anthropic.

**Causa:**

- `app/helpdesk/llm.py:8-9`: os clientes são criados sem `timeout` nem `max_retries`, então
  valem os padrões dos SDKs, conferidos no container: `read=600 s` e `max_retries=2`.
- `classification.py:11`, `extraction.py:12`, `suggestion.py:6` e `report.py:18`: cada feature
  chama um provider fixo.

### Dor 4: trocar o modelo de uma feature exige mudar código e reconstruir

```bash
# alteração TEMPORÁRIA, desfeita antes da tag v1-coupled
sed -i 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose restart app                 # → /admin/calls ainda mostra gpt-fake-large
docker compose up -d --build --wait app    # → só agora mostra gpt-fake-mini
git checkout app/helpdesk/config.py && docker compose up -d --build --wait app
```

**Causa:**

- `app/helpdesk/config.py:10-13`: os nomes dos modelos físicos estão no código.
- `app/Dockerfile:6` copia esse código para dentro da imagem.
- Trocar de provider é ainda pior: muda o SDK, o formato da API e a credencial.

### Reconhecimento: large × mini

Comparação direto no provider, com os 200 primeiros tickets:

| tarefa | large × mini |
|---|---|
| `classify` | 0/200 divergem |
| `topics` | lote de 150: saída idêntica |
| `extract` | **60/200 divergem**: 31 com o pedido errado (o mini pega a nota fiscal: TK-00002 → `#530720` em vez de `#605065`) e 37 sem o produto |
| `suggest` | o mini gera menos da metade do texto (1.066 contra 2.402 caracteres) |

## Como rodar

```bash
cp .env.example .env
docker compose up -d --build --wait     # ~1 min na primeira vez (migrações do gateway)
curl -s localhost:8000/health
```

| serviço | papel | ADR |
|---|---|---|
| `provider-fake` | provider simulado (`localhost:8090`) | — |
| `edge` | borda nginx (`localhost:8000`) | — |
| `app` | o helpdesk | — |
| `gateway` | LiteLLM Proxy (`localhost:4000`, publicado para o roteiro de governança) | 0002 |
| `gateway-db` | Postgres das chaves virtuais do gateway | 0007 |

As chaves virtuais são criadas na subida, e o healthcheck do gateway só fica verde depois disso.

### Testes

Com o compose no ar (pela borda; as URLs podem ser trocadas por `EDGE_URL`, `PROVIDER_URL` e
`GATEWAY_URL`):

```bash
uv run --with-requirements tests/requirements.txt pytest tests/characterization -q   # ~50 s
uv run --with-requirements tests/requirements.txt pytest tests/acceptance -q         # ~3,5 min
```

Sem `uv`: `pip install -r tests/requirements.txt && pytest tests/characterization -q`.

- **`characterization/`:** fixa o corpo das respostas das 4 features (`golden/`).
  - É idêntica nas duas tags (`git diff v1-coupled v2-decoupled -- tests/characterization/`
    vazio).
  - Na `main`, só os testes de F2 e F3 mudaram, para o contrato novo, e continuam comparando
    com os mesmos goldens.
- **`acceptance/`:** percorre os critérios de aceite provocando falhas no provider e conferindo
  `/admin/calls`.

### Métrica de acoplamento

O script usa só a biblioteca padrão e grava `metrics/results/<nome>.csv` e `.svg`:

```bash
python3 metrics/coupling.py app/helpdesk main
git worktree add ../v1 v1-coupled && python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree add ../v2 v2-decoupled && python3 metrics/coupling.py ../v2/app/helpdesk v2-decoupled
```

## Métrica

Zona de dor: `A < 0,5`, `I < 0,5` e `D ≥ 0,5`. Detalhes no ADR 0008 e em
[`docs/refactoring-plan.md`](docs/refactoring-plan.md).

| | [v1-coupled](metrics/results/v1-coupled.svg) | [v2-decoupled](metrics/results/v2-decoupled.svg) | [main](metrics/results/main.svg) |
|---|---|---|---|
| zona de dor | `config` (D 1,00), `schemas` (D 1,00), `llm` (D 0,80) | `schemas` | `schemas` |

- **v1:** os componentes mais estáveis eram os mais concretos e voláteis.
  - `config` (Ca 6) carregava chaves e nomes de modelos.
  - `llm` (Ca 4) conhecia dois SDKs.
- **v2:**
  - **`llm` → `ports` + `adapters.gateway`.** A dependência foi invertida: `ports` é abstrato
    (A 1, D 0), e o adaptador só é importado por `main`.
  - **`config` foi dissolvido.** As chaves e os modelos foram para o gateway, e a configuração
    passou a ser lida só no ponto de composição. O piloto mostrou que reduzir o Ca dele não
    bastava (revisão 1 do plano).
  - **`tickets` virou port + adaptador.**
  - As features ficaram em I 0,67, D 0,33.
- **main:**
  - `ports` ganhou o streaming e a `GatewayError` (A 0,67, D 0,33).
  - A F3 ganhou o ciclo assíncrono dentro de `report`.
  - Nada novo entrou na zona de dor.

**Exceção declarada:** `schemas`, os tipos de valor do contrato fixo das 4 features. É
concreto, sem dependências e sem comportamento.

**Componente que chama o gateway:** **`app/helpdesk/adapters/gateway.py`** (I 0,50, D 0,50,
fora da zona). Só `main.py` o importa.

## Tabela de capacidades

Configurada em `gateway/config.yaml`. Tentativas máximas **por destino**:

- **3** (1 + 2 retries) em `500`, `503` e `429`, com backoff de 0,5 s × 2ⁿ + jitter, ou o
  `Retry-After` do provider;
- **1** em timeout (passa direto ao próximo destino) e em `400`/`401`.

O SDK da aplicação não repete nada (`max_retries=0`).

| capacidade lógica | feature | primário | fallback técnico | modelo fraco | timeout | tentativas (primário / fallback / fraco) |
|---|---|---|---|---|---|---|
| `ticket-classification` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | aceita `openai/gpt-fake-mini` | 4 s | 3 / 3 / 3 |
| `reply-suggestion` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita `anthropic/claude-fake-mini` | 4 s até o 1º trecho | 3 / 3 / 3 |
| `topics-report` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita `anthropic/claude-fake-mini` | 15 s por lote | 3 / 3 / 3 por lote |
| `order-extraction` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **não aceita** | 4 s | 3 / 3 / — |

## Tabela de fallback

Sem nenhum modelo large disponível (os dois large em `error_500`):

| feature | resposta | status |
|---|---|---|
| F1 | classificação pelo `gpt-fake-mini`, idêntica à do large | `200` (~10 s) |
| F2 | rascunho mais curto pelo `claude-fake-mini`, terminando em `event: end` | `200` |
| F3 | relatório completo pelo `claude-fake-mini`, idêntico ao do large | `202`, depois `303` e `200` |
| F4 | **falha explícita**, sem chamar mini: `{"detail": "Nenhum modelo disponível para a capacidade order-extraction ..."}` | `503` (~9 s) |

Com os dois providers inteiros fora, ou com o gateway inacessível:

- F1 e F4: `503` em até 13 s.
- F2: `event: error`.
- F3: `failed` com `reason` em ~14 s.

## Fluxos

### F1 e F4 — síncronos

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}

curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","order_number":"#481516","product":null}
```

Sem resposta dentro do teto: `503 {"detail": "..."}` em até 13 s.

### F2 — streaming (SSE)

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

```text
data: {"chunk": "Olá!"}
data: {"chunk": " Sin"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

O cliente concatena os `chunk`. Uma falha depois do `200` (ex.: provider em `midstream_error`)
chega como:

```text
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}
```

### F3 — Asynchronous Request-Reply

```bash
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# 202 Accepted   location: /reports/topics/status/<id>   retry-after: 5

curl -si localhost:8000/reports/topics/status/<id>
# 200 {"state":"running","progress":"2400/5000"}
# 200 {"state":"failed","progress":"0/5000","reason":"..."}
# 303 See Other   location: /reports/topics/<id>          (quando pronto, ~50 s)

curl -sL localhost:8000/reports/topics/status/<id>        # segue o 303
# 200 {"start":"2026-08-01","end":"2026-08-31","total_tickets":5000,"topics":[...]}
```

- O body do `202` traz `id` e `status` como campos adicionais.
- Uma tarefa inexistente responde `404`.
- As tarefas ficam em memória e se perdem num reinício da aplicação (ADR 0003).

## Troca de modelo

**Arquivo:** `gateway/config.yaml`. Altere o `model` do destino. Se o provider mudar, troque
também o `<<: *openai`/`*anthropic` e o preço. Exemplo, com o primário da F1 indo para a
Anthropic:

```yaml
  - model_name: ticket-classification
    litellm_params: {model: anthropic/claude-fake-large, timeout: 4, <<: *anthropic}
    model_info: *price-claude-large
```

**Comando** (reinicia só o gateway, ~13 s; nesse intervalo as features respondem com erro
explícito):

```bash
docker compose restart gateway && docker compose up -d --wait gateway
```

**Conferir:**

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "Meu pedido não chegou"}'
curl -s "localhost:8090/admin/calls?last=1"                            # → claude-fake-large
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)   # inalterado
```

Mantenha um **large** como primário: um mini muda as saídas fixadas pela suíte de
caracterização.

## Roteiro de governança

As recusas acontecem **no gateway**, então `/admin/calls` só conta as chamadas aceitas.

```bash
GW=localhost:4000
ASK='{"model": "ticket-classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'
COUNT='import json,sys; print(len(json.load(sys.stdin)), "chamada(s)")'

# Orçamento: chave roteiro-orcamento (US$ 0,0001). O 1º passo zera o gasto, para poder repetir.
curl -s -X POST localhost:8090/admin/reset > /dev/null
curl -s -X POST $GW/key/update -H "Authorization: Bearer sk-gateway-master-0001" \
  -H "Content-Type: application/json" -d '{"key": "sk-roteiro-orcamento-0001", "spend": 0}' > /dev/null
for i in 1 2; do
  curl -s -w ' %{http_code}\n' $GW/chat/completions -H "Authorization: Bearer sk-roteiro-orcamento-0001" \
    -H "Content-Type: application/json" -d "$ASK" | tail -c 160
done
# → 200 (custa ~US$ 0,00015); 429 "Budget has been exceeded!" (budget_exceeded)
curl -s localhost:8090/admin/calls | python3 -c "$COUNT"   # → 1 chamada(s)

# Limite de requisições: chave roteiro-limite (2 por minuto)
curl -s -X POST localhost:8090/admin/reset > /dev/null
for i in 1 2 3; do
  curl -s -o /dev/null -w '%{http_code}\n' $GW/chat/completions -H "Authorization: Bearer sk-roteiro-limite-0001" \
    -H "Content-Type: application/json" -d "$ASK"
done
# → 200, 200, 429 ("Rate limit exceeded")
curl -s localhost:8090/admin/calls | python3 -c "$COUNT"   # → 2 chamada(s)
```

Se o roteiro de limite for repetido dentro da mesma janela de 60 s, a recusa vem antes.

## Mapa de decisões

| ADR | nível | resumo |
|---|---|---|
| [0001](docs/adr/0001-providers-homologados-e-teto-de-gasto.md) | corporativa | Só OpenAI e Anthropic, via gateway; teto de US$ 50/30 dias para o helpdesk |
| [0002](docs/adr/0002-ai-gateway-litellm.md) | solução | LiteLLM Proxy self-hosted como serviço `gateway` na frente dos providers |
| [0003](docs/adr/0003-modo-de-execucao-por-feature.md) | solução | F1/F4 síncronas, F2 streaming SSE, F3 Asynchronous Request-Reply |
| [0004](docs/adr/0004-politica-de-fallback.md) | solução | Retry limitado + fallback técnico; mini em F1/F2/F3; F4 falha explícita |
| [0005](docs/adr/0005-governanca-de-chaves.md) | solução | Chave virtual por consumidor, com orçamento e RPM aplicados antes do provider |
| [0006](docs/adr/0006-capacidades-logicas.md) | software | A aplicação conhece 4 capacidades lógicas, e o gateway mapeia para modelos físicos |
| [0007](docs/adr/0007-banco-do-gateway.md) | solução | Serviço `gateway-db` (Postgres), exigido pelas chaves virtuais |
| [0008](docs/adr/0008-leitura-da-metrica.md) | software | Leitura da Main Sequence nas três versões; `schemas` estável por natureza |
