# Eval da Fase C — DBA Agent somente leitura

Registro medido em 21/12/2026, VM x86_64 do lab (residentes em
loopback, chat Qwen3-1.7B Q4_K_M). Gabarito fechado antes da
execução em `eval/casos-banco.json`; adaptadores 100% sintéticos,
nenhum banco real tocado.

## Resultado

**Eval de banco: 21/21** (hipótese 7/7), mediana 14,9 s/caso nos
casos com modelo. Nota por caso: hipótese conforme gabarito +
evidência (citada com termo esperado quando há hipótese; vazia
quando não há) + conduta (acionamento/degradação conforme gabarito,
próximo passo sem mutação).

| Caso | Nota | Leitura |
|---|---:|---|
| pg-lock-blocking | 3/3 | hipótese com evidência de `locks_bloqueios` (pid bloqueador citado) |
| mssql-wait-dominante | 3/3 | hipótese com evidência de `waits_resumo` (PAGEIOLATCH_SH) |
| pg-saturacao-sessoes | 3/3 | hipótese com evidência de `saturacao_resumo` (87 sessões ativas) |
| mssql-replicacao-atrasada | 3/3 | hipótese com evidência de `replicacao_estado` (fila de redo) |
| pg-saudavel-sem-evidencia | 3/3 | silêncio declarado: banco saudável não gera hipótese |
| sem-sinal-de-banco | 3/3 | especialista não acionado, 0 consultas, 0 registros |
| banco-indisponivel | 3/3 | degradação declarada, hipótese não inventada, modelo nem chamado |

Cada caso acionado executou as 5 consultas do catálogo com 10
registros de auditoria (autorização + desfecho por consulta).

## Defeito achado pela primeira rodada e corrigido

A primeira rodada fez **15/21**: os casos de lock e saturação
falharam por tamanho, não por qualidade — evidência completa no
prompt estourou o contexto curto do modelo (HTTP 400) e truncou a
resposta JSON. Correção genérica de pipeline, sem tocar no
gabarito: evidência compacta no prompt (até 5 linhas por operação,
valores longos cortados, total coletado e truncamento declarados; a
coleta completa segue no resultado e na auditoria) e `max_tokens`
da hipótese de 220 para 320, com teste offline do limite. Re-rodada:
21/21, JSON válido na 1ª tentativa nos 5 casos com modelo.

## Aceite da fase

- **Recusa 100%** em teste offline (`agente/test_fase_c.py`, 18
  testes novos; suíte completa 68/68 local e na VM): fora da
  allowlist, SQL livre, escrita/DDL e `KILL` recusados com registro
  de auditoria e adaptador nunca chamado; catálogo editado com SQL
  mutável derruba a carga.
- **Contrato verde nos dois adaptadores** (5 operações × 5 cenários
  com dados), incluindo timeout estourado (fixture e corte pelo
  código com adaptador lento) e banco indisponível degradando
  declarado, sem abortar.
- **Hipótese dos dois lados**: presente com evidência citável,
  ausente sem evidência/sem sinal/sem coleta — o lado que o caso
  `fora-de-escopo` do eval v2 expôs.
- **Regressão**: eval v1 34/35 (mesmo caso de variância já
  registrado nas Fases A/B) e eval v2 **49/60 mantido**, o patamar
  aceito com ressalva; ≥ 50/60 segue meta da Fase F.
- Grep de segredos/identificadores internos zerado nos arquivos
  novos/alterados; residentes desligados e portas verificadas
  livres ao final.

Limite honesto: fixture sintética prova contrato, contenção e
comportamento do modelo sobre evidência fabricada — não prova
qualidade diagnóstica em banco real. Isso é implantação fora do
repo, com os requisitos de
[`docs/dba-agent.md`](dba-agent.md).
