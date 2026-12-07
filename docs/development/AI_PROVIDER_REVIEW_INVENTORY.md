# Inventário acumulado para futura revisão — IA e matching

## Estado atual e caminhos para revisão

Branch `feat/ai-provider-layer`, base `e7f4033bd73857c1d73fa38473285450a0f27ee7`.
Em 2026-12-07, `git ls-remote origin refs/heads/main` retornou essa mesma base.
O checkpoint local, se criado, é posterior a este inventário; consulte o histórico Git.

PostgreSQL dedicado: contêiner `vaganexo-tracker-validation-7b4dc32e`, imagem
`pgvector/pgvector:pg17`, armazenamento tmpfs, loopback `127.0.0.1:44187`, banco
`vaganexo_test`, conexão administrativa ao banco `postgres` na mesma instância. Servidor
PostgreSQL 17.12, extensão vector 0.8.7. `DATABASE_URL` e `TEST_DATABASE_URL` foram
explicitamente iguais. O ciclo real Alembic partiu de banco sem revisão, aplicou head
`d7e8f9a0b1c2`, retornou a `c6d7e8f9a0b1` e reaplicou head. O catálogo confirmou as duas
tabelas, suas chaves primárias, FKs com cascade, checks e índices, incluindo unicidade da
sequência. Isso é execução no servidor, distinta do DDL offline do snapshot abaixo.
O contêiner identificado foi parado e removido após as provas; o armazenamento era tmpfs.

`pytest -p no:cacheprovider -o addopts= tests/integration/test_application_tracker_api.py
tests/integration/test_application_tracker_transactions.py -v`: cinco coletados e cinco
aprovados, nenhum pulado. Cobre ownership com duas contas, CSRF/origem, rollback após flush,
concorrência com duas sessões e recuperação após recriar aplicação e descartar pool. Na
concorrência ambas retornaram `applied` e houve um único evento no histórico.

`tests/integration/test_ai_postgres_session.py`: um aprovado com sessão e ownership reais,
extração PostgreSQL e provedor simulado. A composição da aplicação de teste destaca o ator e
encerra a transação de autenticação antes da leitura; a sessão de leitura é própria e fecha
antes do provedor. No provedor ambas estavam sem transação; negativa de outra conta ocorreu
antes da consulta da extração e da geração. A primeira execução falhou por ausência do
argumento obrigatório do storage na fixture; corrigida para colaborador não utilizado, passou.
Ruff check, format check e mypy passaram no arquivo novo. Não é rota de produção.

API e frontend de teste iniciaram em loopback, com limitador em memória e dados fictícios;
`/health` e `/login` responderam HTTP 200. O host do navegador e o pipe nativo estavam
indisponíveis, portanto não houve interação visual, criação pela interface nem prova de
recuperação do registro criado pela interface. O marco integrado permanece pendente.
Storage mantém a evidência anterior de uma prova real aprovada. Smoke LM Studio não foi
autorizado nem teve servidor, porta e modelo confirmados.

## Snapshot — preparação anterior dos testes PostgreSQL

Os testes PostgreSQL de `test_application_tracker_api.py` foram ampliados para negativas de
POST e PATCH preservarem o estado. `test_application_tracker_transactions.py` prepara
falha depois de flush, repetição concorrente com duas sessões e reconstrução ASGI com novo
login após fechar o cliente e descartar o pool. **Cinco testes de integração foram coletados;
nenhum executado**, sem prova real das propriedades. A seleção pura posterior passou com
190 testes; Ruff e format check passaram nos dois módulos de integração alterados.

O runner `python -m examples.test_storage_mirror <diretório-vazio>` executou
o teste de espelho pelo pytest com `--noconftest`, cache e plugins automáticos desabilitados:
**1 aprovado**. Antes da execução, um arquivo descartável foi criado, lido e removido na raiz;
a raiz criada para a execução foi removida depois. A fixture injetada pertence somente a esse
runner, sem alteração do harness. O runner não remove a raiz: o chamador deve conferir sua
identidade e limpá-la. O teste cobre chave canônica, leitura real, fechamento e espelho ausente;
não demonstra a cadeia autenticada de IA ou divergência do espelho em filesystem real.
Após a última alteração de teste, a seleção pura com `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`,
`--noconftest`, `-p no:cacheprovider` e `-o addopts=` teve **190 aprovados**, mais o teste
de storage executado separadamente. `test_application_migration_sql.py` gerou DDL PostgreSQL
offline para upgrade e downgrade e conferiu tabelas, FKs e índice; não aplicou migração nem
valida semântica em servidor real. Ruff check e format check passaram nos 11 arquivos selecionados;
mypy passou em quatro arquivos selecionados.

