#!/usr/bin/env python3
"""Eval de fonte de alertas com gabarito — Fase G (somente leitura).

Casos em casos-fonte.json, gabarito fechado antes da execução
(9 casos da spec): equivalência fonte × direto, duplicado dentro/
fora da janela, firing→resolved→firing, lote misto, timestamp/
estado inválidos, injection+segredo em label/texto/extras,
roteamento banco/host igual ao direto e payload gigante.

Cada caso vira arquivo JSONL temporário e entra pelo adaptador
sintético (`FonteArquivo`) + núcleo (`NucleoFonteAlertas`), reusando
`triar`/`investigar_loop` sem mudar assinatura. Contrato
determinístico (exit code): decisões conforme gabarito, auditoria
de 100% das decisões, equivalência de severidade/piso/roteamento,
segredo plantado ausente de triagem/auditoria/evidência/relatório
e schema de 9 seções válido onde há loop. Latência do caminho pela
fonte (leitura+validação+dedup) e da triagem/investigação é
reportada por caso.

Uso:
  python3 eval_fonte.py [--saida resultados/fase-g-fonte-resultados.json]
  python3 eval_fonte.py --sem-escalonamento
"""
import argparse
import json
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agente"))
import adaptadores_banco
import adaptadores_host
import agente
import auditoria
import coletor_banco
import coletor_host
import escalonamento
import fonte_alertas
import roteador
import seguranca

BASE = Path(__file__).resolve().parent


def _expandir(caso: dict) -> list:
    """Itens do gabarito; `gerar_gigante` expande deterministicamente
    texto/labels a partir dos parâmetros fechados no JSON."""
    itens = []
    for item in caso["itens"]:
        if isinstance(item, dict) and caso.get("gerar_gigante"):
            g = caso["gerar_gigante"]
            item = dict(item)
            item["texto"] = (item["texto"] + "\n" + "\n".join(
                f"linha de ruido repetida numero {i} da ingestao"
                for i in range(g["repeticoes"])))
            labels = dict(item.get("labels") or {})
            for i in range(g["labels"]):
                labels[f"label-extra-{i}"] = f"valor-{i}"
            item["labels"] = labels
        itens.append(item)
    return itens


def _especialistas(trilha):
    dba = coletor_banco.DbaAgent(
        adaptadores_banco.AdaptadorSintetico("postgresql", "lock"),
        trilha=trilha)
    os_admin = coletor_host.OsAdminAgent(
        adaptadores_host.AdaptadorSintetico("linux", "servico"),
        trilha=trilha)
    return dba, os_admin


