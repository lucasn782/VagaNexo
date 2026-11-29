# PR #6 — Revisão independente

**Data:** 28/11/2026\
**Pull request:** [#6](https://github.com/lucasn782/VagaNexo/pull/6)\
**Branch:** `feat/account-lifecycle-security-phase2` → `main`\
**Base revisada:** `1686118eb82fc55474535ec0a45d64ea5537b6ec`\
**Head publicado no início:** `18560841ee48639d7f9208b781abdeb2df563cf2`

## 1. Resumo executivo

A revisão independente encontrou três falhas reproduzíveis em caminhos de autenticação e uma lacuna de migração: cadastro duplicado revogava o token vigente de verificação; falhas simultâneas de login podiam ultrapassar o limite por conta; a migração não aplicava redefinição a contas verificadas atualmente suspensas/desativadas; e um token residual de verificação podia alterar a senha de uma conta já ativa. Foram implementadas correções proporcionais e testes de regressão. A migração agora inclui qualquer usuário verificado que não esteja pendente, sem reativar contas suspensas ou desativadas.

PH2-SEC-001 foi confirmado como corrigido no fluxo atual de cadastro: cadastro público não aceita senha, usuário pendente não possui hash utilizável e a senha só é definida após consumo do token de verificação. A suite focada de 21 testes passou, incluindo migração, cadastro/verificação, sessão/senha e concorrência de limite de login. Ruff, format e mypy foram verificados; a execução local da suíte completa não pôde concluir setup de 42 casos porque o Windows negou acesso aos diretórios temporários do pytest. A CI do head corrigido ainda precisa ser confirmada.

**Classificação final desta rodada: REVIEW BLOCKED.** Os cenários de concorrência obrigatórios listados abaixo não têm evidência dinâmica individual suficiente e o CI do head corrigido está pendente. Não executar merge nem iniciar Fase 3.

## 15. Adendo de validação — 28/11/2026

Na continuação, as correções locais foram preservadas no head `18560841ee48639d7f9208b781abdeb2df563cf2`; a branch local continua `feat/account-lifecycle-security-phase2`. O diff contém cinco arquivos modificados e os relatórios PR4/PR5 mais este relatório seguem não rastreados, sem staging. Os hashes PR4/PR5 foram conferidos e coincidem com os valores esperados.

As verificações executadas nesta continuação passaram: Ruff, Ruff format, mypy, ESLint, Next.js typegen, TypeScript e build de produção. O build gerou as rotas da aplicação sem erro.

A recuperação de infraestrutura não foi possível. A consulta Docker dentro e fora do sandbox não encontrou o endpoint `dockerDesktopLinuxEngine`; as portas `127.0.0.1:5433` e `127.0.0.1:6379` recusaram conexão. Portanto, não foi possível confirmar `current_database()`, executar regressões com PostgreSQL/Redis, confirmar a migração ou concluir a suíte/cobertura. Nenhuma alteração de ACL foi feita. O `.git` apresenta regras explícitas `Deny` para escrita/remoção e não há `index.lock` existente nem processo Git ativo observado.

O PR #6 foi consultado somente para leitura: permanece aberto, não merged, mergeável, na branch e SHA acima. A integração não reportou novo CI que valide o diff local; o CI histórico continua limitado ao head publicado anterior. Não houve commit, push, alteração do PR, merge ou operação em banco/volume.

**Classificação após esta continuação: REVIEW BLOCKED.** Os critérios de infraestrutura, regressões dinâmicas, matriz concorrente, suíte completa, cobertura, commit, publicação e CI no novo head permanecem pendentes.

## 16. Adendo final após recuperação manual — 28/11/2026

Este adendo substitui o estado operacional do adendo 15. O proprietário recuperou a infraestrutura; o agente repetiu as verificações com a autorização oficial para os acessos necessários.

### Infraestrutura e isolamento

- Docker Engine 29.8.1 e context `desktop-linux` acessíveis mediante execução autorizada; `vaganexo-postgres` e `vaganexo-redis` estavam `healthy`.
- `pg_isready`: accepting connections; Redis: `PONG`; TCP 5433 e 6379: PASS.
- Usando exatamente `_test_database_url()` das fixtures, `SELECT current_database()` retornou `vaganexo_test` e `vaganexo_migration_test`. A fixture de migração, que recria o banco isolado, validou upgrade/downgrade/re-upgrade. Nenhuma conexão foi feita a `vaganexo`.
- A escrita Git não foi necessária para validar os testes e ainda não foi tentada. O diagnóstico anterior de ACL não autoriza contorno; staging/publicação virão após esta atualização documental.
- Pytest executado com diretório novo e exclusivo em `%TEMP%`; a enumeração, execução e limpeza funcionaram. O cache padrão do uv apresentou `Access denied` no lock dentro do sandbox; a execução com o cache local já existente `.uv-cache-review` funcionou. Não houve alteração de ACL ou configuração permanente.

### Correções e regressões

As quatro correções de segurança locais permanecem no diff. Foram adicionados testes PostgreSQL com sessões/conexões independentes e sincronização por barreiras/eventos para a matriz abaixo, cadastro duplicado concorrente, rollback após flush, durabilidade da Outbox após falha de broker pós-commit e corridas de retenção. A indisponibilidade real do Redis foi exercitada apontando um cliente isolado para `127.0.0.1:1`; nenhum Redis compartilhado foi parado ou limpo.

No limitador de login, `max_attempts=1` é o teto por par conta/IP; a configuração atual também estabelece um teto global da conta `max(4 × max_attempts, ip_max_attempts)`, portanto 4. Com cinco IPs distintos sincronizados, o teste observou 4 falhas admitidas (4 verificações Argon2id e 4 registros de falha) e a 5ª requisição bloqueada antes da verificação Argon2id. A descrição antiga “4 falhas e 1 bloqueio para limite configurado 1” referia-se ao limite efetivo global 4, não ao teto por IP. A assertion e esta documentação agora explicitam ambos.

### Matriz de concorrência

| Nº | Teste/caso | Metodologia e ponto de linearização | Resultado persistido | Estado |
|---:|---|---|---|---|
| 1 | `test_login_racing_reset_cannot_leave_old_password_session_active` | Barreira de início; duas sessões PostgreSQL. Lock da linha de usuário serializa login/reset. | Senha nova válida; nenhuma sessão antiga ativa; eventual token de login antigo é rejeitado após reset. | PASS |
| 2 | `test_login_racing_password_change_keeps_only_rotated_session` | Barreira de início; login e troca em conexões independentes; lock do usuário e depois da sessão. | Somente a sessão rotacionada da troca permanece ativa; senha anterior não é válida. | PASS |
| 3 | `test_password_rehash_race_cannot_overwrite_new_credential[racing_operation=reset]` | Evento pausa verificação do login enquanto este mantém o lock; reset concorrente inicia antes da liberação. | Login pode completar primeiro e rehash; reset lineariza em seguida e mantém a senha final nova. Sessão anterior não autentica. | PASS |
| 4 | `test_password_rehash_race_cannot_overwrite_new_credential[racing_operation=change]` | Mesmo arranjo determinístico, competindo com troca de senha autenticada. | Rehash não sobrescreve senha definida pela troca; sessão de login anterior é revogada/inelegível. | PASS |
| 5 | `test_two_password_resets_consume_token_once` | Barreira, duas transações independentes e mesmo token. | Uma redefinição vence; a outra recebe token inválido; hash persistido corresponde à vencedora. | PASS |
| 6 | `test_concurrent_password_changes_serialize_on_the_user_row` | Teste existente com barreira e sessões independentes. | Uma troca vence, outra é rejeitada; estado de hash e sessão é consistente. | PASS |
| 7 | `test_reset_racing_account_deactivation[status=suspended]` | Barreira entre reset e atualização de status sob lock PostgreSQL. | Status final suspended; reset não reativa usuário nem deixa sessão ativa. | PASS |
| 8 | `test_reset_racing_account_deactivation[status=disabled]` | Mesmo teste parametrizado para disabled. | Status final disabled; reset não reativa usuário nem deixa sessão ativa. | PASS |
| 9 | `test_email_verification_racing_resend_never_accepts_revoked_token` | Barreira entre consumo e emissão/revogação; ambas usam lock de usuário. | Se verificação vence, token é consumido e reenvio não emite; se reenvio vence, token antigo revogado não ativa conta e só resta token vigente. | PASS |
| 10 | `test_email_verification_racing_suspension_never_leaves_account_active` | Barreira entre verificação e suspensão; lock da conta lineariza as operações. | Suspensão persiste; conta não fica ativa ao final. | PASS |
| 11 | `test_revocation_racing_last_seen_update_never_reactivates_session` | Barreira entre update condicional de `last_seen_at` e revogação em sessões distintas. | `revoked_at` permanece preenchido e o token falha numa requisição protegida subsequente. | PASS |
| 12 | `test_concurrent_login_failures_cannot_bypass_account_rate_limit` | Cinco requisições sincronizam as consultas iniciais; rechecagem efetiva ocorre após lock de usuário. | 4 admitidas no teto global efetivo 4; 1 bloqueada antes de Argon2id; 4 falhas registradas. | PASS |
| 13 | `test_two_workers_cannot_claim_the_same_outbox_message_concurrently` | Barreira, duas conexões e uma mensagem; claim adquire `FOR UPDATE SKIP LOCKED` e lease. | Exatamente um worker recebe claim token enquanto a concessão está válida. | PASS |

**Matriz: 13/13 PASS.** As corridas foram validadas pelo estado final no PostgreSQL; os casos de login/reset e login/troca aceitam qualquer vencedor permitido pelo lock e verificam que nenhuma credencial/sessão antiga continue autorizada.

### Atomicidade, retenção e serviços

- Falha injetada em `after_flush` durante reset: rollback preservou hash antigo e token não consumido; não persistiram sessão nem notificação parcial. PASS.
- Broker indisponível após commit: hash/token e notificação `password_changed` permaneceram persistidos na Outbox pending. PASS.
- Retenção concorrente: dois cleaners removem uma sessão expirada somente uma vez; limpeza não remove token ainda válido durante consumo; sessão válida permanece durante revogação; mensagem pending é reivindicável durante limpeza; lease SENDING expirado é re-claimado com token novo e não apagado. PASS.
- Rate limiter com endpoint Redis realmente inalcançável (loopback porta 1), `fail_closed=True`: `RateLimiterUnavailableError`. PASS.
- SMTP: inspeção confirma lock de usuário e conexão/transação mantidos durante `provider.send`. Nenhum SMTP externo ou medição de contenção/pool foi executado; risco operacional documentado, sem evidência de falha High neste código/teste.

### Migrações, suite e frontend

- Testes de `test_auth_migrations.py` e `test_migration_downgrade.py` passaram usando apenas `vaganexo_migration_test`, incluindo upgrade, estados legados, downgrade permitido/bloqueado e re-upgrade. A fixture confirmou o banco antes das operações. O banco principal não foi consultado.
- Suíte backend final: **171 passed, 1 skipped, 0 failed, 0 setup errors, 86% coverage, 26.95 s, exit 0**. A cobertura mínima de 85% foi preservada. Os 21 testes focados anteriores foram cobertos novamente pela suite/regressões; a seleção focada das quatro correções e migrações passou.
- Ruff check: PASS; Ruff format: PASS (114 arquivos Python enumerados); mypy: PASS (82 arquivos).
- ESLint, Next.js typegen e TypeScript: PASS. Build Next.js inicialmente recebeu `spawn EPERM` no sandbox; build autorizado fora dele passou, incluindo TypeScript e geração estática das rotas.
- E2E navegador, carga/deadlock, SMTP externo, worker/Beat operacional, auditorias online e scanner dedicado de segredos: não executados nesta validação.

### Git/CI e parecer

Os relatórios PR4/PR5 continuam com os hashes esperados. A branch permanece em `18560841ee48639d7f9208b781abdeb2df563cf2`, igual ao head remoto consultado; PR #6 aberto e sem merge. Ainda não há commits ou push dessas alterações. O CI conhecido valida apenas o head publicado antigo, portanto o CI do novo head permanece **PENDING**.

As correções e regressões atendem à validação local; para integração ainda faltam commits explícitos, publicação normal da branch e CI aprovado no SHA novo. Não executar merge ou iniciar a Fase 3.

**Classificação atual: REVIEW BLOCKED**, exclusivamente pelos gates de publicação e CI ainda pendentes; nenhuma falha de teste ou erro de setup permanece.

### Estado Git pós-validação

Após a validação, os commits locais foram organizados em mudanças normais na branch do PR: correções de lifecycle/rate limit, testes de concorrência/retention e documentação PR6. O remoto ainda aponta para o head publicado `18560841ee48639d7f9208b781abdeb2df563cf2`; o push normal da branch existente permanece pendente e será a próxima operação. Os relatórios PR4/PR5 continuam fora do staging e com os hashes esperados. `main` não foi alterada; não houve rebase, force push ou merge. O CI só poderá ser avaliado após a publicação.

## 2. Escopo e metodologia

Inspecionados o diff publicado desde a base, caminhos adjacentes de autenticação, rate limiting, tokens, sessões, outbox, manutenção, modelos, APIs, migrações, testes e frontend; também os oito documentos de arquitetura, API, design, auditoria, relatório, validação, recuperação de infraestrutura e remediação da Fase 2. Foram conferidos estado Git/PR, hashes dos relatórios PR4/PR5, isolamento de banco pelas fixtures, testes focados, ferramentas estáticas e CI remoto disponível.

Não houve merge, alteração de `main`, force push, rebase, limpeza de branch, envio de e-mail real ou operação no banco `vaganexo`. O teste de migração valida `current_database()` e opera somente em `vaganexo_migration_test`; os testes de integração autorizados usam `vaganexo_test`. Volumes Docker não foram removidos.

## 3. Git e Pull Request

No início da revisão, HEAD local e remoto coincidiam em `18560841ee48639d7f9208b781abdeb2df563cf2`; `origin/main` e a base eram `1686118eb82fc55474535ec0a45d64ea5537b6ec`, ancestral do head. PR #6 estava aberto, não draft, não merged e mergeável, com 4 commits, 36 arquivos e +2.633/−132. Não havia reviews, threads nem comentários impeditivos reportados pelo conector. Esses dados descrevem o estado observado antes de publicar as correções desta revisão; o estado final e o CI dependem da confirmação pós-push.

Proteções/rulesets e checks obrigatórios configurados não puderam ser consultados pela integração disponível. Isso não significa ausência de proteções. Não foram alteradas configurações do repositório. Não foram identificados commits locais prévios sem publicação.

## 4. Achados

| ID | Severidade | Evidência e impacto | Correção e regressão | Estado |
|---|---|---|---|---|
| PR6-REV-001 | High | A migração `b5c6d7e8f9a0` selecionava apenas `status='active'`. Conta verificada suspensa/desativada podia voltar a operar após reativação administrativa com a credencial anterior. | Migração seleciona todo status exceto `pending_verification`, desde que `email_verified_at` exista. Teste de migração cobre ativa, disabled, suspended e ativa não verificada, além da revogação de sessão. | Corrigido; migração testada isoladamente. |
| PR6-REV-002 | Medium | `register_public_user` reemitia token ao receber cadastro repetido para e-mail pendente. Cada chamada revogava token vigente e enfileirava e-mail; endpoint público tinha limite de IP, sem limite por conta. Possibilitava negação de serviço de onboarding e spam. | Cadastro duplicado agora mantém resposta genérica sem revogar token. Reenvio explícito continua disponível no endpoint separado com limites por IP/conta. Teste reproduz repetição e valida token/outbox e reenvio. | Corrigido; teste passou. |
| PR6-REV-003 | Medium | Checagem de limite por conta ocorria antes do lock do usuário. Requisições concorrentes podiam aprovar a checagem inicial simultaneamente e registrar falhas depois. | Recheca limite após obter lock da linha do usuário. Teste determinístico sincroniza cinco checagens iniciais e valida serialização do limite. | Corrigido; teste passou. |
| PR6-REV-004 | Informational | `verify_email` aceitava token válido residual mesmo se a conta já estivesse ativa, podendo substituir senha. Fluxo normal não deveria deixar token não consumido nessa situação; é defesa para estado legado/inconsistente. | Endpoint agora exige status `pending_verification`. Teste valida rejeição e preservação do hash/estado/token. | Corrigido; teste passou. |
| PR6-REV-005 | Informational | Senha tem comprimento de 8–256 e não aplica lista de senhas comprometidas nem normalização NFC. O NIST SP 800-63B-4 estabelece mínimo de 15 para senha usada como único fator e recomenda NFC/lista de bloqueio; o projeto não declara conformidade NIST. | Sem mudança nesta correção para evitar alteração de política fora do escopo; avaliar como decisão de produto. | Melhoria futura; não é apresentada como conformidade. |

Não foi observado achado Critical. Os achados High/Medium acima foram corrigidos no diff desta revisão. A limitação de testes concorrentes impede um parecer positivo de integração nesta rodada.

## 5. Matriz de rastreabilidade dos documentos

| Afirmação documentada | Evidência no código | Evidência em teste | Resultado |
|---|---|---|---|
| Cadastro público verifica posse do e-mail antes de definir senha | Serviço cria conta pendente sem hash; verificação consome token e grava hash; mudança exige estado pendente | `test_registration_verification_and_login_flow`; caso de senha provisória legada | VERIFIED |
| Repetir cadastro mantém o token existente | Caminho de duplicidade não chama serviço de emissão | `test_duplicate_registration_does_not_revoke_pending_verification_token` | VERIFIED nesta revisão |
| Contas verificadas existentes precisam redefinir senha e revogar sessões | Migração aplica flag a usuários não pendentes com e-mail verificado e revoga sessões ativas | teste Alembic cobre ativa/disabled/suspended e sessão | VERIFIED no banco de migração isolado |
| Contas sem e-mail verificado não recebem remediação histórica | Condição requer `email_verified_at` | teste cobre usuário ativo não verificado | VERIFIED |
| Tokens são de uso único sob concorrência | Consumo condicional e lock observados | teste genérico existente de consumo concorrente; não é específico para reset concorrente | PARTIALLY VERIFIED |
| Alterações concorrentes de senha serializam por usuário | Lock da linha e transação mantêm mudanças consistentes | teste determinístico existente: duas alterações concorrentes | VERIFIED para esse cenário |
| Todos os conflitos login/reset/change/rehash são seguros | Locks e ordem inspecionados; login segura o lock durante Argon2; mudança de senha transaciona rotação/revogação | faltam testes dinâmicos individuais de vários cenários da matriz abaixo | PARTIALLY VERIFIED |
| Sessão revogada não volta a ficar ativa via `last_seen_at` | Atualização condicional exige `revoked_at IS NULL` e expiração futura | inspeção e testes de revogação; corrida simultânea não reproduzida | PARTIALLY VERIFIED |
| Outbox criptografada, claim concorrente e verificação antes de envio | AES-GCM com AAD, claim token/lease e validação de estado | testes de claim concorrente e mensagem revogada existentes | VERIFIED para cenários testados; SMTP externo não testado |
| Limpeza preserva pendências e trabalha em lotes | Códigos limitam lote, usam `SKIP LOCKED`, removem registros elegíveis e confirmam por lote | testes existentes e inspeção | PARTIALLY VERIFIED; execução operacional não realizada |
| Redis indisponível falha fechado | Rate limiter de produção propaga falha Redis em vez de aprovar | testes de unitário/mock; servidor Redis indisponível não foi derrubado nesta revisão | PARTIALLY VERIFIED |
| CI anterior aprovou os quatro commits publicados | Run #29/ID `46203655732` passou para head `1856084…` | registro remoto consultado anteriormente | VERIFIED apenas para o head original; não se transfere ao novo head |
| E2E, SMTP/worker real e carga foram validados | Fora do código/testes executados nesta revisão | Nenhuma execução | NOT VERIFIED |

## 6. PH2-SEC-001 e cenários de pre-hijacking

O cadastro atual rejeita senha no contrato público, cria `pending_verification` sem hash e só cria hash após token de e-mail de uso único. O login de conta sem hash faz trabalho dummy e falha. Para conta pendente legada com hash provisório, verificação válida substitui o hash. Reutilização do token falha. Esses caminhos têm testes de integração.

Para contas já verificadas, a migração marca redefinição obrigatória e revoga sessões anteriores. A dependência de sessão bloqueia contas nessa condição; reset validado atualiza hash e remove a flag na mesma transação. A correção agora inclui estados disabled e suspended, sem alterar tais estados. Contas ativas sem `email_verified_at` não são presumidas verificadas; contas criadas por CLI não estão incluídas pela migração se não tiverem e-mail verificado. A política para credenciais administrativas/contas CLI sem esse marcador deve ser validada operacionalmente antes de reativação.

Tokens de recuperação pré-existentes são objetos do novo fluxo e não aparecem no baseline de usuário pré-lifecycle. Tokens de verificação residuais não podem mais ativar ou substituir senha de conta que não esteja pendente. PH2-SEC-001 é **corrigido para o fluxo verificado**, com a ressalva de que o processo global de redefinição ainda não tem todos os cenários concorrentes abaixo testados.

## 7. Concorrência obrigatória

| Cenário | Resultado exigido | Evidência nesta revisão | Status |
|---|---|---|---|
| Login versus reset | senha antiga não cria sessão após reset | lock e transações inspecionados; corrida não executada deterministicamente | NOT VERIFIED |
| Login versus alteração de senha | credencial anterior não cria sessão válida | lock inspecionado; corrida não executada | NOT VERIFIED |
| Rehash versus reset | hash antigo não sobrescreve novo | rehash analisado; corrida não executada | NOT VERIFIED |
| Rehash versus alteração | nova credencial preservada | rehash analisado; corrida não executada | NOT VERIFIED |
| Dois resets simultâneos | consumo único | teste genérico de token não é reset concorrente | NOT VERIFIED |
| Duas alterações simultâneas | uma operação válida e estado consistente | teste PostgreSQL existente usa barreira e duas conexões | PASS |
| Reset versus suspensão | conta não reativada | estado/lock inspecionados; corrida não executada | NOT VERIFIED |
| Reset versus desativação | conta não reativada | estado/lock inspecionados; corrida não executada | NOT VERIFIED |
| Verificação versus reenvio | token revogado não ativa conta | consumo e reenvio serializam por usuário; corrida específica não executada | NOT VERIFIED |
| Verificação versus suspensão | estado protegido | validação de status inspecionada; corrida não executada | NOT VERIFIED |
| Revogação versus `last_seen_at` | sessão não reativada | update condicional inspecionado; corrida não executada | NOT VERIFIED |
| Falhas de login simultâneas | limite por conta não é ultrapassado | teste PostgreSQL usa barreiras e rechecagem sob lock; 4 falhas e 1 bloqueio para limite configurado 1 | PASS |
| Dois workers reivindicam mesma mensagem | claim único | teste existente com barreira e conexões independentes | PASS |

Análise estática de `FOR UPDATE` não substitui as execuções pendentes. O serviço de login mantém o lock da linha do usuário durante Argon2, o que serializa credenciais, mas aumenta contenção por conta, duração de transação e retenção de conexão. Nenhuma medição de carga ou deadlock foi feita nesta revisão.

## 8. Atomicidade, sessões, CSRF e ownership

Reset consome token, bloqueia/revalida usuário e atualiza hash, timestamp, flag, sessões e tokens relacionados na mesma transação; despacho de e-mail é pós-commit. Alteração de senha valida senha atual/sessão, rotaciona sessão e CSRF e revoga outras sessões transacionalmente. Dependências validam status e flag em requests protegidos. Ownership das sessões é limitado ao usuário autenticado; teste existente cobre tentativa de revogar sessão alheia. Falta reproduzir em paralelo as corridas específicas listadas.

## 9. Outbox, retenção e rate limiting

Outbox usa AES-256-GCM com nonce aleatório e AAD ligada ao ID/template; versões de chave; claim com token/lease, `SKIP LOCKED`, retries e backoff; valida usuário/token antes do envio e sanitiza erros do provider. SMTP é pelo menos uma vez, podendo duplicar mensagem após lease expirar. O envio segura lock de usuário e conexão durante I/O SMTP, com risco de contenção.

Retenção é limitada por lotes e preserva mensagens pendentes/em envio. Redis usa script Lua para atualização atômica e produção falha fechado ao erro de Redis; comportamento com servidor Redis efetivamente indisponível ficou sem validação operacional nesta revisão. Limites por IP/conta não eliminam abuso distribuído periódico contra reenvio de e-mail.

## 10. Migrações e compatibilidade

Head Alembic previsto: `b5c6d7e8f9a0`. Teste específico passou em `vaganexo_migration_test`, incluindo upgrade, guardas de downgrade, downgrade e re-upgrade, preservação de perfil legado, flags para contas verificadas e revogação de sessão. Downgrade de estado com `password_hash IS NULL` ou reset pendente é bloqueado. A migração altera schema e atualiza usuários/sessões em lote único sem paginação; o impacto em banco grande deve ser avaliado no plano operacional.

## 11. Frontend

Fluxos revisados: cadastro, confirmação, esqueci/redefinição, login, home, provedor de autenticação, cliente API e gerenciamento de sessões/segurança. Token é lido do fragmento e removido do endereço; não há ação automática por GET. React escapa texto de User-Agent. CSRF fica em memória e é atualizado na troca de senha. Build de produção, ESLint e TypeScript passaram em validação prévia independente antes das correções deste turno; as mudanças atuais são apenas backend/migração/testes/documentação e não alteram frontend. Não há E2E funcional dedicado para a tela de segurança; revogar sessão própria pode causar navegação transitória por estado local obsoleto, sem impacto de autorização observado.

## 12. Testes e ferramentas

| Indicador | Baseline reportado | Resultado desta revisão |
|---|---:|---|
| Testes aprovados | 149 | 21 testes focados passaram; execução completa registrou 110 passed antes de falhar setup/ACL |
| Ignorados | 1 | 1 na tentativa de suite completa |
| Reprovados | 0 | 0 asserts reportados na tentativa completa; 42 erros de setup/ambiente |
| Cobertura | 85% | Suite completa não concluiu; cobertura final não disponível |
| Ruff check | PASS | PASS após formatação |
| Ruff format | PASS | PASS após formatação |
| Mypy | PASS | PASS |
| ESLint/TypeScript/build | PASS anterior | Mudanças atuais não atingem frontend; não repetidos nesta rodada |
| npm audit completo | zero vulnerabilidades reportadas anteriormente | PASS em execução prévia da revisão, inclui dependências dev |
| `uv audit` | — | PASS anterior nesta revisão: 131 pacotes sem vulnerabilidades/adverse status reportados |

A suíte completa tentou primeiro seu diretório temporário padrão em `C:\Users\lucas\AppData\Local\Temp\pytest-of-lucas` e depois um `--basetemp` dentro do workspace. Ambas as tentativas receberam `PermissionError: [WinError 5]` ao enumerar/limpar pastas temporárias; 42 testes falharam no setup por esse bloqueio. Não foi solicitado bypass de sandbox. A execução focalizada (migração, lifecycle e sessões/senhas) passou: 21 passed.

Scanner de segredos, testes de carga, E2E, SMTP externo, worker/Beat em ambiente operacional e teste real de indisponibilidade do Redis: **PENDING**.

## 13. CI e integridade

CI histórico: run #29, ID `46203655732`, evento pull_request, sucesso nos jobs Linux/PostgreSQL 17 + Redis 7, Windows e frontend para head original `18560841ee48639d7f9208b781abdeb2df563cf2`. Essa aprovação não cobre correções desta revisão. O SHA final e novo run devem ser registrados após push; sem esse run, CI do head final é **PENDING**.

Hashes iniciais dos relatórios locais preservados; devem ser conferidos novamente no fechamento:

| Arquivo | Hash inicial | Hash final observado |
|---|---|---|
| `PR4_MERGE_REPORT.md` | `2B6AA1AFDBCDB75B5E6F9EE6C3616325CF93BA2D15DCD16D582698CC2537EB91` | `2B6AA1AFDBCDB75B5E6F9EE6C3616325CF93BA2D15DCD16D582698CC2537EB91` |
| `PR5_MERGE_REPORT.md` | `50F713A3B2C0C6F7E5E03835725FA9E152CDAA342527B0F9E70A1D8D1B269ADF` | `50F713A3B2C0C6F7E5E03835725FA9E152CDAA342527B0F9E70A1D8D1B269ADF` |

Os dois arquivos permaneceram não rastreados e fora do staging. Nenhuma credencial foi exposta nem e-mail real enviado. Nenhuma operação tocou o banco principal. `main` não foi modificada; PR não foi integrado.

## 14. Limitações e parecer

**Bloqueios para integração nesta rodada:** (1) CI ainda precisa passar no SHA final corrigido; (2) testes dinâmicos individuais pendentes na matriz de concorrência; (3) suíte completa local indisponível por ACL do diretório temporário, sem confirmação final local de cobertura. Não são apresentados como PASS.

**Limitações de produção:** E2E, teste de carga/deadlock, SMTP externo e operação real de worker/Beat não foram executados. Rulesets e branch protections não puderam ser consultados. Recomenda-se decidir posteriormente uma política de senha compatível com o produto e o risco.

Os achados reproduzíveis foram corrigidos no código e têm regressões focadas, mas os critérios explícitos de aceitação exigem todos os cenários de concorrência e CI do head final. Portanto, o parecer é **REVIEW BLOCKED**, sem recomendação de merge ainda. Não executar merge e não iniciar Fase 3.