Sem URLs de teste configuradas nem `.env` na worktree, o alvo PostgreSQL continua não
verificado. A fixture importaria a aplicação e seu engine antes de resolver `TEST_DATABASE_URL`;
quando acionada ela pode criar banco, migrar e executar `TRUNCATE ... CASCADE`. Não executá-la
sem configuração e autoridade explícitas, alvo dedicado confirmado e preflight adequado.
Lifecycle de IA, API com PostgreSQL, concorrência, rollback e reinício seguem pendentes.
Frontend: lint, typecheck e build já passaram; verificação visual e API continuam pendentes.
Não há autorização de staging/commit, consulta remota ou tráfego ao LM Studio.

Arquivos rastreados modificados: `backend/app/main.py`, `backend/app/models/__init__.py`,
`frontend/src/app/page.tsx`. Arquivos novos, agrupados por diretório:

- `backend/app/ai/`: `composition.py`, `fake.py`, `isolated_resume_entry.py`,
  `job_intelligence.py`, `openai_compatible.py`, `profile_intelligence.py`, `provider.py`,
  `resume_intelligence.py`, `service.py`, `synthetic_authorized_resume.py`.
- `backend/app/`: `api/routes/applications.py`, `applications/persistent.py`,
  `applications/tracker.py`, `matching/deterministic.py`, `models/application.py`.
- `backend/alembic/versions/`: `d7e8f9a0b1c2_application_tracker.py`.
- `backend/examples/`: `ai_fake.py`, `ai_local.py`, `application_tracker.py`,
  `authorized_resume.py`, `job_local.py`, `job_matching.py`, `mock_http.py`,
  `profile_intelligence.py`, `resume_flow.py`, `resume_local.py`, `synthetic_access.py`,
  `test_storage_mirror.py`.
- `backend/tests/integration/`: `test_application_tracker_api.py`,
  `test_application_tracker_transactions.py`, `test_ai_postgres_session.py`.
- `backend/tests/unit/`: `test_ai_openai_compatible.py`, `test_ai_provider.py`,
  `test_ai_session_entry_isolated.py`, `test_ai_storage_mirror.py`,
  `test_ai_transport_limits.py`, `test_application_api_isolated.py`,
  `test_application_migration_sql.py`, `test_application_tracker.py`, `test_job_matching.py`, `test_persistent_tracker.py`,
  `test_profile_intelligence.py`, `test_resume_intelligence.py`,
  `test_synthetic_authorized_resume.py`.
- `docs/development/AI_PROVIDER_LAYER.md`, `docs/development/AI_PROVIDER_REVIEW_INVENTORY.md`,
  `frontend/src/app/applications/page.tsx`.

Temporários, caches, `.env`, credenciais e dados pessoais ficam fora da revisão.
Mensagem proposta vigente: `feat: add synthetic AI layer and application tracker`.

## Snapshot — validação adicional anterior do Tracker

O frontend da worktree agora tem dependências instaladas. `npm run lint`,
`tsc --noEmit --incremental false` e `npm run build` passaram; o build incluiu
`/applications`. O hash SHA-256 observado do lockfile foi
`b297e3216af159ea24916dfcbb2de89bd9f2227e5499644087bb300103cfe2ab`.
Não houve instalação nesta rodada nem demonstração visual ou chamada à API pela tela.

O teste `test_real_mirror_key_read_and_close` foi chamado diretamente em Python, usando
uma raiz descartável criada com PowerShell e removida após sucesso. A implementação real
`ResumeStorage` escreveu e leu o espelho fictício, confirmou a chave, fechou o arquivo e
recusou a leitura após remoção. Esta execução não foi uma invocação do pytest nem prova a
cadeia de geração com filesystem. Os diretórios antigos inacessíveis foram preservados.

