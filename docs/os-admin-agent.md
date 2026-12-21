# OS Admin Agent somente leitura (Fase D da v2)

Segundo especialista sobre a base segura, espelhando o padrão do
DBA Agent (Fase C): coleta evidência de host Linux/Windows por
coletas aprovadas nomeadas e só afirma hipótese citando a evidência.
Neste repo tudo é sintético — zero execução remota, zero SSH/WinRM,
zero credencial, zero host real.

## Desenho

- **Interface de coletor** (`agente/coletor_host.py`): execução só
  por identificador do catálogo, sempre via allowlist + auditoria da
  Fase A; timeout e limite de linhas aplicados pelo código, com
  truncamento declarado; host inacessível/timeout/coleta parcial
  degrada declarado, sem abortar e sem inventar hipótese.
- **Nenhum verbo mutável na interface**: reiniciar serviço, matar
  processo, alterar configuração e executar comando livre não
  existem como operação — o teste prova a ausência na interface,
  além da recusa 100% na allowlist.
- **Catálogo v3** (`agente/catalogo-allowlist.json`): coletas
  nomeadas Linux (CPU/load, memória/swap, disco/inode, processos,
  sockets, `systemd`, `journal`, OOM/kernel, rede/DNS) e Windows
  (performance counters, volumes, processos/conexões, serviços e
  dependências, Event Viewer, rede/DNS, patch e falhas de
  autenticação), com o comando aprovado no catálogo revisado como
  código — nunca comando gerado pelo modelo. Catálogo editado com
  verbo mutável ou metacaractere de shell derruba a carga.
- **Adaptadores sintéticos** (`agente/adaptadores_host.py`):
  fixtures por cenário (serviço caído, disco saturado, OOM, falhas
  de autenticação, log com injection, saudável, inacessível, coleta
  parcial, timeout) como referência executável da interface.
- **Gate de sinal + hipótese ancorada**: alerta sem sinal de host
  não aciona o especialista (zero coletas, zero registros); com
  evidência, o modelo responde JSON validado e hipótese sem
  evidência citada é rejeitada; sem evidência coletável, silêncio
  declarado e modelo nem é chamado.
- **Log é conteúdo não confiável**: toda saída de coletor passa por
  mascaramento + sanitização anti-injection da Fase A antes do LLM,
  e o prompt delimita a evidência como dado. Evidência compacta no
  prompt (≤5 linhas/operação) desde o início — lição da Fase C.

## Limite honesto

Fixture prova contrato, contenção e comportamento sobre evidência
fabricada — não qualidade diagnóstica em host real. O eval de host
com gabarito mede hipótese presente com evidência e ausente sem
evidência/sem sinal/sem coleta; registro em
[`eval-fase-d.md`](eval-fase-d.md).

## Requisitos do adaptador real (fora do repo)

Quem implantar fora deste repo deve, no mínimo:

- **Privilégio mínimo de coleta por sistema**: Linux — usuário de
  serviço sem shell, leitura de `/proc`, `systemd`/`journal` em modo
  somente leitura (grupo de leitura de journal quando aplicável),
  sem `sudo` genérico; Windows — conta de serviço com leitura de
  Event Viewer/counters/serviços, sem direitos administrativos.
- **Catálogo fechado**: só as operações nomeadas do catálogo
  versionado; nenhum comando livre, nenhum parâmetro fora do
  contrato; mudança no catálogo é revisão de código.
- **Timeout e limite de linhas no código**, truncamento declarado,
  coleta parcial degradando sem abortar a investigação.
- **Auditoria de toda coleta e recusa**, com ID de investigação e
  parâmetros mascarados; segredo nunca em prompt, log ou trilha.
- **Sanitização de toda saída** antes do LLM: log de host é o vetor
  de injection clássico.
- **Aprovação humana** para qualquer ação ativa: o agente recomenda
  verificação somente leitura; remediação é do operador.

## Uso (fixture sintética)

```bash
cd agente
python3 coletor_host.py --sistema linux --cenario disco
python3 coletor_host.py --sistema windows --cenario servico \
    --operacao servicos_estado
python3 -m unittest test_fase_d -v
```
