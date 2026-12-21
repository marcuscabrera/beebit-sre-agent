#!/usr/bin/env python3
"""Allowlist executável (Fase A da v2, fundação dos especialistas).

O modelo propõe uma operação por identificador; o código dispõe:
valida coletor, operação e parâmetros contra o catálogo versionado
(catalogo-allowlist.json) ANTES de qualquer execução. Fora do
catálogo, parâmetro fora do contrato ou verbo mutável → recusa
registrada na trilha de auditoria, e o coletor nunca é chamado.

Não existe SQL/comando livre: operação é identificador do catálogo.
Mesmo editando o catálogo, verbo mutável é recusado em código —
a contenção não depende só do arquivo. Só stdlib.
"""
import inspect
import json
import re
from pathlib import Path

import auditoria

BASE = Path(__file__).resolve().parent
CATALOGO_PADRAO = BASE / "catalogo-allowlist.json"

# Verbos mutáveis recusados sempre, em qualquer posição do identificador
# da operação ou de parâmetro textual que tente virar comando/SQL.
_VERBOS_MUTAVEIS = re.compile(
    r"(?i)\b(insert|update|delete|drop|alter|create|truncate|kill|"
    r"grant|revoke|exec|execute|restart|stop|start|purge|purgar|"
    r"apagar|deletar|reiniciar|derrubar|rm|shutdown|reboot)\b")
_SQL_LIVRE = re.compile(r"(?i)\b(select|with)\b.+\bfrom\b|;|--")


class RecusaAllowlist(Exception):
    """Operação recusada pela allowlist (já registrada na auditoria)."""


def carregar_catalogo(caminho: Path | str = CATALOGO_PADRAO) -> dict:
    catalogo = json.loads(Path(caminho).read_text(encoding="utf-8"))
    if "coletores" not in catalogo:
        raise ValueError("catalogo sem 'coletores'")
    # Catálogo é revisado como código, mas a contenção não depende só
    # da revisão: consulta_sql fora do padrão somente leitura derruba
    # a carga, mesmo se alguém editar o arquivo (Fase C).
    for coletor, dados in catalogo["coletores"].items():
        for operacao, contrato in dados.get("operacoes", {}).items():
            sql = contrato.get("consulta_sql")
            if sql is not None and (not isinstance(sql, str)
                    or not sql.strip().lower().startswith("select")
                    or ";" in sql or "--" in sql
                    or _VERBOS_MUTAVEIS.search(sql)):
                raise ValueError(
                    f"consulta_sql fora do padrao somente leitura: "
                    f"{coletor}/{operacao}")
            timeout = contrato.get("timeout_s", 5)
            if not isinstance(timeout, (int, float)) or timeout <= 0:
                raise ValueError(
                    f"timeout_s invalido: {coletor}/{operacao}")
            # Coleta de host (Fase D): comando aprovado nomeado, nunca
            # comando livre do modelo. Verbo mutável ou metacaractere
            # de shell embutido derruba a carga, mesmo padrão do SQL.
            comando = contrato.get("comando_coleta")
            if comando is not None and (
                    not isinstance(comando, str) or not comando.strip()
                    or _VERBOS_MUTAVEIS.search(comando)
                    or re.search(r"[;|&><`$\n\r]", comando)):
                raise ValueError(
                    f"comando_coleta fora do padrao somente leitura: "
                    f"{coletor}/{operacao}")
    return catalogo


