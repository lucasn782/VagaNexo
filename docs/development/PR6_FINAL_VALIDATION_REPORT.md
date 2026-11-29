# PR #6 — Validação final da revisão independente

**Data da validação:** 28/11/2026\
**Branch:** `feat/account-lifecycle-security-phase2`\
**Base:** `1686118eb82fc55474535ec0a45d64ea5537b6ec`\
**Head local/remoto observado:** `18560841ee48639d7f9208b781abdeb2df563cf2`\
**PR:** [#6](https://github.com/lucasn782/VagaNexo/pull/6)\
**Classificação:** **REVIEW BLOCKED**

## A. Resumo executivo

As quatro correções locais (PR6-REV-001 a 004) foram preservadas. Ruff, Ruff format, mypy e as verificações frontend executadas nesta continuação passaram. A execução dinâmica não pôde ser retomada: Docker Engine não está acessível e PostgreSQL/Redis não respondem nas portas esperadas. Não foi possível confirmar o banco efetivo; nenhuma migração ou teste que altere dados foi executado. Não houve commit, push, merge ou início da Fase 3. O PR continua aberto. A integração não está aprovada.

## B. Ambiente, permissões e recuperação

- Identidade: `lucas-pc\lucas`; branch atual é a branch do PR; HEAD permanece `18560841ee48639d7f9208b781abdeb2df563cf2`.
- A ACL de `.git` mostra regras explícitas `Deny` de escrita e remoção, apesar de entradas `Allow` herdadas. Não existe `.git/index.lock` e não foi observado processo Git ativo. A causa é a restrição aplicada ao diretório de metadados no ambiente; não alterei ACLs nem tentei contorná-la.
- `TEMP` e `TMP` apontam a `C:\Users\lucas\AppData\Local\Temp`. O histórico contém `PermissionError` durante limpeza/enumeração de diretórios temporários do pytest. Esta continuação não executou pytest: sem infraestrutura e sem confirmação do banco alvo, a suite não seria segura nem conclusiva. Não alterei TEMP/TMP ou ACLs.
- Consulta Docker, inclusive tentativa autorizada fora do sandbox, falhou por ausência do endpoint `dockerDesktopLinuxEngine`. As portas TCP 5433 e 6379 estão fechadas. Não reiniciei containers nem volumes.
- `uv` existe e o cache está presente; Ruff e mypy rodaram offline com sucesso.
- Recuperação concedida: somente consulta elevada Docker, que confirmou a indisponibilidade. A autorização não forneceu um daemon ativo. Nenhuma autorização para alterar ACL foi solicitada.
- É necessária intervenção local para iniciar o Docker Desktop e tornar disponíveis os serviços de teste. Depois, validar `SELECT current_database()` antes de qualquer teste ou migração, usando somente `vaganexo_test` e `vaganexo_migration_test`.

## C. Achados

| ID | Severidade | Correção | Regressão/evidência nesta rodada | Estado |
|---|---|---|---|---|
| PH2-SEC-001 | High | Cadastro público sem senha; definir senha somente após verificação; remediação histórica combinada com REV-001 | Relatório anterior registra 21 testes focados; não reexecutados nesta continuação | PENDING validação dinâmica atual |
| PR6-REV-001 | High | Migração abrange todos os status verificados não pendentes, revoga sessões e não reativa status | Diff e regressão de migração inspecionados; banco/migração não executados | PENDING validação dinâmica atual |
| PR6-REV-002 | Medium | Duplicidade não revoga token nem cria mensagem; reenvio explícito permanece separado | Diff e teste inspecionados; não reexecutados | PENDING validação dinâmica atual |
| PR6-REV-003 | Medium | Rechecagem do limite sob lock do usuário | Diff e teste concorrente inspecionados; não reexecutado | PENDING validação dinâmica atual |
| PR6-REV-004 | Informational | Verificação de e-mail exige `pending_verification` | Diff e teste inspecionados; não reexecutados | PENDING validação dinâmica atual |
| PR6-REV-005 | Informational | Política de senha não alterada | Sem regressão solicitada; decisão futura de produto | PENDING decisão futura |

PH2-SEC-001 e REV-001 tratam conjuntamente a remediação histórica; o mesmo impacto não é contado duas vezes. Não há nova validação de runtime que permita encerrar achado High nesta continuação.

## D. Concorrência — matriz obrigatória

Nenhum dos cenários concorrentes foi executado nesta continuação por indisponibilidade de PostgreSQL/Redis. A inspeção do diff não é evidência dinâmica. As evidências históricas indicadas são mantidas apenas como histórico e não alteram o estado pendente atual.

| # | Cenário | Metodologia/evidência requerida | Resultado atual | Estado |
|---:|---|---|---|---|
| 1 | Login versus reset | Barreiras determinísticas, conexões PostgreSQL independentes; senha antiga não cria sessão após reset | Não executado | PENDING |
| 2 | Login versus alteração de senha | Corrida sincronizada; credencial anterior não cria sessão válida | Não executado | PENDING |
| 3 | Rehash versus reset | Corrida sincronizada; hash novo permanece | Não executado | PENDING |
| 4 | Rehash versus alteração | Corrida sincronizada; credencial nova permanece | Não executado | PENDING |
| 5 | Dois resets simultâneos | Duas conexões; token consumido uma única vez | Não executado | PENDING |
| 6 | Duas alterações simultâneas | Evidência histórica reportada: teste PostgreSQL com barreira, uma vencedora e outra rejeitada; não reexecutado | Histórico PASS; atual não revalidado | PENDING |
| 7 | Reset versus suspensão | Corrida sincronizada; reset não reativa conta | Não executado | PENDING |
| 8 | Reset versus desativação | Corrida sincronizada; reset não reativa conta | Não executado | PENDING |
| 9 | Verificação versus reenvio | Corrida sincronizada; token revogado não ativa conta | Não executado | PENDING |
| 10 | Verificação versus suspensão | Corrida sincronizada; status protegido | Não executado | PENDING |
| 11 | Revogação versus `last_seen_at` | Corrida sincronizada; sessão revogada não retorna ativa | Não executado | PENDING |
| 12 | Falhas simultâneas de login | Teste concorrente com limite de conta; até uma tentativa permitida conforme configuração | Histórico relata teste focado; não reexecutado | PENDING |
| 13 | Dois workers reivindicam mesma mensagem | Barreiras e conexões independentes; claim único | Histórico reporta teste existente; não reexecutado | PENDING |

**Matriz atual: 0/13 revalidados nesta execução.** Atomicidade/rollback, retenção concorrente e Redis fail-closed também não foram exercitados.

## E. Testes e ferramentas

| Indicador | Baseline | Tentativa anterior bloqueada | Continuação atual |
|---|---:|---:|---:|
| Aprovados | 149 | 110 | Não executados |
| Ignorados | 1 | 1 | Não executados |
| Reprovados | 0 | 0 assertions reportadas | Não executados |
| Erros de setup | 0 | 42 | Não executados |
| Cobertura | 85% | Indisponível | Indisponível |

Os 21 testes focados anteriores passaram segundo o relatório independente; não foram reexecutados. Na continuação atual: Ruff PASS; Ruff format PASS (113 arquivos); mypy PASS (82 arquivos). Duração/exit: comandos concluídos com código 0. Suite completa, cobertura e regressões dinâmicas: PENDING.

## F. Migrações

Head Alembic esperado: `b5c6d7e8f9a0`. Upgrade, downgrade, re-upgrade, remediação e isolamento em `vaganexo_migration_test`: PENDING nesta validação. Não foi possível consultar `current_database()` porque PostgreSQL não estava acessível; nenhuma migração foi iniciada. Evidência histórica de teste isolado consta no relatório anterior e não foi reclassificada como validação atual.

## G. Frontend

Executado nesta continuação: ESLint PASS, `next typegen` PASS, `tsc --noEmit` PASS e `next build` PASS. Os testes funcionais/E2E e a validação de contrato contra o backend não foram executados nesta continuação (PENDING). Os arquivos modificados localmente são backend, migração e testes backend.

## H. Git e PR

- HEAD inicial e final local: `18560841ee48639d7f9208b781abdeb2df563cf2`.
- Branch: `feat/account-lifecycle-security-phase2`; branch remota observada no mesmo SHA.
- Working tree: cinco arquivos rastreados modificados; três documentos de revisão não rastreados. Não há staging nem commits novos.
- `git diff --check` não relatou erro de whitespace; o comando relatou pastas temporárias inacessíveis ao enumerar arquivos não rastreados.
- Não foi possível criar commits devido às regras de escrita em `.git`; nenhuma tentativa de contorno foi feita.
- PR #6 aberto, não merged, mergeável, head `18560841ee48639d7f9208b781abdeb2df563cf2`. Nenhuma alteração/publicação foi feita pelo GitHub.
- Novo head, commits organizados, push e atualização da descrição do PR: PENDING.

## I. CI

Run do novo head: PENDING, pois não houve novo head. O run histórico `46203655732` validou somente `18560841ee48639d7f9208b781abdeb2df563cf2` sem as alterações locais. Não há validação de CI para o diff desta revisão.

## J. Integridade

- Hash PR4: `2B6AA1AFDBCDB75B5E6F9EE6C3616325CF93BA2D15DCD16D582698CC2537EB91` — confere.
- Hash PR5: `50F713A3B2C0C6F7E5E03835725FA9E152CDAA342527B0F9E70A1D8D1B269ADF` — confere.
- Banco principal: nenhuma conexão/operação foi feita; como os bancos de teste estavam indisponíveis, nenhuma consulta SQL foi realizada.
- Volumes: não removidos; comandos Docker de inventário não alcançaram o daemon.
- Main: não modificada. Branch preservada. PR aberto. Nenhum merge executado.
- Nenhuma credencial foi exibida nos resultados; nenhum e-mail real foi enviado.

## K. Limitações e critérios

| Critério | Estado |
|---|---|
| Correções locais preservadas | PASS |
| Ambiente de testes recuperado | FAIL — Docker/serviços indisponíveis |
| Banco de teste confirmado | PENDING |
| PH2-SEC-001 validado | PENDING |
| PR6-REV-001/002/003/004 validados dinamicamente | PENDING |
| Matriz de concorrência 13/13 | PENDING (0/13 nesta continuação) |
| Atomicidade, retenção, Redis fail-closed | PENDING |
| Migrações | PENDING |
| Suíte completa, zero setup errors e cobertura mínima | PENDING |
| Ruff, mypy, frontend | PASS |
| Achados Critical/High pendentes | PENDING — High sem validação dinâmica suficiente |
| Commits/publicação/CI novo head | PENDING |
| Main, volumes e relatórios PR4/PR5 preservados | PASS dentro do escopo observado |
| PR #6 aberto; merge não executado | PASS |

Limitações complementares: E2E, auditorias online, scanner de segredos, carga, SMTP real e worker/Beat operacional não foram executados nesta continuação. São verificações separadas e não substituem os critérios obrigatórios pendentes.

## L. Parecer final

**REVIEW BLOCKED.** A infraestrutura de testes não foi recuperada, então o banco autorizado não pôde ser confirmado e nenhum cenário dinâmico ou suíte completa foi executado. Não existem evidências para declarar os critérios obrigatórios PASS, nem CI no novo head. O diff local e os hashes históricos foram preservados; as verificações estáticas e frontend listadas acima passaram. Não fazer merge, não publicar até completar as validações e não iniciar a Fase 3. A integração oficial poderá ser apresentada como próxima etapa somente após validação positiva completa e CI aprovado no novo head.

## Atualização final após recuperação — 28/11/2026

Esta atualização substitui os estados `PENDING` das seções anteriores quando cobertos pelas evidências abaixo; as tentativas históricas continuam registradas acima.

### Ambiente e destino dos testes

- Docker Engine 29.8.1/context desktop-linux acessível com autorização oficial; containers `vaganexo-postgres` e `vaganexo-redis` healthy, PostgreSQL accepting connections e Redis PONG.
- Portas TCP 5433/6379 acessíveis.
- Pela função de URL efetiva das fixtures, `SELECT current_database()` confirmou `vaganexo_test` e `vaganexo_migration_test`. A fixture de migração confirmou novamente antes de migrar. Nenhum acesso ao banco `vaganexo`.
- Pytest usou pasta nova exclusiva em `%TEMP%`; nenhum PermissionError/erro de setup na execução completa. Cache uv global negado por sandbox foi substituído temporariamente pelo cache local `.uv-cache-review`; ACLs e configurações permanentes não foram alteradas.

### Matriz individual

| # | Teste | Evidência resumida | Estado |
|---:|---|---|---|
| 1 | Login versus reset | Duas sessões PostgreSQL e barreira; senha nova permanece, sessão antiga revogada/inválida. | PASS |
| 2 | Login versus alteração | Barreira em conexões independentes; apenas sessão rotacionada ativa, senha anterior inválida. | PASS |
| 3 | Rehash versus reset | Evento pausa login com lock do usuário; reset lineariza depois e mantém senha nova. | PASS |
| 4 | Rehash versus alteração | Evento/barreira com troca autenticada; rehash não sobrescreve a senha nova. | PASS |
| 5 | Dois resets | Duas transações consomem mesmo token; uma vence e outra é rejeitada. | PASS |
| 6 | Duas alterações | Teste PostgreSQL sincronizado; uma vencedora, uma rejeitada, estado consistente. | PASS |
| 7 | Reset versus suspensão | Barreira e lock de usuário; status suspended e sem reativação. | PASS |
| 8 | Reset versus desativação | Barreira e lock de usuário; status disabled e sem reativação. | PASS |
| 9 | Verificação versus reenvio | Locks serializam; token antigo é consumido ou revogado, nunca aceito após revogação. | PASS |
| 10 | Verificação versus suspensão | Estado final suspended, nunca active. | PASS |
| 11 | Revogação versus `last_seen_at` | Update condicional concorrente; `revoked_at` permanece e token falha em request posterior. | PASS |
| 12 | Falhas simultâneas de login | 5 checagens sincronizadas, teto global efetivo 4: 4 admitidas/Argon2id/registradas, 1 bloqueada antes de Argon2id. | PASS |
| 13 | Dois workers Outbox | Duas conexões, barreira, uma mensagem e lease válido; claim único. | PASS |

No cenário 12, `max_attempts=1` é o limite por conta/IP; o limite global configurado pela implementação é `max(4 × max_attempts, ip_max_attempts)`, neste caso 4. A anotação anterior “4 falhas e 1 bloqueio para limite 1” era ambígua; o teste agora conta explicitamente quatro verificações Argon2id e quatro registros, com a quinta bloqueada previamente.

### Atomicidade, retenção e Redis

- Falha simulada em `after_flush` durante reset reverte token consumido, hash, sessões e Outbox: PASS.
- Falha do broker pós-commit deixa a notificação persistida em Outbox pending: PASS.
- Corridas de retenção: dois cleaners removem registro expirado uma vez; limpeza/token válido-consumo, limpeza/revogação de sessão, limpeza/claim pending e limpeza/recuperação de lease foram testadas: PASS.
- Redis real inacessível por endpoint isolado `127.0.0.1:1`, fail-closed em produção: `RateLimiterUnavailableError`, PASS. Redis compartilhado não foi parado nem limpo.
- O worker segura lock da conta durante `provider.send`; SMTP externo e medição de contenção/pool não foram feitos. Risco operacional sem falha High comprovada.

### Testes finais

| Indicador | Baseline | Tentativa bloqueada anterior | Resultado final |
|---|---:|---:|---:|
| Aprovados | 149 | 110 | 171 |
| Ignorados | 1 | 1 | 1 |
| Reprovados | 0 | 0 asserts reportados | 0 |
| Erros de setup | 0 | 42 | 0 |
| Cobertura | 85% | Indisponível | 86% |
| Duração/exit code | — | incompleta | 26,95 s / 0 |

O conjunto focado passou: 18 casos de matriz (incluindo parâmetros), 27 casos de matriz mais unitários Redis e 22 regressões de lifecycle/sessões/migrações em execuções focadas anteriores desta retomada. A suíte completa final, que inclui esses testes e o restante do backend, é a evidência de integração local: **171 passed, 1 skipped**.

Ruff check, Ruff format (114 arquivos Python), mypy (82 arquivos), ESLint, Next typegen e TypeScript: PASS. O Next.js build recebeu `spawn EPERM` dentro do sandbox; a execução oficial fora do sandbox passou, inclusive TypeScript e geração de páginas.

Migrações foram validadas pelos testes em `vaganexo_migration_test`, inclusive upgrade, compatibilidade legada, estados, downgrade seguro/inseguro e re-upgrade. Testes gerais e fixtures usam somente `vaganexo_test`/`vaganexo_migration_test`.

### Achados e limites

PH2-SEC-001 e PR6-REV-001 foram validados conjuntamente em cadastro/verificação/migração: PASS. PR6-REV-001, 002, 003 e 004: PASS com regressões atuais. PR6-REV-005 permanece decisão futura de política; nenhuma alteração de política foi feita. Nenhum Critical/High pendente foi identificado nesta validação.

E2E navegador, carga/deadlock, SMTP externo, worker/Beat operacional, auditorias online e scanner dedicado de segredos não foram executados; são limitações complementares. Nenhuma credencial foi exibida; nenhum e-mail real foi enviado.

### Git, PR e CI

Hashes PR4/PR5 continuam corretos. Branch local e remota observada continuam em `18560841ee48639d7f9208b781abdeb2df563cf2`; working tree contém alterações de segurança/teste/documentação sem staging ou commits. PR #6 permanece aberto, não merged. Main preservada; volumes não removidos; banco principal intocado.

**Commits: PENDING. Push: PENDING. CI correspondente ao novo head: PENDING.** O run histórico `46203655732` valida somente o head anterior. A escrita em `.git` e a publicação ainda não foram tentadas nesta retomada; não alterar ACLs nem contornar o sandbox.

## L. Parecer atualizado

**REVIEW BLOCKED.** As validações locais técnicas passaram: matriz 13/13, migrações, suite completa, cobertura e verificações frontend. Ainda não há commits/publicação nem CI no novo SHA. A integração somente poderá receber parecer positivo depois de preparar commits sem incluir PR4/PR5, publicar normalmente na branch existente e observar sucesso no CI do novo head. Merge e Fase 3 não foram executados.

### Estado de publicação após a preparação local

Os commits locais já foram organizados em mudanças normais: correções de lifecycle/rate limit, regressões concorrentes/retention e relatórios PR6. O remoto ainda está no head publicado `18560841ee48639d7f9208b781abdeb2df563cf2`; o push normal está pendente. PR4/PR5 permanecem não rastreados e fora do staging. Não houve rebase, force push ou merge. Portanto, a classificação permanece REVIEW BLOCKED até publicar e validar o CI do novo head.
