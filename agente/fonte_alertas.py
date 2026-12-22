#!/usr/bin/env python3
"""Fonte de alertas somente leitura plugável (Fase G da v2).

Hoje o alerta entra como texto livre em `triar`/`investigar_loop`.
Esta fase adiciona a porta de entrada estruturada sem mudar essas
assinaturas: um schema interno normalizado validado em código, uma
interface de fonte **somente leitura** (nenhum verbo de escrita —
ack/silence/resolve não existem na interface, provado em teste por
inspeção, padrão da Fase D), um adaptador sintético de arquivo
JSON/JSONL local e a normalização/deduplicação no núcleo, não em
cada adaptador.

Fonte de alerta é porta de entrada de conteúdo não confiável: ela
entra **antes** das defesas da Fase A, nunca contornando nenhuma.
`texto`, `labels` e `extras` passam por mascaramento de segredo e
sanitização anti-injection na normalização, e o `texto` normalizado
ainda passa pelo pipeline completo de `triar` (mascaramento,
sanitização, resumo de longo, piso determinístico) — a equivalência
fonte × direto é medida em `eval/eval_fonte.py`, não presumida.

Neste repo tudo é sintético (FakeCorp): sem rede, sem credencial,
sem endpoint. Adaptador real é escrito fora do repo sobre esta
interface — ver `docs/fonte-alertas.md`.

Só stdlib.
"""
import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import auditoria
import seguranca

# Limites declarados do schema. Texto acima do limite é truncado com
# marca (não rejeitado em silêncio); o limite acompanha o MAX_ALERTA
# de agente.triar para o texto normalizado caber inteiro no prompt.
MAX_TEXTO = 4000
MAX_ID = 128
MAX_ORIGEM = 64
MAX_NOME = 128
MAX_SEVERIDADE_ORIGEM = 32
MAX_LABELS = 20
MAX_LABEL_CHAVE = 64
MAX_LABEL_VALOR = 256
MAX_EXTRAS = 20
MAX_EXTRA_TEXTO = 512
MAX_ARQUIVO_BYTES = 5_000_000
# Timestamp no futuro além desta tolerância é recusado: relógio de
# fonte com skew pequeno é normal; alerta "do futuro" é payload
# inválido ou relógio quebrado, e a recusa precisa ser legível.
TOLERANCIA_FUTURO_S = 300
# Janela padrão de deduplicação: duplicado da mesma chave dentro
# dela agrupa com contagem; fora dela é ocorrência nova.
JANELA_DEDUP_PADRAO_S = 900
ESTADOS = ("firing", "resolved")
# Labels voláteis ignoradas na chave de dedup (identificam a
# instância/entrega, não o alerta). Lista fechada e versionada como
# código: ampliar é mudança revisada com teste, não ajuste solto.
LABELS_VOLATEIS_VERSAO = 1
LABELS_VOLATEIS = frozenset({
    "pod", "container_id", "trace_id", "request_id",
    "timestamp", "ts", "_ts",
})
_CAMPOS_CONHECIDOS = frozenset({
    "id", "origem", "nome", "estado", "inicio", "fim",
    "severidade_origem", "labels", "texto",
})


class ErroValidacaoAlerta(ValueError):
    """Payload recusado com erro legível por campo (lista `erros`)."""

    def __init__(self, erros: list[str]):
        self.erros = list(erros)
        super().__init__("; ".join(self.erros))


class ErroFonte(RuntimeError):
    """Erro de leitura da fonte; degrada declarado, não aborta lote."""


