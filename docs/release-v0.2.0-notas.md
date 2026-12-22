# Notas de release — v0.2.0 (preparadas, não publicar sem gate)

## beebit-sre-agent v0.2.0 — base segura, especialistas somente leitura e eval no CI

A v2 evolui a PoC de agente SRE local (BeeBit/GGUF em CPU, sem
custo por token) para uma base segura e extensível de investigação
assistida de incidentes, com cada fase aceita por número medido —
não por impressão.

### Destaques

- **Base segura**: sanitização anti-injection, mascaramento de
  segredos, piso determinístico de severidade, allowlist
  executável e trilha de auditoria. O modelo propõe; o código
  dispõe.
- **Modelos residentes** em loopback (chat, embedding e modelo de
  escalonamento), sem recarga por troca de modelo: triagem com
  RAG 14,87 → 5,17 s/caso.
- **DBA Agent e OS Admin Agent somente leitura** sobre fixtures
  sintéticas, com catálogos de consultas/coletas aprovadas,
  timeout no código, recusa de 100% fora da allowlist e interface
  sem verbo de escrita.
- **Loop integrado**: roteamento determinístico por sinais
  (precisão/revocação 1,0 no gabarito), evidência citada no RCA e
  relatório no schema de 9 seções do template de investigação.
- **Escalonamento 1.7B → 4B** com gatilhos determinísticos
  auditados e fallback marcado: eval difícil 49/60 → 55/60, host
  28/30 → 30/30.
- **Fonte de alertas somente leitura plugável** com dedup por
  janela e equivalência medida fonte × direto (9/9).
- **Eval no CI**: suíte offline completa e eval determinístico
  como gate de PR; eval com modelo real manual/agendado, fora do
  caminho crítico.

### Números (medição local, residentes em loopback)

Eval v1 34/35 (variância conhecida) · v2 difícil 55/60 com
escalonamento · banco 21/21 · host 30/30 · loop 30/30 · fonte
9/9 · suíte offline 148/148 ao fim da Fase G. Detalhes e
ressalvas históricas em `CHANGELOG.md` e `docs/eval-fase-*.md`.

### Limites

Fixtures sintéticas provam contrato e contenção, não diagnóstico
em produção. Nenhum conector real, credencial ou ferramenta de
escrita neste repositório; adaptador real é implantação de quem
usa, fora daqui. Base de estudo e piloto assistido com humano
decidindo — não é produto de plantão.
