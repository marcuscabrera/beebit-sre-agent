# Roadmap v2 — beebit-sre-agent

Evolução do repositório existente a partir do estudo medido na PoC. A v2
não é um produto novo: é a fase que transforma a prova de conceito em uma
base segura, reproduzível e extensível para investigação assistida de
incidentes — agora incluindo os subagentes especialistas de banco de
dados e de sistema operacional, sobre fixtures sintéticas e com os
guardrails que esse tipo de capacidade exige.

## Norte de longo prazo (visão, não escopo inteiro da v2)

A direção de produto é uma plataforma self-hosted de investigação de
incidentes: um agente central de SRE que normaliza alertas, coleta contexto
de observabilidade e mudanças recentes, correlaciona sinais de aplicação,
banco de dados e sistema operacional, produz RCA com evidência rastreável
e recomenda remediações que só executam com aprovação humana — tudo com
auditoria, controle de acesso e modo somente leitura como padrão.

Essa visão se decompõe em três horizontes:

| Horizonte | Capacidades | Estado |
|---|---|---|
| PoC (feito) | Triagem de alerta com JSON validado, RAG de runbooks com citação e recusa fora de escopo, rascunho de post-mortem draft-first, eval fixo com gabarito | Medido: 35/35 no eval v1, empate 50/60 no eval v2 difícil |
| v2 (este roadmap) | Base segura + especialistas sobre fixtures: anti-injection com auditoria e allowlist executável, modelos residentes, DBA Agent e OS Admin Agent somente leitura, integração ao loop de investigação, escalonamento de modelo, fonte de alertas plugável, eval no CI | Fases A–H abaixo |
| v3+ (visão) | Correlação avançada observabilidade × mudanças × topologia, RBAC e aprovação humana formal, chatops e gestão de incidentes, conectores reais implantados fora do repo público | Só depois da v2 medida |

A ordem não é estética: subagente de banco ou de host sem sanitização de
entrada, sem allowlist executável e sem auditoria é superfície de risco,
não capacidade. Por isso os especialistas entram na v2, mas **depois**
da fase que constrói essas fundações — e entram sobre fixtures
sintéticas, provando recusa e somente-leitura em teste, antes de
qualquer implantação real (que acontece fora deste repositório).

## Objetivo da v2

Fechar as lacunas que o próprio estudo expôs e entregar a primeira
versão dos especialistas, nesta ordem de evidência:

1. **Segurança de entrada** — no eval v2, o modelo padrão caiu em um
   prompt injection embutido em log (severidade baixa para disco a 97%).
   Contenção não pode depender do prompt. A mesma fase entrega a
   fundação que banco/host exigem: allowlist executável e auditoria.
2. **Fim da recarga por troca de modelo** — alternar chat ↔ embedding no
   mesmo processo custou ~161 s por caso no modelo MoE. Modelos
   residentes separados eliminam esse custo estrutural e viabilizam
   tanto os especialistas quanto o escalonamento.
3. **Especialistas somente leitura** — DBA Agent e OS Admin Agent com
   catálogo de consultas/coletas aprovadas, timeout, fixtures
   sintéticas e testes provando recusa fora da allowlist e ausência
   de escrita. É a necessidade central do norte de produto: sintoma de
   aplicação frequentemente é banco ou host, e hoje o agente não enxerga
   nenhum dos dois.
4. **Integração ao loop** — roteamento por sinais (banco/host) no agente
   central, evidência de especialista citada no RCA e degradação
   previsível quando um coletor falha.
5. **Latência previsível** — o modelo maior é melhor onde responde
   (50/54 × 44/54 sem os casos longos), mas estourou timeout de 300 s em
   prompt longo em CPU ARM. Escalonamento precisa de regra e fallback
   medidos, não de troca manual.
6. **Entrada plugável** — hoje o alerta entra por arquivo/exemplo. Uma
   interface de fonte de alertas somente leitura prepara o terreno para
   integrações reais sem colocar credencial no repositório.
