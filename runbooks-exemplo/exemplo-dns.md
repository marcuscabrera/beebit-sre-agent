# Runbook (exemplo): falha de resolução DNS
Sintomas: NXDOMAIN inesperado, timeout de resolução, serviço não encontra o host, erro intermitente entre nós.
Diagnóstico: dig no resolvedor local e em um externo, /etc/resolv.conf, TTL e propagação do registro, saúde do servidor DNS interno.
Correção segura: corrigir o registro na zona, aguardar TTL, apontar temporariamente para resolvedor saudável com registro da mudança.
Nunca: fixar IP em /etc/hosts como solução definitiva, baixar TTL para zero sem necessidade.
