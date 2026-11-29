# VagaNexo Account Lifecycle & Security — PR #8 Final Validation

**Run date:** 2026-11-29
**Classification:** **VALIDATION BLOCKED**
**Production readiness:** **NOT READY**
**PR:** [#8](https://github.com/lucasn782/VagaNexo/pull/8), open and unmerged

### A. Resumo executivo

O estado inicial era **VALIDATION BLOCKED**. A matriz de navegador, incluindo dois cenários suplementares, passou **16/16**; as regressões e auditorias locais passaram, e a indisponibilidade PostgreSQL tem resposta controlada. A validação permanece bloqueada: foi confirmado bypass de MFA pelo backend antigo, há incerteza sobre o estado após uma tentativa inicial do harness apontada ao `vaganexo` local, e backup completo, rotação operacional/recuperação de chaves e CI no SHA final ainda precisam de evidência.

### B. Estado Git

- Branch de trabalho: `feat/security-integrated-validation`.
- Base/main: `e7f4033bd73857c1d73fa38473285450a0f27ee7`.
- Head inicial: `f2a0fa70ed19bb5007558d6a24802a7b6227ce56`.
- Commit de implementação publicado: `1c4677aef5e28503c9a5b9561060c17b0cc6ee6c`. Esta atualização documental é um commit posterior na mesma branch; o CI da implementação foi verificado no SHA exato, e o novo head documental será verificado separadamente.
- PR #8 permanece aberto. Nenhum merge, PR #9 ou implantação foi feito.

### C. Integridade

O ponteiro Git de `main` permaneceu em `e7f4033bd73857c1d73fa38473285450a0f27ee7` na verificação inicial; os relatórios PR4–PR7 ficaram fora do staging. Hash PR7: `93EDC0D67746B79720D3A8E0E2DE7826D916C14C881C4981473A6D6BBB2019E6`. Os volumes do Compose isolado e o banco de recuperação anterior foram preservados.

**Limitação de integridade:** uma execução inicial do API carregou o alvo local `127.0.0.1:5433/vaganexo` de `backend/.env` porque `DATABASE_URL` não foi definido explicitamente. Houve respostas genéricas de erro de banco. Nenhuma inspeção posterior ao banco proibido foi feita; o estado pós-execução é indeterminado. Ver SEC-INT-006 em [PR8_BLOCKER_RESOLUTION_REPORT.md](PR8_BLOCKER_RESOLUTION_REPORT.md).

### D. Resolução dos achados

| ID | Situação final |
|---|---|
| SEC-INT-001 | Correção local validada: timeouts e 503 genérico em falhas transitórias; estresse concorrente ainda só caracterizado localmente. |
| SEC-INT-002 | Resolvido no escopo das lockfiles auditadas: zero vulnerabilidades conhecidas em npm e Python. |
| SEC-INT-003 | **High confirmado e aberto:** binário anterior cria sessão sem segundo fator para conta MFA ativa. |
| SEC-INT-004 | Gitleaks v8.30.1 passou no snapshot exato staged da árvore de implementação (1.80 MB), sem leaks. |
| SEC-INT-005 | Matriz E2E-01–14 e E2E-EXT-01–02 passaram 16/16. Requisitos complementares permanecem parciais. |
| SEC-INT-006 | **High aberto:** alvo local `vaganexo` foi configurado em execução inicial; estado persistido não inspecionado. |

### E. Compatibilidade MFA

A reprodução independente foi conclusiva: `5e4bcf5a3ce170fd4800a1dba25a247a0b515bd4` autenticou uma conta sintética com MFA ativo no schema atual, criou cookie de sessão e não emitiu challenge. O backend atual no schema anterior falhou fechado sem sessão, mas é incompatível com schema antigo. O backend atual no schema atual exigiu challenge e validou TOTP. Causa: a versão anterior não lê nem aplica `mfa_credentials`.

Alternativas para revisão: gate de admissão de tráfego por geração; cutover controlado com impossibilidade de reintroduzir imagens antigas; credenciais de banco por geração; ou emissão de sessão imposta pelo banco com prova de challenge. Uma feature flag de enrollment e readiness somente no backend novo não impedem binário antigo. Recomendação: contrato de rollout externo que bloqueie tráfego e rollback incompatíveis, complementado por prova técnica de versão/geração. Impacto: contas já inscritas exigem segundo fator; rollback para a versão antiga não é seguro. Estratégia de migração, rollout, rollback e testes finais dependem de decisão arquitetural autorizada. Nenhuma proteção estrutural foi implementada.

### F. E2E

Execução final única no Chromium, infra isolada, output temporário, sem screenshot/vídeo/trace: **16 passed (1.2 min)**.

| ID | Resultado observado |
|---|---|
| E2E-01 | PASS — cadastro, e-mail, verificação, senha, login, sessão e storage do navegador. |
| E2E-02 | PASS — token de verificação inválido; erro genérico e sem sessão. |
| E2E-03 | PASS — token expirado; negação no navegador e sem sessão. |
| E2E-04 | PASS — token consumido rejeitado em página independente. |
| E2E-05 | PASS — cadastro duplicado genérico; somente uma mensagem. |
| E2E-06 | PASS — login inválido sem cookie de sessão. |
| E2E-07 | PASS — rate limit de login nega tentativas sem sessão. |
| E2E-08 | PASS — enrollment MFA pelo painel de segurança e emissão única de recovery codes. |
| E2E-09 | PASS — challenge TOTP concede sessão somente com passo novo válido. |
| E2E-10 | PASS — TOTP inválido não concede sessão. |
| E2E-11 | PASS — recovery code funciona uma vez e replay é negado. |
| E2E-12 | PASS — logout revoga sessão e limpa cookie. |
| E2E-13 | PASS — reset invalida senha antiga e aceita nova. Não testa reset com MFA ativo. |
| E2E-14 | PASS com limite — novo processo Chromium recebe `storageState` em memória. Não é restart de perfil persistente em disco. |
| E2E-EXT-01 | PASS — troca de senha autenticada, rotação do cookie de sessão atual, rejeição da senha antiga e login com a nova. |
| E2E-EXT-02 | PASS — regeneração de recovery codes e desativação MFA pela UI usando um código novo. |

Rastreabilidade complementar ainda pendente: reenviar verificação e revogar token anterior por browser; rotação do CSRF em UI após MFA; revogar outros dispositivos por browser; reset de senha com MFA ativo; suspender/reativar conta por browser; isolamento entre usuários/perfis/documentos pelo navegador; cookie Secure sob HTTPS; múltiplas abas/respostas fora de ordem; expiração de challenge pelo browser; falha da resposta exatamente durante commit; indisponibilidade temporária do backend pela UI; ausência de segredo em armazenamento persistente após MFA. Testes de integração cobrem partes de Origin/Referer, CSRF, reenviar/concorrência, suspensão, rotação e MFA, mas não substituem esses cenários de browser. Segredos permaneceram em memória dos testes e não foram publicados em artefatos.

### G. PostgreSQL

Configuração: connect timeout 2 s, pool timeout 2 s, statement timeout 5 s e lock timeout 2 s. A aplicação devolve 503, `Retry-After: 1`, `Cache-Control: no-store`, mensagem sem SQL; deadlock continua não classificado como indisponibilidade. Testes: recusa de conexão 503 em 2.035 s; queda no meio de operação bloqueada 503 em 0.49 s e nenhum cookie/sessão; recuperação permitiu uma única conclusão no caso exercitado. Sob 16 operações concorrentes com lock, todas receberam 503, duração 2.22–6.22 s, sem deadlock observado. Não há SLO/RTO aprovado; isso não é garantia de limite global sob saturação.

### H. Scanner de segredos

Gitleaks oficial v8.30.1: snapshot do índice staged (1.80 MB) sem achados; varreduras históricas também sem achados. O snapshot corresponde exatamente à árvore preparada para o commit. SEC-INT-004: PASS para esta árvore.

### I. Dependências

`uv audit --locked`: 133 pacotes resolvidos, zero vulnerabilidades conhecidas/estados adversos. `npm audit --audit-level=moderate`: zero vulnerabilidades. Resultado referente às lockfiles deste head de trabalho.

### J. Celery e Outbox

Worker e Beat reais estavam ativos em Redis DBs isolados 14/15. Beat executou varredura periódica; Worker entregou as mensagens sintéticas para Mailpit. Fault injection: Mailpit foi parado; registro retornou 202; Outbox ficou pending com attempts 1 e payload criptografado. Após reiniciar Mailpit e aguardar Beat, registro mudou para sent com attempts 2 e payload limpo. Não foram validados worker/broker interrompido, lease expirado, tarefa duplicada em corrida, SMTP permanente, TLS/SSL real ou exactly-once. Mailpit não é relay externo.

### K. Backup e restauração

Evidência disponível continua sendo a restauração histórica de dump custom de 77.600 bytes no mesmo serviço PostgreSQL isolado, head Alembic `c6d7e8f9a0b1`, contagens antigas verificadas. Esta rodada não produziu backup completo novo. Arquivos privados, MFA/recovery, keyrings, restore em host/region distinto, invalidade de sessões/tokens após restore e replay permanecem não verificados. RPO/RTO de produção indefinidos.

### L. Criptografia

AES-GCM/key version e fail-closed são exercitados por testes unitários. Foram adicionados testes unitários de coexistência de versões distintas: chave antiga continua descriptografando registros; novo write seleciona a versão mais alta, para MFA e Outbox. Esses testes não usam registros persistidos do banco isolado nem backup/restore real. Recuperação operacional de material histórico, coexistência em dados existentes e rotação do keyring carregado pelo Worker/API continuam pendentes. Não remover/substituir chaves necessárias aos volumes.

### M. Desempenho

Resultados locais anteriores: 1 usuário (6 amostras, p95 86 ms); 5 usuários/5 contas (26, p95 110 ms); 5 usuários/conta compartilhada (27, p95 120 ms, máximo 193 ms); amostra de 5 usuários (28, p95 99 ms, máximo 201 ms, 298.5 MiB combinados de working set no pico amostrado). A execução atual não repetiu Locust, não mediu percentis sob produção, não definiu capacidade/SLO e não mediu peak Argon2 isolado.

### N. Contenção e deadlocks

Characterização anterior: 16 requests sobre uma conta bloqueada foram controlados; nenhuma deadlock/lock wait apareceu no snapshot final. Worker/SMTP adiciona I/O assíncrono via Outbox nesta correção. Não foi executada matriz mista concorrente ampliada de login/reset/change-password/MFA/suspensão/revogação/retention nem SMTP com atrasos de 100 ms–3 s. Ausência observada em amostra não prova ausência de deadlocks.

### O. Fault injection

| Cenário | Resultado |
|---|---|
| PostgreSQL indisponível | PASS limitado — 503 genérico, timeout limitado no caso único, recuperação. |
| PostgreSQL row lock + parada | PASS limitado — request falhou sem sessão; 16 concorrentes também negados; duração máxima 6.22 s. |
| Redis indisponível | Evidência anterior — fail-closed 503 e recuperação; não repetido nesta rodada. |
| Worker/Beat | PASS — entrega real e sweep periódico; interrupção/restart do worker não exercitados. |
| SMTP Mailpit indisponível | PASS — payload permanece encrypted/pending; tentativa falha; serviço retorna e Beat entrega, limpa payload. |
| Backend reiniciado durante enrollment/challenge | PENDENTE. |
| Resposta perdida exatamente no commit | PENDENTE; teste de falha do dispatcher pós-commit anterior mostrou retry idempotente, não perda de resposta no commit. |
| Broker indisponível/lease/task duplicada | PENDENTE. |

### P. Regressão

Backend: regressão completa após os testes novos: **232 passed, 1 platform skip, zero failures, 87% coverage**. Ruff check, Ruff format e mypy passaram. Frontend ESLint, TypeScript e produção build passaram. Playwright **16/16**. Integrações de migração/rollback/atomicidade estão incluídas na suíte, mas este relatório não afirma testes novos além do que a suíte executou. O total cresce em 3 testes de outage e 2 testes de key rotation em relação à baseline inicial de 227 passed/1 skip.

### Q. Documentação

Este relatório e `PR8_BLOCKER_RESOLUTION_REPORT.md` são novos. Addenda datadas preservam os resultados anteriores em integrated validation, readiness, performance, backup/recovery, deployment, runbook e proposta de senha.

### R. CI remoto

Run #37 (`46305257736`), evento `pull_request`, conclusão `success`, validou o commit de implementação `1c4677aef5e28503c9a5b9561060c17b0cc6ee6c`: Linux/PostgreSQL/Redis, Windows backend e Frontend, todos aprovados. URL: https://github.com/lucasn782/VagaNexo/actions/runs/46305257736. Esta atualização documental é um commit posterior e exige CI próprio no novo head.

### S. Limitações e decisões pendentes

- **Segurança:** SEC-INT-003 High, bypass MFA em binário antigo, aguardando decisão de arquitetura; SEC-INT-006 High, execução inicial com alvo local não pretendido e estado proibido não inspecionado.
- **Validação:** matriz E2E-EXT parcial; backup/restore completo, rotação operacional, carga representativa, contenção SMTP/Argon2 e fault injection ampliado pendentes.
- **Integração:** commit de implementação e push concluídos; CI #37 aprovou os três jobs no SHA de implementação. Este commit de atualização documental precisa de CI próprio. PR #8 precisa permanecer aberto.
- **Implantação:** arquitetura de admissão/rollback MFA, SMTP de produção, key custody, monitoramento e RPO/RTO pendentes. Nenhuma implantação realizada.
- **Melhorias futuras:** testes multiaba, order-of-response, operação sustentada, host independente e métricas de capacidade.

### T. Parecer definitivo

**VALIDATION BLOCKED**

Prontidão para produção: **NOT READY**. A matriz operacional 14/14 não resolve o bypass MFA confirmado, o problema de integridade do alvo de teste ou as evidências de recuperação ainda ausentes. Não confundir esta validação, revisão independente, integração no PR e autorização de implantação.