Foram preparados e coletados dois testes em `backend/tests/integration/test_application_tracker_api.py`
para os cenários de sessão real, dono, transições, CSRF e origem. Eles não foram executados:
`TEST_DATABASE_URL` e `DATABASE_URL` não estavam configuradas e não havia `.env` na worktree.
Sem destino dedicado verificado não houve conexão, migração ou evidência de upgrade,
downgrade, rollback real, concorrência, reinício ou lifecycle PostgreSQL da IA. A seleção
isolada final teve 189 aprovados, incluindo controle ASGI novo de CSRF e origem com autenticação
simulada. `alembic heads` indicou `d7e8f9a0b1c2`.
Checkpoint, consulta remota e smoke LM Studio continuam pendentes de seus requisitos próprios.

## Snapshot — Tracker persistente

Arquivos novos: `backend/app/models/application.py`, `backend/app/applications/persistent.py`,
`backend/app/api/routes/applications.py`, `backend/alembic/versions/d7e8f9a0b1c2_application_tracker.py`,
`backend/tests/unit/test_persistent_tracker.py`, `backend/tests/unit/test_application_api_isolated.py`,
`frontend/src/app/applications/page.tsx`, `backend/tests/integration/test_application_tracker_api.py`. Arquivos
rastreados modificados: `backend/app/models/__init__.py`, `backend/app/main.py`,
`frontend/src/app/page.tsx`. Os demais 34 arquivos não rastreados listados por `git status`
pertencem ao baseline IA anterior e incluem este inventário e `AI_PROVIDER_LAYER.md`.
Diretórios temporários inacessíveis, caches, `.env` e artefatos não integram o checkpoint.
Consulte a mensagem vigente no estado atual acima.

O Tracker persiste uma representação mínima da vaga (título e empresa) na candidatura;
catálogo próprio e associações a resultados de IA são extensões futuras. Consultas filtram
o dono; transições adquirem `SELECT FOR UPDATE`, preservam repetição idempotente e confirmam
etapa e histórico juntos. A revisão tem `down_revision = c6d7e8f9a0b1`. Sem PostgreSQL
dedicado, não foi executada, nem foi demonstrada persistência após reinício, rollback real ou
concorrência real. Os testes unitários usam sessão simulada e verificam SQL gerado e chamadas.

Rotas: GET/POST `/api/v1/applications`, GET `/{id}` e PATCH `/{id}/stage`; leitura exige usuário
ativo, escrita exige CSRF e origem. POST retorna 201, recurso fora de escopo retorna 404,
transição inválida retorna 409. A interface usa `apiRequest` e não antecipa confirmação.
Ela não foi executada contra API nem validada visualmente. Lint, typecheck e build de frontend
falharam porque `node_modules` não existe na worktree; a instalação não foi autorizada.

Seleção pura: 188 testes aprovados sem avisos, incluindo três novos testes unitários com sessão
simulada e um teste ASGI que rejeita ausência de cookie antes de consultar o banco;
Ruff check, format check e mypy passaram no escopo de backend verificado. A tentativa adicional
do teste de storage falhou com `PermissionError` na raiz temporária dedicada
`backend/ai-storage-check-20261207`, que ficou inacessível durante limpeza; não houve alteração
de ACL. O diretório anterior permanece igualmente excluído. Não houve consulta remota, staging,
commit, acesso a PostgreSQL ou smoke do LM Studio.

## Snapshot — reconciliação anterior

Foram observados 33 arquivos não rastreados no início, incluindo Tracker e sua suíte já
presentes, contra 30 no relato histórico; branch e HEAD conferem e o índice está vazio.
Adicionou-se `backend/tests/unit/test_ai_storage_mirror.py` ao inventário e ampliou-se
`test_ai_transport_limits.py`. Seleção pura: 184 aprovados sem avisos em processo com
ambiente reduzido, plugins automáticos desabilitados, `--noconftest` e cache desabilitado.
O teste novo de storage não executou por acesso negado à raiz temporária; a tentativa criou
`backend/ai-check-j0wjksr1`, inacessível inclusive para limpeza. Não alterar permissões sem
avaliar a causa. Consultar a atualização de evidências em `AI_PROVIDER_LAYER.md`.

Sem staging nem commit. Remoto e smoke LM Studio permanecem sem consulta ou execução.
PostgreSQL dedicado, lifecycle da sessão de autenticação e filesystem real permanecem pendentes;
o teste em memória não comprova essas fronteiras. Persistência do Tracker, interface e piloto
autenticado exigem trabalho e autorização próprios.

