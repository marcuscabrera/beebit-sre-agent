# Relatório da PoC — Agente de Suporte SRE com modelo pequeno self-hosted (BeeBit)

**Data:** 19/12/2026
**Ambiente:** VM x86_64 (8 vCPU AMD EPYC com AVX2, 23 GiB RAM, Linux), usuário sem privilégio
**Cenário:** operação SRE da **FakeCorp** (empresa fictícia; todos os alertas, runbooks e incidentes deste repositório são sintéticos)
**Estado:** PoC concluída — fases 0 a 4 executadas e medidas, cada uma com critério de aceite explícito
**Código e resultados:** neste repositório (`agente/`, `eval/`, `runbooks-exemplo/`)

---

## 1. Resumo executivo

A PoC provou que um **agente de suporte SRE somente leitura** roda de forma útil em CPU comum, sem custo por token e sem dado saindo da máquina, usando um motor de inferência mínimo (BeeBit, binário Rust de 1,95 MB, zero dependências) e um modelo pequeno (**Qwen3-1.7B Q4_K_M**).

Quatro capacidades foram construídas e medidas:

| Capacidade | Resultado medido |
|---|---|
| Triagem de alerta (JSON validado) | 10/10 schema, 10/10 severidade, 10/10 causa na suíte fixa |
| RAG de runbooks (busca semântica + Q&A citado) | top1 6/8 em consultas parafraseadas; recusa fora de escopo |
| Rascunho de post-mortem (draft-first, 7 seções) | 5/5 checagens estruturais, timeline verbatim, sem horário inventado |
| Eval fixo com baseline de regressão | Qwen3-1.7B **35/35**, melhor nota e metade do tempo do 3B |

**Veredito:** viável como camada de *classificar, resumir e recuperar* com humano decidindo. Não é um substituto de modelo frontier nem de investigação humana — e o desenho inteiro foi feito para essa fronteira: orquestração determinística, ferramentas em allowlist somente leitura, saída estruturada validada e trava draft-first.

## 2. Objetivo e premissas

**Pergunta da PoC:** um modelo de 0,6B–3B rodando local em CPU consegue apoiar o trabalho SRE (triagem, resumo, busca em runbook, rascunho de post-mortem) com qualidade suficiente para reduzir toil, sem custo por token e sem enviar dado operacional para fora?

Premissas adotadas desde o desenho:

- **Somente leitura primeiro.** Nenhuma mutação, nenhum acesso a produção, nenhum shell livre. Qualquer passo além de leitura exige aprovação explícita e desenho de aprovação (desenho de aprovação de ações).
- **Self-hosted e vendor-neutral.** Motor e modelos locais; API compatível com OpenAI para trocar o motor sem reescrever o agente.
- **Humano decide.** O modelo classifica/resume/recupera; severidade final, causa raiz e ação são do analista.
- **Medir antes de afirmar.** Cada fase fecha com eval e números, incluindo os resultados negativos.

## 3. Arquitetura

```
alerta / pergunta / timeline
        │
        ▼
┌─────────────────────────────────────────────────┐
│ agente.py · rag.py · postmortem.py · eval_fixo.py│  Python stdlib, ~1.130 linhas
│ orquestração determinística + allowlist leitura  │
└──────────────┬──────────────────────────────────┘
               │ HTTP 127.0.0.1:11499 (só loopback)
┌──────────────▼──────────────────────────────────┐
│ BeeBit v0.9.2 — motor GGUF Rust, 1,95 MB,        │
│ zero crates, API OpenAI/Ollama, troca dinâmica   │
│  ├─ chat:      Qwen3-1.7B-Q4_K_M (1,03 GiB)      │
│  └─ embedding: Qwen3-Embedding-0.6B-Q8_0 (610 MB)│
└─────────────────────────────────────────────────┘
runbooks/*.md ──► indice-runbooks.json (vetores + hash do corpus)
```

Decisões estruturais:

- **Quem escolhe ferramenta é o código, não o modelo.** Modelo de 1.7B não é confiável para tool-calling livre; a orquestração é determinística e o modelo só classifica/redige dentro de schema.
- **Allowlist somente leitura:** `buscar_runbook`, `ler_log` confinado a `logs/` (path traversal bloqueado e testado), `classificar`. Sem escrita, sem rede externa, sem produção.
- **Saída estruturada validada** com uma tentativa de correção usando o erro do validador; persistindo inválida, o agente falha declarando o erro em vez de entregar lixo.
- **Servidor efêmero:** o agente sobe o BeeBit em localhost se preciso e o encerra ao sair. Nada fica exposto; expor exigiria `--api-key` e aprovação explícita.
- **Execução como usuário sem privilégio**, nunca root.

