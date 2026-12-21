# Integração dos especialistas ao loop (Fase E da v2)

Os especialistas DBA (Fase C) e OS Admin (Fase D) existiam medidos
isolados, mas nenhum entrava na triagem/RCA: faltava o loop central
decidir **quando** acioná-los e **consolidar** a evidência. A Fase E
fecha esse circuito sem afrouxar nenhuma trava anterior: somente
leitura, catálogo aprovado, allowlist executável, auditoria,
degradação declarada e hipótese só com evidência citada.

```
alerta
  │
  ▼
triagem (agente.triar) ── piso determinístico de severidade (Fase A)
  │
  ▼
roteador determinístico (agente/roteador.py) ── decisão na auditoria
  │  dba | os | ambos | nenhum        (o LLM não escolhe especialista)
  ▼
especialistas acionados (mesmo investigacao_id, trilha compartilhada)
  │  coleta via allowlist+auditoria; agregados determinísticos
  │  calculados em código entram no prompt como evidência citável
  ▼
consolidação (agente/consolidacao.py)
  │  evidência citada/rastreável, ruído registrado, âncoras
  │  sintoma × evidência, consenso/conflito declarado
  ▼
relatório de 9 seções (agente/relatorio.py) + validador de schema
```

## Roteador de sinais

- Decisão **determinística em código** sobre o alerta sanitizado
  (mascaramento + anti-injection da Fase A antes de qualquer uso).
  Sinais: os mesmos padrões das Fases C/D, reutilizados sem duplicar
  a lista (`SINAIS_BANCO`/`SINAIS_HOST`), mais extensões genéricas
  versionadas no roteador (plurais e sintomas inequívocos da camada,
  ex.: `bloqueios`, `fora do ar`, `memoria esgotada`). O gate próprio
  de cada especialista (`sinais_de_banco`/`sinais_de_host`) não muda
  de comportamento fora do loop.
- **Negação genérica**: sinal negado na mesma oração não aciona —
  mesma regra do piso de severidade da Fase A
  (`seguranca.sinal_negado`): negação em janela curta antes do
  sinal, fronteira de oração reinicia o alcance. "Nenhum serviço
  fora do ar, nenhum erro" é ausência declarada, não sintoma;
  "nenhum erro no login. Serviço caiu no host" aciona OS pelo
  segundo sinal. Sinais suprimidos são reportados à parte
  (`sinais_negados`), para a auditoria mostrar o que foi negado.
- Sem sinal: nenhum especialista, **0 coletas, 0 registros de
  coletor** — custo e ruído zero no caso comum. Sinal ambíguo
  (banco + host): ambos, nessa ordem, orçamento fechado no catálogo
  de cada um.
- Toda decisão entra na trilha de auditoria
  (`coletor="roteador"`, `operacao="rotear_sinais"`, decisão
  permitida/recusada conforme acionou ou não) com os sinais casados
  e negados — só vocabulário fechado da lista, **nunca o texto bruto
  do alerta**, que pode conter segredo.
- No loop, o especialista recebe `sinal_externo=True`: a decisão já
  foi tomada e auditada pelo roteador, então o gate de sinal próprio
  não redecide. Fora do loop, o gate continua valendo.

## Agregados determinísticos

Coleta repetitiva/contagem vira número citável calculado em código,
genérico para qualquer operação — nenhum campo de fixture é
conhecido pela consolidação:

| Tipo | Regra | Exemplo de agregado citado |
|---|---|---|
| Contagem | máximo de campo de contagem (nome casa `falhas_*`, `*_count`, `sessoes`, `reinicios`...) ≥ 2 | `240 falhas de autenticacao na janela (patch_autenticacao_resumo)` |
| Percentual | máximo de campo `*_pct` ≥ 90 | `uso maximo de 97% (disco_inode_resumo)` |
| Repetição | padrão de linha repetido ≥ 2 (dígitos normalizados) | `6 linhas semelhantes em logs_recentes: ...` |
| Linhas | total coletado > 1 sem agregado mais específico | `3 linhas coletadas em locks_bloqueios` |

Os agregados entram no prompt do especialista **antes da hipótese**
(callback `agregador` opcional de `investigar` nos dois coletores):
o modelo lê a contagem pronta em vez de inferir volume de linhas
repetidas no contexto curto — foi o modo de falha medido na Fase D
com falhas de autenticação em volume. Sem o callback, o prompt é
exatamente o das Fases C/D, e os evals isolados não mudam. Teto de
8 agregados por especialista, maiores magnitudes primeiro.

## Consolidação citada e correlação

- Cada evidência consolidada carrega **id, especialista, coletor,
  operação, total de linhas e agregados**. Citada = operação nomeada
  na hipótese do especialista, número de agregado presente na
  evidência citada, ou âncora de correlação. Coletada, útil e não
  citada é registrada como **ruído** no relatório (sinal de
  roteamento ansioso a revisar); degradada não é ruído, é lacuna.
