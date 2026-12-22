# Fonte de alertas somente leitura (Fase G da v2)

A porta de entrada estruturada do agente: schema interno
normalizado validado em código, interface de fonte **somente
leitura**, adaptador sintético de arquivo JSON/JSONL e
normalização/deduplicação no núcleo. `triar` e `investigar_loop`
são reusados com o texto normalizado, sem mudar assinatura pública
— a equivalência fonte × direto é medida em
[`docs/eval-fase-g.md`](eval-fase-g.md), não presumida.

Fonte de alerta é porta de entrada de conteúdo não confiável: ela
entra **antes** das defesas da Fase A (mascaramento, sanitização
anti-injection, piso de severidade), nunca contornando nenhuma.

## Schema interno (`agente/fonte_alertas.py`)

| Campo | Tipo | Regra |
|---|---|---|
| `id` | str ≤ 128 | estável por origem; vai para a auditoria |
| `origem` | str ≤ 64 | nome da fonte (ex.: `monitoramento-sintetico`) |
| `nome` | str ≤ 128 | nome do alerta na origem |
| `estado` | `firing` \| `resolved` | fora do enum é recusa legível |
| `inicio` | ISO 8601 com fuso | normalizado para UTC; sem fuso recusa (não inventa fuso); futuro além de 300 s de tolerância recusa |
| `fim` | ISO 8601 com fuso, opcional | anterior ao `inicio` recusa |
| `severidade_origem` | str ≤ 32, opcional | metadado da fonte; **não** substitui piso nem triagem |
| `labels` | dict str→str, ≤ 20 | chave ≤ 64, valor ≤ 256 (trunca com marca); valor não textual recusa por campo; excesso descartado com contagem declarada |
| `texto` | str não vazia | o alerta que alimenta `triar`/`investigar_loop`; acima de 4.000 caracteres trunca com marca, não rejeita em silêncio |
| extras | qualquer campo desconhecido | preservado em `extras` mascarado/sanitizado (≤ 20, profundidade e tamanho limitados); nunca vira instrução |

Validação é determinística e coleta **todos** os erros de uma vez,
legíveis por campo (`inicio: timestamp inválido ...`,
`labels.host: valor textual obrigatório ...`). `texto`, `labels` e
`extras` passam por mascaramento de segredo e sanitização
anti-injection na normalização — e o texto ainda passa pelo
pipeline completo de `triar` depois (defesa em profundidade).

Compatibilidade: texto livre vira alerta normalizado por construtor
explícito (`de_texto_livre`, id = hash do texto), para CLI/evals
existentes seguirem idênticos.

## Interface de fonte

```python
class FonteAlertas:
    def listar(self, janela=None) -> list[dict]: ...
    def ler_desde(self, cursor=None): ...  # opcional: (brutos, novo_cursor)
```

- O adaptador entrega **bruto estruturado** (dicts); quem valida,
  mascara e deduplica é o núcleo (`NucleoFonteAlertas`), não cada
  adaptador — integração nova não reinventa parsing/dedup.
- **Nenhum verbo de escrita existe na interface**: nem ack, nem
  silence, nem resolve na fonte. O agente lê, investiga e
  recomenda; quem muda estado na ferramenta de origem é humano ou
  automação aprovada fora daqui. A ausência é provada em teste por
  inspeção (`agente/test_fase_g.py`), padrão da Fase D.
- Erro de fonte degrada declarado (`degradacao_fonte` no resultado
  e registro na auditoria), não aborta o lote nem inventa alerta.
- `janela` opcional em `listar` filtra por `inicio`; item com
  timestamp inválido passa pelo filtro para o núcleo recusar
  legível, nunca some em silêncio.

### Adaptador sintético de arquivo

`FonteArquivo(caminho)`: JSON (lista) ou JSONL local, sem rede,
sem credencial, sem endpoint, com limite de tamanho declarado
(5 MB). Linha JSON inválida no meio do lote vira item recusado com
erro legível e os demais processam — lote misto é caso normal, não
exceção. Leitura incremental por cursor (offset de linha) em
JSONL; arquivo JSON declara cursor não suportado em vez de fingir
incremental.

## Deduplicação determinística por janela

No núcleo, com estado entre lotes:

