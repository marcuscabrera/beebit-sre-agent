# Runbook (exemplo): certificado TLS expirando
Sintomas: certificado vence em poucos dias, renovação automática falhou, erro de validação DNS-01 ou HTTP-01, alerta de expiração.
Diagnóstico: data de validade com openssl s_client, logs do emissor ACME, registros DNS do desafio, relógio do servidor.
Correção segura: corrigir o desafio DNS/HTTP, reemitir pelo fluxo ACME aprovado, validar cadeia completa e recarregar o serviço na janela.
Nunca: instalar certificado autoassinado em produção, desligar verificação TLS no cliente.
