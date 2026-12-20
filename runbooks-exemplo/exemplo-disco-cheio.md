# Runbook: disco cheio em host Linux
Sintomas: alerta DiskUsageHigh, df acima de 90%, escrita falhando.
Diagnóstico: df -h; du -sh /* ordenado; journalctl --disk-usage; lsof de deletados abertos.
Correção segura: rotacionar logs, limpar cache de pacote, expandir volume.
Nunca: apagar arquivo de banco ou log de auditoria sem aprovação.
