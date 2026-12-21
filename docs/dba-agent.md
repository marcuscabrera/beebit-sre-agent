# DBA Agent somente leitura (Fase C da v2)

Especialista de banco sobre a base segura da Fase A e os residentes da
Fase B: coleta evidência diagnóstica por consultas aprovadas nomeadas
e só afirma hipótese de banco citando a evidência. Neste repositório
tudo é **sintético** — adaptadores de fixture, nenhum conector real,
nenhuma credencial, nenhum host. Adaptador real é escrito fora do
repo, com os requisitos abaixo.

## Como funciona

```
alerta ──► gate determinístico de sinal de banco
             │ sem sinal: especialista não acionado, zero consultas
             ▼ com sinal
           DbaAgent.coletar_todas()
             │ cada operação: allowlist (catálogo v2) → auditoria
             │ → adaptador → timeout/limite no código → mascaramento
             ▼
           evidências estruturadas ──► modelo (JSON validado)
             hipótese só com evidência citada; sem evidência, silêncio
             declarado; banco fora/timeout degrada sem inventar
```

- **Interface de coletor** (`agente/coletor_banco.py`): contrato
  mínimo sem assumir fornecedor. O adaptador expõe `coletor`
  (identificador no catálogo) e `consultar(operacao, parametros,
  timeout_s) -> list[dict]`, levantando `BancoIndisponivel` ou
  `TimeoutConsulta`. Quem decide o que pode rodar é a allowlist,
  antes da chamada — não há caminho que pule autorização ou registro.
- **Catálogo versionado v2** (`agente/catalogo-allowlist.json`):
  consultas nomeadas PostgreSQL e MSSQL — waits, locks/blocking,
  sessões e queries ativas, saturação e replicação — com o texto SQL
  no catálogo, revisado como código. Parâmetro só pelo contrato
  tipado (`limite_linhas` inteiro com mínimo/máximo/padrão); sem
  interpolação livre. Na carga, `consulta_sql` fora do padrão somente
  leitura (SELECT único, sem `;`, sem verbo mutável) derruba o
  catálogo, mesmo editando o arquivo.
- **Timeout e limite no código**: prazo do catálogo aplicado com
  corte real da chamada ao adaptador; linhas acima do limite são
  truncadas com `truncado: true` e total coletado — nunca corte
  silencioso.
- **Mascaramento**: literais sensíveis do resultado (ex.: senha num
  texto de consulta) são mascarados antes de prompt e de registro,
  reusando `agente/seguranca.py`.
- **Gate de sinal**: alerta sem sinal de banco não aciona o
  especialista (zero consultas). Contexto de banco em alerta sem
  banco contamina a triagem — lição do caso `fora-de-escopo` do
  eval v2. Roteamento fino entre especialistas é da Fase E.
- **Hipótese ancorada**: o modelo recebe alerta e evidências
  delimitados como dado não confiável e responde JSON validado
  (`hipotese_banco`, `causa_provavel`, `evidencia_citada`,
  `proximo_passo`). Hipótese sem evidência citada é rejeitada pelo
  validador; próximo passo com mutação (matar sessão, apagar,
  reiniciar) também. Sem evidência coletável, o modelo nem é chamado.

## Adaptadores sintéticos

`agente/adaptadores_banco.py`: fixtures fabricadas de PostgreSQL e
MSSQL por cenário — `lock`, `wait`, `saturacao`,
`replicacao_atrasada`, `saudavel`, `indisponivel`, `timeout`. São a
referência executável da interface e a base dos testes de contrato
(`agente/test_fase_c.py`) e do eval de banco
(`eval/casos-banco.json` + `eval/eval_banco.py`, gabarito fechado
antes da execução, medindo hipótese presente com evidência e ausente
sem evidência/sem sinal/sem coleta).

```bash
cd agente
python3 coletor_banco.py --dialeto postgresql --cenario lock
python3 coletor_banco.py --dialeto mssql --cenario wait \
    --operacao waits_resumo
python3 -m unittest test_fase_c -v   # contrato + recusas, offline
```

## Escrever um adaptador real (fora deste repo)

Requisitos, não sugestões — consulta diagnóstica custosa em banco
real impacta produção, e catálogo permissivo vira SQL livre
disfarçado:

1. **Privilégio mínimo somente leitura**: usuário de banco dedicado,
   só `SELECT` nas visões/DMVs do catálogo, sem escrita/DDL/`KILL`
   nem como opção desligada.
2. **Catálogo fechado**: o adaptador executa apenas o `consulta_sql`
   do catálogo versionado, com parâmetros ligados (bind), nunca SQL
   montado a partir de texto do modelo ou do alerta.
3. **Timeout e limite no código e no banco**: prazo curto por
   consulta (statement timeout do próprio banco além do corte no
   cliente) e limite de linhas aplicado antes de materializar.
4. **Auditoria sempre**: toda execução e toda recusa na trilha, com
   ID de investigação e parâmetros mascarados; credencial fora de
   código/log/prompt, vinda de cofre de segredos.
5. **Degradação declarada**: banco indisponível ou timeout vira
   lacuna explícita na investigação, nunca hipótese inventada nem
   retry agressivo contra banco já saturado.
6. **Validação antes de produção**: os testes de contrato e de
   recusa deste repo rodando contra o adaptador real em ambiente de
   homologação, com o catálogo revisado como código.