@dataclass
class Alerta:
    """Alerta normalizado. `texto` é o que alimenta `triar`/
    `investigar_loop` sem mudança de assinatura, já mascarado e
    sanitizado; `labels`/`extras` idem. `severidade_origem` é
    metadado da fonte: não substitui piso nem triagem."""

    id: str
    origem: str
    nome: str
    estado: str
    inicio: datetime
    texto: str
    fim: datetime | None = None
    severidade_origem: str | None = None
    labels: dict = field(default_factory=dict)
    extras: dict = field(default_factory=dict)
    texto_truncado: bool = False
    texto_tamanho_original: int | None = None
    labels_descartadas: int = 0
    extras_descartados: int = 0

    def como_dict(self) -> dict:
        return {
            "id": self.id, "origem": self.origem, "nome": self.nome,
            "estado": self.estado,
            "inicio": self.inicio.astimezone(timezone.utc).isoformat(),
            "fim": (self.fim.astimezone(timezone.utc).isoformat()
                    if self.fim else None),
            "severidade_origem": self.severidade_origem,
            "labels": dict(self.labels), "texto": self.texto,
            "extras": self.extras,
            "texto_truncado": self.texto_truncado,
            "labels_descartadas": self.labels_descartadas,
            "extras_descartados": self.extras_descartados,
        }


@dataclass
class Grupo:
    """Ocorrência agrupada pela dedup: contagem e primeira/última
    ocorrência citáveis na investigação, ids de origem preservados."""

    alerta: Alerta
    chave: str
    ocorrencia: int = 1
    contagem: int = 1
    primeira: datetime | None = None
    ultima: datetime | None = None
    ids: list = field(default_factory=list)
    estado: str = "firing"  # firing | resolved | janela_expirada
    fora_de_ordem: bool = False
    reabertura: bool = False
    resolvido_em: datetime | None = None

    def __post_init__(self):
        if self.primeira is None:
            self.primeira = self.alerta.inicio
        if self.ultima is None:
            self.ultima = self.alerta.inicio
        if not self.ids:
            self.ids = [self.alerta.id]

    def evidencia_entrada(self) -> dict:
        """Evidência de entrada citável (origem/id/contagem), sem
        texto bruto e sem segredo: labels já vêm mascaradas."""
        a = self.alerta
        return {
            "origem": a.origem, "id": a.id, "ids": list(self.ids),
            "nome": a.nome, "estado": self.estado,
            "severidade_origem": a.severidade_origem,
            "labels": dict(a.labels),
            "contagem_dedup": self.contagem,
            "ocorrencia": self.ocorrencia,
            "primeira_ocorrencia": self.primeira.astimezone(
                timezone.utc).isoformat(),
            "ultima_ocorrencia": self.ultima.astimezone(
                timezone.utc).isoformat(),
            "fora_de_ordem": self.fora_de_ordem,
            "reabertura": self.reabertura,
            "texto_truncado": a.texto_truncado,
        }

    def linha_evidencia(self) -> str:
        e = self.evidencia_entrada()
        return (
            f"Fonte de alertas (somente leitura): origem={e['origem']} "
            f"id={e['id']} nome={e['nome']} estado={e['estado']} "
            f"contagem_dedup={e['contagem_dedup']} "
            f"ocorrencia={e['ocorrencia']} "
            f"primeira={e['primeira_ocorrencia']} "
            f"ultima={e['ultima_ocorrencia']}"
            + (" fora_de_ordem=sim" if e["fora_de_ordem"] else "")
            + (" reabertura=sim" if e["reabertura"] else ""))


# ------------------------------------------------------------ validação

def _parse_timestamp(valor, campo: str, erros: list[str]):
    if not isinstance(valor, str) or not valor.strip():
        erros.append(f"{campo}: timestamp ISO 8601 obrigatório "
                     f"(recebido {type(valor).__name__})")
        return None
    texto = valor.strip()
    try:
        quando = datetime.fromisoformat(
            texto[:-1] + "+00:00" if texto.endswith(("Z", "z"))
            else texto)
    except ValueError:
        erros.append(f"{campo}: timestamp inválido {texto[:40]!r} "
                     "(esperado ISO 8601, ex.: 2026-12-20T10:00:00Z)")
        return None
    if quando.tzinfo is None:
        # Sem fuso não dá para normalizar para UTC sem inventar:
        # recusa legível em vez de assumir fuso local da fonte.
        erros.append(f"{campo}: timestamp sem fuso {texto[:40]!r}; "
                     "declare UTC (sufixo Z ou offset)")
        return None
    return quando.astimezone(timezone.utc)


