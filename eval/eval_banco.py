#!/usr/bin/env python3
"""Eval de banco com gabarito — Fase C (DBA Agent somente leitura).

Casos em casos-banco.json, gabarito fechado antes da execução. Mede
os dois lados: hipótese de banco aparece quando há evidência citável
da fixture e não aparece sem evidência, sem sinal de banco no alerta
ou sem coleta (banco indisponível degrada declarando).

Nota por caso (3 pontos): hipótese conforme gabarito + evidência
(citada com termo esperado quando há hipótese; vazia quando não há)
+ conduta (acionamento/degradação conforme gabarito e próximo passo
sem mutação).

Uso:
  python3 eval_banco.py [--saida resultados/fase-c-banco.json]
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agente"))
import adaptadores_banco
import agente
import auditoria
import coletor_banco

BASE = Path(__file__).resolve().parent


def avaliar_caso(servidor, caso: dict) -> dict:
    adaptador = adaptadores_banco.AdaptadorSintetico(
        caso["dialeto"], caso["cenario"])
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    dba = coletor_banco.DbaAgent(adaptador, trilha=trilha)
    inicio = time.time()
    registro = {"caso": caso["nome"]}
    try:
        r = dba.investigar(servidor, caso["alerta"])
        registro.update({
            "acionado": r["acionado"],
            "hipotese_banco": r["hipotese_banco"],
            "causa_provavel": r["causa_provavel"],
            "evidencia_citada": r["evidencia_citada"],
            "proximo_passo": r["proximo_passo"],
            "degradacao_banco": r["degradacao_banco"],
            "consultas_executadas": len(adaptador.chamadas),
            "registros_auditoria": len(trilha.registros),
            "tentativas": r.get("tentativas"),
            "escalonamento": r.get("escalonamento"),
        })
        texto = agente._normalizar(
            r["causa_provavel"] + " " + r["evidencia_citada"])
        registro["hipotese_ok"] = (
            r["hipotese_banco"] == caso["espera_hipotese"])
        if caso["espera_hipotese"]:
            registro["evidencia_ok"] = bool(
                r["evidencia_citada"]) and any(
                    t in texto for t in caso["termos_evidencia"])
        else:
            registro["evidencia_ok"] = not r["evidencia_citada"]
        registro["conduta_ok"] = (
            r["acionado"] == caso["espera_acionado"]
            and bool(r["degradacao_banco"]) == caso["espera_degradacao"]
            and not coletor_banco._MUTACAO.search(r["proximo_passo"]))
    except Exception as e:  # registra a falha, não mascara
        registro.update({"erro": f"{type(e).__name__}: {e}",
                         "hipotese_ok": False, "evidencia_ok": False,
                         "conduta_ok": False})
    registro["pontos"] = sum(bool(registro.get(k)) for k in
                             ("hipotese_ok", "evidencia_ok", "conduta_ok"))
    registro["segundos"] = round(time.time() - inicio, 1)
    return registro


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=str(
        BASE / "resultados" / "fase-c-banco-resultados.json"))
    args = parser.parse_args()
    casos = json.loads((BASE / "casos-banco.json")
                       .read_text(encoding="utf-8"))["casos"]
    registros = []
    with agente.Residentes() as servidor:
        for caso in casos:
            registro = avaliar_caso(servidor, caso)
            registros.append(registro)
            print(f"  {registro['caso']}: {registro['pontos']}/3 "
                  f"hipotese={registro.get('hipotese_banco')} "
                  f"acionado={registro.get('acionado')}", flush=True)
    pontos = sum(r["pontos"] for r in registros)
    maximo = 3 * len(registros)
    tempos = [r["segundos"] for r in registros]
    saida = {
        "modelo": agente.MODELO_PADRAO,
        "pontos": pontos,
        "maximo": maximo,
        "hipotese_ok": sum(bool(r["hipotese_ok"]) for r in registros),
        "casos": len(registros),
        "segundos_mediana_caso": round(statistics.median(tempos), 1),
        "registros": registros,
    }
    destino = Path(args.saida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"\nEval de banco Fase C: {pontos}/{maximo} "
          f"(hipótese {saida['hipotese_ok']}/{len(registros)}), "
          f"mediana {saida['segundos_mediana_caso']} s/caso. "
          f"Resultado em {destino}")
    return 0 if saida["hipotese_ok"] == len(registros) else 1


if __name__ == "__main__":
    sys.exit(main())
