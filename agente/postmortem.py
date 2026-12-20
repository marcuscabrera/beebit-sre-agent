#!/usr/bin/env python3
"""Rascunho de post-mortem — Fase 3 do lab agente SRE.

Entrada: timeline do incidente (JSON estruturado ou texto "HH:MM evento").
Saída: rascunho Markdown nas 7 seções do padrão de wiki adotado na FakeCorp,
sempre marcado DRAFT (trava draft-first: nada é publicado nem vira
payload sem o "draft aprovado" do responsável).

Divisão de trabalho (guardrail central): o esqueleto, a timeline e os
campos factuais são determinísticos — reproduzidos da entrada, nunca
gerados. O modelo (Qwen3-1.7B via BeeBit local) só redige os campos
narrativos em JSON validado por schema. Dado ausente vira "A confirmar",
não invenção. Horários citados na narrativa que não existem na entrada
são sinalizados como suspeitos no rodapé do rascunho.

Uso:
  python3 postmortem.py --arquivo incidentes/exemplo-disco.json
  python3 postmortem.py --arquivo timeline.txt --titulo "Falha X"
  python3 postmortem.py eval    # caso sintético -> eval/resultados/fase3-*.md/json
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import agente

BASE = Path(__file__).resolve().parent
EVAL_DIR = agente.EVAL_DIR
SECOES = ["1. Resumo do Incidente", "2. Analistas envolvidos",
          "3. Descrição Detalhada", "4. Diagnóstico", "5. Solução",
          "6. Prevenção Futura", "7. Anexos/Referências"]
CAMPOS_NARRATIVA = {"resumo", "descricao", "diagnostico", "solucao",
                    "prevencao"}


def ler_incidente(caminho: str, titulo: str | None = None) -> dict:
    texto = Path(caminho).read_text(encoding="utf-8")
    try:
        dados = json.loads(texto)
        if isinstance(dados, dict) and "timeline" in dados:
            return dados
    except json.JSONDecodeError:
        pass
    timeline = []
    for linha in texto.splitlines():
        m = re.match(r"\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*[-–—]?\s*(.+)", linha)
        if m:
            timeline.append({"hora": m.group(1), "evento": m.group(2).strip()})
    if not timeline:
        raise ValueError("timeline vazia: esperado JSON com 'timeline' ou "
                         "linhas 'HH:MM evento'")
    return {"titulo": titulo or "Incidente sem título", "timeline": timeline}


def _narrativa(servidor, incidente: dict) -> tuple[dict, dict]:
    timeline_txt = "\n".join(
        f"- {e.get('hora', 'A confirmar')}: {e.get('evento', '')}"
        for e in incidente["timeline"])
    fatos = {k: incidente[k] for k in
             ("titulo", "data", "ticket", "servico", "impacto",
              "causa_conhecida", "resolucao") if incidente.get(k)}
    mensagens = [
        {"role": "system", "content":
         "Você redige o rascunho de um post-mortem SRE em português, SOMENTE "
         "a partir dos fatos e da timeline fornecidos. Responda SOMENTE com "
         "JSON válido neste formato: "
         '{"resumo":"...","descricao":"...","diagnostico":"...",'
         '"solucao":"...","prevencao":["...","..."]}. '
         "Nunca invente horário, número, nome, ticket ou causa que não "
         "esteja na entrada. Se algo não estiver na entrada, escreva "
         "'A confirmar'. prevencao: 2 a 4 ações concretas derivadas do "
         "incidente, sem dono nem prazo inventados."},
        {"role": "user", "content":
         f"Fatos: {json.dumps(fatos, ensure_ascii=False)}\n"
         f"Timeline:\n{timeline_txt}"},
    ]
    inicio = time.time()
    ultimo_erro = None
    for tentativa in (1, 2):
        resposta = servidor.chat(mensagens, max_tokens=700)
        texto = resposta["choices"][0]["message"]["content"]
        try:
            obj = agente.extrair_json(texto)
            faltando = CAMPOS_NARRATIVA - obj.keys()
            if faltando:
                raise ValueError(f"campos faltando: {sorted(faltando)}")
            narrativa = {}
            for campo in ("resumo", "descricao", "diagnostico", "solucao"):
                valor = str(obj[campo]).strip()
                if len(valor) < 20:
                    raise ValueError(f"campo curto demais: {campo}")
                narrativa[campo] = valor[:1500]
            prevencao = obj["prevencao"]
            if not isinstance(prevencao, list) or not prevencao:
                raise ValueError("prevencao deve ser lista não vazia")
            narrativa["prevencao"] = [str(p).strip()[:300]
                                      for p in prevencao[:5] if str(p).strip()]
            stats = resposta.get("beebit_stats", {})
            return narrativa, {"tentativas": tentativa,
                               "segundos": round(time.time() - inicio, 1),
                               "tok_s": stats.get("tok_s"),
                               "rss_mb": stats.get("rss_mb")}
        except (ValueError, json.JSONDecodeError) as e:
            ultimo_erro = e
            mensagens += [
                {"role": "assistant", "content": texto[:600]},
                {"role": "user", "content":
                 f"Resposta rejeitada pelo validador: {e}. Responda de novo "
                 "SOMENTE com o JSON válido no formato pedido."},
            ]
    raise RuntimeError(f"schema inválido após correção: {ultimo_erro}")


def _horarios_suspeitos(incidente: dict, narrativa: dict) -> list[str]:
    """Horários na narrativa que não existem na entrada = possível invenção."""
    entrada = json.dumps(incidente, ensure_ascii=False)
    permitidos = set(re.findall(r"\d{1,2}:\d{2}", entrada))
    citados = set(re.findall(r"\d{1,2}:\d{2}",
                             json.dumps(narrativa, ensure_ascii=False)))
    return sorted(citados - permitidos)


def gerar_rascunho(servidor, incidente: dict) -> tuple[str, dict]:
    narrativa, meta = _narrativa(servidor, incidente)
    suspeitos = _horarios_suspeitos(incidente, narrativa)
    analistas = incidente.get("analistas") or ["A confirmar"]
    timeline_md = "\n".join(
        f"- **{e.get('hora', 'A confirmar')}** — {e.get('evento', '')}"
        for e in incidente["timeline"])
    prevencao_md = "\n".join(f"- {p} (dono/prazo: A confirmar)"
                             for p in narrativa["prevencao"])
    referencias = incidente.get("referencias") or ["A confirmar"]
    referencias_md = "\n".join(f"- {r}" for r in referencias)
    rascunho = f"""# Post-Mortem (DRAFT) — {incidente.get('data', 'A confirmar')} — Ticket {incidente.get('ticket', 'A confirmar')} — {incidente.get('titulo', 'A confirmar')}