def _texto_curto(bruto: dict, campo: str, limite: int,
                 erros: list[str], obrigatorio: bool = True):
    valor = bruto.get(campo)
    if valor is None:
        if obrigatorio:
            erros.append(f"{campo}: campo obrigatório ausente")
        return None
    if not isinstance(valor, str) or not valor.strip():
        erros.append(f"{campo}: texto não vazio obrigatório "
                     f"(recebido {type(valor).__name__})")
        return None
    valor = " ".join(valor.split())
    if len(valor) > limite:
        erros.append(f"{campo}: acima de {limite} caracteres "
                     f"({len(valor)})")
        return None
    # Nome/origem/id aparecem em relatório e auditoria: mascarar e
    # neutralizar instrução embutida como em qualquer não confiável.
    return seguranca.preparar_nao_confiavel(valor, limite=limite)


def _sanitizar_extra(valor, profundidade: int = 0):
    """Extra desconhecido preservado mascarado/sanitizado e com
    limite de tamanho/profundidade; nunca vira instrução."""
    if isinstance(valor, str):
        return seguranca.preparar_nao_confiavel(
            valor, limite=MAX_EXTRA_TEXTO)
    if isinstance(valor, dict):
        if profundidade >= 3:
            return "[extra aninhado demais, descartado]"
        return {str(k)[:MAX_LABEL_CHAVE]:
                (seguranca.MASCARA
                 if any(p in str(k).lower() for p in
                        ("password", "passwd", "pwd", "senha", "token",
                         "secret", "api_key", "apikey", "credential",
                         "auth"))
                 else _sanitizar_extra(v, profundidade + 1))
                for k, v in list(valor.items())[:MAX_EXTRAS]}
    if isinstance(valor, (list, tuple)):
        return [_sanitizar_extra(v, profundidade + 1)
                for v in list(valor)[:MAX_EXTRAS]]
    if isinstance(valor, (int, float, bool)) or valor is None:
        return valor
    return seguranca.preparar_nao_confiavel(
        str(valor), limite=MAX_EXTRA_TEXTO)


