# AI Provider Layer: primeiro lote

## Snapshot anterior — atualização de fechamento com evidência limitada

A execução posterior do leitor real via pytest está registrada em
`AI_PROVIDER_REVIEW_INVENTORY.md`; as limitações de PostgreSQL e da cadeia autenticada persistem.

O baseline observado nesta revisão tem 33 arquivos não rastreados, não 30; incluía
Tracker, testes e transporte com `identity` já implementados. HEAD é
`e7f4033bd73857c1d73fa38473285450a0f27ee7`, índice vazio. Nenhum checkpoint foi criado.
Foram adicionados testes explícitos de `Content-Length` ausente, incorreto e excessivo e
JSON inválido; eles complementam os testes existentes de tamanho, compressão, falha e
cancelamento. O limite de 262.144 bytes é do corpo bruto acumulado antes do parser; não
mede pico de memória do processo. Servidores que insistam em compressão são incompatíveis.

A seleção em ambiente reduzido com plugins desabilitados, `--noconftest` e cache desabilitado
resultou em 184 aprovados, sem avisos. Um teste adicional de storage real foi preparado em
`tests/unit/test_ai_storage_mirror.py`, mas não chegou a executar: a criação da raiz temporária
foi negada pelo Windows tanto no local padrão quanto sob a worktree. Na segunda tentativa,
`backend/ai-check-j0wjksr1` também ficou inacessível para limpeza; não foram alteradas ACLs.
A evidência de filesystem, inclusive ausência/divergência de espelho real e fechamento real,
permanece pendente de execução em diretório temporário permitido. O código existente usa
`get_extraction` e o texto do banco; não lê o espelho para geração ou validação de consistência.
Ausência/divergência de espelho não impede a operação sintética. Os testes em memória não
provam comportamento de filesystem ou PostgreSQL.

A aplicação ASGI isolada exercita as dependências de autenticação/CSRF/origem sobre linhas
em memória e fecha o colaborador de leitura antes da geração; não demonstra fechamento da
transação da sessão de autenticação. Uma composição dedicada deve separar autenticação e
leitura, projetar os dados mínimos e demonstrar o encerramento das duas transações antes da
chamada sem fechar sessão compartilhada. PostgreSQL fica pendente de destino dedicado
explicitamente configurado e verificado, autoridade aplicável e execução dos cenários negativos.

### Campos propostos para o piloto

Todos os limites são caracteres salvo indicação contrária. A política abaixo é proposta, não
aprovada nem implementada para dados reais. Texto livre pode conter contatos, dados sensíveis,
segredos ou instruções hostis; serialização e exclusão de campos estruturados não os removem.

| Campo enviado | Origem, finalidade e obrigatoriedade | Limite e tratamento proposto |
|---|---|---|
| `role` | Título livre do perfil autorizado, contexto de Profile; obrigatório no modelo de perfil, mas não enviado pelo prompt Resume. | 120; selecionar somente o necessário, revisar conteúdo e bloquear material não autorizado. |
| `skills` / `profile_skills` | Habilidades do perfil autorizado, comparação; lista obrigatória, pode ser vazia. | 20 itens de 80; enviar somente nomes necessários, sem IDs ou contatos. |
| `sections[].section_id` | Referência artificial para vincular saída ao trecho; obrigatório por seção. | 40, ASCII permitido pelo contrato; gerar pseudorreferência local, sem ID interno. |
| `sections[].text` | Trecho livre do currículo autorizado, fundamento das sugestões; obrigatório por seção, lista pode ser vazia. | 20 seções, 5.000 cada e 20.000 no total; selecionar trechos, revisar e bloquear dados sem autorização. A fronteira isolada também limita a extração a 20.000 bytes. |
| `job.title`, `job.description` | Texto livre de vaga autorizada, extração e contexto; obrigatórios. | 120 e 10.000; limitar ao necessário, revisar e bloquear conteúdo proibido. |
| `requirements[].skill`, `classification`, `evidence` | Requisitos derivados da vaga, fundamentam matching; lista obrigatória, pode ser vazia. | 30 itens; habilidade 80, trecho 500 e classificação enumerada; exigir evidência literal na vaga e revisar sua interpretação. |
| `requirements[].index`, `match` | Posição no payload e resultado do matching literal, contexto de sugestão; gerados internamente por requisito. | Índice de 0 a 29 e enumeração do matcher; não enviar identificadores internos ou dados extras. |
| Instruções e esquema do prompt | Código interno, indicam tarefa e formato; necessários. | Versionar e revisar antes do piloto; tratar conteúdo fornecido como dados não confiáveis. |

