#!/usr/bin/env python3
"""Eval fixo por modelo — Fase 4 do lab agente SRE.

Suíte versionada (casos-fixos.json + consultas RAG do rag.py + caso
de post-mortem) rodada contra cada modelo candidato, com nota automática
e comparação contra baseline gravado. Serve para regressão a cada troca
de modelo/prompt: se a nota cair, o comando sai com código 1.

Nota da triagem (por caso): schema válido (1) + severidade esperada (1) +
causa contém termo esperado (1) = 3 pontos/caso.
Post-mortem: 5 checagens estruturais da Fase 3.
RAG: top1 do embedding dedicado (fixo, não varia com o modelo de chat).

Uso:
  python3 eval_fixo.py                  # roda e compara com baseline
  python3 eval_fixo.py --gravar-baseline
  python3 eval_fixo.py --modelos Qwen3-1.7B-Q4_K_M.gguf
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agente"))
import agente
import postmortem
import rag

BASE = Path(__file__).resolve().parent          # eval/
RAIZ = BASE.parent
AGENTE = RAIZ / "agente"
MODELOS = ["Qwen3-1.7B-Q4_K_M.gguf", "Qwen3-0.6B-Q4_K_M.gguf",
           "qwen2.5-1.5b-instruct-q4_k_m.gguf",
           "Llama-3.2-3B-Instruct-Q4_K_M.gguf"]
BASELINE = BASE / "baseline.json"
RESULTADOS = BASE / "resultados"


def avaliar_modelo(modelo: str, casos: list[dict]) -> dict:
    servidor = agente.Residentes(modelo_chat=modelo)
    registros, pontos, maximo = [], 0, 0
    with servidor:
        for caso in casos:
            maximo += 3
            registro = {"caso": caso["nome"]}
            try:
                r = agente.triar(servidor, caso["alerta"])
                causa = agente._normalizar(r["causa_provavel"])
                registro.update({
                    "schema_ok": True,
                    "severidade": r["severidade"],
                    "severidade_ok": r["severidade"] in caso["severidade_esperada"],
                    "causa_ok": any(t in causa for t in caso["termos_causa"]),
                    "fonte_runbook": r["fonte_runbook"],
                    "tentativas": r["tentativas"],
                    "segundos": r["segundos"],
                })
            except Exception as e:
                registro.update({"schema_ok": False, "erro": str(e)})
            registro["pontos"] = sum(bool(registro.get(k)) for k in
                                     ("schema_ok", "severidade_ok", "causa_ok"))
            pontos += registro["pontos"]
            registros.append(registro)
            print(f"  [{modelo}] {caso['nome']}: {registro['pontos']}/3 "
                  f"sev={registro.get('severidade')}", flush=True)
        # post-mortem: mesmo caso sintético da Fase 3
        incidente = postmortem.ler_incidente(
            str(AGENTE / "incidentes" / "exemplo-disco.json"))
        try:
            rascunho, meta = postmortem.gerar_rascunho(servidor, incidente)
            pm = {
                "sete_secoes": all(f"## {s}" in rascunho
                                   for s in postmortem.SECOES),
                "timeline_verbatim": all(
                    e["evento"] in rascunho for e in incidente["timeline"]),
                "draft_marcado": "DRAFT" in rascunho,
                "ausentes_a_confirmar": rascunho.count("A confirmar") >= 3,
                "sem_horario_inventado": not meta["horarios_suspeitos"],
                "segundos": meta["segundos"],
            }
        except Exception as e:
            pm = {"erro": str(e)}
        pm_pontos = sum(bool(pm.get(k)) for k in
                        ("sete_secoes", "timeline_verbatim", "draft_marcado",
                         "ausentes_a_confirmar", "sem_horario_inventado"))
    tempos = [r["segundos"] for r in registros if r.get("segundos")]
    return {
        "modelo": modelo,
        "triagem_pontos": pontos, "triagem_maximo": maximo,
        "triagem_schema": sum(r["schema_ok"] for r in registros),
        "triagem_severidade": sum(bool(r.get("severidade_ok"))
                                  for r in registros),
        "triagem_causa": sum(bool(r.get("causa_ok")) for r in registros),
        "casos": len(casos),
        "segundos_medio_triagem": round(sum(tempos) / len(tempos), 1)
        if tempos else None,
        "postmortem_pontos": pm_pontos, "postmortem_maximo": 5,
        "postmortem": pm,
        "registros": registros,
        "nota_total": pontos + pm_pontos,
        "nota_maxima": maximo + 5,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gravar-baseline", action="store_true")
    parser.add_argument("--modelos", nargs="*", default=MODELOS)
    args = parser.parse_args()
    casos = json.loads((BASE / "casos-fixos.json")
                       .read_text(encoding="utf-8"))["triagem"]
    inicio = time.time()
    resultados = [avaliar_modelo(m, casos) for m in args.modelos]
    # RAG é do modelo de embedding dedicado, não varia com o chat
    with agente.ServidorBeeBit(papel="embedding") as servidor:
        if rag.carregar_indice() is None:
            rag.indexar(servidor)
        rag_resumo = rag.avaliar(servidor)
    saida = {
        "versao_casos": 1,
        "segundos_total": round(time.time() - inicio, 1),
        "modelos": [{k: v for k, v in r.items() if k != "registros"}
                    for r in resultados],
        "rag": {k: rag_resumo[k] for k in
                ("casos", "keyword_top1", "embedding_top1", "hibrido_top1")},
        "detalhe": resultados,
    }
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / "fase4-resultados.json").write_text(
        json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    linhas = ["# Eval fixo — Fase 4", "",
              "| Modelo | Triagem | Schema | Sev. | Causa | Post-mortem | "
              "Nota | s/caso |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in resultados:
        linhas.append(
            f"| {r['modelo']} | {r['triagem_pontos']}/{r['triagem_maximo']} "
            f"| {r['triagem_schema']}/{r['casos']} "
            f"| {r['triagem_severidade']}/{r['casos']} "
            f"| {r['triagem_causa']}/{r['casos']} "
            f"| {r['postmortem_pontos']}/5 "
            f"| **{r['nota_total']}/{r['nota_maxima']}** "
            f"| {r['segundos_medio_triagem']} |")
    linhas += ["", f"RAG (embedding dedicado): top1 "
               f"{saida['rag']['embedding_top1']}/{saida['rag']['casos']}, "
               f"keyword {saida['rag']['keyword_top1']}/{saida['rag']['casos']}, "
               f"híbrido {saida['rag']['hibrido_top1']}/{saida['rag']['casos']}.",
               f"Tempo total da suíte: {saida['segundos_total']} s."]
    tabela = "\n".join(linhas) + "\n"
    (RESULTADOS / "fase4-tabela.md").write_text(tabela, encoding="utf-8")
    print("\n" + tabela)

    notas = {r["modelo"]: r["nota_total"] for r in resultados}
    if args.gravar_baseline:
        BASELINE.write_text(json.dumps(
            {"versao_casos": 1, "notas": notas,
             "rag_embedding_top1": saida["rag"]["embedding_top1"]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Baseline gravado em {BASELINE}: {notas}")
        return 0
    if BASELINE.is_file():
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        regressoes = []
        for modelo, nota in notas.items():
            anterior = baseline["notas"].get(modelo)
            if anterior is not None and nota < anterior:
                regressoes.append(f"{modelo}: {anterior} -> {nota}")
        if saida["rag"]["embedding_top1"] < baseline.get(
                "rag_embedding_top1", 0):
            regressoes.append(
                f"RAG top1: {baseline['rag_embedding_top1']} -> "
                f"{saida['rag']['embedding_top1']}")
        if regressoes:
            print("REGRESSÃO contra baseline: " + "; ".join(regressoes))
            return 1
        print("Sem regressão contra o baseline.")
    else:
        print("Sem baseline; rode com --gravar-baseline para fixar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
