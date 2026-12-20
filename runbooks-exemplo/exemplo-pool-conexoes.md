# Runbook (exemplo): pool de conexões esgotado
Sintomas: pool exhausted, connection timeout, waiters crescendo, deadlock, transações esperando conexão do HikariPool.
Diagnóstico: métricas do pool (active/idle/waiters), pg_stat_activity, queries lentas e locks no banco, thread dump da aplicação.
Correção segura: identificar e encerrar a query/transação bloqueante com aprovação, corrigir query lenta, revisar tamanho do pool e timeouts.
Nunca: aumentar o pool sem achar a causa, matar conexões em massa sem aprovação.