- **Correlação mínima sintoma × evidência em código**: latência de
  aplicação × wait/lock de banco (`waits_resumo`/`locks_bloqueios`
  com linhas); erro de aplicação × serviço/evento de host
  (`servicos_estado`, eventos/logs, kernel/OOM, autenticação). A
  âncora declara compatibilidade temporal, não causalidade; quem
  classifica a hipótese é a consolidação, com evidência favorável,
  contrária e teste.
- **Consenso/conflito explícito** quando ambos investigam: ambos
  com hipótese e causas convergentes = consenso parcial; ambos com
  hipótese em camadas distintas = conflito declarado, mantido
  classificado e nunca resolvido em silêncio pelo modelo; um só com
  hipótese = sem conflito; nenhum = consenso de ausência.

## Relatório de 9 seções

O loop gera o relatório do schema de
[`template-investigacao-incidente.md`](template-investigacao-incidente.md),
deterministicamente a partir de triagem, roteamento, evidências e
hipóteses classificadas — o modelo não redige o relatório livre:

1. Sumário executivo · 2. Linha do tempo correlacionada (tabela UTC
   + local `America/Sao_Paulo`) · 3. Correlação de borda ·
   4. Correlação Kubernetes · 5. Correlação Git e deploy ·
   6. Correlação de logs, traces, dados, host e coleta local ·
   7. Causa raiz e hipóteses · 8. Plano de ação ·
   9. Consultas recomendadas e lacunas de dados.

Seção sem evidência declara a ausência ("Sem evidência coletada
nesta investigação") e vira lacuna na seção 9 — borda, Kubernetes e
Git não têm fonte plugada neste loop, e o relatório diz isso em vez
de inventar correlação. Hipóteses são classificadas
Confirmada/Provável/Possível/Descartada, cada uma com evidência
favorável, contrária e teste de validação; especialista que coletou
e declarou ausência vira hipótese Descartada da camada, e a
inferência da triagem entra como Possível declarada, sem se passar
por evidência.

`validar_relatorio(md)` é o validador determinístico: presença e
ordem das 9 seções, linha do tempo com UTC+local, hipóteses
completas e classificadas, causa afirmada (Confirmada/Provável)
sem evidência citada reprova, ausência declarada sem lacuna na
seção 9 reprova. Relatório inválido degrada declarado no resultado
do loop, nunca sai silenciosamente fora do schema. Post-mortem
continua draft-first e não é gerado pelo loop.

## Degradação e A/B

Degradação nunca aborta a investigação: triagem sem schema válido,
especialista acionado mas não configurado, coletor
indisponível/timeout/recusado e exceção de especialista viram
lacuna declarada na seção correspondente (degradação de coleta na
seção 6), com a investigação completa com o que há e hipótese nunca
inventada.

`investigar_loop(..., com_especialistas=False)` é o braço A/B: mesmo
caso, só triagem+relatório, roteamento registrado na auditoria como
não executado. É o que permite medir, no eval, se causa/ação com
especialista melhoram contra o mesmo caso sem — ou registrar a
ressalva se o limite for do modelo.

## Eval

`eval/casos-loop.json` (gabarito fechado antes da execução) +
`eval/eval_loop.py`: latência+lock (DBA sim/OS não), erro+serviço
caído (OS sim/DBA não), misto (ambos, consenso/conflito declarado),
sem sinal e vago/fora-de-escopo (nenhum, 0 coletas, sem hipótese
contaminada), autenticação em volume (agregado citado), coletor
falhando/timeout (degradação declarada, investigação completa),
log com injection + sinal de host (roteia, hipótese e severidade
não rebaixadas), sinal com camada saudável (silêncio) e A/B nos
casos com especialista. Reporta precisão/revocação DBA e OS,
schema válido %, auditoria completa %, degradação declarada,
agregado citado e latência mediana com/sem especialista. Exit code
é o contrato determinístico (roteamento + schema + auditoria +
agregado em 100%); hipótese do modelo e melhora A/B são número
reportado para o aceite.

## Limites honestos

- Roteamento é lista fechada de termos: sintoma descrito com
  vocabulário fora da lista não aciona (falso negativo medido no
  gabarito, não escondido), e termo da lista em contexto inocente
  pode acionar (falso positivo idem). Ampliar a lista é mudança
  revisada com caso novo no gabarito, não ajuste de prompt.
- Agregado é fato aritmético sobre a coleta, não anomalia: contagem
  alta citada não prova causa; a classificação continua exigindo
  evidência contrária e teste.
- Correlação é âncora temporal/sintomática sobre fixtures
  sintéticas; fontes reais de borda/Kubernetes/Git continuam fora
  do repo, como adaptadores reais de banco/host.
- Medição com modelo (precisão/revocação finais, hipótese, A/B,
  latência) roda com os residentes em loopback; números ficam no
  registro da fase, não neste documento.