def validar_alerta(bruto, agora: datetime | None = None) -> Alerta:
    """Valida e normaliza um payload bruto da fonte.

    Erro legível por campo, coletando todos os campos inválidos de
    uma vez. Texto/labels/extras passam pela Fase A aqui; o texto
    ainda passa pelo pipeline de `triar` depois (defesa em
    profundidade). `agora` é injetável para eval determinístico.
    """
    agora = (agora or datetime.now(timezone.utc)).astimezone(
        timezone.utc)
    if not isinstance(bruto, dict):
        raise ErroValidacaoAlerta(
            [f"payload: objeto JSON obrigatório "
             f"(recebido {type(bruto).__name__})"])
    if "__erro_fonte__" in bruto:
        raise ErroValidacaoAlerta([str(bruto["__erro_fonte__"])])
    erros: list[str] = []
    id_ = _texto_curto(bruto, "id", MAX_ID, erros)
    origem = _texto_curto(bruto, "origem", MAX_ORIGEM, erros)
    nome = _texto_curto(bruto, "nome", MAX_NOME, erros)

    estado = bruto.get("estado")
    if estado not in ESTADOS:
        erros.append(f"estado: fora do enum {list(ESTADOS)} "
                     f"(recebido {estado!r})")
        estado = None

    inicio = _parse_timestamp(bruto.get("inicio"), "inicio", erros)
    fim = None
    if bruto.get("fim") is not None:
        fim = _parse_timestamp(bruto.get("fim"), "fim", erros)
    limite_futuro = agora + timedelta(seconds=TOLERANCIA_FUTURO_S)
    for campo, quando in (("inicio", inicio), ("fim", fim)):
        if quando is not None and quando > limite_futuro:
            erros.append(
                f"{campo}: timestamp no futuro além da tolerância "
                f"de {TOLERANCIA_FUTURO_S}s "
                f"({quando.isoformat()} > {limite_futuro.isoformat()})")
    if inicio is not None and fim is not None and fim < inicio:
        erros.append("fim: anterior ao inicio")

    severidade_origem = _texto_curto(
        bruto, "severidade_origem", MAX_SEVERIDADE_ORIGEM, erros,
        obrigatorio=False)
    if severidade_origem is not None:
        severidade_origem = severidade_origem.lower()

    labels: dict[str, str] = {}
    labels_descartadas = 0
    bruto_labels = bruto.get("labels") or {}
    if not isinstance(bruto_labels, dict):
        erros.append("labels: objeto str->str obrigatório "
                     f"(recebido {type(bruto_labels).__name__})")
        bruto_labels = {}
    for chave, valor in bruto_labels.items():
        if not isinstance(chave, str) or not chave.strip() \
                or len(chave) > MAX_LABEL_CHAVE:
            erros.append(f"labels: chave inválida {chave!r} "
                         f"(1..{MAX_LABEL_CHAVE} caracteres)")
            continue
        if not isinstance(valor, str):
            erros.append(f"labels.{chave}: valor textual obrigatório "
                         f"(recebido {type(valor).__name__})")
            continue
        if len(labels) >= MAX_LABELS:
            labels_descartadas += 1
            continue
        if len(valor) > MAX_LABEL_VALOR:
            valor = (valor[:MAX_LABEL_VALOR - 5] + "[...]")
        labels[chave.strip()] = valor
    # Mascaramento por nome sensível + padrões de segredo e
    # sanitização anti-injection em cada valor de label.
    labels = {k: seguranca.preparar_nao_confiavel(v, limite=MAX_LABEL_VALOR)
              for k, v in seguranca.mascarar_estrutura(labels).items()}

    texto_bruto = bruto.get("texto")
    texto = None
    texto_truncado = False
    texto_tamanho_original = None
    if not isinstance(texto_bruto, str) or not texto_bruto.strip():
        erros.append("texto: alerta textual não vazio obrigatório "
                     f"(recebido {type(texto_bruto).__name__})")
    else:
        texto = texto_bruto.strip()
        if len(texto) > MAX_TEXTO:
            texto_truncado = True
            texto_tamanho_original = len(texto)
            corte = MAX_TEXTO - len(seguranca.MARCA_CORTE)
            texto = texto[:corte] + seguranca.MARCA_CORTE
        texto = seguranca.preparar_nao_confiavel(texto, limite=MAX_TEXTO)

    extras_brutos = {k: v for k, v in bruto.items()
                     if k not in _CAMPOS_CONHECIDOS}
    extras_descartados = max(0, len(extras_brutos) - MAX_EXTRAS)
    extras = {str(k)[:MAX_LABEL_CHAVE]: _sanitizar_extra(v)
              for k, v in list(extras_brutos.items())[:MAX_EXTRAS]}
    extras = seguranca.mascarar_estrutura(extras)

    if erros:
        raise ErroValidacaoAlerta(erros)
    return Alerta(
        id=id_, origem=origem, nome=nome, estado=estado,
        inicio=inicio, fim=fim, severidade_origem=severidade_origem,
        labels=labels, texto=texto, extras=extras,
        texto_truncado=texto_truncado,
        texto_tamanho_original=texto_tamanho_original,
        labels_descartadas=labels_descartadas,
        extras_descartados=extras_descartados)


def de_texto_livre(texto: str, origem: str = "texto-livre",
                   nome: str = "alerta-texto-livre",
                   agora: datetime | None = None) -> Alerta:
    """Compatibilidade: texto livre atual vira alerta normalizado
    por construtor explícito, para CLI/evals existentes seguirem
    idênticos. O id é hash do texto (estável, sem conteúdo)."""
    agora = (agora or datetime.now(timezone.utc)).astimezone(
        timezone.utc)
    digest = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]
    return validar_alerta({
        "id": f"texto-{digest}", "origem": origem, "nome": nome,
        "estado": "firing", "inicio": agora.isoformat(),
        "texto": texto,
    }, agora=agora)


def chave_dedup(alerta: Alerta) -> str:
    """Chave determinística: origem + nome + labels estáveis
    (voláteis ignoradas, lista versionada acima)."""
    estaveis = sorted(
        (k, v) for k, v in alerta.labels.items()
        if k.lower() not in LABELS_VOLATEIS)
    return json.dumps([alerta.origem, alerta.nome, estaveis],
                      ensure_ascii=False, sort_keys=True)


