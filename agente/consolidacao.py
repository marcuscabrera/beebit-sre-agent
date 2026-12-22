#!/usr/bin/env python3
"""Consolidação de evidências e loop de investigação (Fase E da v2).

Fecha o circuito entre triagem, especialistas (DBA Fase C, OS Admin
Fase D) e relatório de 9 seções:

1. `agente.triar` classifica o alerta (piso determinístico da Fase A).
2. `roteador.rotear` decide em código quais especialistas entram —
   o LLM não escolhe especialista — e a decisão vai para a auditoria.
3. Especialistas acionados coletam via allowlist+auditoria com o
   mesmo `investigacao_id` e a trilha compartilhada. Antes da
   hipótese, agregados determinísticos calculados em código sobre a
   evidência coletada entram no prompt como evidência citável: o
   modelo lê "240 falhas de autenticacao na janela" em vez de
   inferir volume de linhas repetidas no contexto curto.
4. A consolidação cita cada evidência (coletor, operação, agregado),
   registra evidência coletada e não citada como ruído, ancora
   correlações sintoma × evidência em código e declara
   consenso/conflito entre especialistas sem resolver em silêncio.
5. O relatório de 9 seções (relatorio.py) é gerado e validado por
   schema determinístico; inválido degrada declarado, nunca sai
   silenciosamente fora do schema.

Degradação nunca aborta: triagem que falha, especialista não
configurado, coletor indisponível/timeout ou exceção de especialista
viram lacuna declarada na seção correspondente e a investigação
completa com o que há. `com_especialistas=False` é o braço A/B:
mesmo caso, só triagem+relatório, para medir o que o especialista
adiciona à causa/ação.

Só stdlib; neste repo os especialistas usam adaptadores sintéticos.
"""
import json
import re
import time
import unicodedata
from collections import Counter
from datetime import datetime, timezone

import agente
import auditoria
import relatorio
import roteador
import seguranca

# ---------------------------------------------------------- agregados
# Genéricos para qualquer coleta repetitiva/contagem: nenhum campo de
# fixture é conhecido aqui. Campo de contagem é reconhecido pelo nome
# (falhas_*, *_count, sessoes, reinicios...), percentual saturado
# pelo sufixo _pct, repetição pelo padrão da linha com dígitos
# normalizados. Limiares evitam citar ruído de contagem 1.

_CAMPO_CONTAGEM = re.compile(
    r"(falhas|erros|reinicios|tentativas|contagem|quantidade|total|"
    r"count|sessoes|conexoes|bloqueios|waits|waiting)")
_MAX_AGREGADOS = 8


def _humanizar_contagem(campo: str, valor) -> str:
    """`falhas_autenticacao_janela` + 240 -> frase citável genérica."""
    tokens = campo.split("_")
    janela = tokens[-1] == "janela"
    if janela:
        tokens = tokens[:-1]
    if len(tokens) > 1 and tokens[0] in (
            "falhas", "erros", "reinicios", "tentativas"):
        texto = f"{valor} {tokens[0]} de {' '.join(tokens[1:])}"
    else:
        texto = f"{valor} em {' '.join(tokens)}"
    if janela:
        texto += " na janela"
    return texto


def _padrao_linha(linha: dict) -> str:
    """Linha canônica com dígitos normalizados (repetição com variação
    de id/tentativa conta como o mesmo padrão)."""
    canonica = json.dumps(linha, ensure_ascii=False, sort_keys=True,
                          default=str)
    return re.sub(r"\d+", "#", canonica)


