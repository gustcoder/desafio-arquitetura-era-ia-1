# Helpdesk com IA: da integração frágil à arquitetura resiliente

Fork do desafio do módulo **Arquitetura na Era da IA** (enunciado original em
<https://github.com/devfullcycle/desafio-arquitetura-era-ia-1>).

## Diagnóstico da v1

Ambiente: `cp .env.example .env && docker compose up -d --build --wait`. Todas as chamadas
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

### Testes de caracterização

Exercitam as 4 features **pela borda** (`localhost:8000`) e fixam o corpo das respostas
(`tests/characterization/golden/`). Usam só `POST /admin/reset` do provider simulado, para
garantir o modo normal. Com o compose no ar:

```bash
uv run --with-requirements tests/requirements.txt pytest tests/characterization -q
```

Sem `uv`: `pip install -r tests/requirements.txt && pytest tests/characterization -q`.
As URLs podem ser trocadas por `EDGE_URL` e `PROVIDER_URL`.

### Métrica de acoplamento

Só usa a biblioteca padrão do Python (3.10+). Recebe a pasta `app/helpdesk/` de qualquer checkout
e grava `metrics/results/<nome>.csv` e `metrics/results/<nome>.svg` (gráfico A × I com a
Main Sequence):

```bash
python3 metrics/coupling.py app/helpdesk main                # checkout atual
git worktree add ../v1 v1-coupled                            # medir uma tag
python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
```
