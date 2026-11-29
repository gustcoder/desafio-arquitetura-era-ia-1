# 0008. Leitura da métrica de acoplamento e componentes estáveis por natureza

- Status: aceita
- Data: 2026-11-29
- Nível: software

## Contexto

A régua é a do requisito 3, implementada em `metrics/coupling.py`:

- componente = módulo `.py` de `app/helpdesk/`, exceto `__init__.py`;
- dependência = import que resolve para outro componente;
- `I = Ce/(Ce+Ca)`;
- `A` = classes que herdam de `Protocol` ou `ABC` sobre o total de classes;
- `D = |A+I-1|`.

Zona de dor: `A < 0,5`, `I < 0,5` e `D ≥ 0,5`.

| versão | componentes na zona de dor |
|---|---|
| `v1-coupled` | `config` (D 1,00), `schemas` (D 1,00), `llm` (D 0,80) |
| `v2-decoupled` | `schemas` (D 1,00) |
| `main` | `schemas` (D 1,00) |

## Opções consideradas

1. Mover `schemas` para fora da zona: torná-lo "abstrato" ou fazer com que importe algo.
   Seria desenhar o código em função da fórmula: um import ou um Protocol sem papel nenhum.
2. Declarar `schemas` estável por natureza, com justificativa.

## Decisão

**Opção 2.** `schemas` é o **único** componente declarado estável por natureza.

**Justificativa:**

- `schemas` contém só os tipos de valor pydantic do **contrato do helpdesk**:
  - entradas: `TicketInput` e `PeriodInput`;
  - resultados: `Classification`, `OrderData`, `Topic` e `TopicsReport`.
- O enunciado declara esse contrato fixo: "as quatro features são fixas no que recebem e no
  resultado que produzem".
- O módulo não tem comportamento nem dependência de nada volátil (provider, modelo, formato de
  API, credencial). Mudar `schemas` é mudar o contrato com os clientes, que é justamente o que
  não deve acontecer.
- Ser concreto, estável e muito usado é o esperado para tipos de valor. O ponto (0, 0) aqui
  não indica rigidez que doa.

**Não são exceção**, e estão fora da zona de dor pela própria fórmula:

- o componente que chama o gateway, `adapters.gateway` (I 0,50, D 0,50);
- os componentes das features: `classification`, `extraction`, `suggestion` e `report`
  (I 0,67, D 0,33).

**Leitura dos componentes de fronteira (I = 0,50):** `adapters.gateway` e `adapters.tickets`
importam só o port que implementam (Ce = 1) e são importados só pelo ponto de composição
(Ca = 1). Ficam no limite do triângulo, mas fora dele.

- Os dois são concretos e voláteis: mudam quando muda o gateway ou a fonte de tickets.
- Ninguém além de `main` depende deles, então essa volatilidade não se propaga.
- Não acrescentamos dependências para empurrá-los: o número reflete a estrutura certa, com um
  dependente e uma dependência.

**O que saiu de onde:**

- **`llm` (D 0,80) → `ports` + `adapters.gateway`.** A dependência foi invertida: as features
  passaram a depender de um Protocol (`ports`, A 0,67, D 0,33), e o concreto passou a ser
  conhecido só por `main`.
- **`config` (D 1,00) → dissolvido.** As chaves, URLs e modelos físicos foram para o gateway.
  A configuração de implantação passou a ser lida só no ponto de composição, e cada constante
  foi para o seu dono. O piloto mostrou que só reduzir o Ca de `config` não o tiraria da zona
  (revisão 1 do plano).
- **`tickets` (D 0,50) → `ports.TicketSource` + `adapters.tickets`.**

## Consequências

- O critério de pronto da refatoração é verificável por um comando
  (`python3 metrics/coupling.py app/helpdesk main`).
- Qualquer componente novo na zona de dor que não seja `schemas` é regressão.
- Se `schemas` começar a ganhar comportamento (regras ou chamadas), a exceção deixa de valer.

## Evidência

- `metrics/results/v1-coupled.csv`, `v2-decoupled.csv` e `main.csv`, com os gráficos `.svg`.
- Rodar `python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled` sobre um worktree da tag
  reproduz o CSV versionado.
