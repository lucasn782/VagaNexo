# Account Lifecycle & Security v1.0 — Fase 2: Auditoria de Segurança

**Data:** 28/11/2026
**Branch:** `feat/account-lifecycle-security-phase2`
**Base:** `main` / `origin/main` em `1686118eb82fc55474535ec0a45d64ea5537b6ec`
**Estado:** auditoria local parcial; validação PostgreSQL, integração e publicação pendentes.

## 1. Resumo executivo

A revisão estática confirmou um problema High de account pre-hijacking no fluxo herdado: o cadastro público anterior guardava a senha escolhida por quem digitou o e-mail; a confirmação pelo dono da caixa apenas ativava essa credencial. A mudança aprovada nesta auditoria remove a senha do cadastro, define a senha somente na confirmação do e-mail, substitui hashes de contas pendentes existentes e exige reset para contas já ativas com `email_verified_at`. A revisão de banco também revoga suas sessões existentes.

A correção está no working tree, mas seus testes de integração e migrações não foram executados: a conexão de teste configurada para `vaganexo_test` na porta local 5433 expirou; o Docker Engine não está disponível. Nenhum banco foi alterado. Portanto, o achado High não pode ser considerado encerrado por evidência dinâmica e a branch não foi commitada, publicada ou aberta em PR. Não houve CI remoto.

## 2. Escopo e metodologia

Foram inspecionados o diff da Fase 2, serviços de autenticação, rotas, schemas, modelos, Outbox, rate limiter, tarefas Celery, migrações, interfaces de cadastro/verificação/recuperação/sessões, testes de ciclo de vida, configuração e relatórios anteriores. A inspeção rastreou operações de escrita, transações, `FOR UPDATE`, atualizações condicionais, tokens, expiração, ownership, payloads de resposta, limites de rate e efeitos pós-commit.

Foi executado `git fetch origin`; `origin/main` permaneceu no SHA validado. `git diff --check` passou. Ruff lint, Ruff format check e Mypy passaram depois da correção de formatação. ESLint, TypeScript e build Next.js passaram; uma tentativa intermediária de build falhou com `spawn EPERM`, seguida de repetição bem-sucedida. Testes de integração e testes completos não foram executados por indisponibilidade de PostgreSQL. Nenhum resultado está sendo tratado como garantia absoluta.

## 3. Modelo de ameaças

Ator sem autenticação pode tentar enumerar e-mails, solicitar links de reset, abusar de tokens ou se cadastrar usando e-mail de terceiros. Ator com sessão pode tentar CSRF, explorar concorrência de credenciais ou acessar/revogar sessão alheia. Workers/outbox podem concorrer com reenvio, revogação e limpeza. O banco e o Redis são fronteiras de segurança; nenhum provedor externo ou e-mail real foi usado nesta auditoria.

## 4. Inventário técnico

- **Serviços reutilizados:** `AuthService`, `ActionTokenService`, `EmailOutboxService`, `RateLimiter`, `OutboxCrypto`, Celery e provedores de e-mail existentes.
- **Rotas:** login, cadastro, verificação, reenvio, forgot/reset/change-password, listagem/revogação de sessões, logout, `/me` e CSRF.
- **Schemas/modelos:** schemas auth; `User`, `AuthSession`, `AccountActionToken`, `EmailOutbox`.
- **Migrações:** `a4b5c6d7e8f9` (timestamp de troca, metadados e índices); `b5c6d7e8f9a0` (senha só após verificação e reset obrigatório para contas verificadas existentes).
- **Tarefas:** sweep da Outbox e limpeza periódica de sessões, tokens e mensagens terminais.
- **Frontend:** cadastro, verificação, login, recuperação, redefinição e configurações de segurança.
- **Testes relevantes:** `test_account_lifecycle_api.py`, `test_password_and_sessions_api.py`, `test_auth_migrations.py`, `test_auth_api.py`, `test_auth_service.py`.

## 5. Matriz de rastreabilidade

