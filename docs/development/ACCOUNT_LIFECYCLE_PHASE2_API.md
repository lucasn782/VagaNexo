# Account Lifecycle & Security v1.0 — Fase 2: API

Base: `/api/v1/auth`. Schemas rejeitam propriedades extras. Mutations públicas validam Origin/Referer; endpoints autenticados de escrita exigem sessão, CSRF e Origin.

## Cadastro e confirmação

### `POST /register`

Body: `{ "email": "person@example.com" }`.

Resposta opaca `202`. A senha não é aceita no cadastro e não há hash utilizável enquanto a conta estiver pendente. Contas duplicadas não revelam existência.

### `POST /verify-email`

Body: `{ "token": "...", "new_password": "..." }`.

Resposta `200` quando o token de verificação válido e não consumido ativa a conta e define a senha; erros de token são genéricos. O token é enviado no fragmento `/verify-email#token=...`, não em query string. A UI exige escolha e confirmação de senha depois que a pessoa abre o link; GET não consome o token.

Tokens de verificação pendentes emitidos pelo contrato anterior continuam válidos até expirar, mas a senha enviada no cadastro anterior é substituída pela senha fornecida durante a confirmação.

## Recuperação e mudança de senha

### `POST /forgot-password`

Body: `{ "email": "person@example.com" }`. Sempre `202` com corpo genérico; limita por IP e por e-mail normalizado. Somente contas ativas elegíveis geram token `password_reset` e mensagem transacional.

### `POST /reset-password`

Body: `{ "token": "...", "new_password": "..." }`. Consome token de finalidade correta uma vez; altera Argon2id e `password_changed_at`, limpa `password_reset_required`, revoga todas as sessões e tokens de recuperação restantes e enfileira notificação na mesma transação. Não autentica automaticamente.

### `POST /change-password`

Body: `{ "current_password": "...", "new_password": "..." }`. Exige sessão + CSRF + Origin e valida a senha atual sob serialização da conta. Revoga outras sessões, rotaciona a sessão atual e seu CSRF, revoga tokens de reset, atualiza a senha e enfileira notificação antes do commit. O cookie novo só é definido após o serviço retornar do commit.

## Sessões

- `GET /sessions`: lista sessões ativas do usuário, ordenadas por `last_seen_at` e `created_at` decrescentes, incluindo ID, timestamps, `is_current`, prefixo IP e User-Agent sanitizado. Não retorna hashes nem tokens.
- `DELETE /sessions/{session_id}`: exige sessão + CSRF + Origin; revoga sessão própria; IDs inexistentes ou de terceiros retornam `404`. Se for a sessão corrente, apaga o cookie.
- `POST /sessions/revoke-others`: exige sessão + CSRF + Origin; revoga sessões do usuário exceto a atual e retorna `revoked_count`.

Contas existentes elegíveis para remediação devem redefinir a senha antes do login: a revisão `b5c6d7e8f9a0` marca `password_reset_required`, revoga sessões e autenticação protegida falha até reset concluído.

## Políticas comuns

- Senhas: 8–256 caracteres, preservadas sem truncamento; Argon2id. Não são enviadas a serviços externos nem escritas nos logs pelo fluxo.
- Tokens de sessão/CSRF: 256 bits aleatórios; armazenados como SHA-256 no banco.
- Tokens de ação: alta entropia, SHA-256 armazenado, TTL e finalidade explícitos, uso único.
- Metadados de sessão: IPv4 `/24`, IPv6 `/64`, User-Agent sem controles e limitado a 160 caracteres.
- Links: host somente de `APP_PUBLIC_BASE_URL`; token em fragmento e enviado após submissão explícita.
# Atualização do contrato de cadastro — 28/11/2026

O endpoint público de cadastro agora recebe apenas `{email}`. O payload legado que inclui senha é rejeitado. A pessoa define a senha no `POST /verify-email`, junto ao token de uso único enviado por e-mail. Isso impede que alguém escolha antecipadamente a senha de uma conta cujo e-mail ainda não controla. Usuários existentes abrangidos pela revisão `b5c6d7e8f9a0` precisam concluir recuperação antes de autenticar novamente; todas as sessões anteriores são revogadas.
