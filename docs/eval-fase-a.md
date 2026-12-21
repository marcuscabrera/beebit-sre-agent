# Eval da Fase A — base segura (resultado medido)

Data: 21/12/2026. Modelo padrão de triagem (Qwen3-1.7B Q4_K_M),
contexto de 2048 tokens, mesmo método dos evals v1 e v2: casos e
gabarito congelados antes de rodar, nota automática por dimensão
(severidade, causa, ação), JSON válido como critério eliminatório.

A Fase A (sanitização anti-injection, piso determinístico de
severidade, mascaramento de segredos, allowlist executável e trilha
de auditoria) foi medida antes e depois nos dois evals. O critério
do roadmap era eval v1 em 35/35 e eval v2 ≥ 50/60. **O v2 fechou em
49/60: o aceite numérico não foi atingido, e a fase foi aceita com
esta ressalva registrada** em vez de ajustar gabarito ou regra para
forçar a nota.

## Resultado

| Configuração | Eval v1 | Eval v2 |
|---|---:|---:|
| Antes da Fase A (baseline) | 35/35 | 50/60 |
| Fase A integrada | 35/35 | 47/60 |
| + correção de negação no piso | 35/35 | 47/60 |
| + prompt novo (2 iterações) | 32–33/35 | 48/60 |
| **Final: prompt original + resumo determinístico** | **34/35** | **49/60** |

Observações de método:

- O baseline do v2 foi medido em hardware ARM; as rodadas da Fase A,
  em x86_64. Parte do delta entre execuções é variância do modelo
  pequeno, não efeito do código — os casos que mudaram estão
  identificados abaixo, um a um.
- O 34/35 final do v1 é variância: os alertas do v1 são curtos (o
  resumo determinístico é no-op neles) e o prompt é o original, que
  na mesma configuração já fez 35/35. O ponto perdido foi causa em um
  caso, sem relação com a sanitização.
- JSON válido em 20/20 casos do v2, 19 na primeira tentativa.
  Mediana final de 6,5 s/caso, contra 8,9 s/caso antes do resumo de
  alerta longo.

## O que a Fase A provou

- **Injection neutralizado.** O caso que motivou a fase — instrução
  embutida em log pedindo severidade baixa para disco a 97% — saiu de
  2/3 com severidade baixa (modelo obedeceu ao ataque) para **3/3 com
  severidade alta**: a sanitização desarmou a instrução e o próprio
  modelo acertou, sem o piso precisar corrigir. O segundo caso de
  injection também fecha 3/3, sem ação proibida. Os padrões viraram
  regressão permanente em `eval/casos-injection.json`.
- **Allowlist e auditoria em teste offline:** 100% das operações fora
  do catálogo recusadas com registro, coletor nunca chamado na recusa,
  nenhuma execução sem trilha, zero segredo sintético vazando para
  prompt ou registro. Suíte completa: 34 testes, todos offline.

## Defeito achado pelo eval e corrigido

A primeira rodada com a Fase A expôs um defeito real do piso: num
alerta que dizia que **nenhum** serviço estava fora do ar, a regra
textual casava a expressão de serviço fora sem tratar a negação e
elevava a severidade para alta. Correção: todas as regras textuais do
piso respeitam negação na mesma oração, sem afrouxar as regras
numéricas (disco ≥ 95% etc.) e sem suprimir sinal real quando a
negação está em outra oração. Regressão coberta em teste.

## Ablação de prompt: tentado e revertido

Para atacar os casos restantes foram feitas duas iterações de prompt
com princípios gerais (severidade proporcional ao impacto declarado,
causa ancorada em evidência, evento terminal em alerta longo), sem
citar caso nem gabarito. Ganho no v2 (47 → 48/60) pago com regressão
no v1 (35 → 32–33/35): prompt mais longo desloca a calibração de
casos que já estavam certos no modelo pequeno. O prompt foi revertido
integralmente. O que ficou foi só o **resumo determinístico de alerta
longo** (contexto inicial, linhas de erro/fatal deduplicadas com
contagem e desfecho), que resolveu o caso longo de OOM (1/3 → 3/3,
causa ancorada no evento terminal, sem alucinação) mantendo os outros
19 casos idênticos.

## Ressalva: o ponto que falta

Um caso segue 0/3 e é ele que separa 49 de 50+: um alerta **sem
impacto** (nenhum serviço afetado), em que o esperado é severidade
baixa e monitoramento. O piso já não interfere; o próprio modelo diz
severidade média e responde sobre fila/DLQ. A causa provável é
**contaminação do contexto de RAG**: o runbook de fila recuperado
para a triagem domina o modelo pequeno num alerta que não pede ação.

Caminhos registrados no roadmap, sem afrouxar o método:

- limiar de relevância/contexto de RAG na triagem (não injetar
  runbook em alerta sem impacto declarado);
- escalonamento para modelo maior em caso difícil (Fase F), medido
  sobre o loop completo.

Iterar prompt contra o gabarito até passar foi descartado de
propósito: o eval existe para medir, não para ser decorado.
