# beebit-sre-agent

[![CI](https://github.com/marcuscabrera/beebit-sre-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/marcuscabrera/beebit-sre-agent/actions/workflows/ci.yml)

Agente de suporte SRE **somente leitura** rodando 100% local em CPU, com
modelo pequeno self-hosted e custo zero por token: triagem de alertas com
JSON validado, RAG de runbooks com citação e rascunho de post-mortem
draft-first.

Cenário da PoC: operação SRE da **FakeCorp** (empresa fictícia). Todos os
alertas, runbooks, incidentes e resultados deste repositório são
**sintéticos**, escritos para a prova de conceito — nenhum dado real de
produção, cliente ou pessoa.

## Resultado em uma tabela

| Capacidade | Resultado medido |
|---|---|
| Triagem de alerta (JSON validado) | 10/10 schema, 10/10 severidade, 10/10 causa na suíte fixa |
| RAG de runbooks | top1 6/8 (embedding 0.6B) e 7/8 (embedding 4B) em 8 consultas; **24/24 nos dois** em 28 consultas ampliadas; recusa fora de escopo |
| Rascunho de post-mortem | 5/5 checagens estruturais, timeline verbatim, sem horário inventado |
| Eval fixo v1 (regressão) | Qwen3-1.7B, Qwen3-4B-2507 e MoE Qwen3-30B-A3B **35/35**; Llama-3.1-8B 34/35; Coder-7B 33/35 |
| Eval v2 difícil (desempate 1.7B × 4B) | **Empate 50/60 × 50/60** — 4B melhor onde responde (50/54 × 44/54 sem os longos), mas estourou timeout de 300 s nos 2 casos longos na VM ARM; 1.7B segue padrão por latência/RAM |

Veredito: viável como camada de *classificar, resumir e recuperar* com
humano decidindo. Não substitui modelo frontier nem investigação humana —
o desenho assume essa fronteira: orquestração determinística, ferramentas
em allowlist somente leitura, saída estruturada validada, trava draft-first.

Relatórios completos: [`docs/relatorio-poc.md`](docs/relatorio-poc.md)
(VM x86_64), [`docs/validacao-arm.md`](docs/validacao-arm.md) (VM ARM
aarch64), [`docs/validacao-arm-moe-llama.md`](docs/validacao-arm-moe-llama.md)
(MoE 30B-A3B + Llama-3.1-8B), [`docs/eval-v2-desempate.md`](docs/eval-v2-desempate.md)
(eval difícil 1.7B × 4B + embedding ampliado) e
[`docs/modelos-compativeis.md`](docs/modelos-compativeis.md) (pesquisa de
modelos/licenças).

## Arquitetura

```
alerta / pergunta / timeline
        │
        ▼
┌──────────────────────────────────────────────────┐
│ agente/agente.py · rag.py · postmortem.py         │  Python stdlib
│ orquestração determinística + allowlist leitura   │
└──────────────┬───────────────────────────────────┘
               │ HTTP só loopback, um processo por papel
┌──────────────▼───────────────────────────────────┐
│ BeeBit — motor GGUF em Rust, zero dependências,   │
│ API compatível com OpenAI/Ollama                  │
│  ├─ chat:      Qwen3-1.7B-Q4_K_M        :11499    │
│  └─ embedding: Qwen3-Embedding-0.6B-Q8_0 :11500   │
└──────────────────────────────────────────────────┘
runbooks-exemplo/*.md ──► índice JSON local (vetores + hash do corpus)
```

Decisões estruturais:

- **Quem escolhe ferramenta é o código, não o modelo.** Modelo de 1.7B
  não é confiável para tool-calling livre; a orquestração é determinística
  e o modelo só classifica/redige dentro de schema.
- **Allowlist somente leitura:** `buscar_runbook`, `ler_log` confinado a
  `agente/logs/` (path traversal bloqueado e testado), `classificar`.
  Sem escrita, sem shell livre, sem rede externa, sem produção.
- **Saída estruturada validada**, com uma tentativa de correção usando o
  erro do validador; persistindo inválida, o agente falha declarando o
  erro em vez de entregar lixo.
- **Residentes em loopback (Fase B):** chat e embedding em processos
  separados (`127.0.0.1:11499`/`:11500`), sem troca/recarga de modelo
  por triagem. O agente sobe os dois se preciso e encerra só os que
  subiu; health check confere o modelo esperado, não só HTTP 200.
- **Achado central:** embedding do modelo de chat é inutilizável para
  busca (top1 1/8). RAG exige modelo de embedding dedicado — aqui,
  Qwen3-Embedding servido pelo mesmo motor.

## Pré-requisitos

- Linux x86_64 com AVX2 **ou** aarch64 com NEON; ~4 GB de RAM livres para
  o conjunto mínimo (chat 1.7B + embedding 0.6B), ~4 GB de disco para os
  modelos mínimos (~35 GB com todos os extras, incluindo o MoE de 18,6 GB;
  o MoE pede ~20 GB de RAM livres para rodar residente).
- Python 3.10+ (só stdlib — nenhuma dependência para instalar).
- `curl` e `sha256sum` para o download dos modelos.
- Motor BeeBit (abaixo) e, para compilar do fonte, toolchain Rust.

## Motor (BeeBit) — não redistribuído aqui

O [BeeBit](https://github.com/layer8labs8/beebit) é um projeto de
terceiros sob **AGPL-3.0**. Este repositório **não redistribui o motor
nem nenhum fork dele**; você obtém o binário do upstream ou compila do
fonte, e coloca em `beebit/beebit`:

```bash
# opção A: release oficial do upstream (confira o SHA256SUMS da release)
mkdir -p beebit
# baixe o tarball da sua plataforma em
# https://github.com/layer8labs8/beebit/releases e extraia o binário
# para beebit/beebit

# opção B: compilar do fonte (zero crates)
git clone https://github.com/layer8labs8/beebit /tmp/beebit-src
cd /tmp/beebit-src && cargo build --release --bin beebit
mkdir -p "$OLDPWD/beebit" && cp target/release/beebit "$OLDPWD/beebit/"
```

Se preferir outro diretório, aponte `BEEBIT_DIR=/caminho` (o agente e os
scripts respeitam a variável). A API é compatível com OpenAI, então trocar
o motor por llama.cpp/Ollama é ajuste de endpoint, não reescrita.

## Modelos — download com SHA-256

Os modelos GGUF têm licenças próprias e também **não são redistribuídos**.
O script baixa dos repositórios públicos originais e confere o SHA-256:

```bash
scripts/baixar-modelos.sh            # mínimo: Qwen3-1.7B + Embedding-0.6B (~1,7 GB)
scripts/baixar-modelos.sh --todos    # + 4B-2507, Embedding-4B, Coder-7B, Llama-3.1-8B, MoE 30B-A3B (~35 GB)
```

| Modelo | Repo | Papel | Licença |
|---|---|---|---|
| Qwen3-1.7B Q4_K_M | `unsloth/Qwen3-1.7B-GGUF` | chat/triagem (padrão) | Apache-2.0 |
| Qwen3-Embedding-0.6B Q8_0 | `Qwen/Qwen3-Embedding-0.6B-GGUF` | RAG | Apache-2.0 |
| Qwen3-4B-Instruct-2507 Q4_K_M | `unsloth/Qwen3-4B-Instruct-2507-GGUF` | escalonamento de qualidade | Apache-2.0 |
| Qwen3-Embedding-4B Q4_K_M | `Qwen/Qwen3-Embedding-4B-GGUF` | RAG melhor (MRL 1024) | Apache-2.0 |
| Qwen2.5-Coder-7B-Instruct Q4_K_M | `bartowski/Qwen2.5-Coder-7B-Instruct-GGUF` | código/IaC offline | Apache-2.0 |
| Llama-3.1-8B-Instruct Q4_K_M | `bartowski/Meta-Llama-3.1-8B-Instruct-GGUF` | contraponto pt-BR fora da família Qwen | Llama 3.1 Community (condicional) |
| Qwen3-30B-A3B-Instruct-2507 Q4_K_M | `unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF` | teto de qualidade offline/batch residente | Apache-2.0 |

## Como rodar

```bash
# testes unitários (sem modelo)
cd agente && python3 -m unittest discover -p 'test_*.py' -v && cd ..

# indexar os runbooks de exemplo (gera agente/indice-runbooks.json)
cd agente && python3 rag.py indexar && cd ..

# triagem de um alerta sintético
cd agente
python3 agente.py triagem --alerta "DiskUsageHigh host=fila-legado-01 uso=94% crescimento=2GB/h processo=java logs de aplicacao"

# Q&A sobre runbooks (responde só com trechos citados ou declara que não sabe)
python3 agente.py perguntar "o que fazer quando o disco enche?"

# rascunho de post-mortem a partir da timeline sintética
python3 postmortem.py --arquivo incidentes/exemplo-disco.json
cd ..

# eval fixo completo (compara com eval/baseline.json; regressão sai com código 1)
python3 eval/eval_fixo.py --modelos Qwen3-1.7B-Q4_K_M.gguf
```

O agente sobe os dois residentes em loopback automaticamente e encerra
os que subiu ao sair (`--manter-servidor` deixa no ar; residente
pré-existente com o modelo certo é reutilizado e nunca encerrado).
Para deixar os dois no ar entre comandos:
`scripts/subir-residentes.sh` / `scripts/parar-residentes.sh`
(idempotente, health check de modelo, PID/log por papel).
`scripts/subir-beebit.sh` segue subindo um modelo só. **Não exponha
fora de loopback** sem `--api-key` e uma decisão explícita de
segurança: endpoint fora de loopback é recusado sem
`BEEBIT_PERMITIR_NAO_LOOPBACK=1`.

Trocar o corpus: substitua os arquivos de `runbooks-exemplo/` (ou aponte
`RUNBOOKS_DIR=/caminho`) e rode `rag.py indexar` de novo — o índice tem
hash do corpus e se invalida sozinho quando um runbook muda.

## Base segura (Fase A da v2)

O eval v2 mostrou o modelo padrão obedecendo a uma instrução embutida
em log (severidade baixa para disco a 97%). A Fase A do
[`docs/roadmap-v2.md`](docs/roadmap-v2.md) fecha isso em código, antes
de qualquer prompt — contenção por prompt não é contenção:

- **`agente/seguranca.py`** — mascaramento de segredos (Bearer,
  `password=`/`api_key=`, chave AWS, JWT, connection string, URL com
  credencial), sanitização anti-injection de alerta/log (instrução
  embutida neutralizada, fato operacional preservado, truncamento com
  marca) e **piso determinístico de severidade** (disco ≥ 95%,
  certificado expirado, fila/DLQ parada, serviço fora, 5xx sustentado):
  o modelo pode subir a severidade, nunca descer abaixo do piso, e a
  correção sai transparente no campo `piso_aplicado`. Alerta longo
  passa ainda por **resumo determinístico** (contexto inicial, linhas
  de erro/fatal deduplicadas e desfecho), para o evento terminal não
  se diluir em ruído repetido no contexto curto.
- **`agente/allowlist.py` + `agente/catalogo-allowlist.json`** —
  mecanismo de allowlist executável (fundação dos especialistas DBA/OS
  das fases seguintes): operação só existe se estiver no catálogo
  versionado, com parâmetros e limites validados em código; fora do
  catálogo, SQL/comando livre ou verbo mutável é recusado antes de
  chegar ao coletor. O modelo propõe; o código dispõe.
- **`agente/auditoria.py`** — trilha JSONL de cada operação proposta,
  permitida ou recusada, com ID de investigação, parâmetros mascarados,
  latência e desfecho. Nenhuma execução sem registro.
- **Regressão permanente** em `eval/casos-injection.json` (padrões do
  eval v2 + severidade forjada + segredo plantado), verificada offline
  em `agente/test_fase_a.py` junto dos testes de recusa da allowlist.

Testes (sem modelo, sem rede): `cd agente && python3 -m unittest
discover -p 'test_*.py' -v` — 148 testes.

Resultado medido da fase: eval v1 35/35 e eval v2 49/60, abaixo do
critério ≥ 50/60, aceita com ressalva registrada em
[`docs/eval-fase-a.md`](docs/eval-fase-a.md) — injection neutralizado,
defeito de negação no piso achado pelo eval e corrigido, e o ponto
que falta endereçado para limiar de RAG ou escalonamento (Fase F).

## Modelos residentes (Fase B da v2)

Chat e embedding dividiam um processo só: cada triagem com RAG
alternava o modelo servido e pagava recarga (no MoE do estudo,
~161 s/caso só de troca). A Fase B separa os papéis:

| Papel | Modelo padrão | Endpoint | Threads |
|---|---|---|---:|
| chat | Qwen3-1.7B-Q4_K_M | `http://127.0.0.1:11499` | 4 |
| embedding | Qwen3-Embedding-0.6B-Q8_0 | `http://127.0.0.1:11500` | 2 |

- Overrides por ambiente: `BEEBIT_CHAT_URL`, `BEEBIT_EMBEDDING_URL`,
  `BEEBIT_CHAT_MODELO`, `BEEBIT_EMBEDDING_MODELO`,
  `BEEBIT_CHAT_THREADS`, `BEEBIT_EMBEDDING_THREADS`. Fora de loopback
  só com `BEEBIT_PERMITIR_NAO_LOOPBACK=1` (o motor não tem auth por
  padrão; expor é decisão de segurança).
- Health check confere o **modelo esperado** em `/v1/models`. Porta
  com modelo errado ou processo desconhecido: erro legível e parada —
  nunca reutilizar em silêncio, nunca matar processo alheio.
- Embedding fora do ar **degrada declarado**: a triagem segue sem RAG
  vetorial (fallback por palavra-chave) e o campo `degradacao_rag` do
  resultado diz isso; contexto não é inventado. Chat fora do ar é
  erro legível, sem download automático.
- `--processo-unico` mantém o legado de um processo com troca de
  modelo, só para medição antes/depois.
- RAM residente medida (2.272 MiB no total) e latência antes/depois
  (mediana 14,87 → 5,17 s/caso):
  [`docs/modelos-residentes.md`](docs/modelos-residentes.md).
  Combinação padrão é a menor; modelo maior residente é opt-in com
  custo de RAM explícito (MoE ~19,3 GB de RSS no estudo — fora do
  padrão).

## DBA Agent somente leitura (Fase C da v2)

Primeiro especialista sobre a base segura: coleta evidência de banco
por consultas aprovadas nomeadas e só afirma hipótese citando a
evidência. Neste repo tudo é sintético — nenhum conector real,
nenhuma credencial, nenhum host.

- **Interface de coletor** (`agente/coletor_banco.py`): execução só
  por identificador do catálogo, sempre via allowlist + auditoria da
  Fase A; timeout e limite de linhas aplicados pelo código, com
  truncamento declarado; banco indisponível/timeout degrada
  declarado, sem abortar e sem inventar hipótese.
- **Catálogo v2** (`agente/catalogo-allowlist.json`): waits,
  locks/blocking, sessões, saturação e replicação para PostgreSQL
  (visões de atividade/estatísticas) e MSSQL (DMVs), com o SQL no
  catálogo revisado como código — nunca SQL livre do modelo.
  Catálogo editado com SQL mutável derruba a carga.
- **Adaptadores sintéticos** (`agente/adaptadores_banco.py`):
  fixtures por cenário (lock, wait, saturação, replicação atrasada,
  saudável, indisponível, timeout) como referência executável da
  interface. Adaptador real é escrito fora do repo, com privilégio
  mínimo somente leitura como requisito —
  [`docs/dba-agent.md`](docs/dba-agent.md).
- **Gate de sinal + hipótese ancorada**: alerta sem sinal de banco
  não aciona o especialista (zero consultas); com evidência, o
  modelo responde JSON validado e hipótese sem evidência citada é
  rejeitada; sem evidência coletável, silêncio declarado.
- **Eval de banco com gabarito** (`eval/casos-banco.json` +
  `eval/eval_banco.py`): **21/21**, medindo hipótese presente com
  evidência e ausente sem evidência/sem sinal/sem coleta; regressão
  v1/v2 mantida (34/35 variância conhecida, 49/60). Registro em
  [`docs/eval-fase-c.md`](docs/eval-fase-c.md).

```bash
cd agente
python3 coletor_banco.py --dialeto postgresql --cenario lock
python3 -m unittest test_fase_c -v
```

## OS Admin Agent somente leitura (Fase D da v2)

Segundo especialista, espelhando o padrão do DBA Agent para host
Linux/Windows. Neste repo tudo é sintético — zero execução remota,
zero SSH/WinRM, zero credencial, zero host real.

- **Interface de coletor** (`agente/coletor_host.py`): coleta só por
  identificador do catálogo, via allowlist + auditoria; **nenhum
  verbo mutável existe na interface** (reiniciar/matar/configurar/
  comando livre), e o teste prova a ausência além da recusa.
- **Catálogo v3**: coletas nomeadas Linux (`systemd`, `journal`,
  disco/inode, OOM/kernel, rede/DNS) e Windows (Event Viewer,
  counters, serviços/dependências, patch/autenticação), comando
  aprovado revisado como código; catálogo adulterado com verbo
  mutável derruba a carga.
- **Adaptadores sintéticos** (`agente/adaptadores_host.py`):
  fixtures por cenário, incluindo log com injection embutida,
  coleta parcial e host inacessível. Adaptador real fora do repo,
  com privilégio mínimo documentado —
  [`docs/os-admin-agent.md`](docs/os-admin-agent.md).
- **Gate de sinal + hipótese ancorada + log não confiável**: sem
  sinal de host, zero coletas; toda saída passa por mascaramento e
  sanitização anti-injection antes do LLM.
- **Eval de host com gabarito** (`eval/casos-host.json` +
  `eval/eval_host.py`): **28/30**, com ressalva registrada no caso
  de falhas de autenticação (modelo pequeno não afirmou a hipótese
  com a evidência coletada); regressões mantidas (banco 21/21,
  v1 34/35, v2 49/60). Registro em
  [`docs/eval-fase-d.md`](docs/eval-fase-d.md).

```bash
cd agente
python3 coletor_host.py --sistema linux --cenario disco
python3 -m unittest test_fase_d -v
```

## Integração dos especialistas ao loop (Fase E da v2)

Os especialistas das Fases C/D entram no loop central: a triagem
classifica, um **roteador determinístico** decide em código quais
especialistas acionam (o LLM não escolhe especialista) e a
consolidação cita a evidência no relatório de 9 seções do
[`docs/template-investigacao-incidente.md`](docs/template-investigacao-incidente.md).

- **Roteador** (`agente/roteador.py`): sinais de banco/host sobre o
  alerta sanitizado (mesmos padrões das Fases C/D + extensões
  genéricas versionadas), com **negação na mesma oração** suprimindo
  sinal ("nenhum serviço fora do ar, nenhum erro" não aciona nada).
  Desfecho DBA/OS/ambos/nenhum registrado na auditoria com os sinais
  casados, sem texto bruto do alerta. Sem sinal: 0 coletas, 0
  registros de coletor.
- **Agregados determinísticos** (`agente/consolidacao.py`):
  contagens, percentuais saturados e linhas repetidas deduplicadas
  calculados em código sobre a evidência coletada e injetados no
  prompt do especialista como evidência citável — o modelo lê
  "240 falhas de autenticacao na janela" em vez de inferir volume
  de linhas repetidas. Genérico para qualquer coleta; sem o
  callback, o prompt das Fases C/D não muda.
- **Consolidação citada**: cada evidência com coletor, operação e
  agregado; coletada e não citada registrada como ruído; correlação
  sintoma × evidência em código (latência × wait/lock, erro ×
  serviço/evento); consenso/conflito entre especialistas declarado,
  nunca resolvido em silêncio.
- **Relatório de 9 seções + validador** (`agente/relatorio.py`):
  linha do tempo UTC + `America/Sao_Paulo`, seção sem evidência
  declara a ausência e vira lacuna, hipóteses
  Confirmada/Provável/Possível/Descartada com evidência favorável,
  contrária e teste; causa afirmada sem evidência citada e lacuna
  omitida reprovam no validador determinístico.
- **Degradação declarada e A/B**: coletor falhando, especialista não
  configurado ou triagem quebrada viram lacuna sem abortar;
  `com_especialistas=False` roda o mesmo caso só com
  triagem+relatório para medir o ganho do especialista.
- **Eval de loop com gabarito** (`eval/casos-loop.json` +
  `eval/eval_loop.py`): precisão/revocação DBA/OS, schema válido %,
  auditoria completa %, degradação declarada, agregado citado e
  A/B causa/ação. Medido na VPS com residentes: roteamento DBA/OS
  precisão/revocação 1,0, hipótese 10/10, schema e auditoria 100%,
  A/B com melhora estrita 5/5, mediana 10,8 s/caso com especialista
  × 3,5 s sem; regressões mantidas. Registro em
  [`docs/eval-fase-e.md`](docs/eval-fase-e.md); desenho e limites em
  [`docs/integracao-loop.md`](docs/integracao-loop.md).

```bash
cd agente
python3 -m unittest test_fase_e -v
cd ..
python3 eval/eval_loop.py   # com os residentes em loopback
```

## Escalonamento de modelo (Fase F da v2)

O 1.7B tria tudo; o 4B-Instruct-2507 entra só quando a **primeira
resposta** mostra sinal objetivo de baixa confiança e o prompt cabe
no orçamento. Quem decide é o código, não o LLM.

- **Gatilhos determinísticos** (`agente/escalonamento.py`): schema
  inválido, severidade abaixo do piso da Fase A, ausência de impacto
  declarada com severidade acima de baixa, dados insuficientes
  indevido, causa genérica, ação mutável, hipótese de especialista
  negada apesar de evidência forte ou afirmada sem evidência.
  Elegibilidade: prompt total ≤ 6.000 caracteres.
- **Terceiro residente opt-in**: papel `escalado` em
  `127.0.0.1:11501` (`BEEBIT_COM_ESCALADO=1
  scripts/subir-residentes.sh`, ou `--escalonamento` na CLI do
  agente), health check de modelo como nos outros papéis, timeout
  próprio de 180 s e piso de orçamento de saída de 512 tokens (o
  modelo maior é mais verboso; com o orçamento do padrão ele
  truncava o JSON — defeito achado e corrigido com ablação).
- **Fallback marcado**: escalado indisponível, timeout ou resposta
  inválida ⇒ vale a resposta do padrão, marcada como não escalonada,
  com degradação declarada no resultado e no loop. Cada decisão
  (escalou ou não, gatilhos, latências, desfecho) vai para a trilha
  de auditoria sem texto bruto.
- **Medido** (`eval/eval_escalonamento.py`, com × sem nos conjuntos
  congelados): v2 49/60 → **55/60** escalando 6/20 (mediana
  escalado 11,7 s × 4,3 s padrão), host 28/30 → **30/30** (1/10),
  loop 30/30 (1/10), banco 21/21 (0/7); as ressalvas
  `fora-de-escopo` (0/3 → 3/3) e `windows-autenticacao` isolado
  (1/3 → 3/3) fecharam nesta medição, sem regressão de caso.
  Registro em [`docs/eval-fase-f.md`](docs/eval-fase-f.md); desenho
  e gatilhos em [`docs/escalonamento.md`](docs/escalonamento.md).

```bash
scripts/baixar-modelos.sh --todos   # inclui o 4B com SHA-256
BEEBIT_COM_ESCALADO=1 scripts/subir-residentes.sh
cd agente && python3 agente.py --escalonamento triagem --alerta "..."
python3 -m unittest test_fase_f -v
cd .. && python3 eval/eval_escalonamento.py
```

## Fonte de alertas somente leitura (Fase G da v2)

A porta de entrada estruturada: o alerta deixa de ser só texto
livre e entra por uma interface de fonte **somente leitura**, sem
mudar a assinatura de `triar`/`investigar_loop`. Neste repo tudo é
sintético — sem rede, sem credencial, sem endpoint.

- **Schema normalizado** (`agente/fonte_alertas.py`): `id`,
  `origem`, `nome`, `estado` (`firing`/`resolved`), `inicio`/`fim`
  UTC ISO 8601 (sem fuso ou futuro além de 300 s recusa legível
  por campo), `severidade_origem` opcional (não substitui piso
  nem triagem), `labels` com limite e `texto` com truncamento
  marcado acima de 4.000 caracteres. Campo extra desconhecido é
  preservado em `extras` mascarado — nunca vira instrução.
- **Interface sem verbo de escrita**: `listar(janela)` devolve
  bruto estruturado e `ler_desde(cursor)` é opcional; ack,
  silence e resolve na fonte não existem na interface, provado em
  teste por inspeção. Adaptador sintético de arquivo JSON/JSONL
  local, com lote misto (item inválido recusado legível, demais
  processam) e cursor por offset de linha.
- **Normalização e dedup no núcleo**, não no adaptador: chave
  `origem + nome + labels estáveis` (voláteis ignoradas, lista
  versionada), janela padrão de 900 s, duplicado agrupado com
  contagem e primeira/última ocorrência citáveis, `resolved`
  fecha e `firing` após `resolved` reabre, fora de ordem aceito e
  marcado. Toda decisão (aceito/agrupado/resolvido/reaberto/
  recusado) entra na auditoria da Fase A com o id de origem, sem
  texto bruto.
- **Injection/segredo em texto, labels ou extras** passa pela
  Fase A na normalização e de novo no pipeline de `triar`;
  origem/id/contagem aparecem no relatório de 9 seções como
  evidência de entrada, sem alterar o schema.
- **Medido** (`eval/casos-fonte.json` + `eval/eval_fonte.py`,
  gabarito de 9 casos fechado antes da execução): **9/9** com
  residentes e escalonamento, equivalência fonte × direto
  (severidade alta, mesmo piso, roteamento `os` nos dois),
  auditoria 100% das 18 decisões, mediana do caminho pela fonte
  de 0,001 s/caso (leitura+validação+dedup) e de 8,5 s/caso com
  triagem/investigação. Registro em
  [`docs/eval-fase-g.md`](docs/eval-fase-g.md); desenho e como
  escrever adaptador próprio fora do repo em
  [`docs/fonte-alertas.md`](docs/fonte-alertas.md).

```bash
cd agente
python3 agente.py triagem --fonte alertas.jsonl
python3 agente.py investigar --fonte alertas.jsonl
python3 -m unittest test_fase_g -v
cd .. && python3 eval/eval_fonte.py
```

## CI e eval — o que cada job prova

| Job | Quando roda | O que prova | O que não prova |
|---|---|---|---|
| `CI` (padrão) | push/PR na `main` | Suíte offline completa (matriz Python 3.11–3.13), JSONs/catálogo válidos, varredura genérica de segredo e eval determinístico offline (injection, roteamento, catálogo somente-leitura) contra `eval/limiares-ci.json` | Qualidade do LLM |
| `Eval com modelo real` | manual (`workflow_dispatch`) e semanal | Evals completos com BeeBit + modelos em loopback, placar como artefato comparado aos limiares com tolerância declarada | Não bloqueia PR; falha é sinal para investigar |

Localmente, os mesmos comandos do CI padrão:

```bash
cd agente && python3 -m unittest discover -p 'test_*.py'
python3 eval/validar_artefatos.py
python3 eval/eval_offline.py
```

Números finais da v2 e ressalvas históricas: `CHANGELOG.md`.

## Estrutura

```
beebit-sre-agent/
├── agente/            # triagem JSON, RAG, post-mortem, testes, exemplos sintéticos
├── eval/              # suítes v1 e v2 (casos congelados), baseline, resultados fechados
├── runbooks-exemplo/  # corpus sintético (8 runbooks)
├── docs/              # relatório da PoC, validações ARM/MoE/Llama, eval v2, modelos
├── scripts/           # download de modelos c/ SHA-256, subida local
├── beebit/            # (local, ignorado) binário do motor + models/*.gguf
└── LICENSE            # MIT (artefatos deste repo)
```

## Resultados medidos

VM x86_64 (8 vCPU EPYC AVX2, 4 threads) — eval fixo v1:

| Modelo | Nota | s/caso |
|---|---:|---:|
| **Qwen3-1.7B Q4_K_M** | **35/35** | 6,7 |
| Llama-3.2-3B Q4_K_M | 34/35 | 11,8 |
| Qwen3-0.6B Q4_K_M | 33/35 | 3,9 |
| Qwen2.5-1.5B Q4_K_M | 32/35 | 8,7 |

VM ARM (4 vCPU Neoverse N1, 4 threads) — mesma suíte, mesmo arquivo:

| Modelo | Nota | s/caso | pp512/tg128 tok/s |
|---|---:|---:|---:|
| Qwen3-1.7B Q4_K_M | **35/35** | 28,6 | 17,4 / 17,8 |
| Qwen3-4B-Instruct-2507 Q4_K_M | **35/35** | 75,0 | 6,8 / 7,7 |
| Qwen2.5-Coder-7B-Instruct Q4_K_M | 33/35 | 89,7 | 4,4 / 4,5 |
| Llama-3.1-8B-Instruct Q4_K_M | 34/35 | 98,3 | 4,05 / 4,12 |
| Qwen3-30B-A3B-Instruct-2507 Q4_K_M (MoE) | **35/35** | 224,5* | 4,50 / 8,08 |

\* s/caso do MoE inclui ~161 s de recarga a cada troca chat↔embedding no
mesmo servidor; residente, sem troca, a geração em si fica ≈ 64 s/caso
(derivado). O MoE roda inteiro em RAM (RSS máx. 19.313 MiB), mas prompt
longo com ctx 8192 é inviável nesta VM (3.012 tokens → TTFT de 1.140 s).
Detalhes em [`docs/validacao-arm-moe-llama.md`](docs/validacao-arm-moe-llama.md).

Embedding ampliado (24 consultas dentro + 4 fora de escopo): **24/24 top1
nos dois** (0.6B e 4B, inclusive 4B truncado MRL para 1024 dims); o 4B
separa melhor dentro/fora (margem 0,290 × 0,208) custando 6,7× por
embedding — para o corpus atual, o 0.6B basta.

Eval v2 difícil (20 casos, regra de desempate pré-registrada): **empate
50/60 × 50/60** entre 1.7B e 4B. O 4B é melhor onde responde (50/54 ×
44/54 excluindo os longos, resistiu aos prompt injections), mas estourou
o timeout de 300 s nos 2 casos de contexto longo; o 1.7B caiu num
injection de disco. Veredito: 1.7B segue padrão de triagem nesta VM por
latência/RAM, 4B como escalonamento de prompt curto/médio. Detalhes em
[`docs/eval-v2-desempate.md`](docs/eval-v2-desempate.md).

Qualidade é portável entre arquiteturas (mesma nota, mesmo top1 de RAG);
latência não — o prefill ARM sem dotprod/i8mm é 8,8× mais lento. JSON
válido na 1ª tentativa em todos os casos medidos. Detalhes, limites e
resultados negativos nos relatórios em `docs/` e nos JSONs em
`eval/resultados/`.

## Limites honestos

- Corpus e casos são sintéticos; qualidade com runbooks/alertas reais
  ainda não foi medida.
- A nota automática é grossa (schema/severidade/termo de causa); o eval v1
  satura em 35/35 e o v2 empatou 1.7B × 4B — qualidade fina entre modelos
  próximos continua sem desempate neste corpus sintético.
- Prompt injection em log derrubou o modelo padrão (1.7B) num caso do
  eval v2: mitigação é no pipeline (sanitizar log, severidade mínima
  determinística por sinal duro), ainda não implementada aqui.
- Guardrail de prompt não é garantia — o modelo já sugeriu mutação apesar
  da instrução contrária. A contenção real é arquitetural: sem ferramenta
  de escrita, ele não executa nada.
- O motor é um projeto jovem; a API compatível com OpenAI reduz o custo
  de trocar de motor se a manutenção falhar.

## Licença

MIT para os artefatos deste repositório (código do agente, eval, runbooks
de exemplo, scripts e documentação) — ver [`LICENSE`](LICENSE). O motor
BeeBit (AGPL-3.0) e os modelos GGUF (licenças próprias) são de terceiros
e não são redistribuídos aqui.