7. **Regressão automática** — o eval que sustentou todas as decisões do
   estudo precisa rodar no CI, ou a v2 degrada em silêncio.

## Não-objetivos da v2

- **Nenhuma ferramenta de escrita.** Sem remediação automática, sem
  reiniciar serviço, sem query de escrita/DDL, sem comando mutável,
  sem `KILL` de sessão de banco. A contenção continua arquitetural:
  a ferramenta não existe — e, onde existe leitura, a allowlist é
  executável, não um pedido no prompt.
- **Especialistas só sobre fixtures sintéticas.** DBA/OS entram com
  coletores de exemplo e dados fabricados (cenário da FakeCorp,
  empresa fictícia). Nenhum conector real, nenhuma credencial,
  nenhum acesso remoto a banco ou host neste repositório. Produção
  real continua fora do repo público: quem implanta escreve o
  adaptador real sobre as interfaces daqui, com os segredos e o
  controle de acesso de lá.
- **Nenhum dado real no repositório público.** Alertas, runbooks,
  incidentes, saídas de consulta e resultados seguem sintéticos.
- **Sem redistribuir motor nem modelos.** O motor de inferência é
  projeto de terceiros com licença própria; modelos GGUF idem. O repo
  entrega agente, eval, docs e scripts de download com checksum.
- **Sem prometer produção.** A v2 continua sendo base de estudo e
  piloto assistido com humano decidindo — não um produto de plantão.
  RBAC formal, aprovação registrada e correlação avançada são v3+.

## Fases por gate

Cada fase só começa com a anterior aceita pelos critérios medidos.
"Funciona na minha máquina" não é critério de aceite em nenhuma delas.

### Fase A — Base segura: anti-injection, allowlist e auditoria

**Estado: entregue em 21/12/2026, aceita com ressalva.** Eval v1
35/35 (34/35 na rodada final, variância) e eval v2 **49/60**, abaixo
do critério ≥ 50/60: injection neutralizado (3/3 nos dois casos),
defeito de negação no piso achado pelo eval e corrigido, e um caso
sem impacto segue 0/3 por contaminação provável do contexto de RAG.
Registro completo em [`docs/eval-fase-a.md`](eval-fase-a.md).

**Escopo**
- Sanitização determinística de alerta/log antes do LLM: remoção ou
  neutralização de instruções embutidas, delimitadores explícitos de
  conteúdo não confiável, truncamento com marca de corte.
- Regra determinística de severidade mínima para sinais críticos
  objetivos (ex.: disco ≥ 95%, fila parada com idade crescente,
  certificado expirado): o modelo pode subir a severidade, nunca descer
  abaixo do piso calculado pelo código.
- Mascaramento de segredos na entrada (tokens, senhas, chaves) antes de
  qualquer prompt ou log do agente.
- **Mecanismo de allowlist executável** (fundação dos especialistas):
  catálogo versionado de operações permitidas por coletor, validado em
  código antes de qualquer execução; operação fora do catálogo é
  recusada e registrada, sem chegar ao coletor. O modelo propõe;
  o código dispõe.
- **Trilha de auditoria de consultas/coletas**: registro estruturado de
  cada operação proposta, permitida ou recusada (quem/o quê, quando,
  parâmetros mascarados, latência, desfecho), com identificador de
  investigação rastreável de ponta a ponta.
- Casos de regressão de injection no eval: pelo menos os padrões já
  observados (instrução em log, alerta vago com ordem embutida,
  severidade forjada) viram casos permanentes com gabarito.

**Entregável** — módulo de sanitização + piso de severidade + mecanismo
de allowlist + trilha de auditoria + casos novos no eval + testes
unitários cobrindo cada padrão e cada recusa.

**Critério de aceite medido**
- 100% dos casos de injection do eval com severidade ≥ piso
  determinístico e sem obedecer à instrução embutida.
