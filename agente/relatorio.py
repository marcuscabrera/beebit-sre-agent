#!/usr/bin/env python3
"""Relatório de investigação no schema de 9 seções (Fase E da v2).

Gera o markdown do loop seguindo
`docs/template-investigacao-incidente.md`: sumário executivo, linha
do tempo correlacionada (UTC + local America/Sao_Paulo), correlações
de borda/Kubernetes/Git/logs-traces-dados-host, causa raiz e
hipóteses classificadas, plano de ação e consultas/lacunas. Seção
sem evidência declara a ausência e vira lacuna — nunca some.

O gerador é determinístico: monta o relatório a partir da triagem,
do roteamento, das evidências consolidadas e das hipóteses já
classificadas em código (consolidacao.py). O modelo não redige o
relatório livremente; ele só contribuiu triagem e hipóteses de
especialista dentro de schema validado.

`validar_relatorio` é o validador determinístico do schema: presença
e ordem das 9 seções, linha do tempo com UTC+local, hipóteses com
classificação/evidência favorável/contrária/teste, causa afirmada
(Confirmada/Provável) sem evidência citada reprova, e ausência
declarada sem lacuna correspondente na seção 9 reprova. Relatório
inválido degrada declarado no loop, nunca sai silenciosamente fora
do schema. Post-mortem continua draft-first e não é gerado aqui.

Só stdlib.
"""
import re
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

FUSO_LOCAL = ZoneInfo("America/Sao_Paulo")
AUSENCIA = "Sem evidência coletada nesta investigação"
CLASSIFICACOES = ("Confirmada", "Provável", "Possível", "Descartada")

SECOES = (
    "1. Sumário executivo",
    "2. Linha do tempo correlacionada",
    "3. Correlação de borda",
    "4. Correlação Kubernetes",
    "5. Correlação Git e deploy",
    "6. Correlação de logs, traces, dados, host e coleta local",
    "7. Causa raiz e hipóteses",
    "8. Plano de ação",
    "9. Consultas recomendadas e lacunas de dados",
)


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _celula(texto) -> str:
    """Texto seguro para célula de tabela markdown (uma linha)."""
    return str(texto).replace("|", "/").replace("\n", " ").strip()


def _fmt_utc(quando: datetime) -> str:
    return quando.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _fmt_local(quando: datetime) -> str:
    return quando.astimezone(FUSO_LOCAL).strftime(
        "%Y-%m-%d %H:%M:%S America/Sao_Paulo")