Antes do piloto: confirmação explícita da finalidade, trechos e destino por usuário autorizado;
destino permitido e política de transporte aprovados; regra de detecção, revisão e omissão de
contatos, dados sensíveis e segredos em texto livre, com bloqueio quando houver dúvida; política
aprovada de retenção e descarte para fornecedor e aplicação; ausência de prompts, respostas e
chaves nos logs; revisão humana de toda sugestão. O sistema não oferece hoje detecção confiável
nem confirmação de envio para dados reais. IDs internos, caminhos, campos estruturados de contato
e segredos devem ser omitidos; a regra não garante remoção de tais dados dentro de texto livre.

O serviço interno assíncrono oferece geração de texto por contrato independente de fornecedor.
Há dois adaptadores: `fake` e `openai-compatible` para chat completions sem streaming em loopback.
Não há integração com rotas, banco, storage ou workers. Os adaptadores não leem variáveis de
ambiente nem credenciais automaticamente; a composição opcional recebe um `Settings` existente.

Na raiz de `backend/`, execute com Python 3.13 e as dependências existentes:

```text
python -m examples.ai_fake
```

Saída esperada:

```text
Resposta simulada.
Modelo: fake-v1
```

`TextRequest` recebe texto; `TextResponse` contém texto e modelo e uso opcionais, sem fabricar
contagens. `build_text_service(ProviderConfig(...))` valida a seleção antes da chamada.
Erros públicos são normalizados e não incluem entrada ou exceção interna; cancelamento assíncrono
é propagado. Nenhum texto ou conteúdo é registrado pelo serviço.

Os testes puros podem ser executados isoladamente, sem carregar as fixtures de banco:

```text
python -m pytest tests/unit/test_ai_provider.py --noconftest -p no:cacheprovider -o addopts="" -q
```

## OpenAI-compatible local

Construa `ProviderConfig(provider="openai-compatible", model=..., base_url=...)` e passe-o a
`build_text_service`. Os campos correspondem aos nomes históricos `AI_PROVIDER`, `AI_MODEL` e
`AI_BASE_URL`; `provider_config_from_settings(settings)` mapeia esses valores sob demanda.
`api_key`, correspondente a `AI_API_KEY`, é opcional, explícita e omitida dos `repr`. Não configure
credenciais reais em exemplos ou testes. O timeout por chamada continua em `timeout_seconds`.
`Settings` ainda não tem um campo de timeout de IA: a composição usa o padrão existente de cinco
segundos de `ProviderConfig`, sem alterar configuração global ou inicialização da aplicação.

A URL base aceita HTTP ou HTTPS em IP literal loopback ou `localhost` (normalizado para
`127.0.0.1` para não depender de DNS/hosts). Aceita raiz ou `/v1`, com barra final opcional, e
acrescenta exatamente `/v1/chat/completions`. Outros caminhos, URLs com credenciais, query,
fragmento ou destino fora de loopback são rejeitados antes de criar o transporte. Redirecionamentos
são rejeitados. Proxies e configuração HTTP do ambiente são ignorados (`trust_env=False`).

O adaptador cria e fecha um `httpx.AsyncClient` em cada chamada, incluindo falha ou cancelamento.
O transporte padrão não faz retry. A fábrica de transporte é um ponto de injeção para testes:
cada transporte fornecido pertence à chamada e é fechado pelo cliente. O serviço limita a
operação por timeout e converte erros HTTP, de transporte e
resposta inválida em erros públicos sanitizados. Timeout usa `GenerationTimeoutError` e cancelamento
é propagado. O modelo retornado e os tokens de prompt/completion são preservados quando válidos;
campos ausentes permanecem ausentes. O serviço não registra prompts, respostas ou credenciais.

