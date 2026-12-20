# Modelos compatíveis com o BeeBit — pesquisa (20/12/2026)

Pesquisa feita para decidir o que testar além do catálogo inicial da PoC,
separando suporte **declarado** pelo motor de suporte **evidenciado** em
medição. Referência: BeeBit v0.9.3 (upstream `layer8labs8/beebit`).

## O que o motor suporta de fato

| Item | Declarado | Evidenciado |
|---|---|---|
| Arquiteturas densas | Qwen3, Qwen2/Qwen2.5, DeepSeek-R1-Distill, Llama-3/3.1/3.2, BitNet b1.58 | Bench upstream (Qwen3-4B, Qwen2.5-7B, Llama-3.1-8B) + os 10 modelos do catálogo medidos na PoC |
| MoE | Qwen3-MoE (ex.: 30B-A3B) e Qwen2-MoE (ex.: Qwen1.5-MoE-A2.7B, shared experts) | Medição upstream e validação local do Qwen3-30B-A3B (35/35, em RAM) — ver validacao-arm-moe-llama.md |
| Quantizações nativas | `Q4_0`, `Q4_1`, `Q5_0`, `Q4_K`, `Q5_K`, `Q6_K`, `Q8_0`, `I2_S`; F16/BF16/F32 carregam repacotados em tiles Q8 | Q4_K_M/Q5_K_M são misturas Q4_K/Q5_K + Q6_K — formato usado em toda a PoC |
| Embeddings | Pooling **last-token** + L2, o método do Qwen3-Embedding | Qwen3-Embedding-0.6B: 6/8 no RAG; 4B: 7/8 (ver `validacao-arm.md`) |
| JSON mode | Via prompt + limpeza do primeiro JSON válido — **não é decodificação restrita por gramática** | O eval 35/35 depende do modelo, não do motor |

**Não suportado / só roadmap:** Gemma, Phi, Mistral, OLMoE e Mixtral.
Consequências práticas:

- Qwen3.5, Gemma 4, Ministral 3, Granite 4.x, Phi-4-mini e SmolLM3 **não
  rodam hoje**, apesar de fortes em outros runtimes. O Qwen3.5 usa
  arquitetura híbrida Gated DeltaNet + atenção — não é `qwen3`.
- Quantizações IQ\*, Q2_K, Q3_K, MXFP4 e UD-\* estão fora da lista nativa.
  Ao baixar conversões da comunidade, pegue só Q4_K_M/Q5_K_M/Q6_K/Q8_0/Q4_0.
- **Reranker: sem suporte.** A API expõe `/v1/embeddings`, nenhum
  `/v1/rerank`. O Qwen3-Reranker precisaria da cabeça classificadora
  `cls.output.weight` (yes/no) + pooling RANK no GGUF — o motor não lê
  esse tensor nem esse pooling. Candidato a contribuição futura.

## Candidatos avaliados

### Chat/instruct (JSON estruturado e português)

| Modelo | Repo GGUF | Q4_K_M | Licença | Avaliação |
|---|---|---:|---|---|
| **Qwen3-4B-Instruct-2507** | `unsloth/Qwen3-4B-Instruct-2507-GGUF` | ~2,5 GB | Apache-2.0 | **Testado: 35/35** no eval fixo (VM ARM), non-thinking puro, sem vazamento de `<think>`. Escalonamento de qualidade sobre o 1.7B; ganho fino A confirmar com eval mais difícil |
| Qwen3-8B | repo GGUF da família Qwen3 | ~5,0 GB | Apache-2.0 | Híbrido thinking — exige `/no_think` disciplinado; não testado |
| **Llama-3.1-8B-Instruct** | `bartowski/Meta-Llama-3.1-8B-Instruct-GGUF` | 4,92 GB | Llama 3.1 Community (condicional) | Português oficialmente suportado; contraponto fora da família Qwen. Validado: 34/35, sem vantagem sobre o Qwen3-4B |
| Qwen2.5-3B-Instruct | `Qwen/Qwen2.5-3B-Instruct-GGUF` | ~1,9 GB | Qwen Research (não comercial) | Não priorizar: licença bloqueia uso comercial |
| DeepSeek-R1-Distill-Qwen-1.5B | catálogo | ~1,1 GB | MIT | Descartado na PoC para saída estruturada: vaza `<think>` e não entrega no orçamento de tokens |

