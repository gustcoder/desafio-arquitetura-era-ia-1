# Plano de refatoração: de `v1-coupled` a `v2-decoupled`

Refatoração é mudança de estrutura **sem mudança de comportamento**. Os juízes deste plano são
dois instrumentos determinísticos:

- **Testes:** a suíte de caracterização (`tests/characterization/`) precisa passar, sem nenhuma
  alteração, contra cada passo.
- **Métrica:** `python metrics/coupling.py app/helpdesk <nome>` (régua do requisito 3) mostra se
  o passo moveu os componentes na direção planejada.

## 1. Ponto de partida (medição da `v1-coupled`)

| componente | Ca | Ce | I | A | D | leitura |
|---|---:|---:|---:|---:|---:|---|
| `config` | 6 | 0 | 0.00 | 0.00 | **1.00** | zona de dor: todo mundo depende dele, e ele carrega o que é mais volátil (chaves, URLs e nomes de modelos físicos) |
| `schemas` | 5 | 0 | 0.00 | 0.00 | **1.00** | zona de dor pela fórmula: tipos de valor do contrato |
| `llm` | 4 | 1 | 0.20 | 0.00 | **0.80** | zona de dor: as 4 features dependem de um módulo concreto que conhece dois SDKs e dois providers |
| `tickets` | 1 | 1 | 0.50 | 0.00 | 0.50 | limite da zona: leitura concreta de arquivo, chamada direto pela F3 |
| `classification`, `extraction`, `suggestion` | 1 | 3 | 0.75 | 0.00 | 0.25 | ok pela fórmula, mas cada uma escolhe provider e modelo |
| `report` | 1 | 4 | 0.80 | 0.00 | 0.20 | idem |
| `main` | 0 | 5 | 1.00 | 0.00 | 0.00 | ok |

O problema estrutural é o do diagnóstico: as features dependem de detalhes concretos e voláteis
(provider, modelo, formato de API, credencial), e esses detalhes estão nos componentes mais
estáveis do grafo (`config` e `llm`). Na direção certa, os componentes estáveis seriam abstratos
e os detalhes voláteis ficariam na ponta instável.

## 2. Componentes-alvo e estratégia

| alvo | estratégia | efeito esperado na métrica |
|---|---|---|
| `llm` | **Inverter a dependência.** Criar `ports` com o protocolo `LLMGateway` (pedir uma *capacidade* por nome lógico). `llm` vira `adapters.gateway`, o único componente que fala com o AI Gateway (um SDK, um formato, uma chave do gateway). As features recebem o port por injeção, montada em `main`. | `ports`: A=1, I=0, D=0 (abstrato e estável). Adaptador: Ca 4 → 1, sai da zona de dor. |
| `config` | **Reduzir Ca.** Credenciais, base URLs dos providers e nomes de modelos físicos saem da aplicação e vão para a configuração do gateway. `config` fica só com URL e chave do gateway, caminho dos tickets e parâmetros do relatório. | Ca 6 → ~2 e D menor. |
| `tickets` | **Inverter a dependência.** A F3 passa a depender de um protocolo `TicketSource` em `ports`. A leitura do JSONL vira um adaptador. | sai do limite da zona. |
| features | **Depender só de abstrações.** Cada feature conhece só o nome lógico da sua capacidade, o port e os seus tipos. | I continua alto (são a ponta instável), sem depender de concretos voláteis. |
| `schemas` | **Nenhuma.** São os tipos de valor do contrato fixo do helpdesk, a candidata natural a "estável por natureza" no ADR da métrica. | permanece em (0, 0). |
| `main` | **Ponto de composição.** É o único lugar que conhece os concretos e monta o grafo. | I=1. |

Fica de fora a ideia de compor em vez de herdar: a v1 não tem herança a desfazer.

## 3. Critério de pronto (`v2-decoupled`)

1. Suíte de caracterização passando **sem alteração** (`git diff v1-coupled -- tests/characterization/` vazio).
2. Nenhum componente na zona de dor (`A < 0,5`, `I < 0,5` e `D ≥ 0,5`), exceto os declarados
   estáveis por natureza no ADR da métrica. O componente que chama o gateway e as features
   **não** podem ser exceção.
3. O SDK que chama o gateway é importado em **um único componente**, e só `main` importa esse
   componente.
4. `grep -rE "gpt-fake|claude-fake" app/` e
   `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` vazios.
5. `/admin/calls` mostra os mesmos modelos large da v1 por trás de cada capacidade.

## 4. Piloto: `llm` → `ports` + `adapters.gateway`