Worktree `.worktrees/ai-provider-layer`, branch `feat/ai-provider-layer`, baseada no SHA local
`e7f4033bd73857c1d73fa38473285450a0f27ee7`. `main` e `origin/main` coincidiam localmente na
criação; a situação remota atual não foi consultada. Nenhum arquivo foi adicionado ao índice.

Os arquivos atualmente não rastreados que comporiam a revisão são:

- `backend/app/ai/provider.py`, `fake.py`, `service.py`, `openai_compatible.py`, `composition.py`,
  `profile_intelligence.py`, `job_intelligence.py` e `resume_intelligence.py`: contratos,
  composição, provedores e casos de uso.
- `backend/app/matching/deterministic.py`: comparação literal e resultado explicável.
- `backend/app/applications/tracker.py`: Tracker em memória, sem persistência durável ou envio.
- `backend/app/ai/synthetic_authorized_resume.py`: fronteira interna restrita ao fixture, que
  usa as regras existentes de usuário ativo e ownership sem afirmar autenticação de sessão real.
- `backend/app/ai/isolated_resume_entry.py`: primitiva não registrada na aplicação de produção;
  usa serviços existentes e texto autoritativo da extração, com sessão injetável em teste isolado.
- `backend/examples/ai_fake.py`, `ai_local.py`, `profile_intelligence.py`, `job_matching.py` e
  `job_local.py`, `resume_flow.py`, `resume_local.py`, `synthetic_access.py` e
  `authorized_resume.py`, `mock_http.py` e `application_tracker.py`: exemplos e colaboradores
  fictícios; modos locais reais exigem
  autorização separada.
- `backend/tests/unit/test_ai_provider.py`, `test_ai_openai_compatible.py`,
  `test_profile_intelligence.py`, `test_job_matching.py` e `test_resume_intelligence.py`: testes
  isolados, além de `test_synthetic_authorized_resume.py`, `test_ai_transport_limits.py` e
  `test_ai_session_entry_isolated.py` e `test_application_tracker.py` para fronteiras sintéticas,
  transporte, sessão e Tracker.
- `docs/development/AI_PROVIDER_LAYER.md` e este inventário: contratos, limites e execução.

O código usa Pydantic e HTTPX já declarados no backend; não houve alteração de dependências ou
lockfile. A regressão pura selecionada é `test_text_normalizer.py`. Os testes são executados com
`--noconftest` e plugins automáticos desabilitados para não carregar fixtures de banco/migração.
Os resultados efetivamente executados e o estado do smoke são informados na entrega do lote.

Antes de integrar dados reais faltam fronteiras de autenticação, autorização e ownership,
minimização de payload, política de envio ao provedor e revisão de qualidade, privacidade e
ameaças. Trechos literais não validam interpretação semântica; matching de termos não avalia
capacidade. Não há rotas públicas, persistência, workers, embeddings ou score nesta entrega.
O smoke real do LM Studio depende de autorização explícita, servidor já disponível, porta
confirmada e modelo carregado; nenhum foi consultado nesta rodada. Os gates do PR #8 permanecem.

O checkpoint histórico anterior foi substituído pela proposta vigente acima.
Todos os caminhos listados estão não rastreados e dependem de aprovação explícita para staging e
commit. Não incluir `.env`, credenciais, dados pessoais, caches, virtualenvs ou artefatos de teste.
Consulta remota, staging, commit, push, PR, merge e deploy não foram autorizados nesta rodada.

Revisão técnica: seleção, timeout/cancelamento, validações de JSON e referências e matching com
perfil original têm testes sintéticos; os adaptadores locais mantêm loopback, sem redirects ou
proxy de ambiente. O contrato genérico limita caracteres e bytes enviados; respostas comprimidas
são rejeitadas antes da leitura e bytes brutos são contados antes do parser. A avaliação de pico
total de memória e exaustão permanece aberta antes de uso real.

A importação das dependências reais de autenticação carrega a sessão de banco da base e instancia
um engine sem conectar; os testes deste lote são executados em processo com ambiente limpo e sem
`.env`, plugins automáticos ou conftest de banco. O ator do exemplo é fictício, e a sessão SQL é
um colaborador em memória: a autenticação real, a consulta PostgreSQL e o acesso a storage ainda
não foram conectados nem validados. `SyntheticAuthorizedResume` não é uma rota nem autorização de
produção. Nenhuma mudança de runtime comum, banco ou harness foi feita para contornar isso.
