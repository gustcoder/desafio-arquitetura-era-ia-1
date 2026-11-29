# 0001. Aceitar só providers homologados, com teto de gasto mensal por aplicação

- Status: aceita
- Data: 2026-11-29
- Nível: corporativa

## Contexto

O helpdesk nasceu com cada feature escolhendo provider "porque funcionou melhor no teste".
Na v1 isso deixou a empresa com:

- dois contratos de fornecedor;
- duas chaves espalhadas na configuração da aplicação;
- nenhum controle de gasto: o diagnóstico mostrou US$ 0,85 em tokens por um relatório que
  ninguém recebeu (dor 1).

A pergunta corporativa é **qual problema resolver**: o uso de IA precisa de fornecedores
autorizados e de um limite de gasto que não dependa da disciplina de cada time.

## Opções consideradas

1. Cada time escolhe livremente provider e modelo e paga do próprio orçamento.
2. Um único provider para a empresa inteira.
3. Uma lista curta de providers homologados (hoje OpenAI e Anthropic), acessados só por um ponto
   central, com teto de gasto mensal por aplicação consumidora.

## Decisão

**Opção 3.**

- **Providers homologados:** OpenAI e Anthropic, os dois que o helpdesk já usa. Ter dois
  homologados é o que permite fallback técnico entre fornecedores (ADR 0004). Um provider só
  (opção 2) voltaria a amarrar o helpdesk à instabilidade de um fornecedor, que é a dor 3.
- **Ponto central:** nenhuma aplicação recebe chave de provider. O acesso é pelo AI Gateway
  (ADR 0002), com uma chave por aplicação.
- **Teto do helpdesk:** **US$ 50 por 30 dias** na chave da aplicação. A conta: o relatório
  mensal completo custa ~US$ 0,85 no large, e as features por ticket custam frações de centavo.
  Com folga para uso normal e reprocessamentos, US$ 50 só estoura num comportamento anômalo,
  que é exatamente o que o teto deve barrar.

## Consequências

- **Fica melhor:**
  - o gasto tem dono e limite;
  - trocar ou acrescentar fornecedor é uma decisão registrada aqui, e não um commit numa
    feature.
- **Fica pior:**
  - um novo provider exige homologação e configuração no gateway antes de qualquer uso;
  - ao atingir o teto, o helpdesk passa a receber recusas (429 do gateway) até o fim da janela.
- **Passa a ser necessário:** acompanhar o gasto por chave no gateway.

## Evidência

- `gateway/config.yaml`: só os destinos `openai/*` e `anthropic/*`.
- `gateway/keys.json`: `helpdesk-app` com `max_budget: 50.0` e `budget_duration: "30d"`.
- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY" app/` vazio, e
  `docker compose exec app env` sem chave de provider.
