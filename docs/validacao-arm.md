# Validação BeeBit em VM ARM (aarch64) — 20/12/2026

Escopo: setup do lab numa VM ARM de nuvem (classe A1, 4 vCPU/24 GB),
build local do motor BeeBit a partir do fonte, download dos 3 modelos
recomendados na pesquisa de modelos + 2 baselines, eval fixo v1 completo,
eval de recuperação de embedding e 3 tarefas IaC no modelo de código.
Cenário: operação SRE da **FakeCorp** (empresa fictícia, dados sintéticos).
Servidor desligado ao final; nada exposto fora de loopback.

## Conclusão direta

| Pergunta | Resposta medida |
|---|---|
| BeeBit roda em aarch64/NEON? | Sim. Build nativo limpo, kernels NEON ativos (`Backend: CPU NEON`), eval completo sem erro de arquitetura |
| Qwen3-4B-Instruct-2507 vale? | **35/35** no eval fixo (empata o teto do 1.7B), schema 10/10 na 1ª tentativa em todos os casos, sem `<think>`. Não dá para provar ganho de qualidade com eval saturado — precisa de casos mais difíceis |
| Qwen3-Embedding-4B vale? | **7/8** top1 contra 6/8 do 0.6B, inclusive truncado MRL para 1024 dims. Custo: 9,53 s/embed contra 1,45 s (6,6×) neste hardware |
| Qwen2.5-Coder-7B para triagem? | Não: **33/35** (perde severidade em `fila-parada` e causa em `alerta-vago`), schema 10/10, post-mortem 5/5. É modelo de código, não de triagem |
| Coder-7B para IaC? | Parcial: Ansible 3/3 erros corrigidos; Terraform com padrão antigo/inválido para provider atual; explicação de state lock com erro factual. Útil como rascunho revisado, não como saída pronta |
| VM ARM classe A1 serve para o agente? | Para lab/validação e tarefas offline, sim. Para triagem com latência: 28,6 s/caso no 1.7B contra 6,7 s na VM x86_64 (4,3× mais lento). Prefill é o gargalo: 17,4 contra 153,5 tok/s (8,8×) |

## Setup

| Item | Valor |
|---|---|
| Host | VM ARM de nuvem classe A1 (4 vCPU/24 GB), Ubuntu 24.04, aarch64 |
| CPU | 4 vCPU, implementer 0x41 / part 0xd0c (Neoverse N1), features: `asimd` (NEON), `asimddp` (dotprod), fp16; **sem i8mm, sem SVE** |
| RAM / disco | 23 GiB (+4 GiB swap); disco de boot ~190 GB |
| Toolchain no host | Sem cargo/rustc/cc/uv. Presentes: curl, python3 3.12.3, docker 29.10.2 arm64, git |
| Build | Container `rust:alpine` aarch64 (imagem oficial), rustc/cargo 1.100.1, `cargo build --release --bin beebit`, 55,7 s. Zero crates, nenhuma dependência adicionada |
| Binário | 1,6 MB, SHA-256 `d40f313c7019791ff9ce46ffad4edb1c1fe201fc74d72be1abfab2e058680bab`, roda direto no host (musl estático) |
| Fonte | Fonte do motor compilado localmente (mesma base v0.9.3; binário não redistribuído neste repositório) |
| Layout | Lab local com `beebit/` (binário + `models/`), `agente/`, `eval/resultados/` |
| Servidor | `beebit serve models/<modelo> --port 11499 -t 4`, bind padrão 127.0.0.1, sem API key (loopback), ctx padrão 2048 — mesmas condições do lab x86_64. Firewall intocado, nada exposto, sem acesso a produção |
| Estado final | Servidor desligado (porta 11499 livre, nenhum processo), modelos e lab permanecem na VM |

Observação de código (leitura, sem alteração): há kernels NEON para Q4/Q8/rmsnorm/quantização
em `src/simd.rs`, mas nenhuma intrínseca de dotprod (`sdot`/`vdot`) nem i8mm — o `asimddp`
do Neoverse N1 não é aproveitado. É candidato a otimização do motor se aarch64 virar alvo real.

## Modelos baixados

Nomes de arquivo confirmados via API do Hugging Face antes do download; SHA-256 local
conferido contra o LFS SHA-256 do repo em todos os 5. Total 11,4 GB.