| Requisito | Componente principal | Teste existente/novo | Estado auditado |
|---|---|---|---|
| Cadastro sem senha antes de confirmar e-mail | auth service/schema, `User`, `/register` | fluxo atualizado + caso de payload legado 422 | IMPLEMENTED BUT UNTESTED (PostgreSQL indisponível) |
| Verificação define senha do proprietário | `/verify-email`, `verify-email/page.tsx` | fluxo atualizado; hash legado de pending substituído | IMPLEMENTED BUT UNTESTED |
| Remediação de contas verificadas anteriormente | migration `b5…`, login, sessão e reset | migration verifica flag/sessões; reset testa flag | IMPLEMENTED BUT UNTESTED |
| Recuperação genérica e rate-limit | `/forgot-password`, `AuthService` | request genérico e limite existentes | IMPLEMENTED AND TESTED (baseline; regressão atual pendente) |
| Reset de senha, tokens e sessões atômicos | `reset_password`, `ActionTokenService` | reset/reuso/revogação existentes | IMPLEMENTED AND TESTED (cobertura parcial; concorrência não executada) |
| Mudança autenticada e rotação de sessão/CSRF | `change_password`, rota e frontend | teste de integração existente | IMPLEMENTED AND TESTED (concorrência não demonstrada) |
| Ownership/listagem/revogação de sessão | rotas `/sessions*` | teste de isolamento existente | IMPLEMENTED AND TESTED (execução deste diff pendente) |
| IP prefixado, UA sanitizado e last_seen throttling | `_session_metadata`, `get_active_session` | teste last_seen existente | IMPLEMENTED AND TESTED (casos concorrentes pendentes) |
| Outbox cifrada, fencing e pós-commit | `outbox.py`, `outbox_crypto.py`, tasks | casos unitários/integração existentes | IMPLEMENTED AND TESTED (carga operacional pendente) |
| Retenção em lotes e agendamento | `maintenance.py`, Celery Beat | teste de limpeza existente | IMPLEMENTED BUT UNTESTED nesta revisão |
| Migração upgrade/downgrade/re-upgrade | Alembic | `test_auth_migrations.py` atualizado | IMPLEMENTED BUT UNTESTED; banco indisponível |
| E2E real no navegador | frontend | sem Playwright configurado | NOT IMPLEMENTED |
| MFA/SSO/passkeys | fora da fase | N/A | NOT APPLICABLE |

## 6. Achados

### PH2-SEC-001 — HIGH — account pre-hijacking por senha definida antes da posse do e-mail

- **Componente/arquivo:** registro/verificação; `backend/app/auth/service.py` (fluxo antigo de `register_public_user` e `verify_email`), schemas e páginas frontend.
- **Tipo:** vulnerabilidade comprovada por fluxo de código; reprodução dinâmica PostgreSQL pendente.
- **Pré-condições:** registro público habilitado; vítima ainda sem conta; terceiro conhece o e-mail e escolhe senha no cadastro.
- **Reprodução lógica:** terceiro envia `{email, password}`; hash fica em conta `pending_verification`; dono abre e confirma link; status muda para ativo sem trocar hash; senha do terceiro autentica.
- **Impacto:** acesso persistente à conta depois de o dono comprovar e-mail, incluindo sessões e dados associados.
- **Causa raiz:** credencial era escolhida antes de provar posse do identificador usado como identidade.
- **Correção aplicada no working tree:** cadastro agora recebe apenas e-mail; confirmação exige senha nova; `password_hash` pode ser nulo exclusivamente enquanto pendente e constraint exige hash nos demais estados; hashes de pending legado são substituídos; contas verificadas existentes são marcadas `password_reset_required`, sessões revogadas e login/sessões bloqueados até reset.
- **Teste de regressão:** cenário end-to-end atualizado rejeita payload antigo e testa login apenas com senha definida após verificação; novo caso verifica substituição do hash de pending legado; teste de migração verifica flag, revogação e guardas de downgrade.
- **Estado final:** correção implementada, evidência dinâmica pendente. Não contar como encerrado até testes e migração aprovarem.

Não foi registrado outro defeito como vulnerabilidade comprovada sem evidência. Os cenários de concorrência, enumeração por rate-limit, atomicidade sob falhas, Redis e tarefas têm cobertura parcial ou não executada e são limitações de evidência, não achados inventados.