**Por que este componente.** É o que mais concentra a dor do diagnóstico: conhece dois SDKs,
dois providers e as credenciais, e as 4 features dependem dele. Também é onde o gateway entra,
então o piloto testa as duas apostas do plano de uma vez: a inversão de dependência e o gateway
na frente dos providers.

**O que mudou:**

- Criados `ports.LLMGateway` (Protocol) e `adapters/gateway.py` (`GatewayClient`): um SDK
  (`openai`, formato Chat Completions do gateway), nome lógico como `model`, chave virtual do
  gateway e `max_retries=0`.
- `llm.py` foi removido. As features recebem o port por parâmetro e cada uma declara o nome
  lógico da sua capacidade.
- `config.py` perdeu as chaves, as base URLs e os modelos físicos, e ficou com URL, chave e
  timeout do gateway, o caminho dos tickets e os parâmetros do relatório.
- O gateway (LiteLLM) entrou no compose com os 4 nomes lógicos mapeados para os **mesmos
  modelos large** da v1.

**Medição antes e depois** (`python metrics/coupling.py app/helpdesk pilot`):

| componente | antes (v1) Ca/Ce · I · A · D | depois do piloto Ca/Ce · I · A · D |
|---|---|---|
| `llm` → `adapters.gateway` | 4/1 · 0.20 · 0.00 · **0.80** | 1/2 · 0.67 · 0.00 · 0.33 |
| `ports` (novo) | — | 5/0 · 0.00 · 1.00 · 0.00 |
| `config` | 6/0 · 0.00 · 0.00 · **1.00** | 3/0 · 0.00 · 0.00 · **1.00** |
| `classification`, `extraction`, `suggestion` | 1/3 · 0.75 · 0.00 · 0.25 | 1/2 · 0.67 · 0.00 · 0.33 |
| `report` | 1/4 · 0.80 · 0.00 · 0.20 | 1/4 · 0.80 · 0.00 · 0.20 |
| `tickets` | 1/1 · 0.50 · 0.00 · 0.50 | 1/1 · 0.50 · 0.00 · 0.50 |

**Testes:** 28/28 da suíte de caracterização passando, sem alteração.
**`/admin/calls`:** `classify` e `extract` em `gpt-fake-large`, `suggest` e `topics` em
`claude-fake-large`, exatamente como na v1, agora chegando via gateway.

**O que o piloto mostrou:**

- A inversão funcionou como previsto. O adaptador saiu da zona de dor (D 0,80 → 0,33) e a
  abstração nova ficou sobre a Main Sequence.
- A estratégia para `config` **falhou**. O Ca caiu de 6 para 3, mas D continuou em 1,00.
  Enquanto `config` tiver Ce = 0, I = Ce/(Ce+Ca) fica em 0 para qualquer Ca > 0. Reduzir os
  dependentes de um módulo concreto e sem dependências não o tira da zona de dor.
- Olhando o conteúdo que sobrou, `config` era um módulo "saco de constantes" que juntava
  coisas de donos diferentes:
  - URL e chave do gateway: decisão de implantação;
  - limite de saída: detalhe da chamada ao modelo;
  - tamanho do lote: fato da janela de contexto, que pertence à F3;
  - caminho do arquivo: detalhe da fonte de tickets.

## 5. Revisões do plano

### Revisão 1 (depois do piloto): dissolver `config` em vez de só reduzir o seu Ca

- **Original:** "Reduzir Ca de `config`, que fica com URL/chave do gateway, caminho dos tickets
  e parâmetros do relatório."
- **Revisado:** `config` deixa de existir, e cada valor vai para o seu dono:
  - URL, chave e timeout do gateway e o caminho dos tickets são lidos do ambiente **só no
    ponto de composição** (`main`) e passados aos construtores dos adaptadores;
  - `MAX_OUTPUT_TOKENS` vai para `adapters.gateway`;
  - `TICKETS_PER_CALL` vai para `report`, junto do comentário que o justifica (janela de 8.000
    tokens).
- **Por quê:** a medição do piloto mostrou que a estratégia original não move o componente, e
  a leitura do conteúdo mostrou que o problema não era o número de dependentes. O problema era
  que configuração de implantação estava num módulo estável importado por quem não deveria
  conhecê-la. Configuração lida no ponto de composição é injeção de dependência, e não um truque
  para a fórmula: nenhum import foi criado para mover número.
- **Consequência:** `tickets` passa a ser tratado como o `llm` foi no piloto. Ganha o port
  `TicketSource`, vira `adapters.tickets` e recebe o caminho pelo construtor. Sem isso ele
  continuaria importando `config`.

## 6. Handoff para o agente

*A preencher ao final da refatoração.*