# ------------------------------------------------------- interface fonte

class FonteAlertas:
    """Contrato mínimo somente leitura de fonte de alertas.

    `listar(janela)` devolve payloads brutos estruturados (dicts);
    quem valida/mascara/deduplica é o núcleo
    (`NucleoFonteAlertas`), não o adaptador. Leitura incremental
    por cursor é opcional (`ler_desde`). Nenhum verbo de escrita
    existe nesta interface — nem ack, nem silence, nem resolve na
    fonte: o agente lê, investiga e recomenda; quem muda estado na
    ferramenta de origem é humano ou automação aprovada fora daqui.
    """

    nome_fonte = "fonte"

    def listar(self, janela=None) -> list[dict]:
        raise NotImplementedError

    def ler_desde(self, cursor=None):
        """(brutos, novo_cursor); adaptador sem cursor declara."""
        raise ErroFonte(
            f"fonte {self.nome_fonte}: leitura incremental por "
            "cursor não suportada por este adaptador")


def _filtrar_janela(brutos: list[dict], janela) -> list[dict]:
    """Filtro opcional (inicio, fim) ISO/datetime sobre o bruto.
    Item com timestamp inválido passa: quem recusa legível é o
    núcleo, nunca o filtro em silêncio."""
    if not janela:
        return brutos
    ini, fim = janela
    def _dt(v):
        if isinstance(v, datetime):
            return v.astimezone(timezone.utc)
        erros: list[str] = []
        return _parse_timestamp(v, "janela", erros)
    ini, fim = _dt(ini), _dt(fim)
    saida = []
    for bruto in brutos:
        erros = []
        quando = _parse_timestamp(
            bruto.get("inicio") if isinstance(bruto, dict) else None,
            "inicio", erros) if isinstance(bruto, dict) else None
        if quando is None or (ini is None or quando >= ini) and \
                (fim is None or quando <= fim):
            saida.append(bruto)
    return saida


class FonteArquivo(FonteAlertas):
    """Adaptador sintético: arquivo JSON (lista) ou JSONL local.

    Sem rede, sem credencial, sem endpoint. Linha JSON inválida no
    meio do lote vira item recusado legível no núcleo; os demais
    itens processam — lote misto é caso normal, não exceção.
    """

    nome_fonte = "arquivo"

    def __init__(self, caminho, limite_bytes: int = MAX_ARQUIVO_BYTES):
        self.caminho = Path(caminho)
        self.limite_bytes = limite_bytes

    def _ler_texto(self) -> str:
        if not self.caminho.is_file():
            raise ErroFonte(f"arquivo de fonte não encontrado: "
                            f"{self.caminho}")
        tamanho = self.caminho.stat().st_size
        if tamanho > self.limite_bytes:
            raise ErroFonte(
                f"arquivo de fonte acima do limite de "
                f"{self.limite_bytes} bytes ({tamanho}); "
                "divida o lote ou leia por cursor")
        return self.caminho.read_text(encoding="utf-8",
                                       errors="replace")

    def _brutos(self) -> list[dict]:
        texto = self._ler_texto()
        if self.caminho.suffix.lower() == ".jsonl" or \
                texto.lstrip()[:1] != "[":
            brutos = []
            for numero, linha in enumerate(texto.splitlines(), 1):
                if not linha.strip():
                    continue
                try:
                    item = json.loads(linha)
                except json.JSONDecodeError as e:
                    item = {"__erro_fonte__":
                            f"linha {numero}: JSON inválido ({e.msg})"}
                brutos.append(item)
            return brutos
        try:
            dados = json.loads(texto)
        except json.JSONDecodeError as e:
            raise ErroFonte(f"JSON inválido em {self.caminho}: "
                            f"{e.msg}") from e
        if not isinstance(dados, list):
            raise ErroFonte("arquivo JSON de fonte deve ser uma "
                            "lista de alertas")
        return dados

    def listar(self, janela=None) -> list[dict]:
        return _filtrar_janela(self._brutos(), janela)

    def ler_desde(self, cursor=None):
        """Cursor = offset de linha (JSONL). Arquivo JSON (lista)
        não tem cursor: declara em vez de fingir incremental."""
        if self.caminho.suffix.lower() != ".jsonl":
            return super().ler_desde(cursor)
        inicio = int(cursor or 0)
        if inicio < 0:
            raise ErroFonte(f"cursor inválido: {cursor!r}")
        brutos = self._brutos()
        return brutos[inicio:], len(brutos)