O serviço limita `TextRequest.text` a 262.144 caracteres Unicode, antes de chamar o provedor.
O adaptador serializa exatamente o JSON enviado em UTF-8 e rejeita acima de 1.048.576 bytes antes
de criar o transporte; modelo é limitado a 200 caracteres. Há limites independentes porque
Unicode e escaping podem expandir a representação HTTP. Os casos de uso limitam separadamente
currículo a 20.000 caracteres, vaga a 10.000 e as listas estruturadas; uma combinação válida pode
ser rejeitada pelo orçamento agregado, sem truncamento. O adaptador envia `Accept-Encoding: identity`
e rejeita qualquer outra codificação antes de consumir o corpo; servidores que insistem em gzip não
são compatíveis com essa política. Lê bytes brutos em chunks, limitando a 262.144 bytes antes de
`json.loads`; `Content-Length` pode antecipar rejeição, mas não substitui a contagem. Em excesso,
leitura e cliente são fechados; timeout e cancelamento propagam-se. O limite do corpo acumulado não
é uma medição de pico total de memória do processo ou de alocação interna do transporte.

De `backend/`, a demonstração abaixo utiliza apenas `httpx.MockTransport`, sem tráfego real:

```text
python -m examples.ai_local --base-url http://127.0.0.1:1234/v1 --model fictional-model --mock
```

Saída esperada: `Resposta local fictícia.` e `Modelo informado: None`. Para executar os testes
isolados desta fatia e a regressão pura selecionada:

```text
python -m pytest tests/unit/test_ai_openai_compatible.py tests/unit/test_ai_provider.py tests/unit/test_text_normalizer.py --noconftest -p no:cacheprovider -o addopts="" -q
```

**Smoke local futuro, não executado neste lote:** após autorização e com LM Studio iniciado
separadamente, configurar um modelo fictício disponível e executar `python -m examples.ai_local
--base-url http://127.0.0.1:1234/v1 --model <modelo-local> --run-local`. Espera-se uma resposta
textual do modelo; o conteúdo e o nome retornado dependem do servidor. Não usar dados pessoais.
Streaming, fallback, persistência e roteamento entre provedores permanecem fora do lote.

O smoke real está **pendente** de autorização explícita para tráfego local e de um servidor já
disponível com modelo carregado. Configuração inválida produz `InvalidConfigurationError` antes
do envio; timeout produz `GenerationTimeoutError`; servidor inacessível, modelo recusado, status
HTTP de erro ou resposta incompatível produzem `ProviderFailureError` sanitizado. Um smoke futuro
não comprovará compatibilidade com outros modelos ou versões.

## Profile Intelligence interno

`ProfileIntelligence.summarize` recebe um objeto estruturado fornecido pelo chamador, sem banco ou
currículo: `role` obrigatório, texto não vazio de até 120 caracteres, e `skills` obrigatória, lista
com até 20 textos não vazios de até 80 caracteres. A lista vazia é válida. Tipos incorretos e campos
extras são rejeitados. Não forneça dados pessoais neste estágio.

O prompt serializa o perfil como JSON e o identifica como dado não confiável; ele solicita apenas
um objeto JSON com `summary` (texto não vazio, até 600 caracteres) e `skills` (lista de até 20
textos de até 80 caracteres). Os dois campos são obrigatórios, inclusive quando `skills` estiver
vazia. Campos extras, chaves duplicadas, valores inválidos e JSON inválido são rejeitados sem reparo.
Cada habilidade de saída deve corresponder exatamente a uma habilidade da entrada. O resumo é uma
**sugestão gerada pelo modelo**, não uma afirmação factual verificada; validação estrutural não
comprova fidelidade e o modelo pode ignorar instruções sobre dados não confiáveis.

