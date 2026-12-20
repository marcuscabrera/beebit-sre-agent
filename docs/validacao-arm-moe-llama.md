# Validação MoE 30B-A3B + Llama-3.1-8B em VM ARM — 20/12/2026

Continuação da [validação ARM](validacao-arm.md), mesmas condições: VM ARM
de nuvem (4 vCPU Neoverse N1, 24 GB, aarch64), motor BeeBit compilado
localmente a partir do fonte, 4 threads, ctx 2048, servidor só em
127.0.0.1:11499, eval fixo v1 completo, servidor desligado ao final.
Cenário: operação SRE da **FakeCorp** (empresa fictícia, dados sintéticos).

## Conclusão direta

| Pergunta | Resposta medida |
|---|---|
| MoE Qwen3-30B-A3B roda em 24 GB? | Sim, **em RAM** (layers 17.689,5 MiB, sem streaming de experts do disco), RSS máx. 19.313 MiB no eval. Carga do modelo: ~160–186 s |
| MoE qualidade? | **35/35** (triagem 30/30, schema 10/10 na 1ª tentativa, post-mortem 5/5) — empata o teto saturado de 1.7B/4B no eval v1 |
| MoE latência? | Decode bom (tg128 8,08 tok/s, melhor que o 4B denso), prefill fraco (pp512 4,50). No eval, **224,5 s/caso** porque a troca chat↔embedding no mesmo servidor recarrega o MoE inteiro a cada triagem (~161 s medidos por recarga) |
| MoE ctx 8192? | Cabe (RSS máx. 19.031 MiB, ~4,8 GiB livres), mas prompt longo colapsa: 3.012 tokens de prompt a pp 2,64 tok/s, TTFT de 1.140 s, total 1.382 s. Contexto longo nesta VM é inviável na prática |
| Llama-3.1-8B vale? | **34/35**, português fluente, mas 98,3 s/caso (pior que o Qwen3-4B: 75,0) e licença condicional. Contraponto válido, sem vantagem para virar padrão |
| Uso recomendado do MoE | Offline/batch com modelo **residente** e sem troca chat↔embedding (post-mortem, análise com prompt curto/médio). Não para triagem com RAG neste hardware |

## Modelos baixados

Nomes de arquivo confirmados via API do Hugging Face antes do download;
SHA-256 local conferido contra o LFS SHA-256 do repo nos dois.

| Modelo | Repo | Arquivo | Bytes | SHA-256 |
|---|---|---|---:|---|
| Llama-3.1-8B-Instruct Q4_K_M | `bartowski/Meta-Llama-3.1-8B-Instruct-GGUF` | `Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf` | 4.920.739.232 | `7b064f58…3557c` |
| Qwen3-30B-A3B-Instruct-2507 Q4_K_M | `unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF` | `Qwen3-30B-A3B-Instruct-2507-Q4_K_M.gguf` | 18.556.686.752 | `6c997b8a…774d0` |

Licenças: MoE Apache-2.0; Llama 3.1 Community License (condicional, não é
Apache). SHA-256 completos em `scripts/baixar-modelos.sh`.

## Bench (pp512/tg128, 4 threads, r=1)

| Modelo | pp512 tok/s | tg128 tok/s | layer RAM | load |
|---|---:|---:|---:|---:|
| Llama-3.1-8B Q4_K_M | 4,05 | 4,12 | 4.088,0 MiB | 66,4 s frio (carga quente no serve: 7,9 s) |
| Qwen3-30B-A3B Q4_K_M | 4,50 | **8,08** | 17.689,5 MiB | 172,1 s |

O MoE decodifica 2× os densos de 7–8B e acima do Qwen3-4B (7,66), como
esperado de 3,3B parâmetros ativos; o prefill continua no patamar dos
densos grandes — é o gargalo NEON já conhecido (sem dotprod/i8mm nos
kernels), somado ao custo de tocar experts distintos por token do prompt.

## Eval fixo v1 — comparativo completo na VM ARM