def agregados_de_evidencias(evidencias: list[dict]) -> list[dict]:
    """Agregados determinísticos estruturados sobre evidências.

    Cada agregado: {operacao, tipo, texto, magnitude}. Tipos:
    contagem (máximo de campo de contagem >= 2), percentual
    (máximo de campo *_pct >= 90), repeticao (padrão de linha
    repetido >= 2) e linhas (total coletado na operação, só quando
    > 1 e sem agregado mais específico da operação).
    """
    agregados: list[dict] = []
    for ev in evidencias:
        operacao = ev["operacao"]
        linhas = ev.get("linhas") or []
        especificos = 0
        # Máximos numéricos por campo.
        maximos: dict[str, float] = {}
        for linha in linhas:
            for campo, valor in linha.items():
                if isinstance(valor, bool) or not isinstance(
                        valor, (int, float)):
                    continue
                if campo not in maximos or valor > maximos[campo]:
                    maximos[campo] = valor
        for campo, valor in sorted(maximos.items()):
            if campo.endswith("_pct") and valor >= 90:
                nome = campo[:-4].replace("_", " ")
                agregados.append({
                    "operacao": operacao, "tipo": "percentual",
                    "texto": f"{nome} maximo de {valor:g}% "
                             f"({operacao})",
                    "magnitude": valor})
                especificos += 1
            elif _CAMPO_CONTAGEM.search(campo) and valor >= 2:
                agregados.append({
                    "operacao": operacao, "tipo": "contagem",
                    "texto": f"{_humanizar_contagem(campo, valor)} "
                             f"({operacao})",
                    "magnitude": valor})
                especificos += 1
        # Linhas repetidas (padrão idêntico a menos de dígitos).
        padroes = Counter(_padrao_linha(linha) for linha in linhas)
        for padrao, repeticoes in padroes.most_common(2):
            if repeticoes >= 2 and len(linhas) > 1:
                resumo = padrao[:140]
                agregados.append({
                    "operacao": operacao, "tipo": "repeticao",
                    "texto": f"{repeticoes} linhas semelhantes em "
                             f"{operacao}: {resumo}",
                    "magnitude": repeticoes})
                especificos += 1
        total = ev.get("total_linhas_coletadas", len(linhas))
        if total > 1 and not especificos:
            agregados.append({
                "operacao": operacao, "tipo": "linhas",
                "texto": f"{total} linhas coletadas em {operacao}",
                "magnitude": total})
    # Maiores magnitudes primeiro; teto para caber no contexto curto.
    agregados.sort(key=lambda a: -a["magnitude"])
    return agregados[:_MAX_AGREGADOS]


def agregados_textuais(evidencias: list[dict]) -> list[str]:
    """Textos dos agregados — é o que entra no prompt do especialista
    (callback `agregador` de coletor_banco/coletor_host)."""
    return [a["texto"] for a in agregados_de_evidencias(evidencias)]


# --------------------------------------------------------- consolidação

def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto).lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _coletas_do_resultado(especialista: str, resultado: dict) -> list[dict]:
    chave = "consultas" if especialista == "dba" else "coletas"
    return resultado.get(chave) or []


def consolidar(resultados: dict) -> dict:
    """Evidências citadas/rastreáveis + ruído, a partir dos
    especialistas executados (`{"dba": r|None, "os": r|None}`).

    Citada = operação nomeada no texto da hipótese do especialista
    ou agregado da operação cujo número aparece na evidência citada.
    Coletada, útil e não citada = ruído registrado (sinal de
    roteamento ansioso). Degradada não é ruído: é lacuna.
    """
    evidencias: list[dict] = []
    ruido: list[dict] = []
    degradacoes: list[str] = []
    contador = 0
    for especialista in ("dba", "os"):
        resultado = resultados.get(especialista)
        if not resultado or not resultado.get("acionado"):
            continue
        texto_hipotese = _norm(
            (resultado.get("causa_provavel") or "") + " "
            + (resultado.get("evidencia_citada") or ""))
        for coleta in _coletas_do_resultado(especialista, resultado):
            degradacao = (coleta.get("degradacao_banco")
                          or coleta.get("degradacao_host"))
            if degradacao:
                degradacoes.append(
                    f"{coleta['coletor']}/{coleta['operacao']}: "
                    f"{degradacao}")
                continue
            contador += 1
            agregados = [a["texto"] for a in
                         agregados_de_evidencias([coleta])]
            citada = coleta["operacao"] in texto_hipotese or any(
                re.search(rf"\b{re.escape(str(int(a['magnitude'])))}"
                          r"\b", texto_hipotese)
                for a in agregados_de_evidencias([coleta])
                if float(a["magnitude"]).is_integer())
            registro = {
                "id": f"ev-{contador:02d}",
                "especialista": especialista,
                "coletor": coleta["coletor"],
                "operacao": coleta["operacao"],
                "linhas_total": coleta.get(
                    "total_linhas_coletadas",
                    len(coleta.get("linhas") or [])),
                "truncado": bool(coleta.get("truncado")),
                "agregados": agregados,
                "citada": citada,
            }
            evidencias.append(registro)
            if not citada:
                ruido.append(registro)
    return {"evidencias": evidencias, "ruido": ruido,
            "degradacoes": degradacoes}