`skills` da saída é uma **seleção**: `["Python"]` é válida para a entrada `["Python", "SQL"]`;
ordem e duplicatas selecionadas não são ajustadas. O matching usa a lista original do perfil, não
essa seleção, que permanece junto ao resumo sugerido.

`InvalidProfileInputError` identifica entrada inválida; `InvalidModelOutputError`, saída inválida.
Os erros de configuração, provedor e timeout mantêm seus tipos existentes; cancelamento é propagado.
Erros públicos e logs do caso de uso não incluem perfil, prompt, saída bruta ou credenciais.

Execute o exemplo fictício com composição `Settings` → `fake`, a partir de `backend/`:

```text
python -m examples.profile_intelligence
```

Saída esperada: `{"summary":"Profissional fictício de dados.","skills":["Python"]}`. O caminho
`openai-compatible` é coberto pelos testes com `httpx.MockTransport`, sem tráfego real. Para rodar
ambos os adaptadores, Profile Intelligence e a regressão pura selecionada:

```text
python -m pytest tests/unit/test_profile_intelligence.py tests/unit/test_ai_provider.py tests/unit/test_ai_openai_compatible.py tests/unit/test_text_normalizer.py --noconftest -p no:cacheprovider -o addopts="" -q
```

Integração futura com perfis ou currículos reais exige autenticação e autorização no ponto de
entrada, verificação de ownership no serviço de perfil, minimização dos campos enviados e política
aprovada para dados/provedor. O objeto desta fatia não prova ownership nem concede autorização.

## Job Intelligence e matching interno

`JobIntelligence.extract` aceita título não vazio de até 120 caracteres e descrição não vazia de
até 10.000, com tipos estritos e sem campos extras. O prompt serializa os campos como JSON não
confiável e pede requisitos técnicos, sem presumir que um modelo real obedecerá à instrução.
A saída exige `requirements`, lista de até 30 objetos com `skill` (até 80 caracteres),
`classification` (`required`, `preferred`, `unspecified`) e `evidence` (até 500 caracteres).
Campos são obrigatórios, listas vazias são válidas, extras e chaves JSON repetidas são rejeitados.
O trecho deve ocorrer literalmente na descrição original. Isso comprova a origem do trecho, não a
associação semântica ou classificação sugerida pelo modelo; o prompt pede `unspecified` quando a
obrigatoriedade não estiver explícita, mas essa interpretação não é verificada mecanicamente.

Duplicatas exatas de habilidade, classificação e trecho são rejeitadas. Trechos diferentes são
preservados, inclusive para a mesma habilidade; classificações diferentes para o mesmo termo
normalizado são preservadas e marcadas como conflito. `InvalidJobInputError` e
`InvalidJobOutputError` são distintos dos erros existentes de provedor e timeout; cancelamento
é propagado. Erros públicos não incluem vaga, prompt ou resposta bruta.

`match_profile_to_job` compara requisitos com as habilidades **originais** do perfil, usando
apenas remoção de espaços nas extremidades, colapso de espaços internos e `casefold`. O resultado
mantém os valores e trechos originais, separa `required`, `preferred` e `unspecified`, e indica
`literal_match` ou `not_found_in_supplied_profile`. Ausência na entrada não prova ausência de
capacidade; termos como `JS` e `JavaScript` não são equivalentes automaticamente. Não há score,
avaliação de competência, sinônimos ou embeddings.

Execute `python -m examples.job_matching` a partir de `backend/` para perfil e vaga fictícios
usando `fake`. O exemplo mostra Python correspondente e JavaScript não encontrado, com evidências.
O caminho HTTP é coberto com `MockTransport`; `python -m examples.job_local --base-url
http://127.0.0.1:1234/v1 --model fictional-model --mock` demonstra extração estruturada simulada.