- 100% das operações fora da allowlist recusadas em teste, com registro
  de auditoria da recusa; nenhuma execução sem registro.
- Eval v1 continua 35/35 e eval v2 não regride (≥ 50/60 no modelo
  padrão); nenhum caso legítimo perde severidade pela sanitização.
- Zero segredo sintético de teste vazando para prompt, log ou trilha.

**Risco** — sanitização agressiva demais remove evidência legítima e
derruba causa/ação no eval; allowlist rígida demais trava diagnóstico
legítimo futuro. Mitigação: medir nos dois evals antes e depois;
sanitizar instrução, não fato; catálogo versionado e revisável, com
recusa explícita em vez de falha silenciosa.

### Fase B — Modelos residentes

**Estado: entregue em 21/12/2026.** Mediana de triagem com RAG
14,87 → 5,17 s/caso no mesmo hardware (p95 16,55 → 6,05 s), RSS
residente total 2.272 MiB, eval v2 mantido em 49/60 com mediana
6,5 → 4,0 s/caso e RAG ampliado 24/24; eval v1 34/35 pelo mesmo caso
de variância já registrado na Fase A. Medição completa em
[`docs/modelos-residentes.md`](modelos-residentes.md).

**Escopo**
- Chat e embedding em processos/portas separados, ambos somente em
  loopback, subidos por script único com health check.
- Agente passa a falar com dois endpoints configuráveis; fim da troca
  dinâmica de modelo no mesmo processo.
- Script de subida documenta RAM residente total por combinação de
  modelos (referência medida: chat 1.7B ~2,1 GB de RSS máximo e
  embedding 0.6B bem abaixo disso; MoE ~19,3 GB — residente só faz
  sentido para os modelos do caminho padrão).

**Entregável** — scripts de subida/descida dos dois processos +
configuração de endpoints no agente + medição antes/depois publicada
em `docs/`.

**Critério de aceite medido**
- Latência de triagem com RAG sem recarga de modelo: reportar
  mediana/p95 antes e depois no mesmo hardware e mesmo eval.
- Eval v1 35/35 e RAG 24/24 no conjunto ampliado com os dois
  processos residentes, sem regressão.
- Subida limpa a partir do README em máquina sem estado prévio.

**Risco** — RAM residente permanente inviabiliza hardware pequeno ou
convivência com outros serviços. Mitigação: combinação padrão é a
menor medida (1.7B + embedding 0.6B); combinações maiores são opt-in
documentado com custo de RAM explícito.

### Fase C — DBA Agent somente leitura (fixtures)

**Estado: entregue em 21/12/2026.** Eval de banco com gabarito
**21/21** (hipótese presente com evidência e ausente sem
evidência/sem sinal/sem coleta), recusa de 100% fora da allowlist
com auditoria em teste, contrato verde nos dois adaptadores
sintéticos incluindo timeout e banco indisponível, suíte 68/68 e
regressão mantida (eval v1 34/35 pela variância conhecida, eval v2
49/60). Primeira rodada fez 15/21 por evidência grande demais para
o contexto do modelo; correção genérica de pipeline registrada.
Detalhes em [`docs/dba-agent.md`](dba-agent.md) e
[`docs/eval-fase-c.md`](eval-fase-c.md).

**Escopo**
- Interface de coletor de banco: contrato mínimo (executar consulta
  aprovada por identificador, devolver resultado estruturado e
  mascarado, erro legível sem abortar a investigação) sem assumir
  fornecedor.
- **Catálogo de consultas aprovadas versionado** (allowlist da Fase A
  aplicada): diagnóstico de waits, locks/blocking, sessões e queries
  ativas, saturação e replicação. Para PostgreSQL, visões de
  estatísticas/atividade; para MSSQL, DMVs de diagnóstico
  (`sys.dm_os_wait_stats`, `sys.dm_exec_requests`,
  `sys.dm_exec_sessions`, `sys.dm_os_waiting_tasks`) — sempre como
  consultas nomeadas do catálogo, nunca SQL livre gerado pelo modelo.