| Modelo | Repo | Arquivo | Bytes | SHA-256 |
|---|---|---|---:|---|
| Qwen3-1.7B Q4_K_M (baseline) | `unsloth/Qwen3-1.7B-GGUF` | `Qwen3-1.7B-Q4_K_M.gguf` | 1.107.409.472 | `b139949c…81897` |
| Qwen3-Embedding-0.6B Q8_0 (baseline) | `Qwen/Qwen3-Embedding-0.6B-GGUF` | `Qwen3-Embedding-0.6B-Q8_0.gguf` | 639.150.592 | `06507c7b…e439` |
| Qwen3-4B-Instruct-2507 Q4_K_M | `unsloth/Qwen3-4B-Instruct-2507-GGUF` | `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | 2.497.281.120 | `3605803b…e597` |
| Qwen3-Embedding-4B Q4_K_M | `Qwen/Qwen3-Embedding-4B-GGUF` | `Qwen3-Embedding-4B-Q4_K_M.gguf` | 2.496.703.776 | `2b0cf8f1…0f16b` |
| Qwen2.5-Coder-7B-Instruct Q4_K_M | `bartowski/Qwen2.5-Coder-7B-Instruct-GGUF` | `Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf` | 4.683.074.336 | `1664fcca…f956b6` |

Baselines são **bit a bit os mesmos arquivos usados na VM x86_64** (SHA conferido):
o 1.7B é o arquivo da unsloth (o repo oficial `Qwen/Qwen3-1.7B-GGUF` só publica Q8_0)
e o Embedding-0.6B é o oficial da Qwen. Correção à pesquisa: o Coder-7B do bartowski tem
4,68 GB, não 4,36 GB (esse era outra conversão).

## Bench (pp512/tg128, 4 threads, turbo-dense)

| Modelo | pp512 tok/s | tg128 tok/s | layer RAM | load |
|---|---:|---:|---:|---:|
| Qwen3-1.7B Q4_K_M (r=2) | 17,38 ± 0,59 | 17,78 ± 0,03 | 826 MiB | 1,7 s |
| Qwen3-4B-Instruct-2507 Q4_K_M (r=1) | 6,81 | 7,66 | 2.121 MiB | 3,5 s |
| Qwen2.5-Coder-7B Q4_K_M (r=1) | 4,39 | 4,51 | 3.830 MiB | 7,9 s |

## Eval fixo v1 (10 triagens + post-mortem, nota /35)

Mesma suíte, mesmos prompts/few-shot/RAG da VM x86_64 (`avaliar_modelo` do
`eval/eval_fixo.py`), índice de runbooks com vetores do Embedding-0.6B, temperatura 0.

| Modelo | Triagem | Schema | Sev. | Causa | Post-mortem | Nota | s/caso triagem | Post-mortem s | RSS máx. processo |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen3-1.7B (baseline VM ARM) | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 28,6 | 65,1 | 2.085 MiB |
| Qwen3-4B-Instruct-2507 | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 75,0 | 177,3 | 3.526 MiB |
| Qwen2.5-Coder-7B-Instruct | 28/30 | 10/10 | 9/10 | 9/10 | 5/5 | **33/35** | 89,7 | 262,3 | 5.818 MiB |

Detalhes que importam:

- JSON válido na **1ª tentativa nos 30 casos** (3 modelos × 10), sem retry de schema.
  O 4B-2507 non-thinking não vazou raciocínio em nenhum caso.
- Perdas do Coder: `fila-parada` classificado `media` (esperado `alta`) e `alerta-vago`
  com causa fora dos termos esperados. Severidade é calibração de instrução, não de código.
- RSS é do processo `serve` durante o eval inteiro, incluindo o modelo de embedding
  carregado para as chamadas RAG de cada triagem — não é só o modelo de chat.
- O 1º caso de cada modelo custa ~2× os demais (carga do embedding + prefixo frio):
  56,2 s / 149,4 s / 195,4 s contra média de ~27 s / ~72 s / ~85 s nos seguintes.
  A troca chat↔embedding no mesmo servidor funciona, mas o primeiro acesso paga a carga.

## Embedding (8 consultas parafraseadas + 2 fora de escopo)

Índice em memória a partir dos mesmos 8 runbooks/chunks do `rag.py`, instrução de consulta
idêntica, cosseno puro (sem bônus keyword).

| Modelo | Dims | Top1 | Cosseno dentro (min–max) | Cosseno fora de escopo | s/embed médio |
|---|---:|---:|---|---|---:|
| Qwen3-Embedding-0.6B Q8_0 | 1024 | 6/8 | 0,528–0,711 | 0,233 / 0,342 | 1,45 |
| Qwen3-Embedding-4B Q4_K_M | 2560 | **7/8** | 0,559–0,813 | 0,282 / 0,284 | 9,53 |
| Qwen3-Embedding-4B truncado MRL 1024 + renorm. | 1024 | **7/8** | 0,574–0,822 | 0,288 / 0,312 | (mesma passada) |

- O 4B corrige o caso "armazenamento esgotado" (0.6B apontava backup; 4B aponta disco).
  O erro restante é o mesmo nos dois: "coletor de lixo…" → latência em vez de JVM/memória.
- Truncamento MRL para 1024 dims **não perde nada neste conjunto** (mesmos 7/8, cossenos
  até maiores) — dá para trocar o modelo mantendo o tamanho do índice atual, com
  truncamento+renormalização no cliente.
- Separação dentro/fora: limiar ~0,45 continua válido nos dois (fora ≤0,34, dentro ≥0,53).
- 8 consultas é conjunto pequeno: 7/8 × 6/8 é **um caso** de diferença. Direção consistente
  com o MTEB, mas decisão fina pede corpus maior. Custo de indexação em volume é o
  contraponto real: 6,6× mais lento por documento neste hardware.

## Tarefas IaC — Qwen2.5-Coder-7B (saídas completas em `eval/resultados/arm-tarefas-iac-coder-7b.json`)

| Tarefa | Tempo | Avaliação |
|---|---:|---|
| Módulo Terraform bucket S3 | 163,6 s | Estrutura e intenção certas (versionamento, SSE-S3, tags, sem `depends_on`), mas usa blocos inline depreciados do `aws_s3_bucket` (`acl`, `versioning`, `server_side_encryption_configuration`) e um bloco `block_public_access` inline que **não existe** nesse recurso (é `aws_s3_bucket_public_access_block` separado) — não passaria no `terraform validate` com provider atual. Provider dentro do módulo também é anti-padrão |
| Corrigir playbook Ansible | 95,7 s | **3/3 erros plantados corrigidos**: `copy`→`template` no `.j2`, handler `reload nginx` definido, `update_cache: yes` no apt. Saída pronta para uso |
| Explicar erro de state lock | 112,1 s | Parcial: acerta quando usar `force-unlock` e o risco, mas inventa um comando `terraform state lock` que não existe e sugere "backend distribuído" quando o lock prova que o backend remoto já existe. Falta o passo certo: identificar o dono do lock, confirmar se o job morreu, esperar/`-lock-timeout` antes de forçar |

Leitura: bom para correção localizada e rascunho com revisão humana; geração de IaC do zero
sai com padrão de provider antigo. Não substitui `terraform validate`/lint no pipeline.

## VM ARM aarch64 × VM x86_64 (baselines, mesmo arquivo, 4 threads)

| Métrica | x86_64 (EPYC AVX2) | ARM (Neoverse N1 NEON) | Razão |
|---|---:|---:|---:|
| Qwen3-1.7B pp512 | 153,5 tok/s | 17,4 tok/s | 8,8× mais lento |
| Qwen3-1.7B tg128 | 32,8 tok/s | 17,8 tok/s | 1,8× mais lento |
| Eval fixo 1.7B | 35/35 | 35/35 | idêntico |
| Triagem média | 6,7 s/caso | 28,6 s/caso | 4,3× mais lento |
| Post-mortem | 17,4 s | 65,1 s | 3,7× mais lento |
| RAG Embedding-0.6B | 6/8 | 6/8 | idêntico |

Qualidade é portável entre arquiteturas (mesma nota, mesmo top1); latência não.
O gargalo é prefill — prompts longos (sistema + few-shot + runbook) pagam o pp fraco do
NEON sem dotprod/i8mm. Decode é só 1,8× pior. Para a VM ARM, o desenho que faz sentido é
offline/batch (indexação, post-mortem, validação) ou triagem assíncrona com fila;
triagem interativa continua na VM x86_64.

## Bloqueios e itens "A confirmar"

- Nenhum bloqueio: build, downloads e eval fecharam de primeira.
- Ganho real do 4B-2507 sobre o 1.7B: **A confirmar** com eval mais difícil (o atual satura
  em 35/35 nos dois). Idem português longo e tool calling, não medidos aqui.
- Embedding-4B em corpus real de runbooks da plataforma de varejo da FakeCorp e custo
  de reindexação: **A confirmar**.
- Suporte a parâmetro `dimensions` na API de embeddings do BeeBit: não testado; o
  truncamento MRL foi feito no cliente.
- Otimização NEON com dotprod (`sdot`) no motor: potencial **A confirmar** medindo;
  hoje o kernel não usa `asimddp`.
- MoE e Llama-3.1-8B (itens 4–5 da pesquisa) foram validados em rodada
  seguinte: ver [validacao-arm-moe-llama.md](validacao-arm-moe-llama.md).
  O desempate 1.7B × 4B com eval mais difícil está em
  [eval-v2-desempate.md](eval-v2-desempate.md).

## Artefatos

- JSONs por modelo em `eval/resultados/arm-*.json` neste repositório.
- Modelos e binário do motor não são redistribuídos; download e build
  estão descritos no README e em `scripts/`.