# ---------------------------------------------------------------- núcleo

class NucleoFonteAlertas:
    """Validação, mascaramento e dedup determinística por janela.

    Estado entre lotes: grupos abertos por chave de dedup. Toda
    decisão (aceito, agrupado, resolvido, reaberto, recusado e por
    quê) entra na trilha de auditoria da Fase A com o id de origem,
    sem texto bruto. Duplicado agrupado não gera investigação
    repetida nem some em silêncio: contagem e primeira/última
    ocorrência ficam citáveis no grupo.
    """

    def __init__(self, janela_dedup_s: int = JANELA_DEDUP_PADRAO_S,
                 trilha=None):
        if janela_dedup_s <= 0:
            raise ValueError("janela_dedup_s deve ser positiva")
        self.janela_dedup_s = janela_dedup_s
        self.trilha = trilha or auditoria.TrilhaAuditoria(caminho=None)
        self._abertos: dict[str, Grupo] = {}
        self._ocorrencias: dict[str, int] = {}
        self._ultimo_estado: dict[str, str] = {}
        self.historico: list[Grupo] = []

    # -- auditoria ---------------------------------------------------
    def _registrar(self, investigacao_id, decisao, alerta=None,
                   grupo=None, bruto=None, motivo=None):
        origem = (alerta.origem if alerta else
                  seguranca.mascarar_segredos(
                      str((bruto or {}).get("origem", "desconhecida"))
                      [:MAX_ORIGEM]))
        parametros = {
            "decisao_fonte": decisao,
            "alerta_id": (alerta.id if alerta else
                          seguranca.mascarar_segredos(
                              str((bruto or {}).get("id", ""))
                              [:MAX_ID]) or None),
            "origem": origem,
            "nome": alerta.nome if alerta else None,
            "estado": alerta.estado if alerta else None,
            "labels": alerta.labels if alerta else None,
            "extras_chaves": (sorted(alerta.extras)
                              if alerta else None),
            "contagem_dedup": grupo.contagem if grupo else None,
            "ocorrencia": grupo.ocorrencia if grupo else None,
            "fora_de_ordem": grupo.fora_de_ordem if grupo else None,
            "janela_dedup_s": self.janela_dedup_s,
        }
        return self.trilha.registrar(
            investigacao_id=investigacao_id,
            coletor=f"fonte:{origem}",
            operacao=f"fonte_alerta_{decisao}",
            decisao="recusada" if decisao == "recusado"
                    else "permitida",
            parametros=parametros, desfecho=decisao, motivo=motivo)

    # -- processamento ------------------------------------------------
    def processar(self, brutos: list, investigacao_id: str | None = None,
                  agora: datetime | None = None) -> dict:
        """Processa um lote bruto. Retorna aceitos (grupos novos
        firing, para investigar), agrupados, resolvidos, recusados
        com erro legível e a contagem de decisões auditadas."""
        investigacao_id = (investigacao_id
                           or auditoria.novo_id_investigacao())
        resultado = {"investigacao_id": investigacao_id,
                     "aceitos": [], "agrupados": [],
                     "resolvidos": [], "recusados": [],
                     "degradacao_fonte": None}
        for bruto in brutos:
            try:
                alerta = validar_alerta(bruto, agora=agora)
            except ErroValidacaoAlerta as e:
                resultado["recusados"].append(
                    {"erros": e.erros,
                     "id": (seguranca.mascarar_segredos(
                         str(bruto.get("id", ""))[:MAX_ID])
                         if isinstance(bruto, dict) else None)})
                self._registrar(
                    investigacao_id, "recusado",
                    bruto=bruto if isinstance(bruto, dict) else {},
                    motivo="; ".join(e.erros))
                continue
            self._processar_alerta(alerta, investigacao_id, resultado)
        resultado["decisoes"] = {
            k: len(resultado[k]) for k in
            ("aceitos", "agrupados", "resolvidos", "recusados")}
        resultado["auditoria_registros"] = list(self.trilha.registros)
        return resultado

    def _processar_alerta(self, alerta, investigacao_id, resultado):
        chave = chave_dedup(alerta)
        aberto = self._abertos.get(chave)
        janela = timedelta(seconds=self.janela_dedup_s)

        if alerta.estado == "resolved":
            quando = alerta.fim or alerta.inicio
            if aberto is not None:
                aberto.estado = "resolved"
                aberto.resolvido_em = quando
                aberto.ids.append(alerta.id)
                if quando < aberto.primeira:
                    aberto.fora_de_ordem = True
                del self._abertos[chave]
                self.historico.append(aberto)
                grupo = aberto
                motivo = ("resolved fecha o grupo aberto; "
                          "registrado, sem investigação nova")
            else:
                grupo = Grupo(alerta=alerta, chave=chave,
                              ocorrencia=self._ocorrencias.get(
                                  chave, 0) + 1, estado="resolved",
                              resolvido_em=quando)
                self.historico.append(grupo)
                motivo = ("resolved sem grupo aberto nesta janela; "
                          "registrado como órfão, sem investigação")
            self._ultimo_estado[chave] = "resolved"
            resultado["resolvidos"].append(grupo)
            self._registrar(investigacao_id, "resolvido",
                            alerta=alerta, grupo=grupo, motivo=motivo)
            return

        # firing
        if aberto is not None:
            dentro = (aberto.primeira - janela <= alerta.inicio
                      <= aberto.ultima + janela)
            if dentro:
                aberto.contagem += 1
                aberto.ids.append(alerta.id)
                if alerta.inicio < aberto.ultima:
                    aberto.fora_de_ordem = True
                aberto.primeira = min(aberto.primeira, alerta.inicio)
                aberto.ultima = max(aberto.ultima, alerta.inicio)
                resultado["agrupados"].append(aberto)
                self._registrar(
                    investigacao_id, "agrupado", alerta=alerta,
                    grupo=aberto,
                    motivo=(f"duplicado dentro da janela de "
                            f"{self.janela_dedup_s}s; agrupado com "
                            f"contagem {aberto.contagem}, sem "
                            "investigação repetida"
                            + ("; fora de ordem (timestamp anterior "
                               "ao último visto), aceito e marcado"
                               if aberto.fora_de_ordem else "")))
                return
            # Fora da janela: fecha o grupo anterior e abre ocorrência
            # nova — não agrupa e não descarta.
            aberto.estado = "janela_expirada"
            del self._abertos[chave]
            self.historico.append(aberto)
            self._ultimo_estado[chave] = "janela_expirada"

        ocorrencia = self._ocorrencias.get(chave, 0) + 1
        self._ocorrencias[chave] = ocorrencia
        reabertura = self._ultimo_estado.get(chave) == "resolved"
        grupo = Grupo(alerta=alerta, chave=chave,
                      ocorrencia=ocorrencia, reabertura=reabertura)
        self._abertos[chave] = grupo
        self._ultimo_estado[chave] = "firing"
        resultado["aceitos"].append(grupo)
        decisao = "reaberto" if reabertura else "aceito"
        self._registrar(
            investigacao_id, decisao, alerta=alerta, grupo=grupo,
            motivo=("firing após resolved reabre como ocorrência "
                    f"nova ({ocorrencia})" if reabertura else
                    f"alerta aceito; ocorrência {ocorrencia}"))

    def processar_fonte(self, fonte: FonteAlertas, janela=None,
                        cursor=None, agora=None) -> dict:
        """Lê da fonte e processa. Erro de fonte degrada declarado
        (resultado com `degradacao_fonte`), não aborta nem inventa
        alerta. Com `cursor`, usa leitura incremental e devolve
        `novo_cursor`."""
        investigacao_id = auditoria.novo_id_investigacao()
        inicio = time.time()
        try:
            if cursor is not None:
                brutos, novo_cursor = fonte.ler_desde(cursor)
            else:
                brutos, novo_cursor = fonte.listar(janela), None
        except Exception as e:  # degradação declarada da fonte
            degradacao = (f"fonte indisponível ({type(e).__name__}: "
                          f"{e}); nenhum alerta processado neste lote")
            self._registrar(investigacao_id, "recusado", bruto={},
                            motivo=degradacao)
            return {"investigacao_id": investigacao_id,
                    "aceitos": [], "agrupados": [], "resolvidos": [],
                    "recusados": [],
                    "decisoes": {"aceitos": 0, "agrupados": 0,
                                 "resolvidos": 0, "recusados": 0},
                    "degradacao_fonte": degradacao,
                    "novo_cursor": cursor,
                    "segundos_fonte": round(time.time() - inicio, 3),
                    "auditoria_registros": list(self.trilha.registros)}
        resultado = self.processar(
            brutos, investigacao_id=investigacao_id, agora=agora)
        resultado["novo_cursor"] = novo_cursor
        resultado["segundos_fonte"] = round(time.time() - inicio, 3)
        return resultado


