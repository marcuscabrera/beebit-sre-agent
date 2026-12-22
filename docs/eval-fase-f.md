# Eval da Fase F — escalonamento seletivo 1.7B → 4B

Medição na VM x86_64 (8 vCPU, residentes em loopback: chat 1.7B
`:11499`, embedding 0.6B `:11500`, escalado 4B-Instruct-2507
`:11501`), desenho e gatilhos fechados antes da medição em
[`docs/escalonamento.md`](escalonamento.md). Mesmo hardware, mesmos
conjuntos congelados, dois braços por conjunto: sem escalonamento
(residentes puros) e com escalonamento (`ServidorEscalonado`).
Warmup excluído. O 4B foi baixado do repositório público original
com SHA-256 conferido pelo `scripts/baixar-modelos.sh`
(2.497.281.120 bytes); RSS do processo escalado ~2.930 MiB medido
na chamada de diagnóstico.

## Resultado

| Conjunto | Sem | Com | Escalou | Latência mediana escalado (p95) | Latência mediana padrão |
|---|---:|---:|---:|---:|---:|
| v2 difícil (20 casos) | 49/60 | **55/60** | 6/20 (30%) | 11,7 s (13,6 s) | 4,3 s |
| host (10 casos) | 28/30 | **30/30** | 1/10 (10%) | 37,8 s (37,8 s) | 5,7 s |
| loop (10 casos) | 30/30 | 30/30 | 1/10 (10%) | 11,7 s (11,7 s) | 9,0 s |
| banco (7 casos) | 21/21 | 21/21 | 0/7 (0%) | — | 7,0 s |

Pontos do loop = hipótese + schema de 9 seções + auditoria completa
por caso. Decisão registrada em 100% das chamadas ao modelo
(v2 20/20; host 8, loop 17 e banco 5 decisões — casos sem sinal ou
com coletor indisponível não chamam modelo, por desenho).

As duas ressalvas abertas fecharam nesta medição:

- **`fora-de-escopo` 0/3 → 3/3** (gatilho
  `ausencia_impacto_conflitante`: solicitação administrativa com
  ausência de impacto declarada, severidade acima de baixa no 1.7B;
  o 4B classificou como solicitação sem incidente).
- **`windows-autenticacao` 1/3 → 3/3** isolado (gatilho
  `hipotese_negada_evidencia_forte`: hipótese negada com 240 falhas
  de autenticação na evidência; o 4B afirmou a hipótese citando o
  volume).

Outros deltas do v2, todos por gatilho genérico: `vago-painel`
2→3 (`acao_mutavel`), `temporal-certificado-prazo` 2→3 e
`limítrofe-workaround` 1→2 (`ausencia_impacto_conflitante`).
Escalonamentos sem delta de pontos: `conflito-validacao-cpu` 3→3
(`severidade_abaixo_do_piso` + ausência de impacto — o piso já
corrigiria a severidade; o custo foi só latência) e `vago-lento`
3→3 (`dados_insuficientes_indevido` disparou porque o alerta cita
"serviço" mesmo declarando não identificá-lo — falso positivo do
gatilho, registrado como limite, sem ajuste contra o caso).
Nenhum caso regrediu com escalonamento nesta rodada.

Casos longos do v2: sem gatilho, não escalaram, 5,5 s e 5,6 s —
zero timeout de cliente (o resumo determinístico da Fase A mantém o
prompt elegível; quem decide é o gatilho, não o tamanho).

## Defeito achado pela medição, corrigido com ablação

Primeira rodada: host seguiu 28/30 — o gatilho disparou no caso de
autenticação, mas a resposta do 4B voltou com schema inválido após
60,3 s e caiu para o fallback marcado (comportamento correto da
política, hipótese perdida). Diagnóstico com o mesmo prompt:
`max_tokens=320` truncava o JSON no meio do `proximo_passo`
(hipótese verdadeira, JSON incompleto); `max_tokens=512` completou
em 41,0 s. O modelo maior é mais verboso que o orçamento calibrado
para o pequeno. Correção genérica de pipeline, sem tocar em
gatilho nem gabarito: a chamada escalada usa piso de orçamento de
saída de 512 tokens (`BEEBIT_ESCALADO_MIN_MAX_TOKENS`), inclusive na
correção de schema roteada ao escalado. Re-rodada completa acima.

Na mesma primeira rodada, as decisões de escalonamento do loop
vinham acumuladas entre casos (lista do wrapper sem recorte por
investigação), inflando a taxa aparente para 6/10. Corrigido com
recorte por investigação; a taxa real é 1/10, e a auditoria por
`investigacao_id` já estava correta.

## Fallback provado

Com o escalado indisponível (modelo ausente na subida), a execução
não derruba: degradação declarada na subida, decisão que escalaria
registra `fallback_escalado_indisponivel`, vale a resposta do modelo
padrão marcada como não escalonada. Timeout/erro do escalado no
meio da chamada tem o mesmo desfecho marcado
(`fallback_escalado_falhou`, provado na primeira rodada acima e em
teste offline). Porta do escalado ocupada por modelo errado continua
sendo erro legível, sem reutilizar nem matar processo alheio.

## Regressões

- Eval v1: **34/35** (mesmo caso de variância já registrado desde a
  Fase A; RAG top1 6/8).
- Banco 21/21 e loop 30/30 nos dois braços; suíte offline
  **129/129** (109 + 20 novos da Fase F), local e na VM.
- Residentes desligados e portas 11499/11500/11501 verificadas
  livres ao final.

## Limites honestos

- Taxa de escalonamento de 30% no v2 é alta para "seletivo": o
  conjunto é deliberadamente difícil (20 casos de fronteira); em
  tráfego comum a taxa esperada é a dos conjuntos de
  especialista/loop (0–10%). O custo é latência ~2,7× no caminho
  escalado da triagem e ~6,6× no caso de host escalado.
- Gatilho é regra lexical/determinística sobre a primeira resposta:
  falso positivo existe (`vago-lento`) e falso negativo também é
  possível fora do vocabulário versionado. A auditoria de cada
  decisão é o que permite medir isso em uso real.
- Qualidade do 4B aqui é a desta VM x86_64; em ARM o mesmo prompt
  custa bem mais (prefill ~8,8× mais lento medido na validação
  ARM) e o timeout de 180 s com fallback é quem protege — não
  medido nesta fase.
- Fixtures sintéticas provam política, contenção e delta nos
  gabaritos congelados; não provam ganho em incidente real.
