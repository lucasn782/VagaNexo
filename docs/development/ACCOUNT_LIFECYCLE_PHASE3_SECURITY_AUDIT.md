# Auditoria técnica inicial de MFA

Escopo: autenticação, gerenciamento, dados, migração, retenção, Outbox e cliente web. Esta é a auditoria inicial da implementação e deve ser seguida por revisão independente.

| ID | Gravidade | Evidência, causa, impacto e pré-condição | Correção e regressão | Estado |
|---|---|---|---|---|
| MFA-01 | High | `AuthService.get_active_session` fazia leitura de conta sem atualizar a identidade SQLAlchemy. Uma sessão ORM reutilizada podia avaliar um status anterior após suspensão concorrente. | Atualização explícita da identidade em leituras de sessão e conta. A matriz verifica suspensão e desativação antes e depois do segundo fator. | Corrigido |
| MFA-02 | High | Um challenge emitido antes da suspensão poderia sobreviver a uma reativação rápida se a verificação consultasse apenas o status final da conta. | Gatilho na nova revisão revoga sessões e remove challenges e enrollments em transições relevantes. Teste de reativação cobre cookies e challenges anteriores. | Corrigido |
| MFA-03 | Medium | A resposta padrão de validação de payload pode incluir a entrada inválida, incluindo material de segundo fator. | O handler em `app/main.py` retorna erro genérico para MFA e desativa cache. Teste HTTP verifica que o valor inválido não volta na resposta. | Corrigido |
| MFA-04 | Medium | Um pedido autenticado já iniciado pode chegar ao lock de gerenciamento depois de outra operação rotacionar a sessão. Usar apenas o identificador da sessão permitiria que o pedido anterior continuasse. | Comparação do hash de sessão e CSRF sob lock no gerenciamento MFA e do hash de sessão na alteração de senha. A matriz cobre confirmação, revogação e regeneração concorrentes. | Corrigido |
| MFA-05 | Medium | Implantar um backend anterior à Fase 3 com credenciais ativas faria esse backend ignorar o segundo fator. | Downgrade de schema bloqueado com credenciais ativas. O plano operacional exige que todas as réplicas imponham MFA após a primeira ativação. | Restrição operacional |
| MFA-06 | Low | Ataques de senha e de segundo fator podem consumir limites de janela ou aumentar a contenção de conta e pool. | Limites por IP, conta e challenge, TTL curto e contadores duráveis. Medição de carga e contenção pendente. | Limitação documentada |

A implementação usa PyOTP 2.9.0 (MIT, sem dependências de runtime próprias) para TOTP e qrcode 8.2 (BSD, geração local) para PNG, usando Pillow já presente. As versões foram adicionadas ao lockfile sem atualização geral do projeto. TOTP não resiste a phishing. A Outbox mantém o lock de usuário e uma conexão durante I/O SMTP. A Fase 3 acrescenta notificações a esse fluxo e não mede o aumento da contenção.

O `uv audit --locked` retornou zero avisos conhecidos e zero estados adversos em 133 pacotes. O registro oficial npm retornou quatro avisos moderados na cadeia do CLI shadcn, com origem em minimatch via ts-morph, e nenhum alto ou crítico. A funcionalidade MFA não adiciona importação desse CLI no runtime. A atualização da cadeia fica registrada separadamente. [Aviso GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249)

Permanecem pendentes E2E em navegador, concorrência sob carga e deadlocks, contenção Argon2id e SMTP, SMTP externo, Celery Worker e Beat reais, scanner dedicado, política de senhas, plano de implantação, backup e recuperação.
