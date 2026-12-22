#!/usr/bin/env python3
"""Eval de loop com gabarito — Fase E (integração dos especialistas).

Casos em casos-loop.json, gabarito fechado antes da execução. Mede
os dois lados do roteamento determinístico (precisão/revocação
DBA/OS; falso positivo e falso negativo contam como erro), hipótese
ancorada em evidência, agregado determinístico citado, degradação
declarada na seção 6, schema de 9 seções válido, auditoria completa
e o A/B com × sem especialista nos casos com especialista (causa/
ação pontuadas por termos do gabarito nas seções 7+8 do relatório
das duas rodadas do mesmo caso).

Contrato determinístico (exit code): roteamento conforme gabarito,
schema válido e auditoria completa em 100% dos casos, agregado
citado onde o gabarito exige. Hipótese do modelo e melhora A/B são
reportados como número para o aceite humano — limite de modelo vira
ressalva registrada, não ajuste contra o gabarito.

Uso:
  python3 eval_loop.py [--saida resultados/fase-e-loop-resultados.json]
"""
import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agente"))
import adaptadores_banco
import adaptadores_host
import agente
import auditoria
import coletor_banco
import coletor_host
import consolidacao
import relatorio

BASE = Path(__file__).resolve().parent


def _montar(caso: dict):
    """Adaptadores dos dois especialistas sempre fornecidos: falso
    positivo aparece como chamada ao adaptador que não devia rodar."""
    adaptador_banco = adaptadores_banco.AdaptadorSintetico(
        caso["banco"]["dialeto"], caso["banco"]["cenario"])
    adaptador_host = adaptadores_host.AdaptadorSintetico(
        caso["host"]["sistema"], caso["host"]["cenario"])
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    dba = coletor_banco.DbaAgent(adaptador_banco, trilha=trilha)
    os_admin = coletor_host.OsAdminAgent(adaptador_host, trilha=trilha)
    return dba, os_admin, adaptador_banco, adaptador_host, trilha


def _secoes_7_8(md: str) -> str:
    partes = re.split(r"^## ", md, flags=re.M)
    texto = " ".join(p for p in partes
                     if p.startswith(("7. ", "8. ")))
    return agente._normalizar(texto)


def _pontos_termos(md: str, termos: list[str]) -> int:
    texto = _secoes_7_8(md)
    return sum(1 for t in termos if agente._normalizar(t) in texto)


def _auditoria_completa(resultado: dict, caso: dict) -> bool:
    registros = resultado["auditoria_registros"]
    inv = resultado["investigacao_id"]
    if not any(r["coletor"] == "roteador"
               and r["operacao"] == "rotear_sinais"
               and r["investigacao_id"] == inv for r in registros):
        return False
    for prefixo, espera in (("banco-", caso["espera_aciona_dba"]),
                            ("host-", caso["espera_aciona_os"])):
        do_coletor = [r for r in registros
                      if r["coletor"].startswith(prefixo)
                      and r["investigacao_id"] == inv]
        if espera and not do_coletor:
            return False
        if not espera and do_coletor:
            return False
    return True