## 4. Fase 0 — Benchmark e escolha do modelo

Os 10 modelos do catálogo do BeeBit foram baixados (8,5 GB, SHA-256 verificado) e medidos: bench pp512/tg128 com 4 threads + 3 tarefas SRE pela API (triagem JSON, resumo de log com causa raiz, Q&A de runbook com o "nunca fazer"), temperatura 0.

| Modelo | pp512 tok/s | tg128 tok/s | RSS máx. | Qualidade (0–15) |
|---|---:|---:|---:|---:|
| Qwen3-0.6B Q4_0 | 320,9 | 94,5 | 522 MB | 6 |
| Qwen3-0.6B Q4_K_M | 383,7 | 88,0 | 541 MB | 6 |
| Qwen3-0.6B Q5_K_M | 387,2 | 65,4 | 587 MB | 5 |
| **Qwen3-1.7B Q4_K_M** | **153,5** | **32,8** | **1.278 MB** | **12** |
| Qwen2.5-0.5B Q4_K_M | 291,0 | 70,7 | 635 MB | 4 |
| Qwen2.5-1.5B Q4_K_M | 163,6 | 33,8 | 1.324 MB | 9 |
| Llama-3.2-1B Q4_K_M | 231,7 | 47,7 | 937 MB | 9 |
| Llama-3.2-3B Q4_K_M | 69,4 | 18,8 | 2.204 MB | 12 |
| DeepSeek-R1-Distill-1.5B | 173,6 | 33,0 | 1.324 MB | 0 |
| BitNet-b1.58-2B I2_S | 76,6 | 45,2 | 1.035 MB | 4 |

**Escolha: Qwen3-1.7B Q4_K_M como padrão.** Foi o único com JSON de triagem limpo e completo (host, causa e próximo passo corretos). O Llama-3.2-3B empatou em qualidade, mas é 1,7× mais lento no decode, 2,2× no prefill e usa 72% mais RAM. Qwen3-0.6B Q4_K_M ficou como via rápida; DeepSeek-R1-Distill foi descartado para saída estruturada (vaza `<think>` e não entrega a resposta no orçamento de tokens) e BitNet/Qwen2.5-0.5B reprovaram em fidelidade operacional.

## 5. Fase 1 — Triagem de alertas

`agente.py triagem` recebe o alerta, recupera runbook relacionado, classifica com o modelo e devolve JSON validado: `severidade`, `servico`, `causa_provavel`, `proximo_passo`, `fonte_runbook`, métricas da chamada.

Eval de fumaça (5 alertas sintéticos): **5/5 schema válido na 1ª tentativa, 5/5 severidade esperada**, média de 3,8 s/caso, RSS ~1,39 GB. Dez testes unitários cobrem schema e guardrails.

Iterações registradas (o prompt foi corrigido por medição, não por gosto):

1. **v1** gerava `proximo_passo: "diagnóstico"` (eco da instrução) e falso positivo de runbook por 1 palavra em comum. Correção: validador rejeita passo genérico; busca exige ≥2 palavras fora de stopwords.
2. **v2** corrigiu isso, mas prefixou "Dados insuficientes:" em todos os casos.
3. **v3** com few-shot de calibração de severidade fechou schema e severidade.

Limites observados: alerta vago não declara dados insuficientes (infere do exemplo few-shot); um caso sugeriu mutação ("tentar renovar manualmente") apesar da restrição de prompt — **guardrail de prompt não é garantia**, por isso a decisão é humana.

## 6. Fase 2 — RAG de runbooks

Busca semântica sobre `runbooks/*.md` (8 runbooks de exemplo), índice JSON local com hash do corpus (runbook alterado invalida o índice), busca híbrida cosseno + palavras-chave, Q&A que responde só com trechos citados ou declara que não sabe.

**Achado central da PoC:** embedding do modelo de chat é **inutilizável para busca**. Com Qwen3-1.7B ou 0.6B, com ou sem instrução de consulta, o top1 foi **1/8** — o cosseno não discrimina (receita de bolo deu 0,74 contra o runbook de disco). A solução foi um modelo dedicado, **Qwen3-Embedding-0.6B Q8_0** (639 MB, repo oficial da Qwen, Apache-2.0, SHA-256 conferido), servido pelo mesmo BeeBit.