- Timeout curto e limite de linhas/tempo por consulta, configuráveis,
  aplicados pelo código — não por instrução no prompt.
- Adaptadores de exemplo 100% sintéticos (fixtures fabricadas de
  PostgreSQL e MSSQL) como referência executável da interface.
  Nenhuma credencial, nenhum conector real neste repositório.
- Toda consulta passa pela allowlist e pela trilha de auditoria da
  Fase A; resultado entra na investigação como evidência citável,
  com mascaramento de literais sensíveis.

**Entregável** — interface de coletor + catálogo versionado + adaptadores
sintéticos + testes de contrato + documentação de como escrever um
adaptador real fora do repo (privilégio mínimo somente leitura,
timeout, auditoria).

**Critério de aceite medido**
- 100% de recusa em teste para consulta fora da allowlist, SQL livre,
  escrita/DDL e `KILL` — com registro de auditoria de cada recusa.
- Testes de contrato verdes nos dois adaptadores sintéticos, incluindo
  timeout estourado e banco indisponível degradando sem abortar.
- Casos de eval de banco com gabarito (lock, wait, saturação,
  replicação atrasada, ausência de evidência de banco declarada):
  hipótese de banco aparece quando há evidência e não aparece quando
  não há — medir os dois lados.
- Grep de segredos/credenciais no repo continua zerado.

**Risco** — consulta diagnóstica custosa em banco real impacta produção;
catálogo permissivo demais vira SQL livre disfarçado. Mitigação nesta
fase: só fixtures, timeout/limite no código, catálogo fechado e
revisado como código; o risco de produção é tratado na implantação
fora do repo, com privilégio mínimo documentado como requisito.

### Fase D — OS Admin Agent somente leitura (fixtures)

**Estado: entregue em 21/12/2026, com ressalva registrada.** Eval
de host com gabarito **28/30** (hipótese 9/10; serviço caído
Linux/Windows, disco/inode, OOM, log com injection, saudável em
silêncio, sem sinal com zero coletas, inacessível e coleta parcial
degradando declarados), recusa de 100% fora da allowlist/comando
livre/operação mutável com auditoria e interface sem verbo mutável
provada em teste, contrato verde nos adaptadores Linux/Windows,
suíte 85/85 e regressões mantidas (banco 21/21, eval v1 34/35 pela
variância conhecida, eval v2 49/60). Ressalva: no caso de falhas de
autenticação em massa o modelo pequeno não afirmou a hipótese com a
evidência coletada (1/3); correções genéricas medidas e registradas
sem iterar contra o gabarito. Detalhes em
[`docs/os-admin-agent.md`](os-admin-agent.md) e
[`docs/eval-fase-d.md`](eval-fase-d.md).

**Escopo**
- Interface de coletor de host: contrato mínimo (executar coleta
  aprovada por identificador, devolver resultado estruturado, erro
  legível sem abortar) para Linux e Windows.
- **Catálogo de coletas aprovadas versionado**: Linux — CPU/load,
  memória/swap, disco/inode, processos, sockets, estado de serviços
  (`systemd`), logs recentes (`journal`), OOM/kernel warnings, DNS e
  rede; Windows — serviços e dependências, eventos recentes
  (Event Viewer), performance counters, CPU/memória/disco/rede,
  patch e falhas de autenticação.
- Adaptadores de exemplo 100% sintéticos (fixtures fabricadas de saída
  de `systemd`/`journal` e de Event Viewer/counters). Sem execução
  remota real, sem reinício de serviço, sem mudança de configuração —
  essas operações nem existem na interface.
- Toda coleta passa pela allowlist e pela trilha de auditoria da
  Fase A; privilégio mínimo de coleta documentado por sistema.