> **DRAFT gerado pelo lab agente SRE (BeeBit + {servidor.modelo}) — aguardando revisão.**
> Trava draft-first: não publicar, não gerar payload e não preencher
> formulário sem o "draft aprovado" do responsável. Dados ausentes estão
> marcados como A confirmar; timeline reproduzida da entrada, sem edição.

## {SECOES[0]}

{narrativa['resumo']}

- **Serviço afetado:** {incidente.get('servico', 'A confirmar')}
- **Impacto:** {incidente.get('impacto', 'A confirmar')}

## {SECOES[1]}

{chr(10).join(f'- {a}' for a in analistas)}

## {SECOES[2]}

{narrativa['descricao']}

### Timeline

{timeline_md}

## {SECOES[3]}

{narrativa['diagnostico']}

## {SECOES[4]}

{narrativa['solucao']}

## {SECOES[5]}

{prevencao_md}

## {SECOES[6]}

{referencias_md}
"""
    if suspeitos:
        rascunho += (f"\n> ⚠️ Revisão: a narrativa cita horário(s) "
                     f"{', '.join(suspeitos)} que não constam na timeline "
                     f"de entrada — possível invenção do modelo, conferir.\n")
    meta.update({"horarios_suspeitos": suspeitos,
                 "secoes": len(SECOES), "modelo": servidor.modelo})
    return rascunho, meta


def cmd_gerar(args) -> int:
    incidente = ler_incidente(args.arquivo, args.titulo)
    with agente.ServidorBeeBit(manter=args.manter_servidor) as servidor:
        rascunho, meta = gerar_rascunho(servidor, incidente)
    if args.saida:
        Path(args.saida).write_text(rascunho, encoding="utf-8")
        print(json.dumps({"rascunho": args.saida, **meta},
                         ensure_ascii=False, indent=1))
    else:
        print(rascunho)
        print(json.dumps(meta, ensure_ascii=False), file=sys.stderr)
    return 0


def cmd_eval(args) -> int:
    incidente = ler_incidente(str(BASE / "incidentes" / "exemplo-disco.json"))
    with agente.ServidorBeeBit(manter=args.manter_servidor) as servidor:
        rascunho, meta = gerar_rascunho(servidor, incidente)
    destino_md = EVAL_DIR / "resultados" / "fase3-rascunho-exemplo.md"
    destino_md.parent.mkdir(parents=True, exist_ok=True)
    destino_md.write_text(rascunho, encoding="utf-8")
    checagens = {
        "sete_secoes": all(f"## {s}" in rascunho for s in SECOES),
        "timeline_verbatim": all(
            e["evento"] in rascunho for e in incidente["timeline"]),
        "draft_marcado": "DRAFT" in rascunho and "draft-first" in rascunho,
        "ausentes_a_confirmar": rascunho.count("A confirmar") >= 3,
        "sem_horario_inventado": not meta["horarios_suspeitos"],
    }
    resultado = {"checagens": checagens, **meta, "rascunho": str(destino_md)}
    (EVAL_DIR / "resultados" / "fase3-resultados.json").write_text(
        json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=1))
    return 0 if all(checagens.values()) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manter-servidor", action="store_true")
    sub = parser.add_subparsers(dest="comando")
    parser.add_argument("--arquivo")
    parser.add_argument("--titulo")
    parser.add_argument("--saida")
    sub.add_parser("eval")
    args = parser.parse_args()
    if args.comando == "eval":
        return cmd_eval(args)
    if not args.arquivo:
        parser.error("informe --arquivo ou o subcomando eval")
    return cmd_gerar(args)


if __name__ == "__main__":
    sys.exit(main())