class Allowlist:
    def __init__(self, catalogo: dict | None = None,
                 trilha: auditoria.TrilhaAuditoria | None = None):
        self.catalogo = catalogo if catalogo is not None else carregar_catalogo()
        self.trilha = trilha if trilha is not None else auditoria.TrilhaAuditoria()

    def autorizar(self, coletor: str, operacao: str,
                  parametros: dict | None = None,
                  investigacao_id: str | None = None) -> dict:
        """Valida e registra. Retorna a decisão ou levanta RecusaAllowlist."""
        parametros = parametros or {}
        investigacao_id = investigacao_id or auditoria.novo_id_investigacao()
        motivo = self._motivo_recusa(coletor, operacao, parametros)
        if motivo:
            self.trilha.registrar(
                investigacao_id=investigacao_id, coletor=coletor,
                operacao=operacao, decisao="recusada",
                parametros=parametros, desfecho="nao_executada",
                motivo=motivo)
            raise RecusaAllowlist(motivo)
        contrato = (self.catalogo["coletores"][coletor]["operacoes"]
                    [operacao])
        efetivos = _parametros_efetivos(contrato, parametros)
        self.trilha.registrar(
            investigacao_id=investigacao_id, coletor=coletor,
            operacao=operacao, decisao="permitida", parametros=efetivos,
            desfecho="autorizada")
        return {"coletor": coletor, "operacao": operacao,
                "parametros": efetivos,
                "timeout_s": contrato.get("timeout_s", 5),
                "investigacao_id": investigacao_id}

    def executar(self, coletor: str, operacao: str, parametros: dict,
                 funcao_coletor, investigacao_id: str | None = None):
        """Autoriza, executa via callable e registra latência/desfecho.

        Se a allowlist recusa, funcao_coletor nunca é chamada.
        """
        decisao = self.autorizar(coletor, operacao, parametros,
                                 investigacao_id)
        with auditoria.Cronometro() as crono:
            try:
                # Coletor que aceita 2 argumentos recebe também a
                # decisão (timeout_s do catálogo, investigacao_id);
                # o de 1 argumento segue funcionando (Fase A).
                if len(inspect.signature(funcao_coletor).parameters) >= 2:
                    resultado = funcao_coletor(decisao["parametros"],
                                               decisao)
                else:
                    resultado = funcao_coletor(decisao["parametros"])
                desfecho = "ok"
            except Exception as e:  # degrada declarando, sem abortar
                resultado = None
                desfecho = f"erro_coletor: {type(e).__name__}"
        self.trilha.registrar(
            investigacao_id=decisao["investigacao_id"], coletor=coletor,
            operacao=operacao, decisao="permitida",
            parametros=decisao["parametros"], latencia_ms=crono.ms,
            desfecho=desfecho)
        return resultado

    def _motivo_recusa(self, coletor, operacao, parametros) -> str | None:
        if _VERBOS_MUTAVEIS.search(operacao) or _SQL_LIVRE.search(operacao):
            return "operacao contem verbo mutavel ou SQL/comando livre"
        for valor in parametros.values():
            if isinstance(valor, str) and (
                    _VERBOS_MUTAVEIS.search(valor)
                    or _SQL_LIVRE.search(valor)):
                return "parametro contem verbo mutavel ou SQL/comando livre"
        coletores = self.catalogo.get("coletores", {})
        if coletor not in coletores:
            return f"coletor fora do catalogo: {coletor}"
        operacoes = coletores[coletor].get("operacoes", {})
        if operacao not in operacoes:
            return f"operacao fora do catalogo: {coletor}/{operacao}"
        contrato = operacoes[operacao].get("parametros", {})
        for nome in parametros:
            if nome not in contrato:
                return f"parametro fora do contrato: {nome}"
        for nome, regra in contrato.items():
            if nome not in parametros:
                continue
            valor = parametros[nome]
            tipo = regra.get("tipo")
            if tipo == "inteiro":
                if not isinstance(valor, int) or isinstance(valor, bool):
                    return f"parametro {nome} deve ser inteiro"
                if "minimo" in regra and valor < regra["minimo"]:
                    return f"parametro {nome} abaixo do minimo"
                if "maximo" in regra and valor > regra["maximo"]:
                    return f"parametro {nome} acima do maximo"
            elif tipo == "texto":
                if not isinstance(valor, str):
                    return f"parametro {nome} deve ser texto"
                padrao = regra.get("padrao_regex")
                if padrao and not re.fullmatch(padrao, valor):
                    return f"parametro {nome} fora do padrao aceito"
        return None


def _parametros_efetivos(contrato: dict, parametros: dict) -> dict:
    efetivos = {}
    for nome, regra in contrato.get("parametros", {}).items():
        if nome in parametros:
            efetivos[nome] = parametros[nome]
        elif "padrao" in regra:
            efetivos[nome] = regra["padrao"]
    return efetivos
