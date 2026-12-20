# Runbook (exemplo): backup falhou
Sintomas: job de backup com erro, snapshot antigo, destino sem espaço, credencial expirada, retenção não aplicada.
Diagnóstico: log do job, espaço e permissão no destino, validade da credencial, último backup íntegro e teste de restore.
Correção segura: corrigir causa, rodar backup manual supervisionado, validar restore de amostra, registrar a janela sem cobertura.
Nunca: apagar backups antigos para liberar espaço sem aprovação, declarar sucesso sem teste de restore.
