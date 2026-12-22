# Escalonamento de modelo (Fase F da v2)

Desenho fechado **antes** da medição da fase. Gatilhos, limiares e
critérios abaixo não foram ajustados contra gabarito de eval: são
regras genéricas de baixa confiança, no mesmo espírito do piso de
severidade (Fase A) e do roteador (Fase E) — o código decide, o LLM
não decide sozinho escalar, e cada decisão fica registrada.

## Problema medido

O modelo padrão de triagem é o Qwen3-1.7B (latência/RAM). O
Qwen3-4B-Instruct-2507 foi melhor onde respondeu no eval v2
(50/54 × 44/54 sem os casos longos), mas estourou timeout em prompt
longo em CPU ARM. Duas ressalvas abertas são candidatas naturais a
escalonamento seletivo:

- eval v2 em **49/60**, com um caso sem impacto classificado como
  incidente (severidade e causa erradas);
- eval de host em **28/30**, com o caso de falhas de autenticação em
  massa sem hipótese afirmada pelo modelo pequeno isolado (na Fase E,
  com agregado determinístico no loop, o mesmo cenário sustentou
  hipótese — o escalonamento ataca o caminho isolado e os casos em
  que nem o agregado basta).

Trocar o padrão pelo 4B em tudo custaria latência/RAM em 100% dos
casos para ganhar em poucos. A política é: 1.7B tria tudo; 4B só
entra quando a **primeira resposta** mostra sinal objetivo de baixa
confiança e o prompt cabe no orçamento.

## Arquitetura

```
triagem / DBA / OS ──► ServidorEscalonado (agente/escalonamento.py)
                          │ 1ª chamada sempre no padrão
                          ▼
                       chat 1.7B residente :11499
                          │ resposta avaliada em código
                          ├─ sem gatilho ─► vale a resposta do padrão
                          └─ gatilho + prompt elegível
                               ▼
                            chat 4B residente :11501 (timeout próprio)
                               ├─ responde ─► vale a resposta do 4B
                               └─ timeout/erro ─► fallback: vale a
                                  resposta do padrão, marcada como
                                  não escalonada + degradação declarada
embedding 0.6B residente :11500 (inalterado)
```

- O escalado é um **terceiro papel residente** (`escalado`), mesmo
  mecanismo da Fase B: processo/porta próprios, só loopback por
  padrão, health check conferindo o modelo esperado, porta com
  modelo errado é erro legível — nunca reutilizar nem matar processo
  alheio. Configuração por ambiente: `BEEBIT_ESCALADO_MODELO`,
  `BEEBIT_ESCALADO_URL`, `BEEBIT_ESCALADO_THREADS`.
- O wrapper expõe a mesma interface `chat(mensagens, max_tokens)` dos
  residentes: triagem, DBA, OS e loop não mudam de contrato. Quem
  não quer escalonamento usa os residentes puros (comportamento das
  Fases A–E intacto).
- **Degradação declarada:** 4B fora do ar na subida não derruba o
  agente — o escalonamento fica indisponível, cada decisão que
  escalaria registra o fallback e o resultado declara a degradação.
  Porta ocupada por modelo errado continua sendo erro (mascarar
  misconfiguração com fallback silencioso seria pior, mesma regra do
  embedding na Fase B).
- Sem download automático: modelo ausente degrada declarado; baixar
  é ato explícito (`scripts/baixar-modelos.sh`, SHA-256 conferido).

## Política (gatilhos determinísticos)

Avaliados em código sobre a primeira resposta do modelo padrão, nos
contextos de triagem, DBA e OS (Q&A e post-mortem ficam fora: são
redação sobre contexto recuperado, não classificação sob incerteza).

**Elegibilidade (prompt curto):** só escala se o prompt total
(sistema + exemplos + alerta/evidências) tiver até **6.000
caracteres** (~1.500 tokens estimados; com a saída de até 448 tokens
cabe no contexto padrão de 2.048 do motor). Prompt acima disso não
escala nem com gatilho — a decisão registra a inelegibilidade. É o
limiar em tamanho de prompt + orçamento de tempo, não constante de
hardware: em ARM o mesmo prompt custa mais, e quem protege lá é o
timeout com fallback.

