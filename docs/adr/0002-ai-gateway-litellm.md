# 0002. Colocar um AI Gateway self-hosted (LiteLLM Proxy) entre a aplicação e os providers

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Na v1 a aplicação depende do que há de mais concreto e volátil (dores 3 e 4 do diagnóstico):

- dois SDKs;
- dois formatos de API;
- duas credenciais;
- nomes de modelos físicos no código (`config.py:10-13`).

Trocar um modelo exigiu rebuild da imagem. Timeout, retry e fallback não existiam, porque
valiam os padrões dos SDKs: 600 s de timeout e 2 retries.

A métrica confirma: `llm` (Ca 4, D 0,80) e `config` (Ca 6, D 1,00) na zona de dor.

Restrições do desafio para o gateway:

- self-hosted, como serviço `gateway` no compose;
- sem SaaS;
- chaves virtuais, orçamento e limite de requisições;
- tudo sobe sem passo manual.

## Opções consideradas

1. **Biblioteca na aplicação** (ex.: SDK do LiteLLM embutido). Tira o formato duplicado, mas
   credenciais, modelos e política continuam dentro da aplicação, e trocar modelo continua
   exigindo deploy.
2. **Proxy próprio** (um FastAPI que roteia). Controle total, mas é reinventar retries,
   fallback, chaves virtuais e orçamento, e tudo isso vira código a manter.
3. **LiteLLM Proxy** (`ghcr.io/berriai/litellm:v1.102.1`, a versão testada pelo provider
   simulado). Tem tudo de que o desafio precisa:
   - expõe o formato OpenAI para qualquer provider;
   - faz roteamento por nome lógico, timeout, retry com backoff e fallback entre grupos;
   - tem chaves virtuais com orçamento e RPM.

## Decisão

**Opção 3, como serviço `gateway` na frente dos providers.**

- A aplicação fala **só** com o gateway, num formato só (Chat Completions, SDK `openai`), com a
  sua chave virtual. O único componente que faz isso é `app/helpdesk/adapters/gateway.py`.
- Toda a configuração fica versionada em `gateway/`:
  - `config.yaml`: capacidades, destinos, timeouts, retries e fallback;
  - `keys.json`: chaves, orçamentos e limites;
  - `entrypoint.sh` e `bootstrap_keys.py`: criação automática das chaves.
- **Posição:** `edge → app → gateway → provider-fake`. O gateway não fica exposto à borda.
  A porta 4000 é publicada só para o roteiro de governança.

## Consequências

- **Fica melhor:**
  - a aplicação pede uma *capacidade*, e a infraestrutura decide o modelo físico (inversão
    de dependência aplicada à IA);
  - trocar modelo vira editar `gateway/config.yaml` e reiniciar só o gateway;
  - credenciais, custo, limites e resiliência ficam num lugar só.
- **Fica pior:**
  - mais um salto de rede (~0,1 a 0,3 s medidos);
  - mais um serviço a operar, que precisa de banco (ADR 0007);
  - durante o reinício do gateway (~13 s medidos) as features respondem erro explícito (503 ou
    evento `error`).
- **Limitação encontrada:** o LiteLLM não cria chaves virtuais a partir do arquivo de
  configuração. Por isso `gateway/entrypoint.sh` sobe o proxy e roda `bootstrap_keys.py`, que
  cria ou reaplica as chaves via API de administração. O healthcheck só fica verde depois
  disso, e a aplicação espera o `service_healthy`.
- **Vigiar:** o gateway concentra o tráfego e virou um ponto único. Se cair, todas as features
  ficam indisponíveis, mas de forma explícita e sem pendurar a borda.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` não retorna nada.
- `grep -rn "openai" app/helpdesk`: só `adapters/gateway.py`.
- `/admin/calls` mostra cada chamada chegando ao modelo físico que `gateway/config.yaml`
  declara para a capacidade.