### Embedding dedicado

O pooling last-token elimina as alternativas clássicas: bge-m3 (XLM-R,
CLS), e5 (XLM-R, mean), nomic-embed (BERT, mean), mxbai e snowflake
(BERT, CLS) são encoders com arquitetura e pooling incompatíveis — mesmo
existindo GGUF deles para outros runtimes.

| Modelo | Repo | Tamanho | Dims | Licença | Avaliação |
|---|---|---:|---:|---|---|
| **Qwen3-Embedding-4B** | `Qwen/Qwen3-Embedding-4B-GGUF` | Q4_K_M 2,50 GB | 2560, MRL 32–2560 | Apache-2.0 | **Testado: 7/8** top1 contra 6/8 do 0.6B, inclusive truncado MRL p/ 1024 dims sem perda no conjunto; custo 6,6×/embed na VM ARM |
| Qwen3-Embedding-8B | `Qwen/Qwen3-Embedding-8B-GGUF` | Q4_K_M ~4,7 GB | 4096, MRL | Apache-2.0 | Teto de qualidade; ganho pequeno sobre o 4B por ~2× custo — só indexação offline |
| jina-embeddings-v5-text-small | repos por tarefa | Q4_K_M ~0,4 GB | 1024, MRL | CC BY-NC 4.0 | Tecnicamente compatível (base Qwen3, last-token), licença não comercial bloqueia produção |
| gte-Qwen2-1.5B-instruct | conversão comunitária | Q4_K_M ~1,1 GB | 1536 | Apache-2.0 | Treinado com atenção bidirecional; motor causal gera vetores divergentes da referência. Qualidade A confirmar, sem vantagem clara |

### Código (SRE/IaC)

| Modelo | Repo GGUF | Q4_K_M | Licença | Avaliação |
|---|---|---:|---|---|
| **Qwen2.5-Coder-7B-Instruct** | `bartowski/Qwen2.5-Coder-7B-Instruct-GGUF` | 4,68 GB | Apache-2.0 | **Testado:** 33/35 no eval de triagem (não é modelo de triagem); nas tarefas IaC corrigiu 3/3 erros plantados de Ansible, mas gerou Terraform com padrão antigo/inválido — rascunho com revisão |
| Qwen2.5-Coder-3B-Instruct | `Qwen/Qwen2.5-Coder-3B-Instruct-GGUF` | ~2,1 GB | Qwen Research no 3B | Não priorizar: licença |
| Qwen3-Coder-30B-A3B-Instruct | `ggml-org/Qwen3-Coder-30B-A3B-Instruct-GGUF` | ~18 GB | Apache-2.0 | Alternativa MoE se o uso dominante for código; não baixar junto com o MoE generalista |

### MoE

| Modelo | Repo GGUF | Q4_K_M | Licença | Avaliação |
|---|---|---:|---|---|
| **Qwen3-30B-A3B-Instruct-2507** | `unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF` | 18,6 GB | Apache-2.0 | Teto de qualidade offline (30,5B totais / 3,3B ativos, non-thinking). Validado: 35/35 em RAM, uso residente offline/batch |
| Qwen1.5-MoE-A2.7B-Chat | conversão comunitária | ~8,8 GB | Tongyi Qianwen (custom) | Não: geração antiga, licença custom, sem ganho prático |

## Licenças — resumo

- **Apache-2.0:** família Qwen3/Qwen3-Embedding, Qwen2.5-Coder-7B.
- **Condicional:** Llama-3.1 (Community License própria).
- **Bloqueiam uso comercial:** Qwen2.5-3B e Coder-3B (Qwen Research),
  jina-embeddings-v5 (CC BY-NC).
- **Motor:** BeeBit é AGPL-3.0 de terceiros, não redistribuído aqui.
- **Este repositório:** MIT para os artefatos próprios.

## Ordem de teste adotada

1. Qwen3-4B-Instruct-2507 — feito, 35/35
2. Qwen3-Embedding-4B — feito, 7/8
3. Qwen2.5-Coder-7B-Instruct — feito, 33/35 + tarefas IaC
4. Qwen3-30B-A3B-Instruct-2507 — validado (35/35)
5. Llama-3.1-8B-Instruct — validado (34/35)