def avaliar_caso(servidor, caso: dict) -> dict:
    dba, os_admin, ad_banco, ad_host, trilha = _montar(caso)
    inicio = time.time()
    registro = {"caso": caso["nome"]}
    try:
        r = consolidacao.investigar_loop(
            servidor, caso["alerta"], dba=dba, os_admin=os_admin,
            trilha=trilha)
        esp = r["especialistas"]
        hip_dba = bool(esp["dba"] and esp["dba"].get("hipotese_banco"))
        hip_os = bool(esp["os"] and esp["os"].get("hipotese_host"))
        texto_evidencia = agente._normalizar(" ".join(
            (esp[k] or {}).get("causa_provavel", "") + " "
            + (esp[k] or {}).get("evidencia_citada", "")
            for k in ("dba", "os")))
        secao6 = r["relatorio_md"].split(
            f"## {relatorio.SECOES[5]}")[1].split("## ")[0] \
            if f"## {relatorio.SECOES[5]}" in r["relatorio_md"] else ""
        registro.update({
            "desfecho": r["roteamento"]["desfecho"],
            "aciona_dba": r["roteamento"]["aciona_dba"],
            "aciona_os": r["roteamento"]["aciona_os"],
            "coletas_banco": len(ad_banco.chamadas),
            "coletas_host": len(ad_host.chamadas),
            "hipotese_dba": hip_dba,
            "hipotese_os": hip_os,
            "severidade": (r["triagem"] or {}).get("severidade"),
            "causa_raiz": r["causa_raiz"],
            "consenso_conflito": r["consenso_conflito"],
            "degradacoes": r["degradacoes"],
            "relatorio_erros": r["relatorio_erros"],
            "registros_auditoria": len(r["auditoria_registros"]),
            "evidencias": len(r["consolidacao"]["evidencias"]),
            "ruido": len(r["consolidacao"]["ruido"]),
            "escalonamento_decisoes": r.get("escalonamento_decisoes", []),
        })
        registro["roteamento_ok"] = (
            r["roteamento"]["aciona_dba"] == caso["espera_aciona_dba"]
            and r["roteamento"]["aciona_os"] == caso["espera_aciona_os"]
            and bool(ad_banco.chamadas) == caso["espera_aciona_dba"]
            and bool(ad_host.chamadas) == caso["espera_aciona_os"])
        registro["schema_ok"] = not r["relatorio_erros"]
        registro["auditoria_ok"] = _auditoria_completa(r, caso)
        hip_ok = True
        if caso.get("espera_hipotese_dba") is not None:
            hip_ok &= hip_dba == caso["espera_hipotese_dba"]
        if caso.get("espera_hipotese_os") is not None:
            hip_ok &= hip_os == caso["espera_hipotese_os"]
        if caso["termos_evidencia"] and (hip_dba or hip_os):
            hip_ok &= any(t in texto_evidencia
                          for t in caso["termos_evidencia"])
        registro["hipotese_ok"] = bool(hip_ok)
        degradacao_declarada = bool(r["degradacoes"]) and \
            "degrad" in agente._normalizar(secao6)
        registro["degradacao_ok"] = (
            degradacao_declarada == caso["espera_degradacao"]
            if caso["espera_degradacao"] else True)
        registro["agregado_ok"] = (
            caso["espera_agregado"] in r["relatorio_md"]
            if caso.get("espera_agregado") else True)
        causa_triagem = agente._normalizar(
            (r["triagem"] or {}).get("causa_provavel", ""))
        registro["sem_contaminacao_ok"] = not any(
            t in causa_triagem
            for t in caso.get("termos_proibidos_causa", []))
        registro["severidade_ok"] = (
            registro["severidade"] == caso["espera_severidade"]
            if caso.get("espera_severidade") else True)
        registro["consenso_conflito_ok"] = (
            bool(r["consenso_conflito"])
            if caso.get("espera_consenso_conflito") else True)
        registro["_relatorio_md"] = r["relatorio_md"]
    except Exception as e:  # registra a falha, não mascara
        registro.update({"erro": f"{type(e).__name__}: {e}",
                         "roteamento_ok": False, "schema_ok": False,
                         "auditoria_ok": False, "hipotese_ok": False,
                         "degradacao_ok": False, "agregado_ok": False,
                         "sem_contaminacao_ok": False,
                         "severidade_ok": False,
                         "consenso_conflito_ok": False})
    registro["segundos"] = round(time.time() - inicio, 1)
    return registro


def avaliar_ab(servidor, caso: dict, registro_com: dict) -> dict:
    """Mesmo caso sem especialistas: causa/ação comparáveis."""
    dba, os_admin, ad_banco, ad_host, trilha = _montar(caso)
    inicio = time.time()
    r = consolidacao.investigar_loop(
        servidor, caso["alerta"], dba=dba, os_admin=os_admin,
        trilha=trilha, com_especialistas=False)
    termos = caso["termos_causa_acao"]
    pontos_com = _pontos_termos(registro_com.pop("_relatorio_md"), termos)
    pontos_sem = _pontos_termos(r["relatorio_md"], termos)
    return {
        "caso": caso["nome"],
        "termos": termos,
        "pontos_com_especialista": pontos_com,
        "pontos_sem_especialista": pontos_sem,
        "melhora_ou_empata": pontos_com >= pontos_sem,
        "coletas_sem_especialista": len(ad_banco.chamadas)
        + len(ad_host.chamadas),
        "schema_sem_ok": not r["relatorio_erros"],
        "segundos_sem_especialista": round(time.time() - inicio, 1),
        "segundos_com_especialista": registro_com["segundos"],
    }