Eval com 8 consultas parafraseadas de propósito + 2 fora de escopo:

| Método | top1 |
|---|---:|
| Keyword (Fase 1) | 6/8 |
| Embedding do modelo de chat | **1/8** |
| Embedding dedicado | 6/8 |
| Híbrido | 6/8 |

O cosseno dedicado discrimina (dentro do escopo 0,53–0,71; fora, 0,24–0,35), o que permite limiar de recusa. Chunk por seção piorou (5/8); documento inteiro por chunk rendeu melhor neste corpus. Na integração com a triagem, o limiar precisou ser mais alto (0,65) que no Q&A (0,45): contexto de runbook errado enviesava a severidade para "alta" e derrubou o eval da Fase 1 para 3/5; com 0,65 voltou a 5/5.

## 7. Fase 3 — Rascunho de post-mortem

`postmortem.py` transforma a timeline do incidente (JSON estruturado ou texto `HH:MM evento`) em rascunho Markdown nas **7 seções do padrão de wiki adotado na FakeCorp** (Resumo, Analistas, Descrição, Diagnóstico, Solução, Prevenção, Anexos), sempre marcado **DRAFT** com a trava draft-first explícita: nada publicado, nenhum payload, nenhum formulário sem o "draft aprovado" do responsável.

Divisão de trabalho: esqueleto, timeline e fatos são **determinísticos, reproduzidos da entrada**; o modelo só redige a narrativa em JSON validado. Dado ausente vira **A confirmar**; horário citado na narrativa que não existe na timeline é sinalizado como possível invenção.

Eval sintético: **5/5 checagens** (7 seções, timeline verbatim, DRAFT marcado, ausentes como A confirmar, nenhum horário inventado), ~24 s por rascunho. Limite: a narrativa se repete entre seções — teto do modelo de 1.7B. Ele acelera a escrita; causa raiz continua sendo investigação humana.

## 8. Fase 4 — Eval fixo e baseline de regressão

Suíte versionada (`eval/casos-fixos.json` v1): 10 triagens × 3 pontos (schema + severidade + causa), post-mortem com 5 checagens, RAG top1 como linha de regressão. Baseline gravado; regressão sai com código 1 nomeando o modelo que caiu.

| Modelo | Triagem | Schema | Sev. | Causa | Post-mortem | `agente/postmortem.py` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Qwen3-1.7B** | 30/30 | 10/10 | 10/10 | 10/10 | 5/5 | **35/35** | 6,7 |
| Llama-3.2-3B | 29/30 | 10/10 | 9/10 | 10/10 | 5/5 | **34/35** | 11,8 |
| Qwen3-0.6B Q4_K_M | 28/30 | 10/10 | 9/10 | 9/10 | 5/5 | **33/35** | 3,9 |
| Qwen2.5-1.5B | 27/30 | 10/10 | 8/10 | 9/10 | 5/5 | **32/35** | 8,7 |

A escolha do padrão se confirmou pela suíte, não só pela Fase 0. Schema 10/10 e post-mortem 5/5 em todos os candidatos mostram que a estrutura determinística segura qualquer modelo — a diferença está em severidade e causa. A suíte levou 10m44; o gargalo é a troca dinâmica chat↔embedding a cada caso.

## 9. Análise complementar — rodaria num host antigo sem AVX2?

Um host antigo disponível no laboratório (dual Xeon X5660, Westmere, **sem AVX2**, 251 GiB RAM) estava desligado; a análise foi feita sem conexão, por estimativa a partir das medições.

O BeeBit não tem backend SSE: sem AVX2 ele cai no fallback escalar (prefill ~15× mais lento; risco de SIGILL se o binário foi compilado acima do baseline). Estimativas para triagem de ~300 tokens de entrada e ~80 de saída:

| Cenário no host sem AVX2 | Tempo/triagem estimado | Veredito |
|---|---:|---|
| BeeBit 1.7B (escalar) | ~65–130 s | Só batch/assíncrono |
| llama.cpp SSE4.2, 1.7B | ~30 s | Melhor rota no host |
| llama.cpp SSE4.2, 0.6B | ~10 s | Viável |
| VM x86_64 atual (medido) | ~4–7 s | Referência |

