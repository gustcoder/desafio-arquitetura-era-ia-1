# 🚀 Desafio MBA Engenharia de Software com IA - Full Cycle

![Status](https://img.shields.io/badge/Status-Concluido-green?style=for-the-badge&logo=github)
![IA](https://img.shields.io/badge/Focus-AI%20Engineering-blueviolet?style=for-the-badge&logo=openai)
![FullCycle](https://img.shields.io/badge/School-FullCycle-yellow?style=for-the-badge)

# Helpdesk com IA: da integração frágil à arquitetura resiliente

Fork do desafio do módulo **Arquitetura na Era da IA** (enunciado original em
<https://github.com/devfullcycle/desafio-arquitetura-era-ia-1>).

| marco | conteúdo |
|---|---|
| tag `v1-coupled` | a aplicação como recebida + suíte de caracterização |
| tag `v2-decoupled` | a aplicação refatorada, já atrás do AI Gateway, com o mesmo comportamento |
| `main` | a versão final, com governança, resiliência e o modo de execução de cada feature |

## Visão geral

A aplicação não conhece mais nenhum provider, modelo físico ou credencial.

- Cada feature pede uma **capacidade lógica** (`ticket-classification`, `reply-suggestion`,
  `topics-report`, `order-extraction`) a um **AI Gateway self-hosted** (LiteLLM Proxy, serviço
  `gateway`), usando uma chave virtual própria.
- O gateway decide o modelo físico e concentra o resto:
  - credenciais dos providers;
  - preços, orçamentos e limites por chave;
  - timeout, retry com backoff e cadeia de fallback de cada capacidade.
- Por isso, trocar um modelo é editar `gateway/config.yaml` e reiniciar só o gateway.
- No código, o único componente que fala com o gateway é `app/helpdesk/adapters/gateway.py`,
  montado no ponto de composição (`main.py`). As features dependem só do port
  `ports.LLMGateway`.

Cada feature é entregue no modo que o seu contrato pede (ADR 0003):

| feature | modo | resultado medido |
|---|---|---|
| F1 classificar | síncrono | ~1,1 s |
| F2 sugestão | streaming SSE | primeiro trecho em ~1 s, em vez de 16 s de tela parada |
| F3 relatório | assíncrono (202 + polling + 303) | aceito em ~35 ms; o mês inteiro fica pronto em ~50 s, com 8 lotes em paralelo |
| F4 extração | síncrono | ~1,1 s |

**Quando um provider cai**, o gateway faz até 3 tentativas no primário (com backoff, só para
falhas transitórias; timeout não é repetido) e passa para o modelo **large equivalente no outro
provider**. A resposta é a mesma e ninguém percebe além da latência:

- F1 ~5 s com o primário travado;
- F1 ~6 s com o primário em `500`.

**Se os dois large caírem:**

- F1, F2 e F3 caem para um modelo mini. Ele dá a mesma resposta na F1 e na F3, e um rascunho
  mais curto na F2, que o atendente edita.
- A F4 **falha explicitamente** com `503`, porque um número de pedido errado numa automação sem
  revisão humana custa mais que nenhuma resposta (ADR 0004).

**Garantias com tudo fora:**

- nenhuma feature pendura a borda;
- as síncronas erram em até 13 s;
- a F2 manda `event: error`;
- a F3 chega a `failed` com motivo.

## Diagnóstico da v1

Medido na tag `v1-coupled` (`git checkout v1-coupled`, `cp .env.example .env`,
`docker compose up -d --build --wait`). Todas as chamadas
foram feitas **pela borda** (`localhost:8000`) e conferidas no registro do provider simulado
(`localhost:8090/admin/calls`). Antes de cada cenário, `curl -s -X POST localhost:8090/admin/reset`.

### Dor 1: o relatório do mês não chega

```bash
curl -s -w '\nstatus=%{http_code} total=%{time_total}s\n' -X POST localhost:8000/reports/topics \
  -H 'Content-Type: application/json' -d '{"start":"2026-08-01","end":"2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=5000"   # repetido nos minutos seguintes
```

**Observado:**

- `504 Gateway Time-out` do nginx da borda em **30,03 s**.
- No momento do 504 o provider tinha recebido 4 chamadas `topics`. 60 s depois eram 10.
- A aplicação continuou trabalhando depois que o cliente desistiu. A última das **34 chamadas**
  (5.000 tickets em lotes de 150) foi às 14:31:25, **5 min 23 s** depois da primeira.
- Cada lote leva cerca de 10 s no `claude-fake-large`: 0,8 s até o primeiro token mais cerca de 360
  tokens de saída a 40 tokens/s.
- Foram 222.114 tokens de entrada e 12.162 de saída, cerca de **US$ 0,85**, por um relatório
  que ninguém recebeu (fricção 2: *desistir não é cancelar*).
- Até um único dia (137 tickets, 1 lote) leva 9,8 s.

**Causa:**

- `app/helpdesk/main.py:30-32`: a rota é síncrona e só responde depois que o relatório
  inteiro fica pronto.
- `app/helpdesk/report.py:15-18`: os lotes rodam **um depois do outro**. 34 × ~10 s ≈ 340 s,
  mais de 10 vezes os 30 s de `proxy_read_timeout` em `edge/nginx.conf:21`.
- Nada liga o fim da conexão HTTP ao laço de lotes, que continua rodando na threadpool do
  FastAPI até o último lote.

### Dor 2: o atendente espera ~16 s olhando uma tela parada

```bash
curl -sN -o /dev/null -w 'status=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s\n' \
  -X POST localhost:8000/tickets/reply-suggestion -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

**Observado:**

- `status=200 ttfb=15.96s total=15.96s`: o primeiro byte chega junto com o último.
- `/admin/calls` registra 1 chamada `suggest` em `claude-fake-large` com `stream: false`.
  A saída tem cerca de 600 tokens, que a 40 tokens/s dão uns 15 s de geração mais 0,8 s até o
  primeiro token.
- O texto é gerado aos poucos pelo provider, mas acumulado inteiro antes de responder.

**Causa:**

- `app/helpdesk/llm.py:21`: `messages.create(...)` sem `stream=True`.
- `app/helpdesk/suggestion.py:6` espera o texto completo.
- `app/helpdesk/main.py:20-22` devolve um JSON único (`ReplySuggestion`) no fim.

### Dor 3: com um provider fora do ar ou travado, parte do helpdesk para

```bash
# provider travado
curl -s -X POST localhost:8090/admin/failures -H 'Content-Type: application/json' \
  -d '{"provider":"openai","mode":"timeout"}'
curl -s -o /dev/null -w 'status=%{http_code} total=%{time_total}s\n' -X POST localhost:8000/tickets/classification \
  -H 'Content-Type: application/json' -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
# (idem para /tickets/extraction)

# provider com erro
curl -s -X POST localhost:8090/admin/failures -H 'Content-Type: application/json' \
  -d '{"provider":"openai","mode":"error_500"}'
curl -s -w '\nstatus=%{http_code} total=%{time_total}s\n' -X POST localhost:8000/tickets/classification \
  -H 'Content-Type: application/json' -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
curl -s "localhost:8090/admin/calls?last=10"
```

**Observado:**

- **`timeout`:** F1 e F4 terminam em `504` da borda aos **30,0 s**. Em `/admin/calls`, 1 chamada
  `classify` e 1 `extract` ficam em aberto (`duration_ms: null`).
- O SDK segue esperando do lado da aplicação, porque o padrão é `read=600 s` com `max_retries=2`.
  Cada requisição pode prender uma thread do servidor por até 3 × 600 s.
- **`error_500`:** F1 responde `500 Internal Server Error` em 1,2 s, e `/admin/calls` mostra
  **3 chamadas** `classify` ao `gpt-fake-large` (1 + 2 retries automáticos do SDK, com
  backoff de 0,5 s a 8 s).
- Em nenhum dos casos há outro destino. F1 e F4 dependem só da OpenAI, F2 e F3 só da Anthropic:
  derrubar um provider derruba metade das features.

**Causa:**

- `app/helpdesk/llm.py:8-9`: os clientes são criados sem `timeout` nem `max_retries`, e valem os
  padrões dos SDKs. Conferido no container: `openai 3.19.0` e `anthropic 1.8.0` usam
  `Timeout(connect=5.0, read=600)` e `max_retries=2` (fricção 3).
- `app/helpdesk/classification.py:11` e `extraction.py:12` chamam `call_openai` diretamente,
  `suggestion.py:6` e `report.py:18` chamam `call_anthropic`. O provider está fixo no código de
  cada feature, sem fallback.

### Dor 4: trocar o modelo de uma feature exige mudar código e reconstruir

```bash
# alteração TEMPORÁRIA, desfeita antes da tag v1-coupled
sed -i 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose restart app                 # só reiniciar
curl -s -X POST localhost:8000/tickets/classification -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
curl -s "localhost:8090/admin/calls?last=1"   # → gpt-fake-large
docker compose up -d --build --wait app    # rebuild da imagem
curl -s -X POST localhost:8000/tickets/classification -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
curl -s "localhost:8090/admin/calls?last=1"   # → gpt-fake-mini
git checkout app/helpdesk/config.py && docker compose up -d --build --wait app
```

**Observado:**

- Depois de só reiniciar, a chamada ainda vai para `gpt-fake-large`.
- Só depois do **rebuild da imagem** ela aparece como `gpt-fake-mini`.
- Trocar o modelo exige um commit em `app/`, um build e um deploy da aplicação.

**Causa:**

- `app/helpdesk/config.py:10-13`: os nomes dos modelos físicos estão no código.
- `app/Dockerfile:6`: `COPY helpdesk ./helpdesk` grava esse código na imagem.
- A escolha do provider também está no código de cada feature (ver dor 3). Trocar de provider
  é ainda pior: muda formato de API, SDK e credencial.

### Reconhecimento: large × mini (fricção 4)

Comparação feita direto no provider, nos 200 primeiros tickets de `data/tickets.jsonl`:

| Tarefa | large × mini |
|---|---|
| `classify` | **0/200** divergem: saída idêntica |
| `topics` | lote de 150 tickets: saída **idêntica** (mesmos temas, contagens e exemplos) |
| `extract` | **60/200** divergem. Em 31 o `order_number` do mini está **errado** (pega o primeiro número de 6 dígitos, que pode ser a nota fiscal: TK-00002 → `#530720` em vez de `#605065`). Em 37 o mini **perde o produto** (`null`) |
| `suggest` | o mini gera um texto **menos da metade do tamanho** (1.066 contra 2.402 caracteres), com os mesmos parágrafos-base e menos conteúdo |

## Como rodar

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Serviços:

| serviço | papel | ADR |
|---|---|---|
| `provider-fake` | provider simulado (`localhost:8090`) | — |
| `edge` | borda nginx (`localhost:8000`) | — |
| `app` | o helpdesk | — |
| `gateway` | LiteLLM Proxy (`localhost:4000`, publicado para o roteiro de governança) | 0002 |
| `gateway-db` | Postgres do gateway | 0007 |

A primeira subida leva ~1 min, por causa das migrações do banco do gateway. As chaves virtuais
são criadas automaticamente: o healthcheck do gateway só fica verde depois disso.

> Se você já tinha um `.env` da versão original, copie de novo o `.env.example`. Ele ganhou
> `LITELLM_MASTER_KEY`, `HELPDESK_GATEWAY_KEY` e `GATEWAY_DB_PASSWORD`.

### Testes

Com o compose no ar, tudo roda pela borda (`localhost:8000`). As URLs podem ser trocadas por
`EDGE_URL`, `PROVIDER_URL` e `GATEWAY_URL`.

```bash
# caracterização (~50 s): as 4 features, corpo das respostas fixado em golden/
uv run --with-requirements tests/requirements.txt pytest tests/characterization -q

# aceitação (~3,5 min): fluxos, fallback, modelo fraco, timeout, midstream e governança
uv run --with-requirements tests/requirements.txt pytest tests/acceptance -q
```

Sem `uv`: `pip install -r tests/requirements.txt && pytest tests/characterization -q`.

- **`tests/characterization/`** é a mesma suíte nas tags `v1-coupled` e `v2-decoupled`
  (`git diff v1-coupled v2-decoupled -- tests/characterization/` vazio).
- Na `main`, só `test_suggestion.py` e `test_report.py` foram atualizados para o contrato
  novo (streaming e assíncrono). Eles comparam o texto montado dos trechos e o relatório
  obtido pelo 303 com **os mesmos goldens** da v1.
- **`tests/acceptance/`** percorre os critérios de aceite provocando falhas pelo
  `/admin/failures` e conferindo `/admin/calls`.

### Métrica de acoplamento

Só usa a biblioteca padrão do Python (3.10+). Recebe a pasta `app/helpdesk/` de qualquer checkout
e grava `metrics/results/<nome>.csv` e `metrics/results/<nome>.svg` (gráfico A × I com a
Main Sequence):

```bash
python3 metrics/coupling.py app/helpdesk main                # checkout atual
git worktree add ../v1 v1-coupled                            # medir uma tag
python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree add ../v2 v2-decoupled
python3 metrics/coupling.py ../v2/app/helpdesk v2-decoupled
```

## Métrica

Régua do requisito 3 (`metrics/coupling.py`). Zona de dor: `A < 0,5`, `I < 0,5` e `D ≥ 0,5`.

| | v1-coupled | v2-decoupled | main |
|---|---|---|---|
| gráfico | [v1-coupled.svg](metrics/results/v1-coupled.svg) | [v2-decoupled.svg](metrics/results/v2-decoupled.svg) | [main.svg](metrics/results/main.svg) |
| na zona de dor | `config` (D 1,00), `schemas` (D 1,00), `llm` (D 0,80) | `schemas` (D 1,00) | `schemas` (D 1,00) |

**Leitura (detalhes no ADR 0008 e em `docs/refactoring-plan.md`):**

- **v1.** Os componentes mais estáveis do grafo eram os mais concretos e voláteis:
  - `config`, com Ca 6, carregava chaves, URLs e nomes de modelos;
  - `llm`, com Ca 4, conhecia dois SDKs e dois providers.

  As features (I 0,75 a 0,80) dependiam diretamente deles. Era a dor 4 em forma de número.
- **v2.**
  - **`llm` → `ports` + `adapters.gateway`.** A dependência foi invertida: `ports` é abstrato e
    estável (A 1,00, I 0, D 0), e o adaptador concreto é importado só por `main` (Ca 1).
  - **`config` foi dissolvido.** As chaves e os modelos foram para o gateway, e a configuração
    de implantação passou a ser lida só no ponto de composição. O piloto mostrou que só reduzir
    o Ca dele não bastava, porque I continuava 0 (revisão 1 do plano).
  - **`tickets` → `ports.TicketSource` + `adapters.tickets`.**
  - As features passaram a depender só de `ports` e `schemas` (I 0,67, D 0,33).
- **main.**
  - `ports` ganhou o contrato de streaming e a `GatewayError` (A 0,67, D 0,33).
  - A F3 ganhou o ciclo de vida assíncrono dentro do próprio componente (`report`).
  - Nada novo entrou na zona de dor.

**Exceção declarada:** `schemas`, os tipos de valor do contrato fixo do helpdesk (entradas e
resultados das 4 features). Ele é concreto, sem dependências e sem comportamento, e só muda se
o contrato com os clientes mudar (ADR 0008).

- O componente que chama o gateway (`adapters.gateway`, I 0,50, D 0,50) e as features
  (I 0,67, D 0,33) **não** são exceção e estão fora da zona.
- O código que chama o gateway está num único componente:
  **`app/helpdesk/adapters/gateway.py`**. Nenhuma feature o importa, só `main.py`.

## Tabela de capacidades

Configuração em `gateway/config.yaml`. Tentativas máximas **por destino**:

- até **3** (1 + 2 retries) em falha transitória (`500`, `503`, `429`), com backoff de
  0,5 s × 2ⁿ + jitter, ou o `Retry-After` do provider;
- **1** em timeout (vai direto ao próximo destino) e em `400`/`401`.

O SDK da aplicação não repete nada (`max_retries=0`).

| capacidade lógica | feature | modelo primário | fallback técnico | política com modelo fraco | timeout por destino | tentativas máx. (primário / fallback / fraco) |
|---|---|---|---|---|---|---|
| `ticket-classification` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | aceita `openai/gpt-fake-mini` | 4 s | 3 / 3 / 3 |
| `reply-suggestion` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita `anthropic/claude-fake-mini` | 4 s até o 1º trecho | 3 / 3 / 3 |
| `topics-report` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita `anthropic/claude-fake-mini` | 15 s por lote | 3 / 3 / 3 (por lote) |
| `order-extraction` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **não aceita**: falha explícita | 4 s | 3 / 3 / — |

## Tabela de fallback

O que acontece **sem nenhum modelo large disponível** (os dois large em `error_500`):

| feature | comportamento | resposta | status |
|---|---|---|---|
| F1 | responde com `gpt-fake-mini` (mesma classificação do large) | `{"ticket_id", "category", "priority"}` | `200` (~10 s) |
| F2 | responde com `claude-fake-mini` (rascunho mais curto) | stream de `data: {"chunk"}` + `event: end` | `200` |
| F3 | a tarefa conclui com `claude-fake-mini` (mesmo relatório do large) | status `303` → relatório completo | `202`, depois `303` e `200` |
| F4 | **falha explicitamente**, sem chamar mini | `{"detail": "Nenhum modelo disponível para a capacidade order-extraction (gateway respondeu 500)"}` | `503` (~9 s) |

Com os **dois providers inteiros fora**, ou com o gateway inacessível:

| feature | resposta |
|---|---|
| F1 e F4 | `503` com `detail` em até 13 s |
| F2 | `200` + `event: error` com `{"ticket_id", "message": "A geração foi interrompida"}` |
| F3 | status `200 {"state": "failed", "reason": "..."}` em ~14 s |

## Fluxos

### F1 — classificar: síncrono

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

Erro explícito: `503 {"detail": "..."}` se nenhuma capacidade responder em 13 s.

### F2 — sugerir resposta: streaming (SSE)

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

- O cliente concatena os `chunk` na ordem.
- Uma falha depois do `200` chega como evento, e o stream termina logo em seguida:

```text
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}
```

Para ver a falha no meio do stream:

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "midstream_error"}'
```

### F3 — relatório de temas: Asynchronous Request-Reply

```bash
# 1) pedir: 202 + Location + Retry-After
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# HTTP/1.1 202 Accepted
# location: /reports/topics/status/7f3a...
# retry-after: 5
# {"id":"7f3a...","state":"pending","status":"/reports/topics/status/7f3a..."}

# 2) consultar o status (a cada Retry-After segundos)
curl -si localhost:8000/reports/topics/status/<id>
# 200 {"state":"running","progress":"2400/5000"}
# 200 {"state":"failed","progress":"0/5000","reason":"..."}      (se não conseguir terminar)
# 303 See Other + location: /reports/topics/<id>                  (quando done)

# 3) buscar o resultado (ou seguir o 303 direto com -L)
curl -s localhost:8000/reports/topics/<id>
curl -sL localhost:8000/reports/topics/status/<id>
# 200 {"start":"2026-08-01","end":"2026-08-31","total_tickets":5000,"topics":[...]}
```

- O body do `202` traz `id` e `status`, campos adicionais ao contrato sugerido.
- Status de uma tarefa inexistente: `404`.
- As tarefas ficam em memória e se perdem num reinício da aplicação (fora de escopo, ADR 0003).

### F4 — extrair dados do pedido: síncrono

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","order_number":"#481516","product":null}
```

Erro explícito: `503 {"detail": "..."}`, inclusive quando não há modelo large (sem fallback para
mini).

## Troca de modelo

**Arquivo:** `gateway/config.yaml`. Altere o `model` (e, se mudar de provider, o
`<<: *openai`/`<<: *anthropic` e o `model_info` de preço) do destino desejado. Exemplo: passar
o primário da F1 da OpenAI para a Anthropic.

```yaml
  - model_name: ticket-classification
    litellm_params: {model: anthropic/claude-fake-large, timeout: 4, <<: *anthropic}
    model_info: *price-claude-large
```

**Comando:** reinicie só o gateway (~13 s; nesse intervalo as features respondem com erro
explícito):

```bash
docker compose restart gateway && docker compose up -d --wait gateway
```

**Conferir:**

```bash
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "Meu pedido não chegou"}'
curl -s "localhost:8090/admin/calls?last=1"          # → "model": "claude-fake-large"
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)   # inalterado
```

> Mantenha um modelo **large** como primário: um mini muda as saídas que a suíte de
> caracterização fixa.

## Roteiro de governança

As chaves de roteiro são criadas automaticamente (ADR 0005). As recusas acontecem **no
gateway**, então `/admin/calls` só registra as chamadas aceitas.

```bash
GW=localhost:4000
MASTER="Authorization: Bearer sk-gateway-master-0001"
ASK='{"model": "ticket-classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'

curl -s -X POST localhost:8090/admin/reset > /dev/null

# --- Orçamento: chave roteiro-orcamento (max_budget US$ 0,0001) ---
# 0) zera o gasto, para o roteiro poder ser repetido
curl -s -X POST $GW/key/update -H "$MASTER" -H "Content-Type: application/json" \
  -d '{"key": "sk-roteiro-orcamento-0001", "spend": 0}' > /dev/null
# 1) aceita: custa ~US$ 0,00015 e passa do orçamento
curl -s -w '\n%{http_code}\n' $GW/chat/completions -H "Authorization: Bearer sk-roteiro-orcamento-0001" \
  -H "Content-Type: application/json" -d "$ASK"
# 2) recusada: 429 {"error": {"message": "Budget has been exceeded! ...", "type": "budget_exceeded"}}
curl -s -w '\n%{http_code}\n' $GW/chat/completions -H "Authorization: Bearer sk-roteiro-orcamento-0001" \
  -H "Content-Type: application/json" -d "$ASK"
curl -s "localhost:8090/admin/calls" | python3 -c "import json,sys; print(len(json.load(sys.stdin)), 'chamada(s)')"
# → 1 chamada(s): a recusada não chegou ao provider

# --- Limite de requisições: chave roteiro-limite (2 por minuto) ---
curl -s -X POST localhost:8090/admin/reset > /dev/null
for i in 1 2 3; do
  curl -s -o /dev/null -w '%{http_code}\n' $GW/chat/completions \
    -H "Authorization: Bearer sk-roteiro-limite-0001" -H "Content-Type: application/json" -d "$ASK"
done
# → 200, 200, 429 ("Rate limit exceeded ... Limit type: requests. Current limit: 2")
curl -s "localhost:8090/admin/calls" | python3 -c "import json,sys; print(len(json.load(sys.stdin)), 'chamada(s)')"
# → 2 chamada(s)
```

Se o roteiro de limite for repetido dentro do mesmo minuto, a recusa vem antes. A janela é de
60 s.

## Mapa de decisões

| ADR | nível | resumo |
|---|---|---|
| [0001](docs/adr/0001-providers-homologados-e-teto-de-gasto.md) | corporativa | Só OpenAI e Anthropic, acessados pelo gateway; teto de US$ 50/30 dias para o helpdesk |
| [0002](docs/adr/0002-ai-gateway-litellm.md) | solução | LiteLLM Proxy self-hosted como serviço `gateway`, entre a aplicação e os providers |
| [0003](docs/adr/0003-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas, F2 em streaming SSE, F3 em Asynchronous Request-Reply (uma seção por feature) |
| [0004](docs/adr/0004-politica-de-fallback.md) | solução | Retry limitado + fallback técnico para o large do outro provider; mini em F1/F2/F3; F4 falha explícita |
| [0005](docs/adr/0005-governanca-de-chaves.md) | solução | Uma chave virtual por consumidor, com orçamento e RPM aplicados antes do provider |
| [0006](docs/adr/0006-capacidades-logicas.md) | software | A aplicação conhece 4 capacidades lógicas, e o gateway mapeia para modelos físicos |
| [0007](docs/adr/0007-banco-do-gateway.md) | solução | Serviço `gateway-db` (Postgres), exigido pelas chaves virtuais do LiteLLM |
| [0008](docs/adr/0008-leitura-da-metrica.md) | software | Leitura da Main Sequence nas três versões; `schemas` estável por natureza |

Plano, piloto, revisão e handoff da refatoração: [`docs/refactoring-plan.md`](docs/refactoring-plan.md).
