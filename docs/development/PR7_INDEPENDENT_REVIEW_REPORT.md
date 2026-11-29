# PR #7 — revisão independente de segurança

Data da revisão: 29/11/2026 (America/Sao_Paulo)

## Parecer atual

**REVIEW BLOCKED.** A revisão local encontrou duas variantes de segurança e aplicou correções pequenas, cobertas pela suíte local. As correções foram publicadas nos commits `4b38715c1a8d2ce1a62bcbb9906e0c2ada2942ec` e follow-up `e2ab4f6d679e1b33b52b73bbecdeac9143ec1874`. O run #33 do head e2ab falhou apenas no Ruff por ordenação dos imports de um teste; a ordenação foi corrigida localmente e Ruff/format/mypy passaram. O novo head com a correção e CI final ainda estão pendentes. O PR #7 segue aberto, sem merge.

Não há achados Critical ou High novos em aberto. Esta conclusão não é uma declaração de conformidade integral com OWASP ou NIST nem de prontidão para produção.

## Escopo e método

- Comparação auditada: base `5e4bcf5a3ce170fd4800a1dba25a247a0b515bd4` a head publicado `5c6dea62b79c2b13fc21c463990bfcbc7a0cc8c9` (34 arquivos, seis commits), seguida de revisão das alterações locais descritas neste relatório.
- PR consultado pelo conector GitHub em 29/11/2026: aberto, não merged, base `main`, mergeable no momento da consulta; sem reviews ou threads inline. A primeira tentativa de `git fetch` foi negada pelo sandbox; a repetição via autorização oficial foi aprovada e confirmou refs locais/remotos e a base.
- Leitura integral dos documentos da Fase 3, arquitetura MFA e validação; diff completo; inspeção dos fluxos de autenticação, modelos, dependências, CLI, migração, cliente e testes que interagem com MFA.
- Reprodução por leitura de código e regressões determinísticas; suíte PostgreSQL/Redis completa e verificações estáticas. As fixtures consultam `current_database()` e limitam escritas a `vaganexo_test` e schemas isolados em `vaganexo_migration_test`.
- Nenhuma credencial ou segredo de ambiente foi impresso. Os relatórios históricos PR4/PR5/PR6 foram apenas lidos e permaneceram inalterados e fora do staging.

## Arquivos examinados

Documentação: `ACCOUNT_LIFECYCLE_PHASE3.md`, `ACCOUNT_LIFECYCLE_PHASE3_SECURITY_AUDIT.md`, `MFA_ARCHITECTURE.md`, `PR7_VALIDATION_REPORT.md` e relatórios de regressão da Fase 2.

Backend: `auth/mfa.py`, `auth/mfa_crypto.py`, `auth/service.py`, `auth/outbox.py`, `auth/maintenance.py`, `auth/security.py`, `auth/rate_limit.py`, `auth/dependencies.py`, rotas `api/routes/auth.py`, modelos e schemas MFA, configuração, inicialização, Celery, migração Alembic e testes de integração, migração, concorrência e criptografia.

Frontend: rota de login MFA, configurações de segurança, `auth-provider.tsx`, `mfa-settings.tsx`, `lib/api.ts`, `next.config.ts` e lockfile npm.

## Matriz de rastreabilidade

