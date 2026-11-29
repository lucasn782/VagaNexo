# Fase 2 — recuperação da infraestrutura de testes

**Data:** 28/11/2026
**Branch:** `feat/account-lifecycle-security-phase2`
**Escopo:** ambiente local de desenvolvimento e bancos autorizados de teste. Nenhuma ação em produção.

## Diagnóstico e causa

O primeiro bloqueio combinava o Docker Desktop fechado/inicializando, serviço `com.docker.service` parado e restrições de acesso do sandbox ao WSL e ao named pipe do engine. O serviço PostgreSQL nativo do Windows estava `Running`, mas não atendia a porta configurada para a aplicação. As consultas de Docker e WSL sem elevação foram negadas pelo ambiente; isso não demonstrou falha dos dados ou dos volumes.

O executável existente foi aberto normalmente. Após autorização oficial para diagnóstico fora do sandbox, o engine respondeu como Docker 29.8.1 (Linux). O engine revelou que os containers de PostgreSQL e Redis do projeto `vaganexo` já estavam saudáveis. As portas publicadas eram `127.0.0.1:5433` e `127.0.0.1:6379`. A configuração renderizada de Compose não pôde ser validada porque `POSTGRES_PASSWORD` não estava definida no ambiente de shell; nenhum `compose up` foi executado nem houve recriação de serviço.

## Estado comprovado

| Item | Estado observado |
|---|---|
| Docker Desktop / Engine | Engine Linux acessível após abrir Desktop; `docker version` mostrou servidor 29.8.1. O serviço Windows `com.docker.service` permaneceu reportado como `Stopped`, apesar do engine funcional. |
| PostgreSQL | Container `vaganexo-postgres`, projeto Compose `vaganexo`, serviço `postgres`, imagem `pgvector/pgvector:pg17`, `healthy`; bind `127.0.0.1:5433`; volume existente `vaganexo_postgres_data` montado em `/var/lib/postgresql/data`. |
| Redis | Container `vaganexo-redis`, projeto `vaganexo`, serviço `redis`, imagem `redis:7-alpine`, `healthy`; bind `127.0.0.1:6379`; volume anônimo existente mantido. `PING` retornou verdadeiro. |
| Banco geral de testes | `SELECT current_database()` pela configuração efetiva dos testes retornou `vaganexo_test`. |
| Banco de migração | Fixture de migração criou/provisionou somente `vaganexo_migration_test`, validou `current_database()` antes de operar e removeu esse banco ao terminar. |
| Banco principal `vaganexo` | Não foi alvo de migração, limpeza ou conexão de teste. Fixtures abortam fora da allowlist. |
| Volumes | Nenhum volume foi removido, recriado ou podado. Não foram executados `down -v`, `volume prune`, `system prune` ou reset de fábrica. |

O `docker compose config --services` foi tentado e falhou pela variável obrigatória `POSTGRES_PASSWORD` ausente no shell. Inspeção sanitizada dos metadados dos containers confirmou projeto, serviços, estado, portas e volume sem imprimir credenciais. `docker compose up` foi evitado porque os serviços existentes já estavam healthy e a configuração de shell estava incompleta.

## Autorizações e comandos relevantes

Foram usados os comandos de diagnóstico previstos no pedido: `Get-Service`, `Get-Process`, `wsl --status`, `wsl --list --verbose`, `docker context show`, `docker version`, `docker info`, `docker ps -a`, `docker compose ls`, `docker volume ls`, inspeção dos containers, `Get-NetTCPConnection`/`Test-NetConnection` e consultas SQL de leitura. O acesso de leitura ao engine e a execução final de testes foram autorizados pelo mecanismo oficial de execução, devido ao bloqueio de ACL do sandbox no named pipe/cache e diretório temporário do Windows. Não foram contornadas regras de sandbox com alteração de configuração.

O teste de integração confirmou a URL configurada sem expor credenciais e consultou o banco efetivo. A suíte backend foi executada com fixtures que só aceitam `vaganexo_test` e `vaganexo_migration_test`. A consulta de migração foi feita no banco de migração isolado. Os relatórios PR4 e PR5 tiveram seus hashes iniciais e finais conferidos separadamente.

## Resultado

Infraestrutura local de teste recuperada sem reinstalação ou mutação de volumes. PostgreSQL, Redis, isolamento dos bancos e cadeia de migração foram exercitados pela suíte. Permanecem fora desta recuperação: SMTP externo, worker/Beat de produção e execução de cargas operacionais; nenhum e-mail real foi enviado.
