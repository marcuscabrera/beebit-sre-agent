# Changelog

Formato [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Cada entrada traz o número medido que aceitou a fase; o registro
completo fica em `docs/eval-fase-*.md`. Ressalvas históricas são
registradas, não reescritas.

## [0.2.0] - 2026-12-22

Fecha a v2 do roadmap (`docs/roadmap-v2.md`): base segura,
especialistas somente leitura sobre fixtures, loop integrado,
escalonamento, fonte de alertas plugável e regressão automática
no CI. Nenhuma ferramenta de escrita, nenhum dado real, nenhum
conector real neste repositório.

### Adicionado

- **Fase A — base segura**: sanitização anti-injection,
  mascaramento de segredos, piso determinístico de severidade,
  allowlist executável e trilha de auditoria. Aceita com ressalva:
  eval v2 **49/60** (critério ≥ 50/60), injection neutralizado
  3/3 nos dois casos. Ver `docs/eval-fase-a.md`.
- **Fase B — modelos residentes**: chat e embedding em processos
  separados em loopback. Triagem com RAG 14,87 → **5,17 s/caso**
  (mediana), RAG ampliado 24/24. Ver `docs/modelos-residentes.md`.
- **Fase C — DBA Agent somente leitura** (fixtures sintéticas
  PostgreSQL/MSSQL, catálogo de consultas aprovadas): eval de
  banco **21/21**, recusa de 100% fora da allowlist com auditoria.
  Ver `docs/eval-fase-c.md`.
- **Fase D — OS Admin Agent somente leitura** (fixtures
  Linux/Windows, interface sem verbo mutável): eval de host
  **28/30** com ressalva registrada (autenticação em massa 1/3 no
  modelo pequeno). Ver `docs/eval-fase-d.md`.
- **Fase E — integração ao loop**: roteamento determinístico por
  sinais (precisão/revocação **1,0**), evidência consolidada e
  citada, relatório no schema de 9 seções, A/B com especialista
  melhorando causa/ação em **5/5**. Ver `docs/eval-fase-e.md`.
- **Fase F — escalonamento 1.7B → 4B** com gatilhos
  determinísticos auditados e fallback marcado: eval v2
  49/60 → **55/60**, host 28/30 → **30/30**; as ressalvas das
  Fases A e D fecharam nesta medição. Ver `docs/eval-fase-f.md`.
- **Fase G — fonte de alertas somente leitura plugável**: schema
  normalizado, dedup por janela, interface sem verbo de escrita;
  gabarito **9/9** com equivalência fonte × direto e auditoria de
  100% das decisões. Ver `docs/eval-fase-g.md`.
- **Fase H — eval no CI**: workflow padrão (suíte offline
  completa na matriz Python 3.11–3.13, validação de JSONs,
  varredura genérica de segredo, eval determinístico offline
  contra limiares versionados) e workflow manual/agendado de eval
  completo com modelo real, fora do caminho de PR. Ver
  `docs/eval-fase-h.md`.

### Números finais da v2 (medição local, residentes em loopback)

| Conjunto | Resultado |
|---|---:|
| Eval v1 | 34/35 (variância conhecida) |
| Eval v2 difícil, com escalonamento | 55/60 |
| Banco (DBA) | 21/21 |
| Host (OS Admin) | 30/30 |
| Loop (roteamento + RCA) | 30/30 |
| Fonte de alertas | 9/9 |
| Suíte offline | 148/148 ao fim da Fase G |

### Limites honestos

- Fixtures sintéticas provam contrato, contenção e comportamento
  sobre evidência fabricada — não provam qualidade diagnóstica em
  banco/host reais. Adaptador real é implantação fora deste repo.
- O CI padrão prova contenção e determinismo sem modelo; qualidade
  de LLM só é medida no eval completo com modelo real.
- Continua sendo base de estudo e piloto assistido com humano
  decidindo — não é produto de plantão. RBAC formal, aprovação
  registrada e correlação avançada são v3+.

## [0.1.0] - 2026-12-20

PoC inicial: triagem JSON estruturada, RAG de runbooks com
citação, rascunho de post-mortem draft-first e eval fixo com
gabarito (35/35 no v1; empate 50/60 no v2 difícil entre 1.7B e
4B), modelos GGUF locais em CPU via BeeBit, sem custo por token.