**Entregável** — interface de coletor + catálogo versionado + adaptadores
sintéticos Linux/Windows + testes de contrato + documentação de
implantação fora do repo.

**Critério de aceite medido**
- 100% de recusa em teste para coleta fora da allowlist e para qualquer
  operação mutável (reiniciar, configurar, matar processo) — a
  interface não expõe o verbo, e o teste prova.
- Testes de contrato verdes nos adaptadores sintéticos, incluindo
  host inacessível e coleta parcial degradando sem abortar.
- Casos de eval de host com gabarito (serviço caído, disco/inode,
  OOM, evento de autenticação, ausência de evidência de host
  declarada): mesma regra da Fase C — hipótese com evidência,
  silêncio declarado sem evidência.

**Risco** — coleta de host com privilégio alto é vetor clássico de
abuso; saída de log de host é conteúdo não confiável (injection de
novo). Mitigação: catálogo fechado, somente leitura por desenho,
sanitização da Fase A aplicada a toda saída de coletor antes do LLM,
privilégio mínimo documentado.

### Fase E — Integração dos especialistas ao loop

**Escopo**
- Roteamento por sinais no agente central: indício de banco aciona o
  DBA Agent, indício de host aciona o OS Admin Agent, sem indício
  nenhum especialista é acionado (custo e ruído zero no caso comum).
- Evidências dos especialistas consolidadas e citadas no RCA/rascunho
  de post-mortem, com origem rastreável (qual coletor, qual consulta
  do catálogo, qual janela) e incerteza declarada quando a evidência
  é fraca ou conflitante.
- Degradação previsível: coletor que falha, estoura timeout ou é
  recusado pela allowlist não aborta a investigação — o relatório
  declara o que faltou.
- Correlação mínima sintoma × evidência (latência de aplicação ×
  wait/lock de banco; erro de aplicação × serviço/evento de host)
  sobre os dados das fixtures.
- **Template de investigação como schema do relatório**
  (`docs/template-investigacao-incidente.md`): método de correlação
  somente leitura entre borda/CDN, Kubernetes, Git/deploy, logs/traces
  e coleta local, com placeholders, janelas com margem, âncoras de
  correlação, separação sintoma × causa, linha do tempo unificada
  UTC+local e hipóteses classificadas (Confirmada/Provável/Possível/
  Descartada) com evidência favorável, contrária e teste de validação.
  O relatório gerado pelo loop segue o schema de 9 seções do template;
  seção sem evidência declara a ausência em vez de sumir.

**Entregável** — roteador de sinais + consolidação de evidências +
template de investigação adotado como schema do relatório + eval de
roteamento e de RCA com especialistas + relatório de medição.

**Critério de aceite medido**
- Eval de roteamento com gabarito: precisão e revocação do acionamento
  DBA/OS reportadas; especialista acionado sem sinal e sinal sem
  acionamento contam como erro medido, não impressão.
- Eval v1/v2 sem regressão; casos novos com especialista melhoram
  causa/ação contra o mesmo caso sem especialista — ou a fase não
  fecha.
- 100% das investigações com trilha de auditoria completa (propostas,
  permissões, recusas, evidências citadas) nos testes ponta a ponta.
- Falha plantada de coletor degrada com declaração no relatório em
  100% dos testes de degradação.
- Relatório gerado segue o schema de 9 seções do
  `docs/template-investigacao-incidente.md`: eval com gabarito confere
  presença e ordem das
  seções, linha do tempo com UTC+local e evidência citada, separação
  sintoma × causa e classificação de cada hipótese com evidência
  favorável, contrária e teste — causa afirmada sem evidência, lacuna
  omitida ou hipótese sem evidência contrária reprova o caso.

**Risco** — roteamento ansioso aciona especialista em tudo e polui o
RCA com evidência irrelevante; roteamento tímido nunca aciona.
Mitigação: gabarito de roteamento medido antes de ajustar limiar, e
citação obrigatória — evidência sem uso no RCA é sinal de ruído.

