# Runbook (exemplo): latência alta em API
Sintomas: p99 acima do SLO, timeouts no cliente, erros 502/504 no gateway, fila de requisições crescendo.
Diagnóstico: trace distribuído por etapa, saturação de CPU/memória/pool, dependência lenta, deploy recente correlacionado.
Correção segura: rollback do deploy suspeito, limitar concorrência, cache temporário aprovado, escalar réplicas dentro do orçamento.
Nunca: desligar timeout do cliente, retry agressivo sem backoff (tempestade de retries).
