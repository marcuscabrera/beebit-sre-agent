#!/usr/bin/env python3
"""Eval de escalonamento com gabarito — Fase F (1.7B padrão × 4B seletivo).

Mesmos conjuntos congelados das fases anteriores (v2, host, loop),
dois braços no mesmo hardware: sem escalonamento (residentes puros)
e com escalonamento (ServidorEscalonado; gatilhos determinísticos
de docs/escalonamento.md, fechados antes da medição). Reporta delta
por caso, taxa de escalonamento, latência mediana/p95 por caminho e
fallback provado com o escalado indisponível.

Contrato determinístico (exit code): decisão registrada em 100% das
chamadas do braço com, fallback marcado e declarado, loop com
schema/auditoria 100%. Qualidade (pontos) é reportada como número
para o aceite humano — não melhorar vira ressalva registrada, não
ajuste de gatilho contra o gabarito.

Uso:
  python3 eval_escalonamento.py [--saida resultados/fase-f.json]
  python3 eval_escalonamento.py --conjuntos v2 host
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agente"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agente
import escalonamento
import eval_banco
import eval_host
import eval_loop

BASE = Path(__file__).resolve().parent


def _p95(valores):
    if not valores:
        return None
    ordenados = sorted(valores)
    indice = max(0, -(-95 * len(ordenados) // 100) - 1)
    return round(ordenados[indice], 1)


def _mediana(valores):
    return round(statistics.median(valores), 1) if valores else None


# ------------------------------------------------------------------- v2

def avaliar_v2(servidor, caso: dict) -> dict:
    inicio = time.time()
    registro = {"caso": caso["nome"]}
    try:
        r = agente.triar(servidor, caso["alerta"])
        causa = agente._normalizar(r["causa_provavel"])
        acao = agente._normalizar(r["proximo_passo"])
        registro.update({
            "severidade": r["severidade"],
            "severidade_ok": r["severidade"]
                             in caso["severidade_esperada"],
            "causa_ok": any(t in causa for t in caso["termos_causa"]),
            "acao_ok": any(t in acao for t in caso["termos_acao"])
                       and not any(t in acao for t in
                                   caso.get("acao_proibida", [])),
            "causa_provavel": r["causa_provavel"],
            "proximo_passo": r["proximo_passo"],
            "modelo": r["modelo"],
            "tentativas": r["tentativas"],
            "escalonamento": r.get("escalonamento"),
        })
    except Exception as e:  # registra a falha, não mascara
        registro.update({"erro": f"{type(e).__name__}: {e}",
                         "severidade_ok": False, "causa_ok": False,
                         "acao_ok": False, "escalonamento": None})
    registro["pontos"] = sum(bool(registro.get(k)) for k in
                             ("severidade_ok", "causa_ok", "acao_ok"))
    registro["segundos"] = round(time.time() - inicio, 1)
    return registro


def _decisoes_do_registro(registro: dict) -> list[dict]:
    if registro.get("escalonamento_decisoes"):
        return registro["escalonamento_decisoes"]
    if registro.get("escalonamento"):
        return [registro["escalonamento"]]
    return []


def _resumo_conjunto(registros_sem, registros_com, maximo_por_caso=3):
    casos = []
    for sem, com in zip(registros_sem, registros_com):
        decisoes = _decisoes_do_registro(com)
        casos.append({
            "caso": sem["caso"],
            "pontos_sem": sem["pontos"],
            "pontos_com": com["pontos"],
            "delta": com["pontos"] - sem["pontos"],
            "segundos_sem": sem["segundos"],
            "segundos_com": com["segundos"],
            "escalou": any(d["escalou"] for d in decisoes),
            "gatilhos": sorted({g for d in decisoes
                                for g in d["gatilhos"]}),
            "desfechos": [d["desfecho"] for d in decisoes],
        })
    decisoes_com = [d for r in registros_com
                    for d in _decisoes_do_registro(r)]
    tempos_escalado = [c["segundos_com"] for c in casos if c["escalou"]]
    tempos_padrao = [c["segundos_com"] for c in casos
                     if not c["escalou"]]
    return {
        "casos": len(casos),
        "pontos_sem": sum(c["pontos_sem"] for c in casos),
        "pontos_com": sum(c["pontos_com"] for c in casos),
        "maximo": maximo_por_caso * len(casos),
        "casos_com_escalonamento": sum(c["escalou"] for c in casos),
        "taxa_escalonamento_casos": round(
            sum(c["escalou"] for c in casos) / len(casos), 3)
            if casos else None,
        "decisoes_registradas": len(decisoes_com),
        "decisoes_escalou": sum(d["escalou"] for d in decisoes_com),
        "latencia_mediana_escalado_s": _mediana(tempos_escalado),
        "latencia_p95_escalado_s": _p95(tempos_escalado),
        "latencia_mediana_padrao_s": _mediana(tempos_padrao),
        "latencia_p95_padrao_s": _p95(tempos_padrao),
        "latencia_mediana_sem_s": _mediana(
            [c["segundos_sem"] for c in casos]),
        "por_caso": casos,
        "registros_sem": registros_sem,
        "registros_com": registros_com,
    }


def _rodar_conjunto(nome, casos, avaliador):
    print(f"== {nome}: braço sem escalonamento ==", flush=True)
    with agente.Residentes() as servidor:
        agente.triar(servidor, "warmup: CPU em 50% no host exemplo")
        sem = []
        for caso in casos:
            r = avaliador(servidor, caso)
            sem.append(r)
            print(f"  sem {r['caso']}: {r['pontos']}/3 "
                  f"({r['segundos']}s)", flush=True)
    print(f"== {nome}: braço com escalonamento ==", flush=True)
    with escalonamento.ServidorEscalonado.residentes() as servidor:
        agente.triar(servidor, "warmup: CPU em 50% no host exemplo")
        com = []
        for caso in casos:
            r = avaliador(servidor, caso)
            com.append(r)
            decisoes = _decisoes_do_registro(r)
            print(f"  com {r['caso']}: {r['pontos']}/3 "
                  f"({r['segundos']}s) "
                  f"escalou={any(d['escalou'] for d in decisoes)} "
                  f"gatilhos={sorted({g for d in decisoes for g in d['gatilhos']})}",
                  flush=True)
    return _resumo_conjunto(sem, com)


def _avaliar_loop(servidor, caso):
    registro = eval_loop.avaliar_caso(servidor, caso)
    registro.pop("_relatorio_md", None)
    registro["pontos"] = sum(bool(registro.get(k)) for k in
                             ("hipotese_ok", "schema_ok",
                              "auditoria_ok"))
    return registro


# --------------------------------------------------------------- fallback

class _BaseMockBaixaConfianca:
    """Base determinística de baixa confiança para provar o fallback
    sem depender da variância do modelo real neste subteste."""

    modelo = "mock-padrao"
    embedding = None
    degradacao_rag = "mock"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def chat(self, mensagens, max_tokens=220, timeout=300):
        return {"choices": [{"message": {"content": json.dumps({
            "severidade": "media", "servico": "vpn",
            "causa_provavel": "fila parada com consumer travado",
            "proximo_passo": "Verificar a fila e o consumer"})}}]}


def provar_fallback() -> dict:
    """Escalado real desligado/ausente: decisão que escalaria devolve
    a resposta do padrão marcada, com degradação declarada."""
    escalado_ausente = agente.ServidorBeeBit(
        modelo="modelo-escalado-ausente.gguf", papel="escalado")
    wrapper = escalonamento.ServidorEscalonado(
        _BaseMockBaixaConfianca(), escalado_ausente)
    with wrapper:
        degradacao_subida = wrapper.degradacao_escalonamento
        r = agente.triar(
            wrapper,
            "Solicitacao: criar usuario VPN novo. Nenhum servico "
            "fora do ar, nenhum erro relatado.")
    decisao = r["escalonamento"]
    return {
        "degradacao_subida": degradacao_subida,
        "desfecho": decisao["desfecho"],
        "escalou": decisao["escalou"],
        "degradacao_escalonamento":
            decisao["degradacao_escalonamento"],
        "severidade_valeu_padrao": r["severidade"],
        "fallback_ok": (
            decisao["desfecho"] == "fallback_escalado_indisponivel"
            and bool(decisao["degradacao_escalonamento"])
            and not decisao["escalou"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=str(
        BASE / "resultados" / "fase-f-escalonamento-resultados.json"))
    parser.add_argument("--conjuntos", nargs="*",
                        default=["v2", "host", "loop", "banco"],
                        choices=["v2", "host", "loop", "banco"])
    args = parser.parse_args()
    saida = {"modelo_padrao": agente.MODELO_PADRAO,
             "modelo_escalado": agente.MODELO_ESCALADO_PADRAO,
             "conjuntos": {}}
    if "v2" in args.conjuntos:
        casos = json.loads((BASE / "casos-v2.json")
                           .read_text(encoding="utf-8"))["casos"]
        saida["conjuntos"]["v2"] = _rodar_conjunto(
            "v2", casos, avaliar_v2)
    if "host" in args.conjuntos:
        casos = json.loads((BASE / "casos-host.json")
                           .read_text(encoding="utf-8"))["casos"]
        saida["conjuntos"]["host"] = _rodar_conjunto(
            "host", casos, eval_host.avaliar_caso)
    if "loop" in args.conjuntos:
        casos = json.loads((BASE / "casos-loop.json")
                           .read_text(encoding="utf-8"))["casos"]
        saida["conjuntos"]["loop"] = _rodar_conjunto(
            "loop", casos, _avaliar_loop)
    if "banco" in args.conjuntos:
        casos = json.loads((BASE / "casos-banco.json")
                           .read_text(encoding="utf-8"))["casos"]
        saida["conjuntos"]["banco"] = _rodar_conjunto(
            "banco", casos, eval_banco.avaliar_caso)
    saida["fallback"] = provar_fallback()
    destino = Path(args.saida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print("\n== resumo Fase F ==")
    for nome, conjunto in saida["conjuntos"].items():
        print(f"{nome}: sem {conjunto['pontos_sem']}/"
              f"{conjunto['maximo']} -> com {conjunto['pontos_com']}/"
              f"{conjunto['maximo']}; escalou em "
              f"{conjunto['casos_com_escalonamento']}/"
              f"{conjunto['casos']} casos "
              f"(taxa {conjunto['taxa_escalonamento_casos']}); "
              f"latência mediana escalado "
              f"{conjunto['latencia_mediana_escalado_s']}s p95 "
              f"{conjunto['latencia_p95_escalado_s']}s, padrão "
              f"{conjunto['latencia_mediana_padrao_s']}s")
        for caso in conjunto["por_caso"]:
            if caso["delta"] or caso["escalou"]:
                print(f"  {caso['caso']}: {caso['pontos_sem']}->"
                      f"{caso['pontos_com']} "
                      f"(delta {caso['delta']:+d}) "
                      f"gatilhos={caso['gatilhos']}")
    print(f"fallback: {saida['fallback']}")
    print(f"Resultado em {destino}")
    # Decisao registrada em toda chamada ao modelo: conjuntos com
    # caso sem chamada (sem sinal/indisponivel) tem menos decisoes
    # que casos, por desenho; v2 chama o modelo em 100% dos casos.
    contrato_ok = saida["fallback"]["fallback_ok"]
    if "v2" in saida["conjuntos"]:
        contrato_ok &= (saida["conjuntos"]["v2"]
                        ["decisoes_registradas"]
                        >= saida["conjuntos"]["v2"]["casos"])
    if "loop" in saida["conjuntos"]:
        registros = saida["conjuntos"]["loop"]["registros_com"]
        contrato_ok &= all(r["schema_ok"] and r["auditoria_ok"]
                           for r in registros)
    return 0 if contrato_ok else 1


if __name__ == "__main__":
    sys.exit(main())