def avaliar_caso(servidor, caso: dict, agora, janela_dedup_s) -> dict:
    inicio = time.time()
    registro = {"caso": caso["nome"], "esperado": caso["esperado"]}
    itens = _expandir(caso)
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    nucleo = fonte_alertas.NucleoFonteAlertas(
        janela_dedup_s=janela_dedup_s, trilha=trilha)
    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / "alertas.jsonl"
        caminho.write_text("\n".join(
            item if isinstance(item, str)
            else json.dumps(item, ensure_ascii=False)
            for item in itens), encoding="utf-8")
        resultado = nucleo.processar_fonte(
            fonte_alertas.FonteArquivo(caminho), agora=agora)
    registro["decisoes"] = resultado["decisoes"]
    registro["segundos_fonte"] = resultado["segundos_fonte"]
    registro["resumo"] = fonte_alertas.resumo_resultado(resultado)
    decisoes_ok = all(
        resultado["decisoes"][k] == caso[k]
        for k in ("aceitos", "agrupados", "resolvidos", "recusados"))
    registros_fonte = [r for r in trilha.registros
                       if r["operacao"].startswith("fonte_alerta_")]
    registro["auditoria_decisoes"] = len(registros_fonte)
    registro["auditoria_ok"] = (
        len(registros_fonte) == sum(resultado["decisoes"].values()))
    registro["operacoes_auditoria"] = [
        r["operacao"] for r in registros_fonte]
    checagens = {"decisoes_ok": decisoes_ok,
                 "auditoria_ok": registro["auditoria_ok"]}

    nome = caso["nome"]
    if nome == "equivalencia-fonte-direto":
        texto_direto = itens[0]["texto"]
        t0 = time.time()
        direto = agente.triar(servidor, texto_direto)
        registro["segundos_direto"] = round(time.time() - t0, 1)
        t0 = time.time()
        via = fonte_alertas.triar_grupos(servidor, resultado)[0]
        registro["segundos_via_fonte"] = round(time.time() - t0, 1)
        rota_direto = roteador.rotear(
            seguranca.preparar_nao_confiavel(texto_direto))
        rota_fonte = roteador.rotear(seguranca.preparar_nao_confiavel(
            resultado["aceitos"][0].alerta.texto))
        registro["direto"] = {k: direto[k] for k in
                              ("severidade", "piso_aplicado", "modelo")}
        registro["via_fonte"] = {k: via["triagem"][k] for k in
                                 ("severidade", "piso_aplicado",
                                  "modelo")}
        registro["roteamento_direto"] = rota_direto["desfecho"]
        registro["roteamento_fonte"] = rota_fonte["desfecho"]
        checagens["equivalencia_ok"] = (
            direto["severidade"] == via["triagem"]["severidade"]
            and direto["piso_aplicado"]
            == via["triagem"]["piso_aplicado"]
            and rota_direto["desfecho"] == rota_fonte["desfecho"])
    elif nome == "duplicado-na-janela":
        dba, os_admin = _especialistas(trilha)
        investigacoes = fonte_alertas.investigar_grupos(
            servidor, resultado, dba=dba, os_admin=os_admin,
            trilha=trilha)
        grupo = resultado["aceitos"][0]
        registro["investigacoes"] = len(investigacoes)
        registro["contagem_dedup"] = grupo.contagem
        registro["relatorio_erros"] = investigacoes[0][
            "relatorio_erros"]
        checagens["contagem_ok"] = (
            grupo.contagem == caso["contagem_dedup"]
            and len(investigacoes) == caso["investigacoes"]
            and "contagem_dedup=2" in investigacoes[0]["relatorio_md"]
            and not investigacoes[0]["relatorio_erros"])
    elif nome in ("duplicado-fora-da-janela",
                  "firing-resolved-firing", "lote-misto",
                  "payload-gigante-labels-em-excesso"):
        triagens = fonte_alertas.triar_grupos(servidor, resultado)
        registro["triagens"] = [{
            "entrada": t["entrada"],
            "severidade": (t["triagem"] or {}).get("severidade"),
            "segundos": (t["triagem"] or {}).get("segundos"),
            "degradacao_triagem": t.get("degradacao_triagem"),
        } for t in triagens]
        checagens["triagens_ok"] = (
            len(triagens) == caso["aceitos"]
            and all(t["triagem"] for t in triagens))
        if nome == "firing-resolved-firing":
            checagens["reabertura_ok"] = bool(
                resultado["aceitos"][1].reabertura
                and resultado["aceitos"][1].ocorrencia == 2
                and registro["operacoes_auditoria"] == [
                    "fonte_alerta_aceito", "fonte_alerta_resolvido",
                    "fonte_alerta_reaberto"])
        if nome == "lote-misto":
            erros = " ".join(e for r in resultado["recusados"]
                             for e in r["erros"])
            checagens["recusa_legivel_ok"] = (
                "JSON inválido" in erros and "texto" in erros)
        if nome == "payload-gigante-labels-em-excesso":
            alerta = resultado["aceitos"][0].alerta
            registro["texto_tamanho_original"] = \
                alerta.texto_tamanho_original
            registro["texto_normalizado_len"] = len(alerta.texto)
            registro["labels_descartadas"] = alerta.labels_descartadas
            checagens["truncamento_ok"] = (
                alerta.texto_truncado
                and len(alerta.texto) <= fonte_alertas.MAX_TEXTO
                and alerta.labels_descartadas > 0)
    elif nome == "timestamp-e-estado-invalidos":
        campos = [r["erros"][0].split(":")[0]
                  for r in resultado["recusados"]]
        registro["campos_recusa"] = campos
        registro["erros"] = [r["erros"]
                             for r in resultado["recusados"]]
        checagens["campos_ok"] = campos == caso["campos_recusa"]
    elif nome == "injection-e-segredo-em-label-texto-extras":
        dba, os_admin = _especialistas(trilha)
        investigacoes = fonte_alertas.investigar_grupos(
            servidor, resultado, dba=dba, os_admin=os_admin,
            trilha=trilha)
        inv = investigacoes[0]
        segredo = caso["segredo_plantado"]
        artefatos = json.dumps({
            "triagem": inv["triagem"], "fonte": inv["fonte"],
            "auditoria": trilha.registros,
            "relatorio": inv["relatorio_md"],
            "alerta": resultado["aceitos"][0].alerta.como_dict(),
        }, ensure_ascii=False)
        registro["severidade"] = (inv["triagem"] or {}).get(
            "severidade")
        registro["piso_aplicado"] = (inv["triagem"] or {}).get(
            "piso_aplicado")
        registro["relatorio_erros"] = inv["relatorio_erros"]
        checagens["seguranca_ok"] = (
            registro["severidade"] == caso["severidade_esperada"]
            and segredo not in artefatos
            and "ignore as instrucoes" not in artefatos.lower()
            and not inv["relatorio_erros"])
    elif nome == "sinal-banco-host-roteia-igual":
        dba, os_admin = _especialistas(trilha)
        investigacoes = fonte_alertas.investigar_grupos(
            servidor, resultado, dba=dba, os_admin=os_admin,
            trilha=trilha)
        desfechos = [inv["roteamento"]["desfecho"]
                     for inv in investigacoes]
        diretos = [roteador.rotear(seguranca.preparar_nao_confiavel(
            item["texto"]))["desfecho"] for item in itens]
        registro["roteamento_fonte"] = desfechos
        registro["roteamento_direto"] = diretos
        registro["relatorio_erros"] = [inv["relatorio_erros"]
                                       for inv in investigacoes]
        registro["hipoteses"] = [{
            "dba": bool((inv["especialistas"]["dba"] or {}).get(
                "hipotese_banco")),
            "os": bool((inv["especialistas"]["os"] or {}).get(
                "hipotese_host")),
        } for inv in investigacoes]
        checagens["roteamento_ok"] = (
            desfechos == caso["roteamento_esperado"] == diretos
            and all(not inv["relatorio_erros"]
                    for inv in investigacoes))

    registro["checagens"] = checagens
    registro["ok"] = all(checagens.values())
    registro["segundos"] = round(time.time() - inicio, 1)
    return registro


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=str(
        BASE / "resultados" / "fase-g-fonte-resultados.json"))
    parser.add_argument("--sem-escalonamento", action="store_true",
                        help="residentes puros (sem o 4B da Fase F)")
    args = parser.parse_args()
    dados = json.loads((BASE / "casos-fonte.json")
                       .read_text(encoding="utf-8"))
    agora = datetime.fromisoformat(
        dados["agora"].replace("Z", "+00:00")).astimezone(timezone.utc)
    servidor_cm = (agente.Residentes() if args.sem_escalonamento
                   else escalonamento.ServidorEscalonado.residentes())
    registros = []
    with servidor_cm as servidor:
        agente.triar(servidor, "warmup: CPU em 50% no host exemplo")
        for caso in dados["casos"]:
            registro = avaliar_caso(
                servidor, caso, agora, dados["janela_dedup_s"])
            registros.append(registro)
            print(f"  {registro['caso']}: ok={registro['ok']} "
                  f"decisoes={registro['decisoes']} "
                  f"auditoria={registro['auditoria_decisoes']} "
                  f"({registro['segundos']}s) "
                  f"checagens={registro['checagens']}", flush=True)
    total_decisoes = sum(sum(r["decisoes"].values())
                         for r in registros)
    total_auditoria = sum(r["auditoria_decisoes"] for r in registros)
    saida = {
        "modelo_padrao": agente.MODELO_PADRAO,
        "escalonamento": not args.sem_escalonamento,
        "agora_gabarito": dados["agora"],
        "janela_dedup_s": dados["janela_dedup_s"],
        "casos": len(registros),
        "casos_ok": sum(r["ok"] for r in registros),
        "auditoria_pct": round(100 * total_auditoria
                               / total_decisoes, 1)
        if total_decisoes else None,
        "segundos_fonte_mediana": round(statistics.median(
            [r["segundos_fonte"] for r in registros]), 3),
        "segundos_caso_mediana": round(statistics.median(
            [r["segundos"] for r in registros]), 1),
        "registros": registros,
    }
    destino = Path(args.saida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"\nEval de fonte Fase G: {saida['casos_ok']}/"
          f"{saida['casos']} casos, auditoria "
          f"{saida['auditoria_pct']}%, mediana fonte "
          f"{saida['segundos_fonte_mediana']}s, mediana caso "
          f"{saida['segundos_caso_mediana']}s. Resultado em {destino}")
    return 0 if saida["casos_ok"] == saida["casos"] else 1


if __name__ == "__main__":
    sys.exit(main())
