# Fase 3 de Account Lifecycle e Security

O MFA é opcional por conta e usa TOTP com códigos de recuperação de uso único. As contas existentes mantêm sessões e fluxo de login na migração. Ativar ou desativar MFA rotaciona a sessão iniciadora e revoga as demais. Leia [a arquitetura e o modelo de ameaças](MFA_ARCHITECTURE.md).

## Contratos HTTP

Todos os caminhos abaixo são relativos a `/api/v1/auth`. As mutações autenticadas exigem a sessão e o cabeçalho `X-CSRF-Token` já usados pelo cliente. As duas mutações de challenge exigem o cabeçalho `X-MFA-Request: 1` e a validação de origem do login, com Origin ou Referer obrigatório em produção.

| Método e caminho | Entrada | Resultado |
|---|---|---|
| POST `/login` | `email`, `password` | Conta sem MFA recebe `user` e `csrf_token`. Conta protegida recebe `status: mfa_required`, `expires_in` e `methods` e somente o cookie de challenge. |
| POST `/mfa/challenge/verify` | `method` e `code` | Consome o challenge e abre a sessão, retornando `user` e `csrf_token`. O cookie do challenge é removido. |
| POST `/mfa/challenge/cancel` | Cookie de challenge | Revoga o challenge e limpa o cookie. |
| GET `/mfa/status` | Sessão | `enabled`, `enabled_at`, `method` e `recovery_codes_remaining`. |
| POST `/mfa/enrollment/start` | `current_password` | `enrollment_id`, `manual_key`, `provisioning_uri`, `qr_png` (PNG em Base64), `expires_in`. Substitui setup anterior. |
| POST `/mfa/enrollment/confirm` | `enrollment_id`, `code` TOTP | Ativa MFA, consome o setup e retorna `csrf_token` e dez `recovery_codes` uma única vez. |
| POST `/mfa/enrollment/cancel` | `enrollment_id` | Cancela o setup da sessão iniciadora. |
| POST `/mfa/recovery-codes/regenerate` | `current_password`, `method`, `code` | Substitui a geração inteira e retorna uma vez os novos códigos e o CSRF rotacionado. |
| POST `/mfa/disable` | `current_password`, `method`, `code` | Exclui a credencial e seus códigos e challenges. Rotaciona sessão e CSRF, com lista de códigos vazia. |

Os valores de `method` são `totp` e `recovery_code`. Códigos são strings. O TOTP preserva zeros à esquerda. Códigos de recuperação usam quatro grupos de oito caracteres hexadecimais, separados por hífen e sem espaços. O challenge vence em 300 segundos. O enrollment vence em 600 segundos. `vaganexo_mfa_challenge` tem Path `/api/v1/auth`, SameSite Strict, HttpOnly e Secure em produção. O frontend não persiste códigos, QR ou segredos. Reiniciar o login cancela o challenge anterior do navegador. Logout autenticado ou cancelamento de challenge revoga o respectivo artefato no servidor.

## Configuração e operação

Configure `AUTH_MFA_ENCRYPTION_KEYS` como uma lista separada por vírgula de entradas `versão:chave-base64url`. Gere cada chave com CSPRNG e 32 bytes independentes. Guarde os valores no gerenciador de segredos e mantenha-os separados das chaves de Outbox. Configure também a chave de Outbox, relógios sincronizados, Redis e a lista de origens da aplicação. Mantenha o maior número de versão como chave de escrita e as versões antigas para leitura durante uma rotação planejada. Valide a recuperação do chaveiro e do banco em ambiente isolado.

Verificações de challenge têm cinco falhas duráveis por challenge, dez tentativas por conta e trinta por IP em 15 minutos. O gerenciamento usa trinta por IP em 15 minutos e cinco por operação e conta, com confirmação limitada por enrollment e por conta. O Redis usa os mesmos contadores atômicos com TTL da Fase 2. Em produção, falha de Redis bloqueia autenticação. Sem chave utilizável, a verificação do segundo fator falha fechada.

Status e `password_reset_required` invalidam sessões e artefatos transitórios quando a conta perde elegibilidade. O reset de senha preserva credencial e códigos. Outbox guarda quatro tipos de aviso de MFA, sem material secreto. A transação grava o aviso, e o dispatcher o agenda após commit. Retenção remove enrollments e challenges após expiração e recovery codes consumidos após 30 dias. Cancelamento, regeneração e desativação excluem imediatamente o material incompatível. A limpeza usa o job Celery existente em lotes com `SKIP LOCKED`.

## Migração

`c6d7e8f9a0b1` descende de `b5c6d7e8f9a0`. Cria quatro tabelas e um gatilho de revogação em transições de conta. A migração não ativa MFA por padrão. O downgrade recusa remover proteção quando existem credenciais ativas. Planeje o rollout do schema e do backend em conjunto. Depois de permitir ativações, voltar apenas o binário para a Fase 2 ignoraria as credenciais. Mantenha versões que imponham o segundo fator em todos os workers e réplicas durante a atualização e qualquer recuperação operacional.