| Modelo | Triagem | Schema | Sev. | Causa | Post-mortem | Nota | s/caso | Post-mortem s | RSS máx. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen3-1.7B | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 28,6 | 65,1 | 2.085 MiB |
| Qwen3-4B-Instruct-2507 | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 75,0 | 177,3 | 3.526 MiB |
| Qwen2.5-Coder-7B | 28/30 | 10/10 | 9/10 | 9/10 | 5/5 | 33/35 | 89,7 | 262,3 | 5.818 MiB |
| Llama-3.1-8B | 29/30 | 10/10 | 10/10 | 9/10 | 5/5 | **34/35** | 98,3 | 204,5 | 6.158 MiB |
| Qwen3-30B-A3B (MoE) | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 224,5 | 159,1 | 19.313 MiB |

JSON válido na **1ª tentativa em todos os 20 casos** desta rodada (sem
retry de schema). RSS inclui o modelo de embedding carregado nas chamadas
RAG de cada triagem, como nas rodadas anteriores.

### Llama-3.1-8B — detalhes

- Único ponto perdido: causa em `pool-deadlock` (resposta genérica, sem os
  termos esperados de pool/deadlock). Severidade 10/10, inclusive
  calibração fina nos casos limítrofes.
- Português fluente e operacional nas 10 triagens e no post-mortem (5/5);
  deslizes menores de acentuação ocasional. O Qwen3-4B entrega o mesmo ou
  melhor em 75,0 s/caso com Apache-2.0.
- Primeiro caso 215,8 s (cargas frias), demais ~82–98 s.

### Qwen3-30B-A3B — detalhes

- Triagem perfeita e causas mais específicas que as dos densos. Post-mortem
  5/5 em 159,1 s — mais rápido que 4B/Llama/Coder porque nessa etapa não há
  troca de modelo e o decode é o melhor dos grandes.
- **O custo está na troca de modelo**: o servidor dinâmico descarrega o MoE
  para carregar o embedding de cada triagem e recarrega os 17,7 GiB na
  volta — 160,7 s medidos por recarga. Dos 224,5 s/caso médios, ~161 s são
  recarga; a geração em si fica ≈ 64 s/caso (derivado, não medido isolado).
  Com embedding em processo separado ou índice pré-computado, o MoE
  residente seria competitivo com o 4B em latência de caso — a confirmar
  medindo nesse desenho.
- Nota de harness: a primeira tentativa do eval abortou porque o agente
  espera o servidor em 60 s e a carga do MoE leva ~186 s. Correção
  candidata: timeout de subida proporcional ao tamanho do modelo.

### Smoke ctx 8192 (MoE, 2 prompts)

| Métrica | Valor |
|---|---:|
| Carga até no ar | 159,4 s |
| RSS após carga / máx. | 18.442 / 19.031 MiB (memória disponível após carga: 4.817 MiB) |
| Prompt curto (43 tok → 101 tok) | 15,6 s; pp 11,62 tok/s, tg 8,39 tok/s, TTFT 3,7 s; resposta correta em pt-BR |
| Prompt longo de log (3.012 tok → 320 tok) | **1.382,4 s**; pp 2,64 tok/s, TTFT 1.139,8 s, tg 1,32 tok/s; resumo correto nos 5 tópicos, truncado no limite de tokens |

Ctx 8192 cabe em RAM com folga, mas o prefill de prompt longo degrada muito
além do pp512 de bench (4,50 → 2,64 tok/s, decode 8,08 → 1,32): contexto
longo nesta VM é inviável para uso interativo e caro até para batch.
`--kv-type q8` não foi testado.

## Itens a confirmar

- Ganho de qualidade do MoE sobre 4B/1.7B: o eval v1 satura em 35/35 nos
  três; desempate exige suíte mais difícil (ver
  [eval-v2-desempate.md](eval-v2-desempate.md) para 1.7B × 4B; MoE não foi
  rodado na v2).
- MoE residente sem troca chat↔embedding: latência real por caso.
- MoE em VM x86_64/AVX2 (carga, pp/tg, contexto longo) — não medido.
- Efeito de `--kv-type q8` e de ctx intermediário (4096) no prefill longo.

## Artefatos

JSONs em `eval/resultados/arm-eval-chat-llama31-8b.json`,
`arm-eval-chat-qwen3-30b-a3b.json` e `arm-smoke-moe-ctx8192.json` neste
repositório. Modelos e binário do motor não são redistribuídos; download
com SHA-256 em `scripts/baixar-modelos.sh --todos`.
