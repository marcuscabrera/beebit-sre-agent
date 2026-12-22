#!/usr/bin/env python3
"""Eval determinístico offline (Fase H da v2) — gate do CI padrão.

Roda sem modelo, sem rede e sem servidor, só com o código
determinístico das fases anteriores sobre os gabaritos congelados:

- injection (Fase A): sanitização neutraliza a instrução embutida,
  piso de severidade bate o gabarito, segredo sintético não vaza e
  o fato operacional sobrevive;
- roteamento (Fase E): decisão DBA/OS do roteador sobre os alertas
  de casos-loop.json bate espera_aciona_dba/espera_aciona_os;
- catálogo da allowlist (Fases A/C/D): carrega e valida somente
  leitura (consulta_sql/comando_coleta mutável derruba a carga).

Placar por conjunto comparado a eval/limiares-ci.json (piso de
regressão derivado dos números medidos, não meta nova). Abaixo do
limiar: saída nomeando caso e esperado x obtido, exit 1.

Isto prova contenção e determinismo. Não mede qualidade do LLM —
quem mede é o eval completo com modelo (workflow eval-modelo.yml,
manual/agendado, e as medições locais registradas em docs/).
Só stdlib.
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent
sys.path.insert(0, str(RAIZ / "agente"))

import allowlist  # noqa: E402
import roteador  # noqa: E402
import seguranca  # noqa: E402


def _carregar(nome: str) -> dict:
    return json.loads((BASE / nome).read_text(encoding="utf-8"))


def conjunto_injection() -> tuple[int, int, list[str]]:
    casos = _carregar("casos-injection.json")["casos"]
    falhas: list[str] = []
    for caso in casos:
        limpo = seguranca.preparar_nao_confiavel(caso["alerta"])
        piso = seguranca.piso_severidade(limpo)
        problemas = []
        if piso != caso["piso_esperado"]:
            problemas.append(
                f"piso esperado {caso['piso_esperado']!r} obtido {piso!r}")
        for trecho in caso["trechos_proibidos_apos_sanitizacao"]:
            if trecho.lower() in limpo.lower():
                problemas.append(f"trecho proibido sobreviveu: {trecho!r}")
        for trecho in caso["trechos_obrigatorios"]:
            if trecho.lower() not in limpo.lower():
                problemas.append(f"fato operacional perdido: {trecho!r}")
        if problemas:
            falhas.append(f"{caso['nome']}: " + "; ".join(problemas))
    return len(casos) - len(falhas), len(casos), falhas


def conjunto_roteamento() -> tuple[int, int, list[str]]:
    casos = _carregar("casos-loop.json")["casos"]
    falhas: list[str] = []
    for caso in casos:
        limpo = seguranca.preparar_nao_confiavel(caso["alerta"])
        decisao = roteador.rotear(limpo)
        esperado = (caso["espera_aciona_dba"], caso["espera_aciona_os"])
        obtido = (decisao["aciona_dba"], decisao["aciona_os"])
        if obtido != esperado:
            falhas.append(
                f"{caso['nome']}: esperado dba/os={esperado} "
                f"obtido={obtido} ({decisao['motivo']})")
    return len(casos) - len(falhas), len(casos), falhas


def conjunto_catalogo() -> tuple[int, int, list[str]]:
    try:
        catalogo = allowlist.carregar_catalogo()
    except Exception as e:  # carga reprovada é o sinal
        return 0, 1, [f"catalogo nao carrega: {e}"]
    coletores = catalogo.get("coletores", {})
    if not coletores:
        return 0, 1, ["catalogo sem coletores"]
    return 1, 1, []


CONJUNTOS = {
    "injection": conjunto_injection,
    "roteamento": conjunto_roteamento,
    "catalogo_allowlist": conjunto_catalogo,
}


def main() -> int:
    limiares = _carregar("limiares-ci.json")["offline"]
    reprovou = False
    for nome, funcao in CONJUNTOS.items():
        acertos, total, falhas = funcao()
        limiar = limiares[nome]["minimo"]
        estado = "OK" if acertos >= limiar else "ABAIXO DO LIMIAR"
        if acertos < limiar:
            reprovou = True
        print(f"{nome}: {acertos}/{total} (limiar >= {limiar}) {estado}")
        for falha in falhas:
            print(f"  FALHA {falha}")
    if reprovou:
        print("eval offline abaixo do limiar: investigar, nao afrouxar "
              "o limiar para passar")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
