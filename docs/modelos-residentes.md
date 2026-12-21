# Modelos residentes (Fase B) — medição antes/depois

Medido em 21/12/2026, mesmo hardware nas duas configurações
(x86_64 AVX2, 8 vCPU, 24 GB RAM), mesmos casos (10 alertas do eval
fixo v1, triagem com RAG), warmup excluído, cold start à parte.
Threads: chat 4, embedding 2.

## Configurações

| | Antes | Depois |
|---|---|---|
| Processos | 1 (chat+embedding, troca dinâmica) | 2 residentes |
| Chat Qwen3-1.7B-Q4_K_M | 127.0.0.1:11499 | 127.0.0.1:11499 |
| Embedding Qwen3-Embedding-0.6B-Q8_0 | mesmo processo | 127.0.0.1:11500 |

## Latência de triagem com RAG (10 casos)

| Métrica | Antes | Depois |
|---|---:|---:|
| Mediana | 14,87 s/caso | **5,17 s/caso** |
| p95 | 16,55 s | **6,05 s** |
| Média | 14,73 s | 4,96 s |
| Etapa RAG (mediana) | 6,72 s | **0,38 s** |
| Etapa chat (mediana) | 8,06 s | **4,78 s** |

A etapa RAG antes é quase só recarga do modelo de embedding; a etapa
chat antes inclui recarga do modelo de chat antes de gerar. Depois,
nenhuma das duas recarrega: o primeiro modelo listado em
`/v1/models` de cada porta é o mesmo antes e depois da rodada
(antes, no processo único, ele alternava entre embedding e chat).

Ganho de mediana: **~2,9×** nos modelos padrão. No MoE do estudo a
troca custava ~161 s/caso; residente é o que viabiliza chamadas
múltiplas dos especialistas e escalonamento nas fases seguintes.

## RAM residente (RSS medido após a rodada)

| Processo | RSS |
|---|---:|
| Chat 1.7B (4 threads) | 1.554 MiB |
| Embedding 0.6B (2 threads) | 718 MiB |
| **Total residente** | **2.272 MiB (~2,2 GiB)** |
| Processo único (antes, referência) | 1.387 MiB |

Combinação padrão é a menor medida. Modelo maior residente é opt-in
com custo explícito (MoE 30B-A3B: ~19,3 GB de RSS no estudo — fora do
padrão).

## Cold start e subida limpa

- Cold start do chat sozinho: 2,6 s até responder com o modelo certo.
- Subida dos dois residentes pelo script, sem servidor prévio:
  10,3 s até os dois com health check de modelo OK.
- Subida limpa seguindo o README, sem índice e sem servidor no ar:
  `scripts/subir-residentes.sh` → `rag.py indexar` (7,2 s, 8 chunks)
  → triagem pela CLI com RAG (fonte citada, `degradacao_rag: null`).
- Rodar o script de subida de novo com os dois no ar: no-op
  verificado nos dois papéis. `scripts/parar-residentes.sh` encerra
  só os PID dos pidfiles; portas verificadas livres ao final.

## Regressão de qualidade (residentes no ar)

| Eval | Referência | Com residentes |
|---|---|---|
| v1 (triagem+post-mortem) | 35/35 (34/35 por variância na Fase A) | 34/35 — mesmo caso de variância (`deploy-latencia`, causa), schema 10/10, severidade 10/10, post-mortem 5/5 |
| RAG top1 (8 consultas) | 6/8 | 6/8 |
| RAG ampliado (24 dentro de escopo) | 24/24 | **24/24** (cosseno fora de escopo ≤ 0,36) |
| v2 (20 casos difíceis) | 49/60 aceito com ressalva | **49/60** — mesmos pontos fracos (`fora-de-escopo` 0/3), injection 3/3 nos dois casos, JSON 20/20 na 1ª tentativa |
| Mediana v2 | 6,5 s/caso (Fase A) | **4,0 s/caso** |

Sem regressão atribuível à Fase B: as notas repetem as referências e
o único ponto abaixo do baseline é a variância já registrada na
Fase A.

## Comportamento operacional

- Health check confere o modelo esperado em `/v1/models`, não só
  HTTP 200. Porta com modelo errado ou processo desconhecido: erro
  legível e parada, sem reutilizar nem matar processo alheio.
- Residente pré-existente correto é reutilizado e **não** é encerrado
  ao sair do agente; o que o agente subiu, ele encerra.
- Embedding fora do ar: triagem segue sem RAG vetorial (fallback por
  palavra-chave) com `degradacao_rag` declarado no resultado. Chat
  fora do ar: erro legível, sem download automático.
- Endpoint fora de loopback é recusado sem
  `BEEBIT_PERMITIR_NAO_LOOPBACK=1`.
- `--processo-unico` mantém o legado de troca de modelo, só para
  medição antes/depois como esta.