# ---------------------------------------------------------- correlação

_SINTOMA_LATENCIA = re.compile(r"\b(latencia|lento|lenta|timeout|"
                               r"demorando|p99)\b")
_SINTOMA_ERRO = re.compile(r"\b(erro|erros|falha|falhas|5xx|500|"
                           r"fora do ar|caiu|indisponivel)\b")
_OPS_BANCO_ANCORA = ("waits_resumo", "locks_bloqueios")
_OPS_HOST_ANCORA = ("servicos_estado", "eventos_recentes",
                    "logs_recentes", "kernel_oom_eventos",
                    "patch_autenticacao_resumo")


def correlacionar(alerta_sanitizado: str, evidencias: list[dict]) -> list[dict]:
    """Âncoras determinísticas sintoma × evidência, em código.

    Latência de aplicação × wait/lock de banco; erro de aplicação ×
    serviço/evento de host. A âncora é cálculo sobre o que foi
    coletado; quem classifica a hipótese é a consolidação, não o
    modelo inventando a correlação.
    """
    texto = _norm(alerta_sanitizado)
    correlacoes = []
    if _SINTOMA_LATENCIA.search(texto):
        for ev in evidencias:
            if (ev["especialista"] == "dba"
                    and ev["operacao"] in _OPS_BANCO_ANCORA
                    and ev["linhas_total"] > 0):
                detalhe = ("; ".join(ev["agregados"])
                           if ev["agregados"] else
                           f"{ev['linhas_total']} linhas")
                correlacoes.append({
                    "sintoma": "latencia",
                    "evidencia_id": ev["id"],
                    "ancora": f"latencia do alerta x {ev['id']} "
                              f"({ev['coletor']}/{ev['operacao']}): "
                              f"{detalhe} — sintoma compativel com "
                              "espera/bloqueio no banco, nao prova "
                              "causalidade sozinho"})
    if _SINTOMA_ERRO.search(texto):
        for ev in evidencias:
            if (ev["especialista"] == "os"
                    and ev["operacao"] in _OPS_HOST_ANCORA
                    and ev["linhas_total"] > 0):
                detalhe = ("; ".join(ev["agregados"])
                           if ev["agregados"] else
                           f"{ev['linhas_total']} linhas")
                correlacoes.append({
                    "sintoma": "erro",
                    "evidencia_id": ev["id"],
                    "ancora": f"erro/falha do alerta x {ev['id']} "
                              f"({ev['coletor']}/{ev['operacao']}): "
                              f"{detalhe} — evento de host na mesma "
                              "janela do sintoma, nao prova "
                              "causalidade sozinho"})
    return correlacoes


# ------------------------------------------------- hipóteses e conflito

_STOPWORDS = {"para", "com", "sem", "que", "uma", "dos", "das", "por",
              "pelo", "pela", "esta", "este", "isso", "como", "mais",
              "muito", "sobre", "entre", "apos", "antes", "durante",
              "evidencia", "coletada", "janela", "servico", "host"}


def _tokens(texto: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{4,}", _norm(texto))
            if t not in _STOPWORDS}