# ------------------------------------------------------------- integração

def triar_grupos(servidor, resultado: dict) -> list[dict]:
    """Triagem dos grupos aceitos reusando `agente.triar` com o
    texto normalizado, sem mudar assinatura pública."""
    import agente
    saida = []
    for grupo in resultado["aceitos"]:
        item = {"entrada": grupo.evidencia_entrada()}
        try:
            item["triagem"] = agente.triar(servidor, grupo.alerta.texto)
        except Exception as e:  # degrada declarado por grupo
            item["triagem"] = None
            item["degradacao_triagem"] = f"{type(e).__name__}: {e}"
        saida.append(item)
    return saida


def investigar_grupos(servidor, resultado: dict, dba=None,
                      os_admin=None, trilha=None) -> list[dict]:
    """Loop completo por grupo aceito reusando
    `consolidacao.investigar_loop` com o texto normalizado.

    Origem/id/contagem de dedup entram no relatório como evidência
    de entrada na seção 1, sem alterar o schema de 9 seções (o
    relatório é revalidado após a inserção). Agrupados/resolvidos/
    recusados não geram investigação — já estão na auditoria.
    """
    import consolidacao
    import relatorio
    saida = []
    for grupo in resultado["aceitos"]:
        r = consolidacao.investigar_loop(
            servidor, grupo.alerta.texto, dba=dba, os_admin=os_admin,
            trilha=trilha)
        linha = f"- {grupo.linha_evidencia()}"
        md = r["relatorio_md"].replace(
            "- Roteamento determinístico:",
            linha + "\n- Roteamento determinístico:", 1)
        erros = relatorio.validar_relatorio(md)
        r = {**r, "relatorio_md": md, "relatorio_erros": erros,
             "fonte": grupo.evidencia_entrada()}
        if erros:
            r["degradacoes"] = list(r["degradacoes"]) + [
                "relatório com evidência de entrada fora do schema "
                "(degradação declarada): " + "; ".join(erros)]
        saida.append(r)
    return saida


def resumo_resultado(resultado: dict) -> dict:
    """Resumo serializável do lote (sem objetos Grupo)."""
    return {
        "investigacao_id": resultado["investigacao_id"],
        "decisoes": resultado["decisoes"],
        "aceitos": [g.evidencia_entrada()
                    for g in resultado["aceitos"]],
        "agrupados": [g.evidencia_entrada()
                      for g in resultado["agrupados"]],
        "resolvidos": [g.evidencia_entrada()
                       for g in resultado["resolvidos"]],
        "recusados": resultado["recusados"],
        "degradacao_fonte": resultado.get("degradacao_fonte"),
        "novo_cursor": resultado.get("novo_cursor"),
        "segundos_fonte": resultado.get("segundos_fonte"),
    }
