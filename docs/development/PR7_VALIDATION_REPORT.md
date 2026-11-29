# Validação da Fase 3 — MFA

A Fase 3 parte do merge da Fase 2 `5e4bcf5a3ce170fd4800a1dba25a247a0b515bd4` e usa a branch `feat/auth-mfa-totp`. Este relatório fixa a evidência local. A descrição do PR registra o run de CI e o SHA final aprovados.

## Ambiente e regressões

Docker Desktop, PostgreSQL e Redis responderam de forma saudável. A confirmação por `SELECT current_database()` identificou `vaganexo_test` e `vaganexo_migration_test` usando as configurações das fixtures. O banco de migração estava ausente e foi criado. As fixtures de migração usam schemas descartáveis exclusivos no banco autorizado, preservando o banco e os dados fora dos schemas de teste. A suíte usou uma pasta temporária exclusiva.

| Indicador | Baseline | Resultado local |
|---|---:|---:|
| Aprovados | 171 | 223 |
| Ignorados | 1 | 1 |
| Reprovados | 0 | 0 |
| Erros de setup | 0 | 0 |
| Cobertura | 86% | 87% |
| Concorrência Fase 2 | 13/13 | 13/13 |
| Concorrência MFA | Não aplicável | 18/18 |

A suíte final levou 47,70 s. Ruff, Ruff format, mypy, ESLint, Next.js typegen, TypeScript e build de produção passaram. A validação de migração confirmou a cadeia linear até `c6d7e8f9a0b1`, preservação de usuário e perfil legados, integridade referencial, índices, recusa de downgrade com MFA ativo, downgrade permitido sem credencial e re-upgrade.

## Matriz de concorrência MFA

Casos com sessões PostgreSQL independentes, barreiras para início, bloqueio da linha relevante por uma transação e timeouts explícitos. Assertivas cobrem estado gravado e resolução de cookies de sessão após as mudanças.

| Nº | Cenário | Evidência |
|---:|---|---|
| 1 | Logins simultâneos, mesmo TOTP | Um passo aceito, uma sessão nova. |
| 2 | Challenges com o mesmo recovery code | Um único consumo e uma sessão nova. |
| 3 | Confirmações do mesmo challenge | Uma sessão nova e recusa da repetição. |
| 4 | Confirmações do mesmo enrollment | Uma credencial e dez códigos de uma única geração. |
| 5 | Confirmação e cancelamento de enrollment | Cancelamento anterior impede ativação. Confirmação anterior preserva a credencial. |
| 6 | Challenge e reset | Reset anterior invalida o challenge. Reset posterior revoga a sessão emitida. |
| 7 | Challenge e troca de senha | Troca anterior invalida o challenge. Troca posterior revoga a sessão emitida. |
| 8 | Challenge e suspensão | Nenhuma sessão anterior continua autorizada após suspensão. |
| 9 | Challenge e desativação da conta | Nenhuma sessão anterior continua autorizada após desativação. |
| 10 | Challenge e desativação de MFA | Challenge anterior fica inválido. Sessão concorrente emitida primeiro é revogada. |
| 11 | Consumo de código e regeneração | A geração anterior perde validade. A sessão emitida antes da troca é revogada. |
| 12 | Duas regenerações | Prova TOTP usada uma vez e geração persistida consistente. |
| 13 | Ativação e login por senha | Sessão criada primeiro é revogada. Login posterior recebe challenge. |
| 14 | Ativação e revogação da sessão iniciadora | Revogação anterior impede a ativação. Revogação posterior invalida a sessão. |
| 15 | Falhas concorrentes | Cinco falhas gravadas, tentativa seguinte limitada. |
| 16 | Limpeza e consumo de challenge | Limpeza primeiro elimina o challenge. Consumo primeiro cria sessão válida. |
| 17 | Limpeza e confirmação de enrollment | Limpeza primeiro impede confirmação. Confirmação primeiro preserva a credencial. |
| 18 | Confirmação e cancelamento de challenge | Cancelamento primeiro impede a sessão. Verificação primeiro cria sessão e consome o challenge. |

A suíte também confirmou rollback de mutações de enrollment, credencial, recuperação e sessão, reuso legítimo após rollback de verificação, e persistência de Outbox após falha de agendamento. O envio foi avaliado com provider falso. Redis real foi exercitado com chave exclusiva e o teste de indisponibilidade usou um endpoint isolado, sem parar ou limpar Redis compartilhado.

## Auditoria e integridade

O [relatório de auditoria](ACCOUNT_LIFECYCLE_PHASE3_SECURITY_AUDIT.md) registra achados e limitações. `uv audit --locked` não reportou alertas em 133 pacotes. O npm oficial reportou quatro avisos moderados na cadeia do CLI shadcn e nenhum alto ou crítico. Houve busca de padrões de segredos de alta confiança no diff. Scanner dedicado não estava disponível. E2E em navegador, carga, contenção, SMTP externo, Worker e Beat reais e preparação de implantação permanecem pendentes.

Os três relatórios locais de merge permaneceram não rastreados e fora do staging, com os mesmos SHA-256 inicial e final:

| Relatório | SHA-256 |
|---|---|
| PR4 | `2B6AA1AFDBCDB75B5E6F9EE6C3616325CF93BA2D15DCD16D582698CC2537EB91` |
| PR5 | `50F713A3B2C0C6F7E5E03835725FA9E152CDAA342527B0F9E70A1D8D1B269ADF` |
| PR6 | `07B4CA611DD0513CA352EF33CE261989E5BADF413145CF2C613F06BBF24C7463` |

`main`, o banco principal e os volumes foram preservados. A etapa seguinte é a revisão independente de segurança após CI no head publicado.