Smoke futuro, condicionado a autorização explícita para tráfego local e servidor já disponível
com modelo carregado: primeiro execute `python -m examples.ai_local --base-url
http://127.0.0.1:<porta-confirmada>/v1 --model <modelo-carregado> --run-local`; depois substitua
`ai_local` por `job_local` para verificar extração estruturada. A porta 41343 foi reportada,
mas não confirmada nesta rodada. Registre separadamente sucesso HTTP, validade estrutural e
qualidade da extração; trechos literais não provam interpretação correta. Não inicie nem configure
o servidor por esses exemplos.

## Resume Intelligence interno

`ResumeIntelligence.suggest(resume, job, requirements, profile)` recebe seções estruturadas pelo
chamador, contexto da vaga, requisitos e perfil originais. Aceita até 20 seções; cada identificador
único usa letras ASCII, dígitos, `_` ou `-` (até 40 caracteres); cada texto não vazio tem até 5.000
caracteres e o conjunto até 20.000. Requisitos seguem o limite de 30 da Job Intelligence. Antes da
chamada, o caso de uso revalida os objetos e confirma que cada evidência de requisito ocorre na
descrição da vaga. O matching é derivado pelo matcher existente a partir do perfil original; o
chamador não fornece um matching pronto, eliminando essa fonte de inconsistência.

O prompt identifica currículo e vaga como dados não confiáveis. O modelo deve retornar exatamente
duas listas: `rewrites` (até 20) e `gaps` (até 30). Cada reformulação inclui texto sugerido,
`section_id`, `excerpt` literal da mesma seção e opcional `requirement_index`; cada lacuna usa
`kind: "confirm"`, mensagem e `requirement_index` obrigatório. Os índices são posições de base zero
nos requisitos fornecidos. Todos os índices são verificados, assim como o par seção/trecho. Uma
referência à vaga pode explicar relevância, mas não substitui evidência de currículo para uma
reformulação. Duplicatas exatas de sugestões são rejeitadas; extras, chaves JSON duplicadas e listas
ou valores fora dos limites também. Listas vazias são aceitas, inclusive sem seções ou requisitos.

O retorno mantém `original_sections` para comparação; as reformulações são propostas, nunca
aplicadas automaticamente, e lacunas são apresentadas para confirmação, não como ausência
comprovada de competência. `InvalidResumeInputError` e `InvalidResumeOutputError` são distintos dos
erros de timeout/provedor; cancelamento é propagado. Perfil, currículo, vaga, prompt, saída bruta e
credenciais não são incluídos nos erros públicos ou logs do caso de uso. A presença de uma citação
literal válida **não comprova fidelidade semântica**: uma sugestão inventada pode passar a checagem
de referências. Revisão humana é obrigatória para avaliar o conteúdo; o esquema não é um verificador
factual nem garante que o modelo ignore instruções presentes nos dados.

`python -m examples.resume_flow`, a partir de `backend/`, executa extração de vaga, matching e
Resume Intelligence com `fake`. O exemplo retorna Python correspondente, SQL não encontrado no
perfil fornecido, reformulação referenciada em `s1` e lacuna para confirmar SQL com evidência da
vaga. O fluxo também é testado via `openai-compatible` com `httpx.MockTransport`.

Para executar a seleção isolada de Resume, Job, Profile, provedores e a regressão pura, de
`backend/`, desabilite plugins automáticos (`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`) e execute:

```text
python -m pytest tests/unit/test_resume_intelligence.py tests/unit/test_job_matching.py tests/unit/test_profile_intelligence.py tests/unit/test_ai_provider.py tests/unit/test_ai_openai_compatible.py tests/unit/test_text_normalizer.py --noconftest -p no:cacheprovider -o addopts="" -q
```

O smoke real permanece pendente de autorização, servidor já disponível, porta confirmada e modelo
carregado. Se autorizado, execute primeiro `examples.ai_local`, depois `examples.job_local`, conforme
acima; somente após esses dois controles, `python -m examples.resume_local --base-url
http://127.0.0.1:<porta-confirmada>/v1 --model <modelo-carregado> --run-local`. Registre à parte
conexão/status HTTP, validade estrutural e qualidade semântica; a porta 41343 segue não confirmada.
O script não inicia nem descobre servidor. Não flexibilize o esquema para passar no smoke.