| Requisito | Implementação | Evidência | Estado |
|---|---|---|---|
| Conta com MFA não recebe sessão após senha | `AuthService.authenticate` emite challenge e não chama `_create_session` quando há credencial | Teste HTTP sem sessão antecipada; login simultâneo e matriz MFA | VERIFIED |
| Challenge separado, curto, vinculado à credencial/conta e consumido uma vez | Token aleatório de 256 bits; hash persistido; cookie HttpOnly/SameSite Strict; vínculo FK; TTL 300 s | Fluxo HTTP, reutilização, cancelamento e concorrência | VERIFIED |
| Sessão e consumo do challenge são atômicos; cookie só sai após commit | Consumo e sessão na mesma transação; rota define cookie depois do retorno | Falha controlada de commit e testes de consumidor único | VERIFIED |
| TOTP interoperável, janela ±1, replay persistente | PyOTP; segredo 160 bits; 6 dígitos/30 s/SHA-1; maior passo; `last_used_step` sob lock | RFC 6238, zeros à esquerda, ASCII, colisão determinística e replay concorrente | VERIFIED |
| Recovery codes imprevisíveis, como hashes e de uso único | Dez códigos de 128 bits; SHA-256 com separação de finalidade; atualização condicional | Uso único, concorrência e rollback | VERIFIED |
| Enrollment/gestão exigem provas; reset preserva MFA | Senha atual e TOTP de confirmação; senha + fator para desativar/regenerar; reset preserva credencial | HTTP, integração e concorrência | VERIFIED |
| Sessão/CSRF obsoletos não autorizam mutação sensível | Revalidação de hash de sessão/CSRF sob lock; expiração relida depois do lock na correção local | Testes de rotação e relógio controlado | VERIFIED na árvore local |
| Suspensão, desativação e reset obrigatório invalidam artefatos | Trigger PostgreSQL invalida sessões, challenges e enrollments | Testes de transição direta e reativação | VERIFIED |
| Erros de validação não refletem segredos em rotas de auth | Handler genérico sem cache para toda a árvore `/api/v1/auth/*` na correção local | Senha, token e tipo incorreto em regressão HTTP | VERIFIED na árvore local |
| Rate limit distribuído e Redis fail-closed em produção | Redis atômico com TTL; limites por conta/IP/challenge/operação; fallback não produtivo | Testes Redis e fail-closed | VERIFIED; carga NOT VERIFIED |
| Migração, downgrade e re-upgrade | Quatro tabelas, índices e trigger; downgrade recusa credenciais ativas | Teste de migração no banco/schema permitido | VERIFIED |
| Backend antigo não ignora MFA ativo | Versão Fase 2 não conhece credenciais; exige rollout antes de habilitar | Plano operacional; gate técnico ainda não ensaiado | PARTIALLY VERIFIED; bloqueia implantação até provar gate |
| Segredos não aparecem em logs, resposta, QR externo ou persistência frontend | QR local, resposta sem cache, estado temporário em memória, logs sem fator | Inspeção dirigida e testes de payload/Outbox | VERIFIED com scanner dedicado indisponível |

## Revalidação dos achados históricos

| ID | Gravidade | Resultado independente |
|---|---|---|
| MFA-01 | High | **VERIFIED — corrigido.** `get_active_session` atualiza a identidade ORM; operações MFA relêem usuário sob `FOR UPDATE` com `populate_existing`. Regressão e concorrência passaram. |
| MFA-02 | High | **VERIFIED — corrigido.** Trigger remove sessões/challenges/enrollments em suspensão, desativação, reativação e entrada em `password_reset_required`. Testes diretos passaram. Limpar depois a flag de reset não restaura artefatos excluídos. |
| MFA-03 | Medium | **CONTRADICTED no head publicado; CORRIGIDO localmente.** O handler anterior cobria apenas `/auth/mfa/`, deixando login/reset/verificação/troca de senha sob handler que pode incluir `input`. O escopo local agora cobre toda a árvore auth; regressão verifica senha, token, tipo de fator e `no-store`. |
| MFA-04 | Medium | **VERIFIED para rotação hash/CSRF; variante de expiração corrigida localmente.** A troca de senha compara hash original e trava a sessão. Antes, `expires_at > now` podia usar instante anterior à espera pelo lock. Agora revalida expiração com relógio lido após lock. Teste determinístico, sem sleep. |
| MFA-05 | Medium | **Limitação de implantação confirmada.** Binário anterior à Fase 3 pode aceitar senha e ignorar MFA ativo. Downgrade Alembic não protege contra isso. Merge não autoriza ativação: rollout e rollback devem permanecer em versões MFA-aware. |
| MFA-06 | Low | **Disponibilidade parcialmente medida.** Limites existem e Redis indisponível falha fechado em produção. Carga, deadlocks e contenção de Argon2/SMTP não foram medidos. Limite por conta pode afetar temporariamente usuário legítimo; não foi confirmada falha de segurança. |

## Novos achados