def _hipotese_especialista(especialista: str, resultado: dict,
                           evidencias: list[dict],
                           correlacoes: list[dict],
                           outro: dict | None) -> dict:
    rotulo = "banco (DBA)" if especialista == "dba" else "host (OS Admin)"
    chave = "hipotese_banco" if especialista == "dba" else "hipotese_host"
    citadas = [ev for ev in evidencias
               if ev["especialista"] == especialista and ev["citada"]]
    ancorada = any(c["evidencia_id"] in {ev["id"] for ev in citadas}
                   for c in correlacoes)
    if resultado.get(chave):
        favoravel = resultado.get("evidencia_citada") or ""
        ids = ", ".join(ev["id"] for ev in citadas)
        if ids:
            favoravel += f" [evidências: {ids}]"
        agregados = [a for ev in citadas for a in ev["agregados"]]
        if agregados:
            favoravel += " Agregados: " + "; ".join(agregados) + "."
        if outro and outro.get("acionado") and not (
                outro.get("hipotese_banco") or outro.get("hipotese_host")):
            contraria = ("o outro especialista investigou a camada dele "
                         "e declarou ausência de evidência; a hipótese "
                         "fica restrita a esta camada até teste cruzado")
        elif outro and (outro.get("hipotese_banco")
                        or outro.get("hipotese_host")):
            contraria = ("o outro especialista também sustenta hipótese "
                         "na camada dele; contribuição relativa não "
                         "resolvida nesta investigação")
        else:
            contraria = ("nenhuma evidência contrária coletada nas "
                         "fontes disponíveis; fontes de borda/"
                         "Kubernetes/Git não plugadas (lacuna)")
        return {
            "titulo": f"Hipótese de {rotulo}",
            "hipotese": resultado.get("causa_provavel") or "",
            "favoravel": favoravel,
            "contraria": contraria,
            "teste": resultado.get("proximo_passo") or
                     "Repetir a coleta somente leitura do catálogo",
            "classificacao": "Provável" if ancorada else "Possível",
            "confianca": "média" if ancorada else "baixa",
            "motivo_confianca": (
                "evidência citada com âncora sintoma × evidência em "
                "código; falta teste para Confirmada" if ancorada else
                "evidência citada pelo especialista, sem âncora de "
                "correlação determinística"),
        }
    degradacao = (resultado.get("degradacao_banco")
                  or resultado.get("degradacao_host"))
    if degradacao and not citadas:
        return {
            "titulo": f"Hipótese de {rotulo} não testável nesta rodada",
            "hipotese": f"causa na camada de {rotulo} (não afirmada: "
                        "coleta degradada)",
            "favoravel": "sinal da camada presente no alerta, que "
                         "acionou o especialista pelo roteador",
            "contraria": f"coleta degradada declarada: {degradacao}",
            "teste": resultado.get("proximo_passo") or
                     "Verificar disponibilidade e repetir a coleta "
                     "somente leitura",
            "classificacao": "Possível",
            "confianca": "baixa",
            "motivo_confianca": "sem evidência coletável; hipótese "
                                "não inventada",
        }
    return {
        "titulo": f"Causa de {rotulo} descartada nesta janela",
        "hipotese": f"causa na camada de {rotulo}",
        "favoravel": "sinal da camada presente no alerta, que "
                     "acionou o especialista pelo roteador",
        "contraria": "especialista coletou pelo catálogo e declarou "
                     "ausência de evidência de anomalia: "
                     + (resultado.get("causa_provavel") or
                        "sem evidência"),
        "teste": resultado.get("proximo_passo") or
                 "Repetir a coleta somente leitura em janela com "
                 "sintoma",
        "classificacao": "Descartada",
        "confianca": "média",
        "motivo_confianca": "coleta completa sem anomalia citável; "
                            "reabrir só com fato novo",
    }


def _consenso_conflito(resultados: dict) -> str | None:
    dba, os_admin = resultados.get("dba"), resultados.get("os")
    if not (dba and os_admin and dba.get("acionado")
            and os_admin.get("acionado")):
        return None
    hip_dba = bool(dba.get("hipotese_banco"))
    hip_os = bool(os_admin.get("hipotese_host"))
    if hip_dba and hip_os:
        comuns = _tokens(dba.get("causa_provavel") or "") & _tokens(
            os_admin.get("causa_provavel") or "")
        if len(comuns) >= 2:
            return ("consenso parcial: ambos os especialistas sustentam "
                    "hipótese e as causas convergem nos termos "
                    + ", ".join(sorted(comuns))
                    + "; contribuição de cada camada segue em aberto "
                      "até o teste de validação")
        return ("conflito declarado: banco e host sustentam hipóteses "
                "em camadas distintas sem convergência textual; o "
                "relatório mantém as duas classificadas e não resolve "
                "o conflito em silêncio — tratar como contribuintes "
                "até o teste cruzado da seção 8")
    if hip_dba != hip_os:
        quem = "banco (DBA)" if hip_dba else "host (OS Admin)"
        return (f"sem conflito: só {quem} sustenta hipótese com "
                "evidência citada; o outro especialista declarou "
                "ausência na camada dele")
    return ("consenso de ausência: nenhum especialista sustenta "
            "hipótese nas camadas investigadas")