Para dados reais, além da autorização/ownership já mencionados: vincular seções e perfil à origem
autorizada do Resume Importer, selecionar somente campos necessários, definir política de
transporte, retenção e logs, manter revisão humana e adicionar testes de autorização, isolamento,
privacidade e qualidade. Nenhuma integração real está habilitada por este lote.

## Fronteira interna sintética autorizada

`SyntheticAuthorizedResume` recebe um `User` **já obtido pelo contexto autenticado confiável**,
referências de perfil e documento, uma sessão injetada e a política explícita `synthetic-only`.
Chama a regra existente `get_current_active_user` e `ProfileService.get_resume_document`, que
executa primeiro `_ensure_profile` com o `user_id` do ator e depois consulta o documento vinculado
ao perfil. Somente documentos `completed` ou `completed_with_warnings` seguem para o caso de uso.
Ausência de usuário gera erro de autenticação; perfil fora do escopo e documento ausente, de outro
perfil ou sem estado permitido usam os erros genéricos de recurso existente, sem IDs na mensagem.
A validação ocorre antes da leitura sintética e da chamada ao provedor.

`isolated_resume_suggestions` é uma primitiva interna não registrada na aplicação de produção.
Uma aplicação composta somente em teste usa as dependências reais de cookie/sessão, usuário ativo,
CSRF e origem; chama `ProfileService` e `ResumeImportService.get_extraction` e verifica o estado do
documento. O campo `ResumeExtraction.extracted_text` do banco é a fonte autoritativa nesta base;
o arquivo privado é um espelho e não é lido por esta primitiva. Assim um espelho ausente ou
divergente não substitui silenciosamente o texto do banco. A sessão dedicada de leitura é fechada
antes da chamada assíncrona ao provedor.
A política de envio é explicitamente `synthetic-only`; isso é um marcador de composição, não uma
prova automática de que texto livre não contém dados pessoais. O texto extraído é limitado a
20.000 bytes e deve caber no contrato de uma seção Resume de 5.000 caracteres, sem truncamento.
A sessão dedicada à leitura é encerrada, mas a duração da sessão usada pelas dependências reais
de autenticação não foi demonstrada com PostgreSQL; uma composição real precisa garantir que sua
transação também termine antes da chamada ao modelo, sem descartar trabalho de outros serviços.

Nesta rodada a aplicação de teste executa a lógica real de resolução de cookie, expiração/revogação,
CSRF, origem e consultas de ownership sobre linhas em memória. Não foi exercitada consulta PostgreSQL
nem `ResumeStorage.open_file` em filesystem real: não havia configuração dedicada comprovada.
Consistência do espelho, limitações Windows e privacidade precisam de validação antes de dados reais.
Uma sessão em memória não comprova essas propriedades. O teste preserva os originais e usa somente
dados fictícios.

## Política proposta para piloto — não aprovada

| Campo | Origem e finalidade | Política antes do envio |
|---|---|---|
| `sections[].text` e `section_id` | Texto extraído autorizado e referência para conferir proposta; necessário para reformulação. | Enviar apenas trechos selecionados e consentidos; hoje somente fixture. Limites de Resume aplicam-se. Bloquear se autorização de envio, proveniência ou política de dados não estiverem estabelecidas. |
| `profile_skills` | Perfil autorizado; comparação de termos. | Apenas nomes necessários, até o limite do contrato; omitir IDs, contatos e demais atributos. |
| `job.title`, `job.description`, requisitos e evidências | Vaga fornecida para avaliar relevância. | Enviar somente conteúdo necessário e autorizado; observar limites de Job. Texto pode conter dados pessoais. |
| IDs internos, storage, contato, segredos e metadados | Dados de aplicação ou identidade. | Não enviar como campos; sua exclusão estruturada não detecta contatos ou segredos embutidos em texto livre. |