RAM não é gargalo em nenhum cenário; o gargalo é ISA/compute. Energia e contenção não justificam manter o host ligado por este lab — a PoC fica na VM x86_64. Se esse host voltar por outro motivo, a configuração certa nele é llama.cpp com kernels SSE4.2, cuja API OpenAI-compatível troca de endpoint com ajuste mínimo no agente.

## 10. Custos e operação

- **Custo por token: zero.** Custo marginal é o da VM já existente e ~11 GB de modelos em disco.
- **Latência típica:** triagem 4–7 s, Q&A de runbook poucos segundos, rascunho de post-mortem ~12–24 s.
- **Memória:** ~1,4 GB RSS servindo o modelo padrão.
- **Superfície de risco:** processo efêmero em loopback, sem credencial, sem acesso a produção, sem escrita fora do diretório do lab. O servidor é encerrado ao fim de cada comando.
- **Licenças:** os artefatos deste repositório são MIT. O BeeBit é um projeto de terceiros sob AGPL-3.0 (com CLA e licença comercial) e **não é redistribuído aqui**; modelos Qwen3/Qwen3-Embedding são Apache-2.0 e também não são redistribuídos (download pelos scripts, com SHA-256). Uso interno em lab não esbarra na AGPL; distribuição/embedding em produto exigiria avaliar a licença comercial do motor.

## 11. Limites e riscos

1. **Corpus e casos sintéticos.** Os 8 runbooks e os alertas de eval são exemplos escritos para a PoC. Qualidade com runbooks reais, alertas reais e ruído real ainda não foi medida.
2. **Nota automática é grossa.** Schema/severidade/termo de causa não medem qualidade fina de narrativa nem correção profunda de diagnóstico. Diferença de 1–2 pontos não decide troca de modelo.
3. **Guardrail de prompt não é garantia.** O modelo já sugeriu mutação apesar da instrução contrária. A contenção real é arquitetural: sem ferramenta de escrita, ele não executa nada.
4. **Modelo pequeno erra paráfrase e contexto.** Alerta vago, metáfora ("coletor de lixo") e empate semântico entre runbooks são falhas observadas, não hipotéticas.
5. **BeeBit é projeto jovem** (criado em 16/12/2026, poucos dias antes da PoC). Zero dependências e fonte auditável mitigam, mas maturidade, manutenção e segurança de longo prazo são incógnitas. A API OpenAI-compatível reduz o custo de trocar de motor (llama.cpp/Ollama).
6. **Troca dinâmica de modelo é lenta** (~10 s/caso na suíte) porque recarrega pesos entre chat e embedding no mesmo servidor.

## 12. Conclusão e próximos passos

A PoC respondeu à pergunta: **sim, um agente SRE somente leitura com modelo de 1.7B local é útil** para triagem estruturada, recuperação de runbook com citação e rascunho de post-mortem, com latência de segundos, custo marginal zero e nenhum dado saindo da máquina — desde que o desenho assuma a fronteira do modelo pequeno (orquestração determinística, schema validado, humano decidindo).

Próximos passos possíveis, cada um com critério de aceite próprio:

1. **Corpus real:** substituir os runbooks de exemplo pelos reais e remediar o RAG; expandir a suíte fixa com alertas reais anonimizados.
2. **Fonte real somente leitura:** ligar uma fonte de alertas/logs real em modo leitura, com allowlist e registro de auditoria, medindo precisão de severidade contra o desfecho humano.
3. **Otimização:** servidor de embedding em porta separada ou cache de vetores, eliminando a troca de modelo por caso.
4. **Endurecimento para uso contínuo:** serviço supervisionado com `--api-key`, limites de recurso, logs de auditoria das classificações e revisão periódica do baseline — só se o uso real justificar sair do lab.

---

### Anexo — artefatos da PoC

| Artefato | Onde |
|---|---|
| Agente (triagem + Q&A) | `agente/agente.py` |
| RAG de runbooks | `agente/rag.py` + `runbooks-exemplo/` |
| Post-mortem | `agente/postmortem.py` |
| Eval fixo + baseline | `eval/eval_fixo.py`, `eval/baseline.json` |
| Resultados por fase | `eval/resultados/fase{0,1,2,3,4}-*` |
| Documentação | `docs/` |
| Motor e modelos | upstream do BeeBit + `scripts/baixar-modelos.sh` (nada redistribuído) |
