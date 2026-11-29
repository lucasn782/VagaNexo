# Arquitetura MFA da Fase 3

## Contas, sessões e transações

O login existente conserva o contrato para contas sem MFA. Para contas com MFA, a verificação da senha grava um challenge e retorna `mfa_required`. O cookie de challenge é HttpOnly e restrito à árvore de autenticação. O segundo fator exige Origin/Referer permitido e um cabeçalho próprio, além do cookie. A sessão e o CSRF só são publicados após o commit que consome o challenge.

Quatro tabelas guardam credenciais ativas, enrollments vinculados à sessão, challenges vinculados à credencial e hashes dos códigos de recuperação. Operações de autenticação e gerenciamento adquirem primeiro o lock da conta. A sessão iniciadora é relida sob lock antes de qualquer mutação protegida. Todas as decisões de replay são tomadas com o lock da conta e persistidas na mesma transação da sessão ou da mudança de MFA. Exclusões de retenção usam lotes e SKIP LOCKED e não adquirem locks de conta.

O enrollment exige senha atual e prova TOTP. A confirmação consome o enrollment, revoga as outras sessões e rotaciona sessão e CSRF. Desativação e regeneração exigem senha e segundo fator. Reset e troca de senha invalidam challenges e enrollments existentes. O reset preserva MFA e não abre sessão. Um gatilho de transição de conta invalida sessões, challenges e enrollments em suspensão, desativação, reativação e imposição de reset, inclusive quando a atualização é feita diretamente no PostgreSQL. Perda do autenticador e de todos os códigos exige um processo de recuperação futura com política própria.

## Segredos e interoperabilidade

TOTP usa a biblioteca PyOTP com seis dígitos, período de 30 segundos, HMAC-SHA1 para interoperabilidade e segredo aleatório de 160 bits. A janela é de um passo em cada direção. O maior passo correspondente é escolhido e só avança o valor persistido. Um autenticador adiantado pode precisar aguardar até ultrapassar o último passo aceito. Sincronizar relógios dos servidores é requisito operacional. TOTP não é resistente a phishing.

AES-256-GCM usa uma chave exclusiva de MFA, nonce aleatório de 96 bits e AAD com usuário, registro, versão e finalidade. Chaves têm versões e a maior versão cifra registros novos. A ativação cifra novamente para trocar o contexto de enrollment pelo de credencial. Chaves antigas devem permanecer disponíveis até recriptografar os registros sob lock e verificar backups restauráveis. Guarde o chaveiro e os backups em sistemas separados, com acesso restrito. Chave ausente ou ciphertext inválido impede a operação. O QR é gerado localmente e a chave manual fica disponível somente na resposta de enrollment.

Cada código de recuperação tem 128 bits de entropia, representados em hexadecimal com separadores. O banco guarda apenas SHA-256 com separação de finalidade. O formato aceita ASCII em maiúsculas ou minúsculas, em grupos exatos. A emissão retorna uma geração uma única vez, sem armazenamento persistente no navegador.

## Threat model

| Ameaça | Controle |
|---|---|
| Senha comprometida ou caixa postal comprometida | Segundo fator obrigatório. Reset de senha preserva MFA. |
| Sessão roubada ou sessão anterior à ativação | Senha atual para iniciar enrollment. Segundo fator nas mudanças com MFA ativo. Revogação e rotação de sessão nas mudanças sensíveis. |
| Roubo do challenge | Token aleatório de 256 bits, hash persistido, cookie separado, TTL de cinco minutos e validação de origem. |
| Replay de TOTP ou recovery code em múltiplos workers | Passo monotônico e consumo único persistidos em PostgreSQL. |
| Brute force distribuído | Limites de IP e conta no Redis, contador durável por challenge, limites por enrollment e por operação. Redis falha fechado em produção. Bloqueios de janela podem afetar usuários legítimos. |
| Ativação, desativação ou substituição indevidas | Vínculo com sessão e conta, senha atual, prova de posse e verificação do estado sob lock. |
| Cópia parcial do banco ou vazamento em logs | Criptografia autenticada, hashes de tokens de alta entropia e logs sem material secreto. Comprometimento simultâneo do banco e do chaveiro expõe os segredos TOTP. |
| Corridas de senha, suspensão ou revogação | Lock de conta, revalidação de status e sessão, e revogação de artefatos incompatíveis. |
| CSRF e XSS | Origem permitida, proteção CSRF da sessão e cabeçalho obrigatório no challenge. Segredos transitórios e respostas sem cache. XSS na própria origem continua capaz de operar na sessão da vítima. |
| Enumeração | O estado MFA só aparece após validação da senha e elegibilidade da conta. |
| Indisponibilidade de criptografia | Falha fechada e rollback. |
| Reutilização de challenge | Consumo na transação da criação da sessão, revogação no cancelamento e na mudança de credenciais. |

Referências de desenho: [RFC 6238](https://www.rfc-editor.org/rfc/rfc6238), [RFC 4226](https://www.rfc-editor.org/rfc/rfc4226), [OWASP MFA](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html), [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html), [OWASP Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) e [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html). O desenho não declara conformidade integral.