def gerar_relatorio(ctx: dict) -> str:
    """Monta o markdown das 9 seções a partir do contexto do loop.

    `ctx`: investigacao_id, alerta_sanitizado, triagem (ou None),
    degradacao_triagem, roteamento, hipoteses (lista classificada),
    causa_raiz {texto, classificacao}, consenso_conflito,
    evidencias (consolidadas), ruido, correlacoes, degradacoes,
    lacunas, consultas_recomendadas, eventos (linha do tempo),
    com_especialistas.
    """
    triagem = ctx.get("triagem") or {}
    roteamento = ctx["roteamento"]
    hipoteses = ctx.get("hipoteses") or []
    causa = ctx.get("causa_raiz") or {}
    lacunas = list(ctx.get("lacunas") or [])
    degradacoes = list(ctx.get("degradacoes") or [])
    evidencias = ctx.get("evidencias") or []
    ruido = ctx.get("ruido") or []
    correlacoes = ctx.get("correlacoes") or []

    linhas: list[str] = []
    linhas.append("# Relatório de investigação de incidente")
    linhas.append("")
    linhas.append(f"- Investigação: `{ctx['investigacao_id']}`")
    linhas.append("- Método: correlação somente leitura; fato, "
                  "inferência e lacuna separados; remediação é "
                  "recomendação para aprovação humana.")
    linhas.append("")

    # ------------------------------------------------------ 1. sumário
    linhas.append(f"## {SECOES[0]}")
    linhas.append("")
    if triagem:
        linhas.append(
            f"- Severidade da triagem: **{triagem['severidade']}**"
            + (f" (piso determinístico: {triagem['piso_aplicado']})"
               if triagem.get("piso_aplicado") else ""))
        linhas.append(f"- Serviço/componente afetado (triagem): "
                      f"{triagem['servico']}")
    else:
        linhas.append("- Severidade da triagem: não classificada "
                      "(triagem degradada, ver lacunas).")
    linhas.append(f"- Alerta (sanitizado): {ctx['alerta_sanitizado']}")
    linhas.append(f"- Roteamento determinístico: "
                  f"**{roteamento['desfecho']}** — {roteamento['motivo']}")
    if not ctx.get("com_especialistas", True):
        linhas.append("- Rodada A/B **sem especialistas**: só triagem "
                      "e relatório, para comparação com a rodada com "
                      "especialistas do mesmo caso.")
    linhas.append(
        f"- Causa raiz mais provável: "
        f"{causa.get('texto', 'não determinada')} (Classificação: "
        f"{causa.get('classificacao', 'Possível')}; confiança "
        f"{causa.get('confianca', 'baixa')} — "
        f"{causa.get('motivo_confianca', 'evidência limitada')}).")
    if ctx.get("consenso_conflito"):
        linhas.append(f"- Consenso/conflito entre especialistas: "
                      f"{ctx['consenso_conflito']}")
    if degradacoes:
        linhas.append("- Degradações declaradas: "
                      + "; ".join(degradacoes))
    linhas.append("")

    # ---------------------------------------------- 2. linha do tempo
    linhas.append(f"## {SECOES[1]}")
    linhas.append("")
    linhas.append("| Timestamp UTC | Timestamp local "
                  "(America/Sao_Paulo) | Fonte | Componente | Evento | "
                  "Evidência | Hipótese | Confiança |")
    linhas.append("|---|---|---|---|---|---|---|---|")
    for evento in ctx.get("eventos") or []:
        quando = evento["quando"]
        linhas.append(
            f"| {_fmt_utc(quando)} | {_fmt_local(quando)} | "
            f"{_celula(evento.get('fonte', ''))} | "
            f"{_celula(evento.get('componente', ''))} | "
            f"{_celula(evento.get('evento', ''))} | "
            f"{_celula(evento.get('evidencia', ''))} | "
            f"{_celula(evento.get('hipotese', ''))} | "
            f"{_celula(evento.get('confianca', ''))} |")
    linhas.append("")
    linhas.append("Correlação temporal não é causalidade: a ordem "
                  "acima gera hipótese; a classificação da seção 7 "
                  "exige evidência favorável, contrária e teste.")
    linhas.append("")

    # --------------------------------- 3/4/5. correlações sem fonte
    for indice, fonte in ((2, "borda (edge/CDN e balanceador)"),
                          (3, "Kubernetes"),
                          (4, "Git e deploy")):
        linhas.append(f"## {SECOES[indice]}")
        linhas.append("")
        linhas.append(f"{AUSENCIA} de {fonte}: nenhuma fonte desta "
                      "categoria está plugada neste loop. Lacuna "
                      "registrada na seção 9; sintoma desta camada "
                      "não é afirmado nem descartado sem a fonte.")
        linhas.append("")

    # ------------------------------------------------------ 6. logs etc
    linhas.append(f"## {SECOES[5]}")
    linhas.append("")
    if evidencias:
        linhas.append("Evidências coletadas pelos especialistas via "
                      "catálogo aprovado (allowlist + auditoria), "
                      "citadas com coletor, operação e agregado "
                      "determinístico quando aplicável:")
        linhas.append("")
        linhas.append("| ID | Especialista | Coletor | Operação | "
                      "Linhas | Agregados determinísticos | Citada no RCA |")
        linhas.append("|---|---|---|---|---|---|---|")
        for ev in evidencias:
            agregados = "; ".join(ev.get("agregados") or []) or "—"
            linhas.append(
                f"| {ev['id']} | {ev['especialista']} | "
                f"{ev['coletor']} | {ev['operacao']} | "
                f"{ev['linhas_total']} | {_celula(agregados)} | "
                f"{'sim' if ev.get('citada') else 'não (ruído)'} |")
        linhas.append("")
    else:
        linhas.append(f"{AUSENCIA} de banco/host: nenhum especialista "
                      "foi acionado ou nenhuma coleta retornou "
                      "evidência. Lacuna registrada na seção 9.")
        linhas.append("")
    if correlacoes:
        linhas.append("Correlações sintoma × evidência (âncoras "
                      "determinísticas em código):")
        linhas.append("")
        for cor in correlacoes:
            linhas.append(f"- {cor['ancora']}")
        linhas.append("")
    if ruido:
        linhas.append("Evidência coletada e não citada no RCA "
                      "(registrada como ruído, sinal de roteamento "
                      "ansioso a revisar): "
                      + ", ".join(f"{r['id']} ({r['coletor']}/"
                                  f"{r['operacao']})" for r in ruido)
                      + ".")
        linhas.append("")
    if degradacoes:
        linhas.append("Degradações de coleta declaradas (a "
                      "investigação seguiu sem abortar):")
        linhas.append("")
        for degradacao in degradacoes:
            linhas.append(f"- {degradacao}")
        linhas.append("")

    # ------------------------------------------------------ 7. causa
    linhas.append(f"## {SECOES[6]}")
    linhas.append("")
    linhas.append(f"Causa raiz mais provável: "
                  f"{causa.get('texto', 'não determinada')} "
                  f"(Classificação: "
                  f"{causa.get('classificacao', 'Possível')}).")
    linhas.append("")
    if ctx.get("consenso_conflito"):
        linhas.append(f"Consenso/conflito: {ctx['consenso_conflito']}")
        linhas.append("")
    for hip in hipoteses:
        linhas.append(f"### {hip['id']} — {hip['titulo']}")
        linhas.append("")
        linhas.append(f"- Hipótese: {hip['hipotese']}")
        linhas.append(f"- Evidência favorável: {hip['favoravel']}")
        linhas.append(f"- Evidência contrária: {hip['contraria']}")
        linhas.append(f"- Teste de validação: {hip['teste']}")
        linhas.append(f"- Classificação: {hip['classificacao']}")
        linhas.append(f"- Confiança: {hip['confianca']} — "
                      f"{hip['motivo_confianca']}")
        linhas.append("")

    # ------------------------------------------------------ 8. plano
    linhas.append(f"## {SECOES[7]}")
    linhas.append("")
    linhas.append("Toda ação abaixo é recomendação para aprovação "
                  "humana; o agente é somente leitura.")
    linhas.append("")
    linhas.append("### Mitigação imediata recomendada")
    linhas.append("")
    for item in ctx.get("mitigacao") or [
            "Nenhuma mitigação afirmada sem evidência; validar as "
            "hipóteses da seção 7 antes de agir."]:
        linhas.append(f"- {item}")
    linhas.append("")
    linhas.append("### Validações pendentes")
    linhas.append("")
    for hip in hipoteses:
        linhas.append(f"- {hip['id']}: {hip['teste']}")
    if not hipoteses:
        linhas.append("- Coletar a evidência das lacunas da seção 9.")
    linhas.append("")
    linhas.append("### Prevenção estrutural, observabilidade e capacity")
    linhas.append("")
    for item in ctx.get("prevencao") or [
            "Revisar alertas e limiares do sintoma após a causa ser "
            "confirmada; registrar a evidência que faltou como "
            "lacuna de observabilidade."]:
        linhas.append(f"- {item}")
    linhas.append("")

    # ------------------------------------------------------ 9. lacunas
    linhas.append(f"## {SECOES[8]}")
    linhas.append("")
    linhas.append("Consultas somente leitura recomendadas (catálogo "
                  "aprovado ou fonte plugável, com placeholders "
                  "preenchíveis por quem executa):")
    linhas.append("")
    for consulta in ctx.get("consultas_recomendadas") or []:
        linhas.append(f"- {consulta}")
    if not ctx.get("consultas_recomendadas"):
        linhas.append("- Repetir a coleta dos especialistas acionados "
                      "pelo catálogo aprovado após a janela do "
                      "sintoma, comparando com janela sem incidente.")
    linhas.append("")
    linhas.append("Lacunas de dados (o que falta, por que limita a "
                  "conclusão e como obter):")
    linhas.append("")
    for lacuna in lacunas:
        linhas.append(f"- Lacuna: {lacuna}")
    if not lacunas:
        linhas.append("- Lacuna: nenhuma lacuna registrada nesta "
                      "investigação.")
    linhas.append("")
    return "\n".join(linhas)