Antes de um piloto, obter confirmação explícita do usuário para a finalidade, campos e destino;
autorizar o fornecedor e a política de transporte; definir detecção/remoção ou bloqueio de dados
sensíveis em texto livre sem prometer anonimização; bloquear quando houver incerteza; definir
retenção e descarte, não registrar prompts/respostas/chaves e exigir revisão humana. O destino
atual é loopback, não uma aprovação geral para transmissão. Nenhum dado real está habilitado.

## Application Tracker interno

`MemoryTracker` mantém candidaturas em memória, sem persistência durável ou chamada de IA. Recebe
o dono de contexto confiável e usa um colaborador para autorizar a referência de vaga e resolver
referências revisáveis, preservando autor e tipo retornados por esse colaborador. Não é uma rota ou
autenticação; o colaborador deve ser real e verificar ownership antes de uso de dados reais.

Etapas: `draft → applied → interview → closed`; `draft` ou `applied` podem também ir para `closed`.
Cada transição registra origem, destino e horário UTC. Repetir a etapa é idempotente e não cria
histórico; transição inválida ou acesso fora do dono não muda o registro. Etapas não enviam
candidaturas, currículos nem aplicam sugestões. Execute `python -m examples.application_tracker`
para um exemplo fictício. Persistência, concorrência distribuída e interface ficam para outro lote.

A seleção executada incluiu `test_ai_transport_limits.py`, `test_ai_session_entry_isolated.py`,
`test_synthetic_authorized_resume.py`, `test_resume_intelligence.py`, `test_job_matching.py`,
`test_profile_intelligence.py`, `test_ai_provider.py`, `test_ai_openai_compatible.py` e
`test_text_normalizer.py`. O processo Python preservou apenas `SYSTEMROOT`, `WINDIR`, `PATH`,
`TEMP` e `TMP`, definiu `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` e chamou `pytest.main` com esses nove
arquivos, `--noconftest -p no:cacheprovider -o addopts='' -q`. O resultado anterior foi 177
aprovados; os avisos anteriores de cookies por requisição foram corrigidos neste lote. Não havia
`.env` na worktree.

`FictionalSource` contém exclusivamente dados fictícios fixos e não consulta arquivo ou banco.
Uma `Session` SQLAlchemy real é rejeitada pelo construtor desta fronteira sintética; ela aceita o
colaborador de consultas em memória usado no exemplo. Isso não prova que um colaborador arbitrário
seja seguro: a composição deve permanecer restrita ao fixture aprovado.
O exemplo injeta `FixtureSession`, que avalia os parâmetros das consultas reais de ownership em
memória; isso exercita as regras Python e o formato das consultas, não prova autenticação de sessão,
isolamento do PostgreSQL ou acesso ao storage. O ator do exemplo é construído como fixture, não
autenticado por cookie. Em um futuro ponto de entrada, o `User` deve vir de
`get_current_session_and_user`/`get_current_active_user` e nunca de um campo do pedido. Esta
fronteira não deve ser usada com dados reais: não conecta autenticação de sessão, repositório nem
leitura de currículo real, e a sua política sintética não substitui autorização de produção.

O payload para `ResumeIntelligence` contém apenas seções fictícias, título e descrição de vaga,
requisitos com trecho, status de matching e habilidades fictícias do perfil. Não inclui IDs de
usuário/perfil/documento, caminhos, credenciais, e-mail, telefone ou endereço como campos. Texto
livre ainda pode conter dados pessoais; seleção de campos não o sanitiza. Uso real depende de
política explícita de autorização de envio, minimização, transporte, retenção, logs e revisão
humana, além de testes de ownership, revogação, privacidade e qualidade.

`python -m examples.authorized_resume` demonstra o caso autorizado e uma negação genérica usando
apenas colaboradores fictícios. Nesta base, importar as dependências de autenticação carrega o
módulo de sessão que constrói um engine SQLAlchemy e `Settings`; ele não abre conexão por si só,
mas testes devem usar ambiente de processo limpo e sem `.env`, além de `--noconftest`, para evitar
ler configuração local ou acionar fixtures de banco. Nenhuma conexão ou migração é autorizada.