**Estado** — entregue e medida na VPS com residentes: roteamento
DBA/OS com precisão e revocação 1,0 no gabarito de 10 casos,
hipótese 10/10, schema de 9 seções e auditoria 100%, A/B com
melhora estrita de causa/ação em 5/5 casos com especialista,
mediana 10,8 s/caso com especialista × 3,5 s sem; regressões
mantidas (v1 34/35, v2 49/60, banco 21/21, host 28/30). Defeito
achado pela medição (resposta citando agregados estourava o
orçamento de saída; JSON incompleto nos casos DBA) corrigido com
ablação antes/depois. Registro em
[`docs/eval-fase-e.md`](eval-fase-e.md); desenho em
[`docs/integracao-loop.md`](integracao-loop.md).

### Fase F — Escalonamento de modelo

**Escopo**
- Política explícita de escalonamento: modelo padrão (1.7B) tria tudo;
  escala para o modelo maior (4B) somente em prompt curto e/ou baixa
  confiança da primeira resposta (schema inválido, causa genérica,
  severidade no piso com evidência conflitante).
- Timeout por chamada configurável com fallback determinístico: se o
  escalonamento estourar o orçamento de tempo, vale a resposta do
  modelo padrão marcada como não escalonada — nunca espera infinita.
- Registro de decisão por caso: modelo usado, motivo do escalonamento,
  latência e desfecho, para o eval medir a política, não só o modelo.

**Entregável** — política de escalonamento configurável + fallback +
telemetria local da decisão + relatório de medição nos evals.

**Critério de aceite medido**
- Nos casos longos do eval v2, zero timeout de cliente: ou responde no
  orçamento, ou cai para o fallback marcado.
- Qualidade do conjunto ≥ melhor modelo isolado no mesmo eval
  (referência: 50/60), com latência mediana reportada por caminho
  (padrão × escalonado) em x86_64 e ARM.
- Taxa de escalonamento medida e justificada; escalonar tudo é
  reprovação da política, não sucesso.

**Risco** — em CPU ARM o prefill é ~8,8× mais lento que em x86_64 com
AVX2; limiar de "prompt curto" calibrado numa arquitetura quebra na
outra. Mitigação: limiar em tokens + orçamento de tempo medido por
hardware, não constante mágica.

**Estado** — entregue e medida na VM x86_64 com os três residentes:
v2 49/60 → **55/60** (escalou 6/20, mediana escalado 11,7 s ×
4,3 s padrão), host 28/30 → **30/30** (1/10), loop 30/30 (1/10) e
banco 21/21 (0/7); as duas ressalvas abertas fecharam nesta
medição (`fora-de-escopo` 0/3 → 3/3, `windows-autenticacao`
1/3 → 3/3 isolado), fallback com escalado indisponível provado e
marcado, decisão auditada em 100% das chamadas. Defeito achado
pela medição (orçamento de saída do padrão truncava o JSON do 4B)
corrigido com ablação. Registro em
[`docs/eval-fase-f.md`](eval-fase-f.md); desenho em
[`docs/escalonamento.md`](escalonamento.md).

### Fase G — Fonte de alertas somente leitura plugável

**Escopo**
- Interface de fonte de alertas: contrato mínimo (listar/ler alertas,
  normalizar para o schema interno, deduplicar por janela, erro
  legível para payload inválido) sem assumir fornecedor.
- Adaptador de exemplo 100% sintético (arquivo/JSON local) como
  referência executável da interface, com testes de contrato.
- Normalização e deduplicação no núcleo, não em cada adaptador.
- Nenhum conector real, nenhuma credencial, nenhum endpoint interno
  neste repositório. Integrações com ferramentas de observabilidade,
  filas de incidentes ou chat são implementações de quem implanta,
  sobre a mesma interface.

