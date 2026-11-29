# Guia operacional — remediação `b5c6d7e8f9a0`

Este guia descreve o impacto e os controles para uma implantação futura. **Não é autorização para executar a migração em produção** e nenhuma operação de produção foi realizada nesta auditoria.

## Impacto em usuários existentes

A revisão marca usuários ativos com `email_verified_at` existente como `password_reset_required` e revoga suas sessões ativas na mesma migração. Esses usuários serão desconectados e não poderão entrar nem usar sessões antigas até concluir recuperação de senha pelo e-mail cadastrado. A senha anterior deixa de ser aceita após reset. Contas pendentes permanecem pendentes e podem ter o hash provisório removido; o proprietário define a senha durante a confirmação do e-mail. Contas suspensas/desativadas não são reativadas.

O contrato de cadastro é incompatível com clientes antigos que enviam senha junto ao e-mail: o novo cadastro recebe apenas e-mail e a senha é definida na confirmação.

## Pré-condições para implantação

1. Revisar e aprovar o PR e a CI correspondente ao SHA exato que será implantado.
2. Confirmar disponibilidade de entrega de e-mail transacional e monitoramento da Outbox antes de iniciar. A recuperação depende do acesso à caixa postal; falha de entrega amplia o período sem acesso.
3. Fazer backup consistente e testado do banco e validar procedimento/tempo de restauração antes da janela.
4. Confirmar janela, responsável operacional, plano de comunicação e canal de suporte para usuários desconectados.
5. Confirmar que todos os processos da aplicação aceitam o esquema resultante e interromper temporariamente versões incompatíveis durante a migração.
6. Executar primeiro em staging com cópia anonimizada e ensaiar upgrade, reconciliação de contagens, login/reset e monitoramento.
7. Validar URL/alvo e `current_database()` em uma sessão somente leitura antes de executar qualquer migração. Nunca apontar para um banco diferente do alvo aprovado.

## Estratégia de backup e execução

Produção deve usar o mecanismo de backup/restore aprovado pelo operador do banco, com backup consistente imediatamente anterior à janela, retenção e verificação de restauração. O comando de migração precisa ser executado por pipeline/runner operacional autenticado, com logs de versão e revisão Alembic. Faça a conferência do head único antes e depois e monitore locks, duração e contagens. Não use `stamp`, `create_all`, edição manual de `alembic_version` ou remoção de constraints para contornar falhas.

Não executar `downgrade` como rollback padrão. A migração contém guarda que recusa reversão quando existem contas pendentes sem senha ou contas com reset obrigatório ainda não concluído. Mesmo quando a guarda permitir downgrade, restauração de backup deve ser avaliada como mecanismo de recuperação, pois downgrade de schema não restaura credenciais ou sessões revogadas.

## Monitoramento e suporte

Após a migração, acompanhar:

- quantidade de usuários marcados para reset e taxa de conclusão;
- falhas/atrasos e retries da Outbox de reset e aviso de alteração;
- erros de login e aumento de tickets de acesso, sem registrar tokens ou senhas;
- sessões revogadas e tentativas com cookies antigos;
- estado Alembic, erros de constraints, latência e locks no banco;
- saúde do serviço de e-mail e tarefas de entrega.

Manter suporte disponível para usuários que não recebam o e-mail. Não desativar verificação de origem, expiração, consumo único, rate limit ou controles de sessão para acelerar recuperação. Tokens não devem ser solicitados por suporte nem colocados em logs.

## Limitações de rollback

O downgrade é intencionalmente bloqueado quando uma reversão reintroduziria estado de credencial inseguro. Rollback de aplicação para uma versão que ainda exige senha no cadastro é incompatível com a nova regra e pode reabrir pre-hijacking; não deve ser feito sem um plano de compatibilidade aprovado. A opção operacional segura deve ser corrigir para frente ou restaurar backup consistente segundo o plano de recuperação aprovado. Nenhuma dessas ações foi executada em produção.
