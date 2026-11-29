# Runbook — validação operacional isolada

## Estado e escopo deste runbook

O Compose complementar fornece somente PostgreSQL 17/pgvector, Redis 7 e Mailpit. O backend, o frontend, Celery Worker, Celery Beat, Playwright e Locust são executados no host Windows e apontados explicitamente para os serviços de validação. Não use o Compose principal nem seu `.env` para este ambiente.

Project Compose: `vaganexo-security-validation`
Rede: `vaganexo-security-validation-network`
Volumes exclusivos: `vaganexo-security-validation-postgres-data`, `vaganexo-security-validation-redis-data`
Portas loopback: PostgreSQL 15432, Redis 16379, Mailpit SMTP 11025, Mailpit UI 18025.

## Pré-requisitos

- Docker Desktop com engine Linux disponível.
- Windows PowerShell, Python 3.13 do `backend/.venv` e Node/npm do projeto.
- Imagens `pgvector/pgvector:pg17`, `redis:7-alpine` e `axllent/mailpit:v1.22`.
- Uma senha sintética gerada para o ambiente, sem reutilizar valores do `.env` principal.

## Criar configuração temporária

Guarde somente o arquivo abaixo em `%TEMP%`; não o adicione ao Git nem imprima seus valores.

```powershell
$envFile = Join-Path $env:TEMP ('vaganexo-security-validation-' + [guid]::NewGuid().ToString('N') + '.env')
$bytes = New-Object byte[] 32
$rng = New-Object System.Security.Cryptography.RNGCryptoServiceProvider
$rng.GetBytes($bytes)
$dbPassword = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
Set-Content -LiteralPath $envFile -Value ("SECURITY_VALIDATION_POSTGRES_PASSWORD=$dbPassword") -Encoding ascii
```

Gere keyrings AES independentes em variáveis de processo para MFA e Outbox. Preserve o padding Base64 final (`=`); o decoder da aplicação espera a forma canônica. Não coloque chave em argumento de processo, log, relatório ou arquivo do repositório.

## Subir e conferir os serviços

```powershell
docker compose --env-file $envFile -f compose.security-validation.yaml config --quiet
docker compose --env-file $envFile -f compose.security-validation.yaml up -d
docker compose --env-file $envFile -f compose.security-validation.yaml ps
docker exec vaganexo-security-validation-postgres-1 pg_isready -U security_validation -d vaganexo_security_validation
docker exec vaganexo-security-validation-postgres-1 psql -h 127.0.0.1 -p 5432 -U security_validation -d vaganexo_security_validation -c "SELECT current_database(), current_user, inet_server_port()"
docker exec vaganexo-security-validation-redis-1 redis-cli ping
```

Confirme banco `vaganexo_security_validation`, usuário `security_validation`, porta interna 5432/porta host 15432, container `vaganexo-security-validation-postgres-1`, rede e volume exclusivos antes de qualquer migração ou limpeza. Nunca execute comandos de diagnóstico no banco `vaganexo`.

## Preparar bancos e executar migrações

Crie `vaganexo_test` no servidor isolado para a suíte tradicional. A fixture cria `vaganexo_migration_test` quando necessário e só permite esses dois nomes. A aplicação operacional usa o banco separado `vaganexo_security_validation`.

```powershell
docker exec vaganexo-security-validation-postgres-1 psql -U security_validation -d postgres -Atc "SELECT datname FROM pg_database WHERE datname IN ('vaganexo_test','vaganexo_migration_test','vaganexo_security_validation')"
docker exec vaganexo-security-validation-postgres-1 psql -U security_validation -d postgres -c "CREATE DATABASE vaganexo_test"
```

Defina `DATABASE_URL` para `vaganexo_security_validation`, `TEST_DATABASE_URL` para `vaganexo_test`, Redis database 12 para rate limits, database 14 para broker e 15 para resultados Celery, Mailpit `127.0.0.1:11025`, URL pública `http://127.0.0.1:18030` e keyrings sintéticos. Em seguida:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\pytest.exe -v --cov=app --cov-report=term-missing
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe app
```

Os testes de integração fazem truncamento em `vaganexo_test`; a fixture consulta `current_database()` e recusa qualquer destino fora da allowlist. Não defina `TEST_DATABASE_URL` para a base operacional ou principal.

## Backend, Worker e Beat

Na mesma sessão com as variáveis acima:

```powershell
Set-Location backend
Start-Process -WindowStyle Hidden .\.venv\Scripts\uvicorn.exe -ArgumentList 'app.main:app --host 127.0.0.1 --port 18080'
Start-Process -WindowStyle Hidden .\.venv\Scripts\celery.exe -ArgumentList '-A app.workers.celery_app:celery_app worker --pool=solo --loglevel=INFO --hostname security-validation@%h'
Start-Process -WindowStyle Hidden .\.venv\Scripts\celery.exe -ArgumentList '-A app.workers.celery_app:celery_app beat --loglevel=INFO --schedule=%TEMP%\vaganexo-security-validation-beat.db'
```

No Windows, `--pool=solo` evita depender de prefork. Redis broker aponta somente ao database 14 isolado. A fila configurada pela aplicação chama-se `celery`, mas existe apenas nessa instância dedicada do broker. Worker e Beat não devem ser iniciados contra Redis compartilhado.

## Frontend e Playwright

```powershell
Set-Location frontend
$env:NEXT_PUBLIC_API_URL = 'http://127.0.0.1:18080'
npm run build
Start-Process -WindowStyle Hidden 'C:\Program Files\nodejs\node.exe' -ArgumentList 'node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 18030'
npm run test:e2e
```

O teste E2E atual cobre cadastro, Mailpit, verificação por link fragment, definição de senha, login e acesso à tela autenticada. Traces, vídeos e screenshots ficam desativados; `outputDir` usa `%TEMP%`. Os demais cenários listados no relatório integrado ainda não estão implementados no navegador.

## Revalidation addendum — 2026-11-29

A matriz E2E-01–14 e E2E-EXT-01/02 agora existe em `frontend/tests/e2e/account-lifecycle-matrix.spec.ts` e passou 16/16 no Chromium usando o projeto Compose isolado. O API de validação deve receber `DATABASE_URL` explicitamente apontado para `127.0.0.1:15432/vaganexo_security_validation`; nunca depender do `backend/.env` local. Confirme a identidade do banco no servidor antes de executar requisições que gravem dados. O frontend de E2E usa `http://127.0.0.1:3000`, API isolada em `18084`, Mailpit UI em `18025`/SMTP em `11025`, Redis rate-limit namespace dedicado e broker/resultados em DBs 14/15. O namespace de rate limit para os testes deve ser um DB Redis isolado, previamente verificado vazio; não execute FLUSHDB. Para repetição operacional, use `E2E_WEB_URL`, `E2E_MAILPIT_URL` e `PLAYWRIGHT_OUTPUT_DIR` sem credenciais em argumentos/logs. A execução inicial com alvo errado está registrada como SEC-INT-006; esta instrução previne repetição, mas não estabelece o estado do banco após o evento.