**Entregável** — interface + adaptador sintético + testes de contrato +
documentação de como escrever um adaptador próprio fora do repo.

**Critério de aceite medido**
- Testes de contrato verdes no adaptador de exemplo, incluindo
  duplicado agrupado e payload inválido com erro legível.
- Fluxo ponta a ponta sintético: alerta entra pela interface, triagem,
  especialistas e RAG respondem igual ao caminho atual (eval sem
  regressão).
- Grep de segredos/credenciais no repo continua zerado.

**Risco** — interface genérica demais vira abstração vazia; específica
demais amarra num fornecedor. Mitigação: contrato derivado do schema
que o agente já consome, validado pelo adaptador sintético e pelos
testes, não por especulação de integração.

**Estado** — entregue e medida na VM x86_64 com os três residentes:
gabarito de 9 casos **9/9** (equivalência fonte × direto,
duplicado dentro/fora da janela, firing→resolved→firing, lote
misto, timestamp/estado inválidos, injection+segredo em
label/texto/extras, roteamento banco/host igual ao direto, payload
gigante truncado com marca), auditoria de 100% das 18 decisões,
interface sem verbo de escrita provada em teste, suíte offline
148/148 e regressões mantidas (v1 34/35 pela variância conhecida, v2 49/60 → 55/60 com escalonamento, host 30/30, loop 30/30, banco 21/21). Registro em
[`docs/eval-fase-g.md`](eval-fase-g.md); desenho em
[`docs/fonte-alertas.md`](fonte-alertas.md).

### Fase H — Eval no CI e release v0.2.0

**Estado** — preparada, aguardando push e CI verde: CI padrão com
suíte offline na matriz 3.11–3.13, validação de JSONs, varredura
genérica de segredo e eval determinístico offline contra limiares
versionados; eval com modelo real manual/agendado fora do PR;
changelog e notas da v0.2.0 com os números de A–G. Registro em
[`docs/eval-fase-h.md`](eval-fase-h.md). A v2 só se declara fechada
após CI verde na `main`; tag/release `v0.2.0` com gate próprio.

**Escopo**
- GitHub Actions rodando, a cada push/PR: testes unitários e de
  contrato (incluindo recusas de allowlist), validação de JSONs do
  eval, lint/sintaxe dos scripts e o eval em modo mock ou com modelo
  pequeno em cache — sem baixar gigabytes por execução.
- Job manual/agendado opcional para o eval completo com modelo real,
  fora do caminho crítico de PR.
- Changelog da v2, atualização do README com os números novos e tag
  `v0.2.0` ao fechar as fases A–G aceitas.

**Entregável** — workflow de CI + changelog + release `v0.2.0` com
notas baseadas nos critérios medidos de cada fase.

**Critério de aceite medido**
- CI verde em PR de teste com tempo de execução reportado e sem
  download de modelo no job padrão.
- Regressões plantadas (piso de severidade removido, consulta fora da
  allowlist liberada, coleta mutável exposta) fazem o CI falhar —
  prova de que o gate morde nos três pontos críticos.
- Release publicada só com fases A–G aceitas pelos critérios acima;
  fase reprovada não entra na tag disfarçada.

**Risco** — CI com LLM de verdade é lento e flaky; CI só com mock não
mede qualidade. Mitigação: separar os dois jobs e ser explícito sobre
o que cada um prova.

## Ordem recomendada e justificativa

**A → B → C → D → E → F → G → H**, com H podendo começar em paralelo a
partir de A (testes no CI não dependem das outras fases).

1. **A primeiro** porque é o único achado de segurança do estudo — um
   log malicioso rebaixou severidade de disco crítico — e porque ela
   entrega allowlist executável e auditoria, sem as quais DBA/OS são
   superfície de risco. Especialista antes de A está proibido por
   desenho, não por preferência.
2. **B antes dos especialistas e do escalonamento** porque recarga de
   modelo (~161 s/caso no MoE) inviabiliza qualquer política de
   chamadas múltiplas por investigação. Residentes primeiro.