**Gatilhos de baixa confiança** (qualquer um dispara, se elegível):

| Gatilho | Regra genérica |
|---|---|
| `schema_invalido` | JSON não extraível ou reprovado no validador do contexto (triagem/hipótese) já na 1ª resposta |
| `severidade_abaixo_do_piso` | severidade do modelo abaixo do piso determinístico da Fase A (o piso corrigiria, mas a divergência é sinal de leitura errada do alerta) |
| `ausencia_impacto_conflitante` | alerta declara explicitamente ausência de impacto ou é solicitação administrativa, mas a severidade veio acima de `baixa` |
| `dados_insuficientes_indevido` | causa declara dados insuficientes, mas o alerta traz métrica/host/serviço identificáveis |
| `causa_generica` | causa curta/genérica ou declaração explícita de incerteza sem inferência |
| `acao_mutavel` | próximo passo propõe mutação (reiniciar, purgar, apagar…) sem aprovação humana |
| `hipotese_negada_evidencia_forte` | especialista nega hipótese, mas a evidência coletada tem anomalia forte objetiva (contagem alta de falhas/erros, percentual saturado, serviço `failed`/`stopped`, OOM, lock/bloqueio) |
| `hipotese_sem_evidencia` | especialista afirma hipótese sem evidência citada (o validador reprovaria; aqui vira gatilho antes da correção) |

Não são gatilhos: severidade alta sozinha, alerta longo sozinho,
especialista acionado sozinho. Escalonar tudo é reprovação da
política, não sucesso — a taxa de escalonamento é métrica de aceite.

**Timeout e fallback:** a chamada escalada tem timeout próprio
(padrão **180 s**, `BEEBIT_ESCALADO_TIMEOUT_S`) e piso de orçamento
de saída de 512 tokens (`BEEBIT_ESCALADO_MIN_MAX_TOKENS`): o modelo
maior é mais verboso e, com o orçamento do padrão, truncava o JSON
(defeito achado na medição da fase, ablação em
[`docs/eval-fase-f.md`](eval-fase-f.md)). Timeout, erro de
rede ou resposta inválida do 4B ⇒ vale a resposta do modelo padrão,
marcada `escalonamento_fallback` com o motivo, e a degradação é
declarada no resultado (e na seção de degradações do loop). Nunca
espera infinita, nunca resposta vazia por causa do escalonamento.
Se a resposta do padrão era inválida e o fallback a devolve, o
chamador segue o fluxo de correção de schema já existente — o
escalonamento não esconde falha do padrão.

**Auditoria:** cada chamada nos contextos cobertos gera decisão
registrada (escalou ou não, gatilhos, tamanho do prompt,
elegibilidade, modelo que respondeu, latências, desfecho/fallback),
na trilha de auditoria quando há uma (loop) e na lista de decisões
do wrapper sempre. Sem texto bruto de alerta/resposta no registro.

## Aceite medido (antes de rodar)

Com × sem escalonamento nos conjuntos existentes, mesmo hardware,
gabaritos congelados das fases anteriores:

- **v2 (20 casos, alvo):** delta por caso reportado; qualidade do
  conjunto com escalonamento ≥ sem; referência histórica 49/60.
- **host (10 casos, alvo):** idem; referência 28/30, ressalva do
  caso de autenticação reportada como medida, sem forçar gabarito.
- **loop (10 casos):** hipótese/schema/auditoria mantidos (10/10,
  100%, 100%) com o wrapper no caminho.
- **Regressões:** v1 34/35 (variância conhecida) e banco 21/21
  mantidos ou melhorados com evidência.
- **Taxa de escalonamento** reportada por conjunto; seletiva por
  desenho (gatilho, não rotina).
- **Latência** mediana/p95 por caminho (padrão × escalado).
- **Fallback provado** com o 4B desligado: decisão que escalaria
  devolve a resposta do padrão marcada, degradação declarada, sem
  abortar.
- **Casos longos:** zero timeout de cliente — responde no orçamento
  ou cai para o fallback marcado.
- Suíte offline completa verde; grep de sanitização zerado.

Se o escalonamento não melhorar as ressalvas, o registro diz isso
com os números — sem iterar gatilho/prompt contra caso específico.