## 7. Concorrência e atomicidade

| Cenário | Evidência no código | Teste nesta rodada |
|---|---|---|
| Login versus reset | Login bloqueia a linha de User até persistir a sessão; reset consome token/atualiza credencial sob lock do usuário e revoga sessões | PENDING; PostgreSQL indisponível |
| Login versus change-password | Ambos serializam pela linha User; change revalida senha e sessão após lock | PENDING |
| Rehash versus mudança/reset | Rehash do login persiste sob o mesmo lock; reset/change mudam hash sob lock | PENDING |
| Consumo simultâneo de token | `UPDATE` condicional e lock de User; teste concorrente existente cobre token de verificação | PENDING para password_reset e diff completo |
| Duas alterações de senha | Revalidação sob lock; segunda solicitação com credencial anterior deve falhar | PENDING |
| Suspensão/desativação concorrente | Reset/verify revalidam estado; change-password revalida estado dentro do lock | PENDING; não existe endpoint administrativo avaliado aqui |
| Revogação versus last_seen | Atualização de `last_seen_at` condiciona revoked/expiry e intervalo | PENDING em corrida real |
| Limpeza versus Outbox | SKIP LOCKED e deleção terminal em lote; pending/sending excluídos | PENDING em concorrência PostgreSQL |

Nenhuma equivalência temporal absoluta foi afirmada. A operação Argon2id do reset/mudança/verificação nova é preparada antes do lock; login mantém lock durante verificação para serializar credencial e emissão de sessão.

## 8. Recuperação, reset e política de senha

O serviço normaliza e-mail, aceita resposta uniforme `202`, calcula rate limit por IP e e-mail e realiza verificação dummy para reduzir sinal temporal. O token de reset usa alta entropia, SHA-256 persistido, finalidade, expiração e consumo único. Hash, `password_changed_at`, flag de reset, revogação das sessões/tokens e notificação Outbox compartilham transação. Senhas têm limites 8–256 e Argon2id; formulários não enviam senha a terceiros.

Limitação: o bucket de rate limit por e-mail pode permitir que pedidos distribuídos por IP consumam o limite da conta; os limites contam para e-mails inexistentes também, então não foi demonstrado um oráculo direto por existência. Calibração sob carga e análise de resistência a abuso permanecem pendentes.

## 9. Sessões, privacidade e frontend

Listagem filtra owner, exclui expiradas/revogadas, ordena por `last_seen_at` e `created_at`, indica sessão atual e schema de resposta não contém hashes. Revogação individual aplica user_id e a API retorna `404` para terceiros. Revogar sessão corrente limpa cookie. `revoke-others` mantém a sessão atual. IP persistido é prefixo IPv4 `/24`/IPv6 `/64`; User-Agent é sanitizado e limitado a 160 caracteres. UI renderiza dados como texto React; foi acrescentada confirmação antes de revogar as demais sessões.

Reset link usa fragmento, a página remove token da barra e mantém em memória até submissão. ESLint, TypeScript e build passaram; build foi repetido após uma falha transitória de `spawn EPERM`.

## 10. Outbox, limpeza e rate limit

Outbox mantém AES-GCM, AAD, chave versionada, lease e fencing por `claim_token`; links são revalidados contra estado da conta/token antes do envio. Mensagem informativa `password_changed` não exige token. Limpeza tem lotes limitados, `SKIP LOCKED`, retenção de sessões/tokens e remove apenas `sent`/`failed` antigos. Celery Beat agenda sweep por minuto e purga diária. SMTP pode duplicar em timeout ambíguo; exatamente uma entrega não é garantida.

Rate limiter Redis usa script Lua para INCR+TTL; em produção falhas Redis resultam em fail-closed. A verificação automatizada de Redis indisponível, resposta Lua inválida e concorrência não foi executada nesta rodada.

## 11. Migrações e dependências

A revisão esperada agora termina em `b5c6d7e8f9a0`. A nova revisão de remediação permite `password_hash` nulo apenas em pending, adiciona constraint, sinaliza contas já verificadas, revoga sessões e protege downgrade contra registros incompletos/reset pendente. Testes foram atualizados para upgrade, downgrade, re-upgrade e preservação legada, mas não executados. Não foi aplicado Alembic a banco algum.