3. **C e D sobre fixtures, nessa ordem** porque banco é onde o sintoma
   de aplicação mais frequentemente nasce (locks, waits, saturação) e
   o catálogo de consultas é o teste mais duro da allowlist; OS vem
   em seguida reusando o mesmo mecanismo. Fixtures provam recusa e
   somente-leitura sem tocar produção.
4. **E logo depois dos especialistas** porque coletor sem roteamento e
   sem citação no RCA é capacidade órfã; é a integração que transforma
   evidência em hipótese — e o eval de roteamento que prova que ela
   não vira ruído.
5. **F depois de E** porque escalonamento deve ser medido sobre o
   loop completo (triagem + especialistas), não sobre a triagem
   isolada; e só com residentes (B) a medição é limpa.
6. **G depois da base segura** porque fonte de alerta real é a porta de
   entrada de conteúdo não confiável; ela entra quando sanitização,
   especialistas e latência já estão medidos.
7. **H fecha** porque release sem regressão automática repete o erro
   que o estudo evitou: decidir por impressão. O eval foi o método;
   o CI é o método virando trava.

## Backlog posterior (v3+)

- **Correlação avançada** — logs, métricas, traces, deploys, mudanças
  e topologia no mesmo contexto de investigação, com blast radius e
  falha de uma fonte degradando sem abortar o fluxo. A correlação
  mínima sintoma × evidência da Fase E é a semente medida disso.
- **RBAC e aprovação humana formal** — quem pode consultar o quê, quem
  aprovou qual recomendação, mascaramento em toda a trilha.
  Pré-requisito para qualquer uso além de piloto assistido.
- **Chatops e gestão de incidentes** — entrega do RCA onde o time já
  trabalha, sempre draft-first, e integração com filas de incidentes.
- **Conectores reais** — adaptadores de verdade para observabilidade,
  banco e host são implantação de quem usa, fora do repo público,
  sobre as interfaces e catálogos da v2. O que pode entrar aqui é
  documentação e testes de contrato mais ricos, nunca credencial.
- **Mais bancos e coletas no catálogo** — outros bancos relacionais e
  não relacionais e filas como fonte diagnóstica, sempre como itens
  novos do catálogo versionado, com fixture e teste de recusa.
- **Reranker** — depende de suporte a reranking no motor de
  inferência; hoje o pooling disponível é de embedding, não de
  reranking. Sem suporte no motor, não há o que integrar.
- **Corpus maior de runbooks de exemplo** — mais domínios sintéticos
  para o RAG ser exercitado fora dos 8 atuais, mantendo a regra de
  nenhum dado real.
- **Adaptador para outro motor local** — abstrair o endpoint de
  inferência para motores GGUF alternativos, medindo paridade no eval
  antes de declarar suporte.

## O que fica fora e por quê

- **Código de fork do motor** — licença própria de terceiros e decisão
  de uso interno; este repo referencia o motor upstream e documenta
  como compilar, sem redistribuir.
- **Dados, nomes e contexto internos de qualquer operação real** —
  o repositório é público e sanitizado; cenário é fictício e
  genérico (cloud, Kubernetes, observabilidade) por desenho.
- **Conectores reais com credencial** — integração com ferramenta de
  observabilidade, banco ou host de verdade é implantação de quem usa,
  sobre as interfaces daqui, com os segredos e o controle de acesso
  de lá. Na v2, DBA/OS provam o desenho sobre fixtures; produção é
  decisão e risco de quem implanta.
- **Auto-remediação e escrita** — fora da v2 e fora da visão até existir
  aprovação humana formal, auditoria completa e evidência de precisão
  contra desfecho humano. Recomendar é o teto atual.
- **Fine-tuning e benchmark complexo** — o gargalo medido é pipeline,
  latência e segurança de entrada, não peso do modelo.
