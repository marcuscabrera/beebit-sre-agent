# Eval da Fase E (integração dos especialistas ao loop)

Registro medido da entrega da Fase E do roadmap v2, no mesmo padrão
dos evals das Fases A/C/D: número publicado com o defeito achado e
corrigido no caminho, sem esconder a primeira rodada.

## Resultado

Eval de loop com gabarito (`eval/casos-loop.json`, fechado antes da
execução; 10 casos, adaptadores dos dois especialistas sempre
fornecidos para falso positivo ser mensurável), na VPS com
residentes em loopback (Qwen3-1.7B + embedding 0.6B):

| Métrica | Resultado |
|---|---:|
| Roteamento DBA | precisão 1,0 · revocação 1,0 (TP 4, FP 0, FN 0) |
| Roteamento OS | precisão 1,0 · revocação 1,0 (TP 5, FP 0, FN 0) |
| Hipótese conforme gabarito | **10/10** |
| Schema de 9 seções válido | 100% |
| Auditoria completa | 100% |
| Degradação declarada (falha plantada) | 100% |
| Agregado citado onde exigido | 100% |
| A/B causa/ação com × sem especialista | **melhora estrita 5/5** |
| Latência mediana | 10,8 s/caso com especialista · 3,5 s sem |

A/B por caso (termos do gabarito nas seções 7+8 do relatório):
latência+lock 1→3, serviço caído 0→1, misto banco+host 1→3,
autenticação em volume 1→3, log com injection 1→3. Sem
especialista, 0 coletas provadas nos 5 casos.

As duas ressalvas que a fase devia atacar:

- **Alerta vago/fora de escopo**: roteador com negação na mesma
  oração não acionou nenhum especialista (0 coletas, 1 registro de
  auditoria — só a decisão de roteamento) e nenhuma hipótese
  contaminada entrou no relatório.
- **Autenticação em volume**: com o agregado determinístico no
  prompt ("240 falhas de autenticacao na janela"), o especialista
  de host sustentou a hipótese — o mesmo cenário isolado na Fase D
  fez 1/3 declarando ausência de evidência. A ressalva da Fase D
  segue registrada para o especialista isolado; no loop, o agregado
  resolve.

Caso misto banco+host: ambos acionados, conflito declarado no
relatório (hipóteses em camadas distintas sem convergência textual,
mantidas classificadas, sem resolução silenciosa).

## Defeito achado pela medição e corrigido (com ablação)

Primeira rodada: hipótese **8/10** — os dois casos com DBA e lock
falharam com "schema inválido após correção: JSON incompleto",
degradação declarada corretamente, mas hipótese perdida. Isolado,
o DBA fazia 21/21 na mesma rodada de regressão.

Ablação com/sem agregador no mesmo alerta e fixture (2× cada):
sem agregador, hipótese verdadeira na 1ª tentativa nas duas; com
agregador, JSON incompleto nas duas. Causa: a resposta citando
agregados é mais verbosa e estourava o orçamento de saída de 320
tokens. Correção genérica, sem tocar no gabarito: orçamento de 448
tokens só quando há agregados no prompt + instrução de brevidade no
bloco de agregados (campos curtos, evidência citada só com operação
e valores-chave). Prompt das Fases C/D sem agregador intacto.
Re-rodada: **10/10**, A/B melhora estrita 5/5.

## Regressões mantidas (mesma rodada, VPS)

| Eval | Antes | Depois |
|---|---:|---:|
| v1 (fixo) | 34/35 (variância conhecida) | 34/35 |
| v2 (20 casos) | 49/60 aceitos | 49/60 |
| Banco (Fase C) | 21/21 | 21/21 |
| Host (Fase D) | 28/30 com ressalva | 28/30, mesma ressalva |

Suíte offline **109/109** (85 anteriores + 24 novos), local e na
VPS. Residentes desligados e portas 11499/11500 verificadas livres
ao final.

## Limites honestos

- Fixtures sintéticas provam contrato, contenção, roteamento e
  comportamento sobre evidência fabricada — não qualidade
  diagnóstica em banco/host reais. Adaptadores reais seguem fora do
  repo (requisitos em `docs/dba-agent.md` e
  `docs/os-admin-agent.md`).
- Precisão/revocação 1,0 são sobre 10 casos com gabarito escrito
  para os sinais versionados; sinal fora do vocabulário não aciona
  especialista (roteamento tímido por desenho, custo zero no caso
  comum) e a triagem comum segue valendo.
- Latência do loop com especialista é ~3× a da triagem isolada
  (mediana 10,8 s × 3,5 s): é o preço de coletar e consolidar;
  sem sinal, o custo é o da triagem comum.