| ID | Gravidade | Evidência / pré-condição | Impacto / causa | Correção, regressão e estado |
|---|---|---|---|---|
| PR7-REV-001 | Medium | `backend/app/auth/service.py`, troca de senha: a sessão pode expirar durante espera pelo lock; filtro SQL usava instante capturado antes da espera. | Sessão expirada durante a espera podia ser aceita e rotacionada. | Rechecagem após lock com novo instante UTC. Regressão determinística verifica rejeição. **CORRIGIDO localmente; CI do novo head pendente.** |
| PR7-REV-002 | Medium | `backend/app/main.py`: handler anterior cobria apenas rotas MFA; schemas de login/reset/troca contêm senha/token. | HTTP 422 podia refletir o valor inválido de credencial. | Erro genérico e `no-store` cobrem `/api/v1/auth/*`. Regressão verifica login, reset, troca e valor de tipo incorreto. **CORRIGIDO localmente; CI do novo head pendente.** |

Não há outros achados Critical/High novos em aberto. As variantes não são contabilizadas outra vez como achados históricos: MFA-03 era limitado ao handler MFA; MFA-04 tratava rotação concorrente.

## Criptografia, TOTP e recovery

- `pyotp.random_base32()` gera segredo de 32 caracteres Base32 (160 bits); TOTP usa seis dígitos, passo de 30 s e SHA-1 por interoperabilidade. Janela atual ±1, maior passo correspondente e avanço persistido. Testes cobrem fronteira, zero à esquerda, Unicode numérico rejeitado e formatos inválidos.
- Vetor RFC 6238 Appendix B (SHA-1 no Unix 59) e dez vetores RFC 4226 Appendix D passaram. Teste determinístico simula colisão e confirma seleção do maior passo. Nenhum sleep arbitrário.
- AES-256-GCM usa nonce aleatório de 96 bits, keyring MFA dedicado/versionado e AAD com usuário, registro, propósito e versão. Testes rejeitam ciphertext adulterado e divergência de chave/versão/owner/purpose. Falha fechada se chave não servir.
- Recovery codes têm 128 bits aleatórios cada, formato hexadecimal estrito, digest SHA-256 separado por domínio e consumo atômico. Perda simultânea do autenticador e códigos não possui recuperação segura implementada; requer política futura de verificação de identidade. E-mail ou intervenção administrativa isolados não são fallback.
- TOTP pode sofrer phishing relay. Autenticador adiantado pode precisar aguardar até passar o maior passo aceito. NTP e monitoramento de drift são requisitos operacionais.

## Sessões, challenges, concorrência e atomicidade

O challenge não é sessão e não autoriza `/me`, CSRF ou rotas protegidas. Login MFA limpa o cookie de sessão no navegador e emite cookie separado HttpOnly, SameSite Strict, path restrito e TTL 300 s. Verify/cancel exigem Origin permitido e `X-MFA-Request: 1`. Tokens aleatórios são persistidos somente como hash. Consumo e criação da sessão compartilham transação; cookies só são definidos após retorno do serviço/commit. Respostas sensíveis usam `no-store`.

O teste completo aprovou 227 testes e 1 skip. As 18 condições da matriz MFA enumeradas no relatório de validação original passaram: consumo único TOTP/recovery/challenge; confirmações e cancelamentos; enrollment; reset/troca/suspensão/desativação; regeneração; ativação/login; revogação de sessão; falhas concorrentes; limpeza vs consumo/confirmação/cancelamento. **18/18 PASS.** Regressões concorrentes da Fase 2 passaram (**13/13**), incluindo login/reset e login/troca, rehash contra alteração/reset, consumo de reset, registro duplicado, transições de estado, verificação/resend, revogação e limpeza/Outbox.

### Matriz MFA — resultado por cenário

