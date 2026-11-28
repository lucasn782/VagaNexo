# Account Lifecycle & Security v1.0 — Fase 2

## Escopo

Entrega recuperação e redefinição de senha, alteração autenticada, inventário e revogação de sessões, retenção automatizada e interfaces associadas. MFA, SSO, passkeys, alterações de e-mail e exclusão de conta permanecem fora desta fase.

## Contratos de API

Todos os endpoints usam `/api/v1/auth`.

| Endpoint | Acesso | Comportamento |
|---|---|---|
| `POST /forgot-password` | Público; Origin/Referer | `{email}`; sempre `202` com mensagem genérica. Rate limit por IP e conta. |
| `POST /reset-password` | Público; Origin/Referer | `{token,new_password}`; consome `password_reset` uma única vez, atualiza Argon2id, revoga todas as sessões e enfileira aviso de segurança atomicamente. |
| `POST /change-password` | Sessão + CSRF + Origin | `{current_password,new_password}`; valida a senha atual, revoga outras sessões e rotaciona cookie de sessão e CSRF atuais. |
| `GET /sessions` | Sessão | Lista somente sessões ativas do usuário atual, sem hashes de token; identifica a sessão corrente. |
| `DELETE /sessions/{session_id}` | Sessão + CSRF + Origin | Revoga uma sessão própria; IDs de terceiros retornam `404`. Revogar a sessão corrente limpa o cookie. |
| `POST /sessions/revoke-others` | Sessão + CSRF + Origin | Revoga todas as sessões ativas exceto a atual e retorna `revoked_count`. |

Os links de redefinição usam o fragmento `#token=...` baseado apenas em `APP_PUBLIC_BASE_URL`. A página mantém o token em memória, remove-o da barra de endereço e só o envia quando a pessoa confirma o formulário.

## Sessões e privacidade

`auth_sessions` armazena prefixo IPv4 `/24` ou IPv6 `/64` e User-Agent limitado/sanitizado a 160 caracteres; o endereço IP integral não é persistido. Sessões legadas mantêm metadados nulos. `last_seen_at` só grava após o intervalo configurado (padrão: 60 segundos). Os dados da sessão nunca incluem `token_hash` ou `csrf_token_hash` nas respostas.

## Retenção e operação

A revisão Alembic `a4b5c6d7e8f9` adiciona `users.password_changed_at`, metadados e índices de sessão e índice de retenção da Outbox. A tarefa Celery diária apaga em lotes limitados sessões expiradas/revogadas, tokens expirados/consumidos/revogados e linhas `sent`/`failed` antigas da Outbox após 30 dias por padrão. Mensagens `pending` e `sending` nunca são apagadas por esse processo.

Configurações de TTL, rate limit, throttling e retenção estão em `backend/.env.example`. O processo Celery Beat e o worker precisam estar implantados e monitorados em ambientes operacionais. As migrações executadas pela suíte limitaram-se a `vaganexo_test` e `vaganexo_migration_test`, protegidas pelos guardas de `current_database()`.

## Testes adicionados

- Solicitação genérica para contas existentes/inexistentes e expedição simulada por FakeEmailProvider.
- Reset consome token, altera credencial, revoga todas as sessões, bloqueia reutilização e permite novo login.
- Alteração valida senha atual, revoga outras sessões e rotaciona a atual.
- Listagem identifica sessão atual; revogação isola sessões por usuário e exige CSRF.
- Atualização de `last_seen_at` respeita o intervalo configurado.
- Limpeza aplica retenção em lotes e preserva mensagens não terminais.
- Migração valida novas colunas e índices preservando registros legados.

## Verificação da implementação

- Base local e `origin/main`: `1686118eb82fc55474535ec0a45d64ea5537b6ec`; branch local `feat/account-lifecycle-security-phase2`.
- A consulta prévia de `current_database()` retornou `vaganexo_test`. A suíte migrou e executou testes em `vaganexo_test`; o teste de migração também validou `current_database()` como `vaganexo_migration_test` antes dos upgrades/downgrades testados. Nenhuma conexão/migração foi feita em `vaganexo`.
- Backend: 147 aprovados, 1 ignorado, 85% de cobertura; Ruff lint e formatação aprovados; Mypy aprovado.
- Frontend: ESLint, Next.js typegen, `tsc --noEmit` e build de produção aprovados. As rotas `/forgot-password`, `/reset-password` e `/settings/security` foram geradas.
- CI remoto não foi disparado, E2E de navegador não foi executado e nenhuma migração foi aplicada ao banco principal.
- SHA-256 de `PR4_MERGE_REPORT.md` preservado: `2B6AA1AFDBCDB75B5E6F9EE6C3616325CF93BA2D15DCD16D582698CC2537EB91`. SHA-256 de `PR5_MERGE_REPORT.md` preservado: `50F713A3B2C0C6F7E5E03835725FA9E152CDAA342527B0F9E70A1D8D1B269ADF`.

## Limitações

SMTP externo não foi validado; notificações seguem a Outbox criptografada e são entregues pelos processos Celery separados. Continuam fora do escopo testes E2E de navegador, MFA e SSO. Auditoria de dependências e calibração de rate limit sob carga continuam necessárias antes de produção.

## Atualização da auditoria local — 28/11/2026

Esta seção atualiza as afirmações acima com evidências da auditoria. Os números (147 aprovados, 1 ignorado, 85%) e a consulta `current_database()` pertencem à validação anterior e **não** representam uma nova execução desta revisão.