- **Chave**: `origem + nome + labels estáveis`. Labels voláteis
  ignoradas (`pod`, `container_id`, `trace_id`, `request_id`,
  `timestamp`, `ts`, `_ts`) em lista fechada e versionada
  (`LABELS_VOLATEIS_VERSAO = 1`): identificam instância/entrega,
  não o alerta.
- **Janela** configurável, padrão declarado de 900 s
  (`--janela-dedup-segundos` na CLI). Duplicado dentro da janela
  agrupa com **contagem e primeira/última ocorrência** citáveis na
  evidência de entrada e no relatório — não some em silêncio nem
  gera investigação repetida. Fora da janela é ocorrência nova.
- **`resolved` fecha o grupo** e fica registrado, sem investigação
  nova; `firing` após `resolved` **reabre** como ocorrência nova
  marcada. `resolved` sem grupo aberto é registrado como órfão.
- **Fora de ordem** (timestamp anterior ao último visto) é aceito,
  agrupado se dentro da janela e marcado `fora_de_ordem`.
- **Auditoria 100%**: aceito, agrupado, resolvido, reaberto e
  recusado (com motivo) entram na trilha JSONL da Fase A com o id
  de origem, labels mascaradas e contagem — sem texto bruto.

## Integração ao loop

```bash
cd agente
python3 agente.py triagem --fonte alertas.jsonl
python3 agente.py investigar --fonte alertas.jsonl
python3 agente.py --escalonamento triagem --fonte alertas.jsonl
```

- `triagem --fonte`: processa o lote e tria só os grupos aceitos
  (agrupado/resolvido/recusado não chamam modelo), devolvendo o
  resumo de decisões + triagem com a evidência de entrada de cada
  grupo.
- `investigar --fonte`: loop completo da Fase E por grupo aceito;
  origem/id/contagem de dedup aparecem na seção 1 do relatório
  como evidência de entrada, sem alterar o schema de 9 seções (o
  relatório é revalidado após a inserção). Especialistas não são
  configurados na CLI: sinal de banco/host degrada declarado, como
  no loop; quem embute o agente injeta os especialistas via
  `fonte_alertas.investigar_grupos(servidor, resultado, dba=...,
  os_admin=...)`.

## Como escrever um adaptador próprio (fora do repo)

1. Subclasse `FonteAlertas` implementando `listar(janela)` (e
   `ler_desde(cursor)` se a origem tiver leitura incremental).
   Devolva dicts no schema acima; não valide/mascare/deduplique no
   adaptador — o núcleo faz, e é o que o eval mede.
2. **Somente leitura na origem**: credencial com privilégio mínimo
   de leitura, fora do código (variável de ambiente/cofre de quem
   implanta), nunca commitada. Se a ferramenta de origem exige
   escrita para ack/silence, isso fica fora desta interface por
   desenho.
3. Timeout curto e limite de lote no adaptador; erro de rede/API
   vira exceção legível — o núcleo degrada declarado.
4. Não confie no payload: nome/label/texto da origem são conteúdo
   não confiável e serão mascarados/sanitizados no núcleo, mas o
   adaptador não deve executar, interpolar em shell/SQL nem logar
   o payload bruto.
5. Teste de contrato mínimo do seu adaptador: lote misto com item
   inválido, duplicado na janela, firing→resolved→firing e
   injection/segredo plantado — os casos de
   `eval/casos-fonte.json` são o gabarito de referência.

## Limites honestos

- Fixtures sintéticas provam contrato, dedup, contenção e
  equivalência nos gabaritos fechados; não provam integração com
  ferramenta real de observabilidade (que é implantação fora do
  repo, sobre esta interface).
- Dedup é por chave exata + janela: alerta "parecido" com texto ou
  label estável diferente é ocorrência nova, por desenho
  determinístico — agrupamento semântico não é prometido.
- Estado de dedup vive no processo do núcleo; reiniciar o agente
  zera os grupos abertos (a auditoria JSONL preserva as decisões).
  Persistência de estado entre execuções é decisão de quem
  implanta, fora desta fase.
- `resolved` fora de ordem fecha o grupo pela ordem de chegada,
  com a marca `fora_de_ordem`; reconciliação temporal fina entre
  fontes com relógios divergentes não é resolvida aqui.