| # | Cenário | Resultado |
|---:|---|---|
| 1 | Dois logins, mesmo TOTP | PASS — uma sessão vencedora |
| 2 | Dois challenges, mesmo recovery code | PASS — consumo único |
| 3 | Duas confirmações do mesmo challenge | PASS — uma sessão |
| 4 | Duas confirmações do mesmo enrollment | PASS — uma credencial/geração |
| 5 | Confirmação versus cancelamento de enrollment | PASS — ordem serializada |
| 6 | Challenge versus reset de senha | PASS — challenge/sessão invalidados conforme ordem |
| 7 | Challenge versus troca de senha | PASS — challenge/sessão invalidados conforme ordem |
| 8 | Challenge versus suspensão | PASS — nenhuma sessão sobrevive |
| 9 | Challenge versus desativação de conta | PASS — nenhuma sessão sobrevive |
| 10 | Challenge versus desativação de MFA | PASS — desafio anterior inválido |
| 11 | Uso de recovery versus regeneração | PASS — geração antiga invalidada |
| 12 | Duas regenerações concorrentes | PASS — prova aceita uma vez |
| 13 | Ativação MFA versus login por senha | PASS — login posterior exige challenge |
| 14 | Ativação versus revogação da sessão iniciadora | PASS — ordem protegida |
| 15 | Falhas concorrentes de segundo fator | PASS — limite durável aplicado |
| 16 | Limpeza versus consumo de challenge | PASS — um resultado serializado |
| 17 | Limpeza versus confirmação de enrollment | PASS — um resultado serializado |
| 18 | Confirmação versus cancelamento de challenge | PASS — um resultado serializado |

### Regressão Fase 2 — 13 verificações

| # | Classe de regressão | Resultado |
|---:|---|---|
| 1 | Login concorrente com reset | PASS |
| 2 | Login concorrente com troca de senha | PASS |
| 3 | Rehash de senha contra reset | PASS |
| 4 | Rehash de senha contra alteração | PASS |
| 5 | Dois resets consumindo o mesmo token | PASS — consumo único |
| 6 | Registro duplicado concorrente | PASS — única conta e mensagem |
| 7 | Reset contra suspensão da conta | PASS |
| 8 | Reset contra desativação da conta | PASS |
| 9 | Verificação de e-mail contra reenvio | PASS — token revogado rejeitado |
| 10 | Verificação de e-mail contra suspensão | PASS |
| 11 | Revogação de sessão contra atualização last-seen | PASS |
| 12 | Falha pós-flush de reset | PASS — rollback de token, credencial e aviso |
| 13 | Falha de broker após commit do reset | PASS — Outbox durável |

Falhas controladas confirmaram rollback de enrollment/ativação/desativação/regeneração, replay e challenge. Falha do broker após commit preserva Outbox. Dispatcher pode falhar após commit; nesse caso a mutação persiste, mas cookie rotacionado pode não chegar ao cliente, que pode autenticar de novo com segundo fator. Provider de e-mail foi falso; não houve envio externo.

## Rate limit, retenção e Outbox

- MFA limita IP a 30 eventos/15 min em operações relevantes, conta a 5–10 conforme operação e challenge a cinco falhas duráveis. Redis executa INCR/TTL atomicamente; produção falha fechado se Redis cair. Abuso ou tentativas do próprio usuário podem causar bloqueio temporário; calibragem/carga pendentes.
- Limpeza em lotes limitados com `SKIP LOCKED`: enrollments/challenges expirados e recovery codes consumidos há mais de 30 dias. Testes validam competição com consumo e claim; códigos não consumidos persistem até regeneração/desativação.
- Avisos entram na Outbox na transação da mudança, sem fator/código/segredo no payload. Teste usa provider falso. Dispatcher existente mantém conexão/lock durante I/O SMTP; contenção ainda não medida. Worker/Beat reais e recuperação de broker em ambiente operacional pendentes.

## Migração e risco de versão

Migração `c6d7e8f9a0b1` descende de `b5c6d7e8f9a0`, cria quatro tabelas, índices, checks, FKs e trigger. Suite confirmou upgrade, preservação de dados legados, recusa de downgrade com credencial, downgrade sem credencial e re-upgrade. Banco `vaganexo` e volumes não foram usados/removidos.

**Plano de rollout:** backup PostgreSQL consistente antes da migração; backup restaurável do keyring MFA em sistema separado e teste de restore com dados sintéticos. Atualizar todas as réplicas/workers para versão MFA-aware e confirmar versão/schema por health gate; bloquear autenticação pública durante janela de versões misturadas. Liberar enrollment só após isso. Após primeira ativação, rollback de aplicação somente para release que compreenda MFA; rollback para Fase 2 é proibido. Em emergência, manter autenticação em maintenance/deny até restaurar versão MFA-aware. Downgrade de schema somente sem credenciais ativas e com decisão explícita; recuperação preferida restaura aplicação/schema/keyring coerentes. O gate de versão e restore ainda precisam ser implementados e ensaiados antes da produção.