- `git fetch origin` confirmou `origin/main` e `main` em `1686118eb82fc55474535ec0a45d64ea5537b6ec`; a branch da Fase 2 continua sem commits locais.
- Os hashes esperados dos relatórios PR4/PR5 foram conferidos inicialmente e não foram editados.
- Foi confirmado por inspeção um pre-hijacking High: na versão anterior, uma senha fornecida durante o cadastro pendente era mantida depois que o dono do e-mail verificava a conta.
- Correção aprovada e implementada localmente: cadastro público recebe apenas e-mail; confirmação exige senha nova e substitui hash pendente antigo; contas existentes `active` com `email_verified_at` são marcadas para reset obrigatório e têm sessões revogadas pela revisão `b5c6d7e8f9a0`. Login/sessões ficam bloqueados até redefinição.
- Foram atualizados/introduzidos testes de integração para payload legado, substituição de hash, remediação de sessão e guardas de downgrade. **Não executados** por timeout de conexão com `vaganexo_test` em `127.0.0.1:5433`. Docker Engine indisponível; nenhum banco foi alterado.
- Nesta rodada, Ruff lint, Ruff format check, Mypy, ESLint, TypeScript e build Next.js passaram; o build falhou uma vez com `spawn EPERM` e passou na repetição isolada. Dois testes unitários de e-mail passaram.
- Não há nova contagem integral de testes/cobertura, nem validação Alembic dinâmica, CI, E2E, scanner de segredos, CVE, SMTP ou Worker/Beat.
- A documentação atual está em `ACCOUNT_LIFECYCLE_PHASE2_DESIGN.md`, `ACCOUNT_LIFECYCLE_PHASE2_API.md`, `ACCOUNT_LIFECYCLE_PHASE2_SECURITY_AUDIT.md` e `ACCOUNT_LIFECYCLE_PHASE2_VALIDATION_REPORT.md`.

**Estado atualizado: AUDIT BLOCKED.** A correção do achado High está no working tree, mas precisa da suíte PostgreSQL e teste de migração antes de contar como validada. Não houve commit, push, Pull Request ou CI; não declarar pronta para integração.

## Resultado após recuperação e validação — 28/11/2026

Esta seção prevalece sobre os estados históricos acima. A auditoria inicial foi bloqueada por acesso ao Docker/WSL e ACL de temporários; Docker Desktop foi aberto, engine ficou acessível com autorização oficial e os containers de teste existentes estavam saudáveis. A causa exata e os limites estão em `ACCOUNT_LIFECYCLE_PHASE2_INFRASTRUCTURE_RECOVERY.md`.

- Banco efetivo da suíte: `vaganexo_test`; banco de migração: `vaganexo_migration_test`; guardas do fixture limitam escritas a esses bancos. Nenhuma operação de teste foi feita no banco principal `vaganexo`.
- Alembic: head único `b5c6d7e8f9a0`. Migração dedicada passou para upgrade, downgrade seguro, bloqueio de downgrade inseguro e re-upgrade; remediação de usuários verificados e revogação de sessões foram comprovadas.
- Achado High `PH2-SEC-001`: **CLOSED** para o escopo avaliado. Fluxos de cadastro somente por e-mail, rejeição do payload antigo, substituição de hash legado pendente, reset obrigatório para usuários previamente verificados e reset de recuperação passaram nos testes de integração.
- Backend: **149 passed, 1 skipped, 0 failed; 85% de cobertura**. Ruff, formatação e Mypy passaram. Frontend ESLint, TypeScript e build de produção passaram. O `spawn EPERM` intermediário foi seguido por build isolado aprovado.
- Concorrência: consumo único de token e concorrência da Outbox cobertos pela suíte; teste adicional sincronizado de duas trocas de senha passou com uma vencedora e uma rejeitada. Não é teste de carga.
- E2E Playwright, scanner automatizado de segredos, SMTP externo, worker/Beat isolados e carga permanecem **PENDING**. `uv audit` (131 pacotes) e `npm audit --offline --omit=dev` encontraram zero vulnerabilidades conhecidas no escopo consultado; isso não garante ausência geral de CVEs. Busca manual de padrões de segredo não encontrou correspondências; ferramentas abrangentes não estavam instaladas. Nenhum e-mail real foi enviado.
- Hashes PR4/PR5 foram preservados. Branch ainda requer commits, publicação, PR e CI correspondente ao head final; merge não executado.

**Classificação atual:** AUDITED WITH PENDING PUBLICATION. Não é declaração de prontidão de produção. O guia `ACCOUNT_LIFECYCLE_PHASE2_REMEDIATION_GUIDE.md` documenta impactos, pré-condições, backup, rollback e monitoramento da migração; nenhuma operação foi executada em produção.

## Publicação e CI — atualização 28/11/2026

- Commits organizados: `4ee29b3` (backend, migrações e testes), `8424e64` (frontend) e `f965f00` (documentação).
- Branch publicada: `feat/account-lifecycle-security-phase2`; head no momento desta atualização: `f965f00452bc32dccab53945bb1e0cef5cad32a1`.
- Pull Request aberto: [#6](https://github.com/lucasn782/VagaNexo/pull/6), base `main`, head acima, estado aberto e não merged.
- CI run **46203425647** / run #28, evento `pull_request`, head `f965f00452bc32dccab53945bb1e0cef5cad32a1`: **success**. Jobs Linux/PostgreSQL 17 + Redis 7, Windows filesystem/unit e Frontend Next.js/TypeScript/ESLint concluíram success. [Detalhes do run](https://github.com/lucasn782/VagaNexo/actions/runs/46203425647).
- Esta atualização documental cria um novo commit depois desse run; portanto, o run #28 não valida o head que incluir esta atualização. A CI do novo head precisa ser consultada antes de declarar CI final aprovado.
- O PR segue aberto para revisão independente. Merge não executado; nenhuma declaração de prontidão para produção.
