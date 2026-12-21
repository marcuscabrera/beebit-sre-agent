#!/usr/bin/env python3
"""Roteador determinístico de sinais (Fase E da v2).

Decide, em código, quais especialistas entram na investigação:
DBA (banco), OS Admin (host), ambos ou nenhum. O LLM não escolhe
especialista — quem escolhe é esta lista versionada de sinais sobre
o alerta sanitizado, e a decisão entra na trilha de auditoria com os
sinais casados. Especialista acionado sem sinal polui o RCA com
contexto irrelevante; sinal sem acionamento perde a evidência que
ancoraria a hipótese. Precisão/revocação são medidas no eval de loop
(eval/casos-loop.json), não estimadas.

Sinais: os mesmos padrões das Fases C/D (`SINAIS_BANCO`/`SINAIS_HOST`,
reutilizados sem duplicar a lista) mais extensões genéricas abaixo
(plurais e sintomas inequívocos da camada). O comportamento de
`sinais_de_banco`/`sinais_de_host` não muda: o gate próprio de cada
especialista continua valendo fora do loop.

Negação: sinal negado na mesma oração não aciona — mesma regra
genérica do piso de severidade da Fase A (`seguranca.sinal_negado`):
negação em janela curta antes do sinal, fronteira de oração
reinicia o alcance. "Nenhum serviço fora do ar, nenhum erro" é
ausência declarada, não sintoma; já "nenhum erro no login. Serviço
caiu no host" aciona OS pelo segundo sinal, fora do alcance da
negação. Sinais negados são reportados à parte (`sinais_negados`),
para a auditoria mostrar o que foi suprimido e por quê.

Só stdlib. Nenhum texto bruto do alerta vai para a auditoria: só os
termos de sinal casados (vocabulário fechado da lista) e o desfecho.
"""
import re
import unicodedata

import coletor_banco
import coletor_host
import seguranca

# Extensões genéricas da Fase E sobre os sinais das Fases C/D:
# plurais que o padrão original não casa e sintomas inequívocos da
# camada. Lista fechada e versionada como código; ampliar é mudança
# revisada com gabarito novo no eval, não ajuste de prompt.
_SINAIS_BANCO_EXTRA = re.compile(
    r"\b(consultas lentas|bloqueios|transacoes|deadlocks|"
    r"conexoes esgotadas|sessoes suspensas|replica atrasada)\b")
_SINAIS_HOST_EXTRA = re.compile(
    r"\b(servicos (cairam|fora do ar|parados|falharam)|fora do ar|"
    r"reiniciando|processo encerrado|memoria esgotada|"
    r"cpu saturada|memoria saturada)\b")

_PADROES = {
    "dba": (coletor_banco.SINAIS_BANCO, _SINAIS_BANCO_EXTRA),
    "os": (coletor_host.SINAIS_HOST, _SINAIS_HOST_EXTRA),
}


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _sinais_casados(texto_norm: str, especialista: str):
    """(sinais válidos, sinais negados) de um especialista no texto.

    Cada ocorrência é julgada pela regra de negação da Fase A; o
    mesmo termo pode aparecer negado numa oração e válido em outra —
    vale o válido, e o negado fica registrado.
    """
    validos: list[str] = []
    negados: list[str] = []
    for padrao in _PADROES[especialista]:
        for m in padrao.finditer(texto_norm):
            termo = m.group(0)
            if seguranca.sinal_negado(texto_norm, m.start(), m.end()):
                if termo not in negados:
                    negados.append(termo)
            elif termo not in validos:
                validos.append(termo)
    return validos, negados


def rotear(alerta_sanitizado: str) -> dict:
    """Decisão de roteamento a partir do alerta já sanitizado.

    Retorna desfecho ("dba" | "os" | "ambos" | "nenhum"), flags por
    especialista, sinais casados e negados por especialista e o
    motivo legível. Função pura: não coleta, não chama modelo, não
    registra auditoria (quem registra é `registrar_decisao`).
    """
    texto = _normalizar(alerta_sanitizado)
    sinais: dict[str, list[str]] = {}
    negados: dict[str, list[str]] = {}
    for especialista in ("dba", "os"):
        sinais[especialista], negados[especialista] = _sinais_casados(
            texto, especialista)
    aciona_dba = bool(sinais["dba"])
    aciona_os = bool(sinais["os"])
    if aciona_dba and aciona_os:
        desfecho = "ambos"
    elif aciona_dba:
        desfecho = "dba"
    elif aciona_os:
        desfecho = "os"
    else:
        desfecho = "nenhum"
    partes = []
    if aciona_dba:
        partes.append("sinal de banco: " + ", ".join(sinais["dba"]))
    if aciona_os:
        partes.append("sinal de host: " + ", ".join(sinais["os"]))
    if not partes:
        partes.append("nenhum sinal de banco/host no alerta; "
                      "especialistas nao acionados")
        suprimidos = negados["dba"] + negados["os"]
        if suprimidos:
            partes.append("sinais negados na mesma oracao, "
                          "suprimidos: " + ", ".join(suprimidos))
    return {
        "desfecho": desfecho,
        "aciona_dba": aciona_dba,
        "aciona_os": aciona_os,
        "sinais": sinais,
        "sinais_negados": negados,
        "motivo": "; ".join(partes),
    }


def registrar_decisao(trilha, investigacao_id: str, decisao: dict,
                      *, executado: bool = True) -> dict:
    """Registra a decisão na trilha de auditoria da Fase A.

    `decisao` da trilha é "permitida" quando algum especialista é
    acionado de fato e "recusada" quando nenhum é (sem sinal, ou
    A/B com especialistas desligados: `executado=False`). Parâmetros
    levam só vocabulário fechado (sinais casados/negados, desfecho) —
    nunca o texto bruto do alerta, que pode conter segredo; o
    mascaramento da trilha é a segunda linha, não a primeira.
    """
    acionou = executado and decisao["desfecho"] != "nenhum"
    motivo = decisao["motivo"]
    if not executado and decisao["desfecho"] != "nenhum":
        motivo += ("; especialistas nao executados nesta rodada "
                   "(A/B sem especialista)")
    return trilha.registrar(
        investigacao_id=investigacao_id,
        coletor="roteador",
        operacao="rotear_sinais",
        decisao="permitida" if acionou else "recusada",
        parametros={
            "desfecho": decisao["desfecho"],
            "sinais_dba": decisao["sinais"]["dba"],
            "sinais_os": decisao["sinais"]["os"],
            "sinais_negados_dba": decisao["sinais_negados"]["dba"],
            "sinais_negados_os": decisao["sinais_negados"]["os"],
            "com_especialistas": executado,
        },
        desfecho=decisao["desfecho"],
        motivo=motivo)