O teste de fault injection SMTP parou somente `vaganexo-security-validation-mailpit-1`, verificou payload criptografado pendente e confirmou entrega após recuperação pelo sweep do Beat. Volumes foram preservados. Veja [PR8 final validation](PR8_FINAL_VALIDATION_REPORT.md) para limites operacionais.

## Carga controlada com Locust

Versão fixada em `tests/load/requirements.txt`. Instale em diretório temporário (fora do ambiente da aplicação e do Git):

```powershell
$locustHome = Join-Path $env:TEMP 'vaganexo-security-validation-locust'
uv pip install --python backend\.venv\Scripts\python.exe --target $locustHome -r tests\load\requirements.txt
$env:PYTHONPATH = "$locustHome;$locustHome\win32;$locustHome\win32\lib;$((Resolve-Path backend).Path)"
$env:PATH = "$locustHome\pywin32_system32;$env:PATH"
$env:LOAD_TEST_PASSWORD = '<senha sintética de pelo menos 15 caracteres>'
$env:LOAD_TEST_USERS_FILE = Join-Path $env:TEMP ('vaganexo-load-users-' + [guid]::NewGuid().ToString('N') + '.json')
$env:LOAD_TEST_USER_COUNT = '5'
python scripts/security-validation/seed_load_users.py
$env:LOAD_TEST_ORIGIN = 'http://127.0.0.1:18030'
python -m locust -f tests/load/locustfile.py --headless -H http://127.0.0.1:18080 -u 1 -r 1 -t 15s --only-summary --csv (Join-Path $env:TEMP 'vaganexo-security-baseline')
python -m locust -f tests/load/locustfile.py --headless -H http://127.0.0.1:18080 -u 5 -r 1 -t 15s --only-summary --csv (Join-Path $env:TEMP 'vaganexo-security-five-users')
```

`seed_load_users.py` verifica host `127.0.0.1`, porta 15432, servidor interno 5432 e `current_database() = vaganexo_security_validation`; recusa os demais destinos. O arquivo JSON temporário contém credenciais sintéticas e deve ficar fora do Git. Não aumente concorrência enquanto houver pressão de memória ou 429 inesperados.

## SMTP, métricas e falhas controladas

- Mailpit UI: `http://127.0.0.1:18025`. Use somente domínios `.test`/`.example.test`.
- Outbox: verifique estado, tentativas e limpeza de payload usando agregados, sem selecionar conteúdo cifrado ou links.
- Métricas PostgreSQL: consulte `pg_stat_database.deadlocks`, contagem de locks não concedidos e esperas em `pg_stat_activity` apenas na base de validação.
- Recursos: `docker stats --no-stream` identifica os containers de validação. `Get-Process` pode ser usado para medir processos locais de API, Worker, Beat, Next e Locust.
- Redis/SMTP/PostgreSQL: fault injection só pode parar `vaganexo-security-validation-redis-1`, `...-mailpit-1` ou `...-postgres-1`. Registre o estado e reinicie o mesmo serviço logo após cada cenário.

Não pare `vaganexo-redis`, `vaganexo-postgres` ou containers de outros projetos. Não use `FLUSHALL`/`FLUSHDB`.

## Backup, restauração e encerramento

Use `pg_dump -Fc` apenas para o banco sintético e restaure apenas em `vaganexo_security_restore_test`. Consulte [SECURITY_BACKUP_AND_RECOVERY.md](SECURITY_BACKUP_AND_RECOVERY.md) para a execução observada e os limites.

Para parar exclusivamente o ambiente complementar e preservar seus volumes:

```powershell
docker compose --env-file $envFile -f compose.security-validation.yaml stop
```

Se os processos host ainda estiverem ativos, encerre somente os PIDs iniciados pelo runbook. Não remova os volumes de validação sem aprovação. Nunca execute `docker compose down -v`.
