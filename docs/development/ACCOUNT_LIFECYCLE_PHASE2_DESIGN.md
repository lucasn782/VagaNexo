# Account Lifecycle & Security v1.0 — Fase 2: Design

## Status

Implementação local em auditoria. A alteração de contrato de cadastro foi aprovada durante a auditoria: a senha pública é definida somente depois da comprovação do e-mail. A branch não está publicada e as verificações PostgreSQL ainda estão pendentes.

## Objetivos e limites

A fase cobre recuperação e redefinição de senha, mudança autenticada de senha, gestão de sessões, retenção de dados de autenticação e interfaces associadas. MFA, SSO, passkeys, troca de e-mail e exclusão de conta continuam fora do escopo.

## Fluxo de cadastro seguro

1. `POST /api/v1/auth/register` recebe somente o e-mail.
2. A conta é criada em `pending_verification`, sem hash de senha.
3. Token `email_verification` de uso único e mensagem cifrada na EmailOutbox são gravados na mesma transação.
4. O token só é consumido por `POST /api/v1/auth/verify-email`, em ação explícita do usuário.
5. A confirmação exige `new_password`; o hash Argon2id é calculado e, na transação do consumo, substitui qualquer hash provisório legado, define `password_changed_at`, registra a verificação e ativa a conta.
6. Login antes da confirmação não cria sessão. A verificação não cria login automático.

O schema da conta permite `password_hash = NULL` somente enquanto `status = pending_verification`; uma constraint mantém hash obrigatório para os demais estados. Senhas não são armazenadas em texto claro nem incluídas na solicitação de cadastro.

### Contas pendentes existentes

Tokens de verificação ainda válidos continuam utilizáveis; o endpoint agora exige senha nova e substitui o hash anterior antes de ativar a conta. Tokens expirados podem ser reenviados pelo fluxo existente. Não se marca e-mail legado como verificado.

### Contas ativas já verificadas

A revisão `b5c6d7e8f9a0` define `password_reset_required=true` para contas `active` com `email_verified_at` preenchido e revoga suas sessões ativas. Login e sessões protegidas são recusados até a redefinição por e-mail. A recuperação existente limpa a flag dentro da transação que atualiza a senha. A política foi aprovada pelo usuário por ser a forma de remediar contas que possam ter sido verificadas sob o contrato anterior; ela exige redefinição de senha de todas as contas elegíveis, ainda que não tenham sido afetadas.

O downgrade recusa execução quando existirem contas sem senha ou contas que ainda precisem redefinir a senha, evitando reabilitar hashes possivelmente escolhidos por terceiros.

## Concorrência e atomicidade

- Login bloqueia a linha de `User` antes de verificar a senha e mantém o lock até criar e confirmar a sessão. Reset e mudança de senha serializam na mesma linha; o reset também bloqueia conta antes de consumir token. Assim, um login que termine antes do reset terá sua sessão revogada pelo reset, e um login posterior lê a credencial atualizada.
- `ActionTokenService.consume_token` usa lock do usuário e `UPDATE ... WHERE consumed_at IS NULL AND revoked_at IS NULL AND expires_at > now() RETURNING`, tornando consumo concorrente de uso único.
- Reset/mudança atualizam hash, timestamp, tokens, sessões/notificação e flag de reset na mesma transação; o disparo Celery é posterior ao commit, com sweeper da Outbox como recuperação.
- Rehash Argon2id de login ocorre sob o lock já adquirido da conta; não há caminho que grave hash derivado de uma senha validada antes de um reset concorrente sem serialização pela linha do usuário.

Essas propriedades têm cobertura de código e testes existentes/parciais. Os testes concorrentes PostgreSQL da revisão precisam ser executados antes da publicação; a indisponibilidade do banco local impede afirmar validação dinâmica nesta rodada.

## Sessões e privacidade

Tokens opacos de sessão e CSRF são armazenados apenas como SHA-256. A sessão atual é rotacionada após mudança autenticada de senha; reset de senha e a revisão de remediação revogam todas as sessões correspondentes. Endpoints de sessão filtram por ownership. Metadados persistem prefixo IPv4 `/24`, IPv6 `/64` e User-Agent sanitizado limitado a 160 caracteres. `last_seen_at` usa intervalo e atualização condicional sem estender `expires_at`.

## Outbox e retenção

Mensagens usam AES-256-GCM, AAD vinculada a ID/template e versão de chave. O processamento revalida usuário e token antes do envio para mensagens com token, usa `FOR UPDATE SKIP LOCKED`, lease e `claim_token` para fencing de atualizações. SMTP pode duplicar após timeout ambíguo; entrega exatamente uma vez não é garantida. Limpeza remove somente sessões e tokens vencidos conforme retenção e linhas `sent`/`failed` terminais antigas da Outbox, em lotes limitados.

## Componentes

- Backend: FastAPI, `AuthService`, `ActionTokenService`, `EmailOutboxService`, `RateLimiter`, PostgreSQL/Alembic e Celery.
- Frontend: páginas de cadastro, verificação, recuperação, redefinição e segurança; token de link fica no fragmento da URL, é removido do histórico visível e enviado após ação explícita.
- Migrações: `a4b5c6d7e8f9` adiciona campos/índices da fase; `b5c6d7e8f9a0` implementa senha posterior à verificação e reset obrigatório de contas verificadas existentes.

## Riscos e limitações conhecidos

- Testes de integração, concorrência, downgrade e upgrade estão pendentes porque o PostgreSQL local não respondeu; Docker Engine está indisponível.
- CI remoto, E2E no navegador, auditoria CVE online, carga, SMTP e execução isolada de Celery ainda não foram validados.
- Publicação permanece bloqueada até regressões e migrações passarem em `vaganexo_test` e `vaganexo_migration_test` e os achados High serem encerrados com evidência.
# Atualização de segurança e operação — 28/11/2026

O cadastro público recebe somente e-mail. Uma senha passa a existir quando o titular confirma a caixa postal; o contrato antigo `{email,password}` é rejeitado. A revisão Alembic `b5c6d7e8f9a0` suporta hash nulo somente para contas pendentes, substitui o hash provisório de pendentes legados e requer reset para contas ativas já verificadas, revogando as respectivas sessões. Consulte `ACCOUNT_LIFECYCLE_PHASE2_REMEDIATION_GUIDE.md` antes de qualquer implantação futura. Testes locais confirmaram migração e fluxos; nenhuma migração foi aplicada em produção.