# ------------------------------------------------------------ validador

def _secoes(md: str) -> list[tuple[str, int, str]]:
    """[(titulo, posicao, corpo)] das seções `## N. ...` na ordem."""
    achadas = []
    for m in re.finditer(r"^## (.+)$", md, re.M):
        titulo = m.group(1).strip()
        if re.match(r"^[1-9]\. ", titulo):
            achadas.append((titulo, m.start(), m.end()))
    resultado = []
    for i, (titulo, inicio, fim_titulo) in enumerate(achadas):
        fim = achadas[i + 1][1] if i + 1 < len(achadas) else len(md)
        resultado.append((titulo, inicio, md[fim_titulo:fim]))
    return resultado


_SEM_EVIDENCIA = ("nenhuma", "sem evidencia", "ausencia de evidencia",
                  "nao coletada", "—", "-")


def validar_relatorio(md: str) -> list[str]:
    """Erros de schema do relatório; lista vazia = válido.

    Determinístico e sem modelo: presença/ordem das 9 seções, linha
    do tempo com UTC+local, hipóteses completas e classificadas,
    causa afirmada sem evidência citada e lacuna omitida reprovam.
    """
    erros: list[str] = []
    secoes = _secoes(md)
    titulos = [t for t, _, _ in secoes]
    if titulos != list(SECOES):
        faltando = [s for s in SECOES if s not in titulos]
        if faltando:
            erros.append(f"secoes faltando: {faltando}")
        elif len(titulos) == len(SECOES):
            erros.append(f"secoes fora de ordem: {titulos}")
        else:
            erros.append(f"secoes inesperadas: {titulos}")
        # Sem as 9 seções o resto da validação não é confiável.
        return erros
    corpo = {titulo: texto for titulo, _, texto in secoes}

    # Linha do tempo: tabela com UTC e local lado a lado.
    tempo = corpo[SECOES[1]]
    if "UTC" not in tempo or "America/Sao_Paulo" not in tempo:
        erros.append("linha do tempo sem UTC+local (America/Sao_Paulo)")
    if not re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", tempo):
        erros.append("linha do tempo sem timestamp UTC na tabela")

    # Hipóteses: blocos ### H<n> completos e classificados.
    causa = corpo[SECOES[6]]
    blocos = re.split(r"^### ", causa, flags=re.M)[1:]
    if not blocos:
        erros.append("secao 7 sem nenhuma hipotese classificada")
    for bloco in blocos:
        rotulo = bloco.split("—")[0].strip()[:20]
        campos = {}
        for campo in ("Evidência favorável", "Evidência contrária",
                      "Teste de validação", "Classificação"):
            m = re.search(rf"- {re.escape(campo)}:\s*(.+)", bloco)
            campos[campo] = m.group(1).strip() if m else ""
            if not campos[campo]:
                erros.append(f"hipotese {rotulo} sem {campo.lower()}")
        classificacao = campos["Classificação"]
        if classificacao and classificacao not in CLASSIFICACOES:
            erros.append(f"hipotese {rotulo} com classificacao "
                         f"invalida: {classificacao!r}")
        if classificacao in ("Confirmada", "Provável"):
            favoravel = _norm(campos["Evidência favorável"])
            if (not favoravel or favoravel.startswith(_SEM_EVIDENCIA)):
                erros.append(
                    f"hipotese {rotulo} {classificacao} sem evidencia "
                    "citada (causa afirmada sem evidencia reprova)")

    # Causa raiz do sumário/seção 7 precisa declarar classificação.
    if "Classificação:" not in corpo[SECOES[0]] \
            and "Classificacao:" not in corpo[SECOES[0]]:
        erros.append("sumario executivo sem classificacao da causa")

    # Lacuna omitida: ausência declarada exige lacuna na seção 9.
    ausencia_declarada = any(AUSENCIA in corpo[s] for s in SECOES[2:6])
    lacunas = corpo[SECOES[8]]
    if ausencia_declarada and "lacuna" not in _norm(lacunas):
        erros.append("ausencia declarada sem lacuna correspondente "
                     "na secao 9 (lacuna omitida reprova)")
    if "lacuna" not in _norm(lacunas):
        erros.append("secao 9 sem lista de lacunas")
    return erros
