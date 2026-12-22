# Eval da Fase H — eval no CI e release v0.2.0

Registro da fase que transforma o método das Fases A–G (eval com
gabarito, número medido, ressalva registrada) em trava automática.

## O que o CI roda de fato

**Job padrão** (`.github/workflows/ci.yml`, push/PR na `main`,
permissões mínimas `contents: read`, actions pinadas por SHA,
orçamento < 5 min, zero download de modelo):

| Verificação | O que prova |
|---|---|
| Suíte offline completa, matriz Python 3.11/3.12/3.13 | Contrato e contenção das Fases A–G (recusas de allowlist, somente-leitura, dedup, degradação) sem dependência acidental de versão |
| `compileall` + `bash -n scripts/*.sh` | Sintaxe de todo Python e shell do repo |
| `eval/validar_artefatos.py` | JSONs do eval e catálogo da allowlist parseiam e têm os campos obrigatórios |
| Varredura genérica de segredo | Sem PEM/AKIA/Bearer longo no repo (padrões públicos; sanitização de conteúdo segue sendo o grep local pré-push) |
| `eval/eval_offline.py` | Injection neutralizado com piso do gabarito (5/5), roteamento DBA/OS igual ao gabarito (10/10) e catálogo somente-leitura carregando — contra `eval/limiares-ci.json` |

**Job com modelo real** (`.github/workflows/eval-modelo.yml`,
`workflow_dispatch` + semanal, nunca bloqueia PR): baixa os
modelos do caminho padrão com SHA-256 conferido (cache por
checksum, conferência mesmo com cache quente), sobe os residentes
em loopback, roda os evals completos e publica o placar como
artefato, comparado aos limiares com tolerância de variância
declarada em `eval/limiares-ci.json`.

## O que fica fora do CI padrão, e por quê

- **Qualidade do LLM** (v1 34/35, v2 55/60 com escalonamento,
  banco 21/21, host 30/30, loop 30/30, fonte 9/9): exige modelo
  real; CI com LLM a cada PR é lento e flaky. Fica no job
  manual/agendado e nas medições locais registradas em
  `docs/eval-fase-*.md`. O job padrão **não** promete o que não
  mede.
- **Regressões plantadas** (piso removido, consulta fora da
  allowlist liberada, coleta mutável exposta): prova de que o
  gate morde, executada em branches descartáveis após o push
  desta fase, com links das execuções registrados aqui. Não são
  commitadas na `main`.
- **SBOM/assinatura e publicação de pacote**: fora do repo
  público de estudo (frente do fork interno do motor).

## Estado desta entrega

Preparado para revisão: workflows, eval offline, limiares,
validador, `CHANGELOG.md` e notas de release da v0.2.0. Tag e
GitHub Release **não** são criadas nesta etapa — publicação tem
gate próprio, depois do push e do CI verde na `main`. A v2 só é
declarada fechada com A–G aceitas pelos critérios medidos; fase
reprovada não entra na tag disfarçada.