O diff não introduz dependências Python/npm. Scanner de segredos e auditoria CVE automatizada não foram executados; não se declara ausência de CVEs. Não houve varredura de dependências online.

## 12. Limitações e classificação

- PostgreSQL local em `127.0.0.1:5433` expirou ao conectar em `vaganexo_test`; `current_database()` não foi obtido. Serviço `postgresql-x64-17` aparece como Running, mas não havia listener local nas portas 5432/5433; Docker Engine indisponível.
- Suíte backend completa, concorrência, upgrade/downgrade, testes de Outbox e cobertura final: PENDING.
- E2E navegador, CVEs, carga, SMTP, Worker/Beat isolados: PENDING.
- Último build repetido: `spawn EPERM` após compilação e etapa TypeScript iniciada.
- Branch local sem commits da Fase 2; sem push, PR ou CI remoto.

**Classificação desta auditoria:** AUDIT BLOCKED. A correção High está implementada localmente, mas não validada; CI não foi executado e a publicação não atende aos critérios obrigatórios.

## Atualização de evidências — 28/11/2026

Esta seção substitui os estados pendentes acima onde apresenta evidência posterior.

- Infraestrutura recuperada sem recriar/remover volumes; ver `ACCOUNT_LIFECYCLE_PHASE2_INFRASTRUCTURE_RECOVERY.md`.
- `PH2-SEC-001`: **FIX VALIDATED** em testes de integração PostgreSQL. O registro aceita somente e-mail e mantém hash nulo em estado pendente; payload legado com senha é rejeitado; confirmação define senha nova e substitui hash pendente legado. A migração `b5c6d7e8f9a0` marca contas anteriormente verificadas para reset e revoga sessões; login/sessões permanecem bloqueados até reset. O fluxo de recuperação foi executado, a senha antiga foi rejeitada, a nova aceita e o downgrade inseguro recusado sem deixar schema parcial. A cadeia Alembic tem head único.
- A suíte completa atual passou: **149 passed, 1 skipped, 0 failed; 85% de cobertura**. Ruff, Ruff format, Mypy, ESLint, TypeScript e build de produção passaram. O teste recém-adicionado sincroniza duas trocas de senha em sessões PostgreSQL independentes; uma vence, a outra é rejeitada, só a nova sessão permanece ativa.
- Consumo concorrente de token, fencing/lease da Outbox e limpeza são cobertos pelos testes existentes de integração executados pela suíte. O teste de mudança concorrente é sincronizado por barreira entre dois workers; não é teste de carga nem mede comportamento em múltiplas instâncias distribuídas.
- A classificação do achado é **CLOSED para o escopo do pre-hijacking e da remediação cobertos pelos testes listados**. Não equivale a prontidão de produção: SMTP externo, E2E de navegador, CVE automatizado, scanner automatizado de segredo, carga, workers isolados e CI remoto ainda não foram concluídos.
- O build teve uma falha intermediária de `spawn EPERM`; a repetição independente concluiu com sucesso. Não registrar a tentativa intermediária como resultado final.
- `uv audit`: exit 0, 131 pacotes resolvidos, “no known vulnerabilities” e sem status adverso. `npm audit --offline --omit=dev --audit-level=high`: exit 0, zero vulnerabilidades. Esses resultados refletem os lockfiles/escopo consultados; não são garantia permanente nem cobrem dependências transitivas de produção fora do lock.
- `gitleaks`, `detect-secrets` e `semgrep` não estão instalados. Revisão manual do diff e varredura local de padrões de credenciais de alta confiança não encontrou correspondências nos arquivos alterados/não rastreados; isso não equivale a scanner abrangente.

**Classificação da auditoria local:** PH2-SEC-001 CLOSED. A branch foi publicada e o PR #6 está aberto; run 46203425647 passou para o head `f965f00452bc32dccab53945bb1e0cef5cad32a1`. A atualização deste relatório gera novo head; a CI precisa passar novamente para esse novo SHA antes da revisão considerar o head atual validado.
