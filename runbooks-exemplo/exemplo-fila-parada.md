# Runbook (exemplo): fila de mensagens parada
Sintomas: mensagens acumulando, consumer sem processar, lag crescendo, DLQ recebendo mensagens, nenhuma entrega.
Diagnóstico: profundidade da fila e taxa de consumo, saúde dos consumers, erro da última mensagem, poison message na DLQ, conectividade com o broker.
Correção segura: isolar a mensagem venenosa, corrigir o consumer, reprocessar a DLQ de forma controlada com aprovação.
Nunca: purgar a fila ou a DLQ sem aprovação, reprocessar tudo de uma vez sem limite de taxa.
