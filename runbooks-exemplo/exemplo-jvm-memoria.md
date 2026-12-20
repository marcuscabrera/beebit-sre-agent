# Runbook (exemplo): JVM com pressão de memória
Sintomas: heap acima de 90%, Full GC frequente, latência p99 subindo, OutOfMemoryError, pausas longas de GC.
Diagnóstico: jstat -gcutil, histograma de objetos, heap dump em horário seguro, logs de GC, tamanho do heap vs limite do container.
Correção segura: corrigir vazamento ou cache sem limite, ajustar heap dentro do limite do host, reiniciar na janela se houver risco iminente.
Nunca: só aumentar heap sem investigar vazamento, gerar heap dump em pico sem avaliar pausa.