# ---------------------------------------------------------------- loop

def investigar_loop(servidor, alerta: str, dba=None, os_admin=None,
                    trilha=None, com_especialistas: bool = True) -> dict:
    """Loop completo: triagem → roteamento → especialistas →
    consolidação → relatório de 9 seções validado.

    `dba`/`os_admin` são especialistas já construídos pelo chamador
    (adaptador sintético neste repo); para a trilha ser única, o
    chamador os constrói com a mesma `trilha` passada aqui. Sem
    `trilha`, uma em memória é criada e devolvida nos registros.
    Especialista acionado pelo roteador mas não configurado degrada
    declarado. Nunca aborta por degradação de coletor/triagem.
    """
    inicio = time.time()
    investigacao_id = auditoria.novo_id_investigacao()
    trilha = trilha or auditoria.TrilhaAuditoria(caminho=None)
    # Fase F: decisoes de escalonamento entram na mesma trilha/ID.
    if hasattr(servidor, "definir_contexto_auditoria"):
        servidor.definir_contexto_auditoria(trilha, investigacao_id)
    decisoes_inicio = len(getattr(servidor, "decisoes", []))
    alerta_limpo = seguranca.preparar_nao_confiavel(
        alerta.strip()[:agente.MAX_ALERTA], limite=agente.MAX_ALERTA)
    eventos = []
    degradacoes: list[str] = []
    lacunas = [
        "borda (edge/CDN e balanceador): fonte não plugada neste "
        "loop; obter status da borda/origem e âncoras da janela "
        "para separar sintoma de causa",
        "Kubernetes: fonte não plugada neste loop; obter eventos, "
        "reinícios/OOM e estado do proxy na janela",
        "Git e deploy: fonte não plugada neste loop; obter commits/"
        "deploys da janela de mudanças com horário efetivo",
    ]

    def evento(fonte, componente, descricao, evidencia="",
               hipotese="", confianca="média"):
        eventos.append({
            "quando": datetime.now(timezone.utc), "fonte": fonte,
            "componente": componente, "evento": descricao,
            "evidencia": evidencia, "hipotese": hipotese,
            "confianca": confianca})

    evento("alerta", "loop", "alerta recebido e sanitizado "
           "(mascaramento + anti-injection da Fase A)")

    # 1. Triagem (degrada declarada, não aborta).
    triagem = None
    degradacao_triagem = None
    try:
        triagem = agente.triar(servidor, alerta)
        evento("triagem", triagem["servico"],
               f"severidade {triagem['severidade']}; causa da "
               f"triagem: {triagem['causa_provavel']}")
        if triagem.get("degradacao_rag"):
            degradacoes.append(f"RAG: {triagem['degradacao_rag']}")
        esc = triagem.get("escalonamento") or {}
        if esc.get("degradacao_escalonamento"):
            degradacoes.append(
                f"escalonamento: {esc['degradacao_escalonamento']}")
    except Exception as e:  # schema/modelo: lacuna, não aborto
        degradacao_triagem = (f"triagem indisponível "
                              f"({type(e).__name__}: {e}); severidade "
                              "não classificada nesta rodada")
        degradacoes.append(degradacao_triagem)
        lacunas.append("triagem: modelo não devolveu schema válido; "
                       "repetir a triagem ou classificar manualmente")
        evento("triagem", "loop", degradacao_triagem, confianca="baixa")

    # 2. Roteamento determinístico + auditoria da decisão.
    decisao = roteador.rotear(alerta_limpo)
    roteador.registrar_decisao(trilha, investigacao_id, decisao,
                               executado=com_especialistas)
    evento("roteador", "loop",
           f"desfecho {decisao['desfecho']}: {decisao['motivo']}")

    # 3. Especialistas acionados (mesmo ID, trilha compartilhada,
    #    agregados determinísticos no prompt via callback).
    resultados: dict[str, dict | None] = {"dba": None, "os": None}
    if com_especialistas:
        for especialista, agente_esp, aciona in (
                ("dba", dba, decisao["aciona_dba"]),
                ("os", os_admin, decisao["aciona_os"])):
            if not aciona:
                continue
            rotulo = "banco (DBA)" if especialista == "dba" \
                else "host (OS Admin)"
            if agente_esp is None:
                degradacao = (f"especialista de {rotulo} acionado "
                              "pelo roteador mas não configurado "
                              "nesta execução; evidência da camada "
                              "não coletada")
                degradacoes.append(degradacao)
                lacunas.append(f"{rotulo}: configurar o especialista "
                               "(adaptador somente leitura) e repetir "
                               "a coleta pelo catálogo aprovado")
                evento("especialista", rotulo, degradacao,
                       confianca="baixa")
                continue
            try:
                resultado = agente_esp.investigar(
                    servidor, alerta,
                    investigacao_id=investigacao_id,
                    agregador=agregados_textuais,
                    sinal_externo=True)
            except Exception as e:  # degrada declarado, nunca aborta
                degradacao = (f"especialista de {rotulo} falhou "
                              f"({type(e).__name__}: {e}); hipótese "
                              "não inventada")
                degradacoes.append(degradacao)
                lacunas.append(f"{rotulo}: repetir a coleta somente "
                               "leitura após verificar o coletor")
                evento("especialista", rotulo, degradacao,
                       confianca="baixa")
                continue
            resultados[especialista] = resultado
            esc = resultado.get("escalonamento") or {}
            if esc.get("degradacao_escalonamento"):
                degradacoes.append(
                    "escalonamento: "
                    f"{esc['degradacao_escalonamento']}")
            chave_hip = ("hipotese_banco" if especialista == "dba"
                         else "hipotese_host")
            evento("especialista", rotulo,
                   f"acionado; hipótese={bool(resultado.get(chave_hip))}"
                   f"; causa: {resultado.get('causa_provavel') or '—'}")

    # 4. Consolidação citada + correlação + hipóteses classificadas.
    consolidacao = consolidar(resultados)
    degradacoes.extend(consolidacao["degradacoes"])
    if consolidacao["degradacoes"]:
        lacunas.append("coleta degradada (ver seção 6): repetir as "
                       "operações degradadas pelo catálogo aprovado "
                       "quando o coletor voltar")
    correlacoes = correlacionar(alerta_limpo, consolidacao["evidencias"])
    # Evidência citada pela âncora de correlação também é citada no
    # RCA (seção 6), não ruído.
    ancoradas = {c["evidencia_id"] for c in correlacoes}
    for ev in consolidacao["evidencias"]:
        if ev["id"] in ancoradas:
            ev["citada"] = True
    consolidacao["ruido"] = [ev for ev in consolidacao["evidencias"]
                             if not ev["citada"]]
    consenso = _consenso_conflito(resultados)

    hipoteses = []
    for especialista in ("dba", "os"):
        resultado = resultados.get(especialista)
        if resultado and resultado.get("acionado"):
            outro = resultados.get("os" if especialista == "dba"
                                   else "dba")
            hipoteses.append(_hipotese_especialista(
                especialista, resultado, consolidacao["evidencias"],
                correlacoes, outro))
    if triagem:
        hipoteses.append({
            "titulo": "Inferência da triagem (sem evidência coletada "
                      "própria)",
            "hipotese": triagem["causa_provavel"],
            "favoravel": "sintoma descrito no alerta sanitizado e "
                         "classificação da triagem"
                         + (f"; runbook citado: "
                            f"{triagem['fonte_runbook']}"
                            if triagem.get("fonte_runbook") else ""),
            "contraria": "inferência de modelo pequeno sem evidência "
                         "coletada que a sustente diretamente; vale "
                         "como Possível até a evidência das camadas "
                         "investigadas confirmar ou derrubar",
            "teste": triagem["proximo_passo"],
            "classificacao": "Possível",
            "confianca": "baixa",
            "motivo_confianca": "triagem classifica e sugere; não "
                                "coleta evidência",
        })
    for i, hip in enumerate(hipoteses, start=1):
        hip["id"] = f"H{i}"

    afirmadas = [h for h in hipoteses
                 if h["classificacao"] in ("Provável", "Confirmada")]
    possiveis = [h for h in hipoteses
                 if h["classificacao"] == "Possível"
                 and "triagem" not in h["titulo"].lower()]
    if afirmadas:
        principal = afirmadas[0]
        causa_raiz = {
            "texto": principal["hipotese"],
            "classificacao": principal["classificacao"],
            "confianca": principal["confianca"],
            "motivo_confianca": principal["motivo_confianca"]}
    elif possiveis:
        principal = possiveis[0]
        causa_raiz = {
            "texto": principal["hipotese"],
            "classificacao": "Possível",
            "confianca": principal["confianca"],
            "motivo_confianca": principal["motivo_confianca"]}
    elif triagem:
        causa_raiz = {
            "texto": triagem["causa_provavel"] + " (inferência da "
                     "triagem, sem evidência coletada que a confirme)",
            "classificacao": "Possível",
            "confianca": "baixa",
            "motivo_confianca": "nenhum especialista sustenta "
                                "hipótese nesta rodada"}
    else:
        causa_raiz = {
            "texto": "não determinada nesta rodada (triagem e/ou "
                     "coleta degradadas; ver lacunas)",
            "classificacao": "Possível",
            "confianca": "baixa",
            "motivo_confianca": "sem triagem nem evidência citável"}

    consultas = []
    if decisao["aciona_dba"]:
        consultas.append(
            "banco: repetir pelo catálogo aprovado as operações "
            "waits_resumo, locks_bloqueios, sessoes_ativas, "
            "saturacao_resumo e replicacao_estado na janela do "
            "sintoma e numa janela de comparação sem incidente")
    if decisao["aciona_os"]:
        consultas.append(
            "host: repetir pelo catálogo aprovado as coletas de "
            "serviços, eventos/logs, disco, CPU/memória e "
            "autenticação na janela do sintoma e numa janela de "
            "comparação sem incidente")
    consultas.append(
        "borda/Kubernetes/Git (quando as fontes forem plugadas): "
        "status e âncoras da janela, eventos do cluster e deploys "
        "da janela de mudanças, sempre somente leitura")

    mitigacao = []
    for especialista in ("dba", "os"):
        resultado = resultados.get(especialista)
        if resultado and resultado.get("proximo_passo"):
            rotulo = "DBA" if especialista == "dba" else "OS Admin"
            mitigacao.append(f"({rotulo}, somente leitura) "
                             f"{resultado['proximo_passo']}")
    if triagem:
        mitigacao.append(f"(triagem) {triagem['proximo_passo']}")

    evento("consolidacao", "loop",
           f"{len(consolidacao['evidencias'])} evidências citáveis, "
           f"{len(consolidacao['ruido'])} de ruído, "
           f"{len(correlacoes)} âncoras de correlação")

    # 5. Relatório de 9 seções + validação determinística.
    md = relatorio.gerar_relatorio({
        "investigacao_id": investigacao_id,
        "alerta_sanitizado": alerta_limpo,
        "triagem": triagem,
        "roteamento": decisao,
        "com_especialistas": com_especialistas,
        "hipoteses": hipoteses,
        "causa_raiz": causa_raiz,
        "consenso_conflito": consenso,
        "evidencias": consolidacao["evidencias"],
        "ruido": consolidacao["ruido"],
        "correlacoes": correlacoes,
        "degradacoes": degradacoes,
        "lacunas": lacunas,
        "consultas_recomendadas": consultas,
        "mitigacao": mitigacao,
        "eventos": eventos,
    })
    erros = relatorio.validar_relatorio(md)
    if erros:
        degradacoes.append("relatório fora do schema de 9 seções "
                           "(degradação declarada): "
                           + "; ".join(erros))

    return {
        "investigacao_id": investigacao_id,
        "triagem": triagem,
        "degradacao_triagem": degradacao_triagem,
        "roteamento": decisao,
        "com_especialistas": com_especialistas,
        "especialistas": resultados,
        "consolidacao": consolidacao,
        "correlacoes": correlacoes,
        "consenso_conflito": consenso,
        "hipoteses": hipoteses,
        "causa_raiz": causa_raiz,
        "degradacoes": degradacoes,
        "lacunas": lacunas,
        "relatorio_md": md,
        "relatorio_erros": erros,
        "escalonamento_decisoes": list(
            getattr(servidor, "decisoes", []))[decisoes_inicio:],
        "auditoria_registros": list(trilha.registros),
        "segundos": round(time.time() - inicio, 3),
    }
