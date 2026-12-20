# Post-Mortem (DRAFT) — 19/12/2026 — Ticket A confirmar — Disco cheio no fila-legado-01 (exemplo sintético)

> **DRAFT gerado pelo lab agente SRE (BeeBit + Qwen3-1.7B-Q4_K_M.gguf) — aguardando revisão.**
> Trava draft-first: não publicar, não gerar payload e não preencher
> formulário sem o "draft aprovado" do responsável. Dados ausentes estão
> marcados como A confirmar; timeline reproduzida da entrada, sem edição.

## 1. Resumo do Incidente

O disco do serviço fila-legado-01 foi cheio devido ao crescimento acelerado dos logs de aplicação Java. A rotina de rotação manual dos logs e limpeza de cache de pacote foi implementada com sucesso, reduzindo o uso de disco e encerrando o alerta.

- **Serviço afetado:** fila-legado-01 (servidor de integração legado (filas))
- **Impacto:** escrita de logs degradada; impacto em filas A confirmar

## 2. Analistas envolvidos

- A confirmar

## 3. Descrição Detalhada

O incidente ocorreu devido ao crescimento acelerado dos logs de aplicação Java, que não foram rotacionados de forma efetiva. O alerta de disco cheio foi ativado, e após a triagem, foi identificado o processo Java como o maior consumidor de espaço em disco. A solução envolveu a rotação manual dos logs e a limpeza de cache de pacote, com sucesso.

### Timeline

- **03:12** — Alerta DiskUsageHigh: uso de disco em 94% no fila-legado-01, crescimento de 2GB/h
- **03:20** — Triagem confirmou processo Java como maior consumidor, logs de aplicação dominando /var/log
- **03:35** — Diagnóstico com df -h, du ordenado e journalctl --disk-usage conforme runbook de disco cheio
- **04:05** — Rotação manual dos logs e limpeza de cache de pacote executadas com aprovação
- **04:20** — Uso de disco caiu para 71% e o alerta foi encerrado
- **04:40** — Início do monitoramento reforçado do crescimento de logs

## 4. Diagnóstico

O crescimento acelerado dos logs de aplicação Java foi identificado como a causa principal do disco cheio. A rotação manual dos logs e a limpeza de cache de pacote foram implementadas para resolver o problema.

## 5. Solução

A rotação manual dos logs e a limpeza de cache de pacote foram executadas com sucesso, reduzindo o uso de disco e encerrando o alerta.

## 6. Prevenção Futura

- Implementar uma rotina de rotação automática dos logs de aplicação para evitar crescimento acelerado. (dono/prazo: A confirmar)
- Monitorar o uso de disco em tempo real e configurar alertas conforme necessário. (dono/prazo: A confirmar)
- Configurar a limpeza de cache de pacote de forma regular para manter o espaço em disco disponível. (dono/prazo: A confirmar)
- Realizar testes de carga e monitoramento de logs antes de implementar novas rotinas de rotação. (dono/prazo: A confirmar)

## 7. Anexos/Referências

- A confirmar