Produção também exige validar TLS/cookies Secure/HttpOnly/SameSite/Domain/Path no proxy real, CORS/Origin, NTP, Redis HA/fail-closed, secrets manager e rotação/backup de keyring, SMTP, Worker/Beat, monitoramento de falhas/drift/Outbox/locks, backup/restore. Nenhuma implantação foi feita.

## Frontend e política de senhas

Cliente não grava CSRF, challenge, TOTP, QR ou recovery codes em local/session storage; mantém estado temporário em memória, limpa campo após submissão, usa `no-store` e não envia QR ao otimizador de imagem. E2E de navegador não está configurado; fica PENDING.

Política atual: mínimo 8, máximo 256 caracteres, sem composição obrigatória, Argon2id e suporte a autofill/paste. Comprimento conta code points Python e Unicode é aceito, mas não há NFC nem blocklist de senhas comuns/comprometidas. O mínimo 8 serve para senha usada com MFA; para senha como fator único NIST SP 800-63B-4 define mínimo 15 e recomenda máximo de pelo menos 64, blocklist e Unicode/normalização. A implementação não satisfaz todas as recomendações; não se declara conformidade. Proposta e migração de contas legadas ficam fora desta fase. Fonte oficial: https://pages.nist.gov/800-63-4/sp800-63b.html, seção 3.1.1.2.

## Dependências e busca de segredos

- `uv audit --locked`: zero vulnerabilidades conhecidas/estados adversos em 133 pacotes; avisos apenas de metadados no feed.
- `npm audit --json`: zero vulnerabilidades conhecidas; 614 dependências no metadata. Os quatro avisos moderados históricos não foram reproduzidos na consulta atual do lock/registry.
- `gitleaks`, `detect-secrets` e `trufflehog` não estavam disponíveis. Busca manual por formatos de chaves privadas e credenciais de alta confiança não encontrou correspondência nos diretórios de código e configuração de exemplo. Não prova ausência absoluta. Arquivo `.env` local não foi lido nem exibido; `.env.example` foi inspecionado.

## Testes e validações operacionais

| Validação | Resultado |
|---|---|
| Backend completo PostgreSQL/Redis/migração | **PASS — 227 passed, 1 skipped, 0 falhas, 87% cobertura**, 43,77 s; temp exclusivo. |
| Ruff lint / format check / mypy | **PASS** — checks limpos, 122 arquivos formatados, mypy em 86 arquivos. |
| `SELECT current_database()` | **PASS** — `vaganexo_test` e `vaganexo_migration_test`; fixtures conferem antes de escritas. |
| Docker/PostgreSQL/Redis | **PASS** — Docker 29.8.1, PostgreSQL e Redis healthy; nenhum container/volume alterado. |
| ESLint / Next typegen / TypeScript / build | **PASS** — Next.js 16.4.6. |
| Frontend tests / E2E | **PENDING** — sem script de teste frontend ou harness E2E. |
| Carga, Argon2id, SMTP/Outbox, deadlocks | **PENDING** — não executados; limitação de produção/operacional. |
| Worker/Beat reais, broker recovery, restore sintético | **PENDING** — testes locais Outbox/provider fake aprovados; processos/restauração reais não executados. |
| Redis fail-closed | **PASS** — testado com endpoint isolado; serviço compartilhado preservado. |
| CI remoto do head original | **PASS** — run #32, ID `46220458247`, SHA `5c6dea62b79c2b13fc21c463990bfcbc7a0cc8c9`. |
| CI remoto do head com correções | **PENDING** — alterações ainda não publicadas. |

## Limitações e parecer

Integração/publicação bloqueada até publicar a correção de lint e confirmar os três jobs no SHA final. Os commits anteriores já estão publicados; o novo diff local ainda aguarda commit/push e CI. Pendências de E2E/carga/ops e gate de versão bloqueiam implantação em produção, não foram declaradas aprovadas.

**Parecer: REVIEW BLOCKED.** Esta árvore local não está apta para merge até o novo head ser publicado e sua CI aprovada. PR #7 permanece aberto e sem merge.
