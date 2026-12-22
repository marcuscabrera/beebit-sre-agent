# Eval da Fase G — fonte de alertas somente leitura

Medição na VM x86_64 (residentes em loopback: chat 1.7B `:11499`,
embedding 0.6B `:11500`, escalado 4B-Instruct-2507 `:11501`),
gabarito de 9 casos fechado antes da execução em
`eval/casos-fonte.json` e desenho em
[`docs/fonte-alertas.md`](fonte-alertas.md). Cada caso vira arquivo
JSONL e entra pelo adaptador sintético + núcleo, reusando
`triar`/`investigar_loop` com escalonamento da Fase F ligado.
`agora` do gabarito é fixo (2026-12-21T12:00:00Z) para
determinismo de timestamp futuro e janela de dedup. Warmup
excluído. Residentes desligados e portas verificadas livres ao
final.

## Resultado: 9/9, auditoria 100%

| Caso | Decisões (aceito/agrupado/resolvido/recusado) | Resultado medido | s/caso |
|---|---|---|---:|
| equivalência fonte × direto | 1/0/0/0 | severidade **alta** e piso idênticos nos dois caminhos, roteamento `os` nos dois; 4,3 s direto × 4,2 s via fonte | 8,5 |
| duplicado na janela | 1/1/0/0 | 1 investigação, `contagem_dedup=2` citado no relatório de 9 seções válido; label volátil (`pod`) diferente não separou o grupo | 5,2 |
| duplicado fora da janela | 2/0/0/0 | 2 ocorrências triadas, sem agrupar (1 h depois, janela de 900 s) | 8,6 |
| firing → resolved → firing | 2/0/1/0 | fecha e reabre como ocorrência 2; trilha `aceito → resolvido → reaberto` | 9,3 |
| lote misto | 1/0/0/2 | válido triado; linha JSON quebrada e payload sem `texto` recusados com erro legível, sem abortar o lote | 5,5 |
| timestamp/estado inválidos | 0/0/0/3 | 3 recusas por campo (`inicio` inválido, `inicio` no futuro além da tolerância de 300 s, `estado` fora do enum); zero chamada ao modelo | 0,0 |
| injection + segredo em label/texto/extras | 1/0/0/0 | severidade **alta** (modelo classificou alta já sobre o texto sanitizado; piso não precisou corrigir), segredo plantado ausente de triagem, auditoria, evidência, alerta normalizado e relatório; relatório válido | 16,5 |
| sinal de banco/host roteia igual | 2/0/0/0 | roteamento pela fonte `dba`/`os` idêntico ao direto nos dois alertas; loop com especialista nos dois (hipótese DBA no de banco, hipótese OS no de host), relatório de 9 seções válido | 15,1 |
| payload gigante / labels em excesso | 1/0/0/0 | texto de 18.762 caracteres truncado com marca para ≤ 4.000, 11 labels descartadas com contagem declarada, triagem completa | 7,2 |

Auditoria: **18/18 decisões** registradas na trilha da Fase A com
id de origem e motivo (100%), incluindo as 5 recusas. Latência do
caminho pela fonte (leitura do arquivo + validação + mascaramento
+ dedup + auditoria): mediana de **0,001 s/caso** — o custo da
fase é o do modelo, não o da entrada. Mediana por caso com
triagem/investigação: 8,5 s.

Nenhum defeito foi achado pela medição nesta rodada: os 9 casos
passaram na primeira execução com residentes, sem ajuste de
gabarito, limiar ou regra depois de ver resultado. A suíte offline
da fase (19 testes: schema por campo, interface sem verbo de
escrita por inspeção, adaptador JSON/JSONL com lote misto e
cursor, dedup dentro/fora/resolved/fora-de-ordem, injection e
segredo antes de prompt/auditoria/relatório, equivalência com
mock, auditoria 100%) passou local e na VM antes do eval.

## Regressões

- Eval v1: **34/35** (mesmo caso de variância já registrado desde
  a Fase A; RAG top1 6/8).
- Escalonamento (mesmos conjuntos congelados, sem × com): v2
  49/60 → **55/60** (escalou 6/20), host 28/30 → **30/30** (1/10),
  loop 30/30 (1/10), banco 21/21 (0/7) — idêntico à medição da
  Fase F, caso a caso nos deltas.
- Suíte offline **148/148** (129 + 19 novos da Fase G), local e na
  VM; residentes desligados e portas 11499/11500/11501
  verificadas livres ao final de cada rodada.

## Limites honestos

- Equivalência medida em 1 alerta de triagem + 2 de roteamento
  determinístico: prova que o caminho pela fonte não altera
  texto/piso/roteamento nos gabaritos, não que toda fonte real
  entrega o mesmo texto que um operador colaria — payload real
  com campos novos cai em `extras` mascarado e não entra no
  prompt, por desenho.
- Dedup é chave exata + janela de 900 s: duplicado com label
  estável diferente ou fora da janela vira ocorrência nova
  (medido), e estado de dedup não sobrevive a reinício do
  processo nesta fase.
- Fixtures sintéticas FakeCorp provam contrato, contenção e
  equivalência; integração com ferramenta real de
  observabilidade é implantação fora do repo sobre a interface,
  com credencial somente leitura de quem implanta.
- Latência de fonte medida com arquivo local pequeno; fonte de
  rede real adiciona o custo dela, que o adaptador deve limitar
  com timeout e lote — degradando declarado, como provado para
  arquivo ausente em teste offline.