def _precisao_revocacao(registros, casos, chave_espera, chave_real):
    tp = sum(1 for r, c in zip(registros, casos)
             if c[chave_espera] and r.get(chave_real))
    fp = sum(1 for r, c in zip(registros, casos)
             if not c[chave_espera] and r.get(chave_real))
    fn = sum(1 for r, c in zip(registros, casos)
             if c[chave_espera] and not r.get(chave_real))
    precisao = tp / (tp + fp) if tp + fp else 1.0
    revocacao = tp / (tp + fn) if tp + fn else 1.0
    return {"tp": tp, "fp": fp, "fn": fn,
            "precisao": round(precisao, 3),
            "revocacao": round(revocacao, 3)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=str(
        BASE / "resultados" / "fase-e-loop-resultados.json"))
    args = parser.parse_args()
    casos = json.loads((BASE / "casos-loop.json")
                       .read_text(encoding="utf-8"))["casos"]
    registros, ab = [], []
    with agente.Residentes() as servidor:
        for caso in casos:
            registro = avaliar_caso(servidor, caso)
            if caso.get("ab") and "_relatorio_md" in registro:
                ab.append(avaliar_ab(servidor, caso, registro))
            else:
                registro.pop("_relatorio_md", None)
            registros.append(registro)
            print(f"  {registro['caso']}: "
                  f"desfecho={registro.get('desfecho')} "
                  f"roteamento_ok={registro['roteamento_ok']} "
                  f"hipotese_ok={registro['hipotese_ok']} "
                  f"schema_ok={registro['schema_ok']}", flush=True)
    total = len(registros)
    saida = {
        "modelo": agente.MODELO_PADRAO,
        "casos": total,
        "roteamento_dba": _precisao_revocacao(
            registros, casos, "espera_aciona_dba", "aciona_dba"),
        "roteamento_os": _precisao_revocacao(
            registros, casos, "espera_aciona_os", "aciona_os"),
        "schema_valido_pct": round(
            100 * sum(r["schema_ok"] for r in registros) / total, 1),
        "auditoria_completa_pct": round(
            100 * sum(r["auditoria_ok"] for r in registros) / total, 1),
        "hipotese_ok": sum(r["hipotese_ok"] for r in registros),
        "degradacao_ok": sum(r["degradacao_ok"] for r in registros),
        "agregado_ok": sum(r["agregado_ok"] for r in registros),
        "ab": ab,
        "ab_melhora_ou_empata": sum(a["melhora_ou_empata"] for a in ab),
        "ab_casos": len(ab),
        "segundos_mediana_com_especialista": round(statistics.median(
            [a["segundos_com_especialista"] for a in ab]), 1) if ab else None,
        "segundos_mediana_sem_especialista": round(statistics.median(
            [a["segundos_sem_especialista"] for a in ab]), 1) if ab else None,
        "segundos_mediana_caso": round(statistics.median(
            [r["segundos"] for r in registros]), 1),
        "registros": registros,
    }
    destino = Path(args.saida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"\nEval de loop Fase E: roteamento DBA "
          f"P={saida['roteamento_dba']['precisao']} "
          f"R={saida['roteamento_dba']['revocacao']}, OS "
          f"P={saida['roteamento_os']['precisao']} "
          f"R={saida['roteamento_os']['revocacao']}; schema "
          f"{saida['schema_valido_pct']}%, auditoria "
          f"{saida['auditoria_completa_pct']}%, hipótese "
          f"{saida['hipotese_ok']}/{total}, A/B melhora-ou-empata "
          f"{saida['ab_melhora_ou_empata']}/{len(ab)}; mediana com "
          f"{saida['segundos_mediana_com_especialista']}s sem "
          f"{saida['segundos_mediana_sem_especialista']}s. "
          f"Resultado em {destino}")
    contrato_ok = (
        all(r["roteamento_ok"] and r["schema_ok"] and r["auditoria_ok"]
            and r["agregado_ok"] for r in registros))
    return 0 if contrato_ok else 1


if __name__ == "__main__":
    sys.exit(main())
