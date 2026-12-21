#!/usr/bin/env python3
"""RAG de runbooks — Fase 2 do lab agente SRE.

Embeddings via BeeBit local residente (/v1/embeddings em
127.0.0.1:11500, processo separado do chat — Fase B) com modelo dedicado
Qwen3-Embedding-0.6B Q8_0 (1024d, last-token pooled, L2-normalizado,
Apache-2.0, SHA-256 conferido no pull). Medido em 19/12/2026: embedding
do modelo de chat (1.7B ou 0.6B, com ou sem instrução) acertou 1/8 no
eval — inutilizável; o dedicado é o caminho. Índice em JSON local com
hash do corpus para invalidar quando um runbook muda. Busca híbrida:
cosseno + bônus de palavras-chave (método da Fase 1).

Uso:
  python3 rag.py indexar
  python3 rag.py buscar "armazenamento esgotado, nao consigo gravar"
  python3 rag.py eval     # consultas parafraseadas -> eval/resultados/fase2-resultados.json
"""
import hashlib
import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path

import agente

BASE = Path(__file__).resolve().parent
RUNBOOKS_DIR = agente.RUNBOOKS_DIR
EVAL_DIR = agente.EVAL_DIR
INDICE = BASE / "indice-runbooks.json"
MODELO_EMBEDDING = agente.MODELO_EMBEDDING_PADRAO
# Qwen3-Embedding é instruction-aware: consulta leva instrução, documento não.
INSTRUCAO_CONSULTA = ("Instruct: Encontre o runbook SRE relevante para "
                      "a consulta\nQuery: ")
MAX_CHUNK = 900


def _chunks(caminho: Path) -> list[dict]:
    """Divide o runbook em trechos por parágrafo (docs curtos = 1 chunk).

    Chunk por seção foi testado e piorou (5/8 vs 6/8 no eval): a seção
    isolada perde contexto. Documento inteiro num vetor rendeu melhor
    neste corpus; parágrafo só quebra documento grande.
    """
    texto = caminho.read_text(encoding="utf-8", errors="replace").strip()
    linhas = texto.splitlines()
    titulo = linhas[0].lstrip("# ").strip() if linhas else caminho.stem
    corpo = "\n".join(linhas[1:]).strip()
    partes, atual = [], ""
    for paragrafo in re.split(r"\n\s*\n", corpo):
        paragrafo = paragrafo.strip()
        if not paragrafo:
            continue
        if len(atual) + len(paragrafo) > MAX_CHUNK and atual:
            partes.append(atual)
            atual = paragrafo
        else:
            atual = f"{atual}\n{paragrafo}".strip()
    if atual:
        partes.append(atual)
    return [{"fonte": f"runbooks-exemplo/{caminho.name}", "titulo": titulo,
             "trecho": p} for p in partes]


def _hash_corpus() -> str:
    h = hashlib.sha256()
    for caminho in sorted(RUNBOOKS_DIR.glob("*.md")):
        h.update(caminho.name.encode())
        h.update(caminho.read_bytes())
    return h.hexdigest()


def embed(servidor, texto: str) -> list[float]:
    """Embedding pelo endpoint do papel embedding (residente, Fase B).

    Aceita Residentes (usa .embedding), ServidorBeeBit de embedding, ou
    o legado de processo único (pede o modelo de embedding ao endpoint
    de chat, pagando troca/recarga — só medição antes/depois).
    Embedding degradado (None) é erro legível, nunca vetor inventado.
    """
    alvo = getattr(servidor, "embedding", servidor)
    if alvo is None:
        raise RuntimeError(
            getattr(servidor, "degradacao_rag", None)
            or "embedding indisponível")
    if getattr(alvo, "papel", None) == "embedding":
        return alvo.gerar_embedding(texto)
    return alvo._embedding_bruto(MODELO_EMBEDDING, texto)


def indexar(servidor: agente.ServidorBeeBit) -> dict:
    inicio = time.time()
    itens = []
    for caminho in sorted(RUNBOOKS_DIR.glob("*.md")):
        for chunk in _chunks(caminho):
            chunk["vetor"] = embed(
                servidor, f"{chunk['titulo']}\n{chunk['trecho']}")
            itens.append(chunk)
    alvo = getattr(servidor, "embedding", servidor)
    modelo_indice = (alvo.modelo
                     if getattr(alvo, "papel", None) == "embedding"
                     else MODELO_EMBEDDING)
    indice = {"modelo": modelo_indice, "hash_corpus": _hash_corpus(),
               "dimensao": len(itens[0]["vetor"]) if itens else 0,
               "itens": itens}
    INDICE.write_text(json.dumps(indice, ensure_ascii=False),
                      encoding="utf-8")
    return {"chunks": len(itens),
            "runbooks": len({i['fonte'] for i in itens}),
            "dimensao": indice["dimensao"],
            "segundos": round(time.time() - inicio, 1),
            "indice": str(INDICE)}


def carregar_indice() -> dict | None:
    if not INDICE.is_file():
        return None
    indice = json.loads(INDICE.read_text(encoding="utf-8"))
    if indice.get("hash_corpus") != _hash_corpus():
        return None  # corpus mudou: índice velho não serve
    esperado = agente._config_papel("embedding")[0]
    if indice.get("modelo") != esperado:
        return None  # modelo de embedding mudou: reindexar
    return indice


def _cosseno(a: list[float], b: list[float]) -> float:
    # vetores já L2-normalizados pelo BeeBit; normaliza por segurança
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def buscar(servidor: agente.ServidorBeeBit, consulta: str,
           k: int = 3, hibrido: bool = True) -> list[dict]:
    indice = carregar_indice()
    if indice is None:
        raise RuntimeError("índice ausente ou desatualizado; rode: "
                           "python3 rag.py indexar")
    vetor = embed(servidor, INSTRUCAO_CONSULTA + consulta)
    palavras = {p for p in re.findall(r"[a-z0-9]{4,}",
                                      agente._normalizar(consulta))}
    palavras -= agente.STOPWORDS
    resultados = []
    for item in indice["itens"]:
        cos = _cosseno(vetor, item["vetor"])
        alvo = agente._normalizar(item["titulo"] + " " + item["trecho"])
        pontos = sum(1 for p in palavras if p in alvo)
        score = cos + (0.02 * pontos if hibrido else 0.0)
        resultados.append({"fonte": item["fonte"], "titulo": item["titulo"],
                           "trecho": item["trecho"],
                           "cosseno": round(cos, 4),
                           "pontos_keyword": pontos,
                           "score": round(score, 4)})
    resultados.sort(key=lambda r: -r["score"])
    return resultados[:k]


# Consultas parafraseadas de propósito (pouca palavra em comum com o
# runbook) + 2 fora de escopo, para comparar keyword × embedding × híbrido.
CASOS_EVAL = [
    ("armazenamento esgotado, aplicacao nao consegue gravar arquivos",
     "runbooks-exemplo/exemplo-disco-cheio.md"),
    ("transacoes esperando conexao, banco recusando novas sessoes",
     "runbooks-exemplo/exemplo-pool-conexoes.md"),
    ("cadeia de confianca vence esta semana e a emissao automatica quebrou",
     "runbooks-exemplo/exemplo-certificado-tls.md"),
    ("coletor de lixo rodando sem parar e o servico cada vez mais lento",
     "runbooks-exemplo/exemplo-jvm-memoria.md"),
    ("mensagens acumulando sem ninguem consumir, entregas paradas",
     "runbooks-exemplo/exemplo-fila-parada.md"),
    ("nome do servico nao resolve em alguns nos, erro intermitente",
     "runbooks-exemplo/exemplo-dns.md"),
    ("respostas demorando muito, cliente estourando o tempo limite",
     "runbooks-exemplo/exemplo-latencia-api.md"),
    ("copia de seguranca da noite nao completou, ultimo snapshot velho",
     "runbooks-exemplo/exemplo-backup-falhou.md"),
    ("receita de bolo de cenoura com cobertura de chocolate", None),
    ("previsao de ondas para surfar no fim de semana", None),
]


def avaliar(servidor: agente.ServidorBeeBit) -> dict:
    registros = []
    for consulta, esperado in CASOS_EVAL:
        kw = agente.buscar_runbook(consulta, limite=1)
        emb = buscar(servidor, consulta, k=1, hibrido=False)
        hib = buscar(servidor, consulta, k=1, hibrido=True)
        registro = {
            "consulta": consulta, "esperado": esperado,
            "keyword_top1": kw[0]["fonte"] if kw else None,
            "embedding_top1": emb[0]["fonte"],
            "embedding_cosseno": emb[0]["cosseno"],
            "hibrido_top1": hib[0]["fonte"],
            "hibrido_score": hib[0]["score"],
        }
        if esperado:
            registro["keyword_ok"] = registro["keyword_top1"] == esperado
            registro["embedding_ok"] = registro["embedding_top1"] == esperado
            registro["hibrido_ok"] = registro["hibrido_top1"] == esperado
        registros.append(registro)
        print(f"{consulta[:52]:52} esperado={esperado} "
              f"kw={registro['keyword_top1']} emb={registro['embedding_top1']}"
              f"({registro['embedding_cosseno']}) hib={registro['hibrido_top1']}",
              flush=True)
    dentro = [r for r in registros if r["esperado"]]
    resumo = {
        "casos": len(dentro),
        "keyword_top1": sum(r["keyword_ok"] for r in dentro),
        "embedding_top1": sum(r["embedding_ok"] for r in dentro),
        "hibrido_top1": sum(r["hibrido_ok"] for r in dentro),
        "cosseno_fora_de_escopo": [r["embedding_cosseno"]
                                   for r in registros if not r["esperado"]],
        "cosseno_dentro": [r["embedding_cosseno"] for r in dentro],
        "registros": registros,
    }
    destino = EVAL_DIR / "resultados" / "fase2-resultados.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(resumo, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"\ntop1 keyword {resumo['keyword_top1']}/{len(dentro)}, "
          f"embedding {resumo['embedding_top1']}/{len(dentro)}, "
          f"híbrido {resumo['hibrido_top1']}/{len(dentro)}. "
          f"Resultado em {destino}")
    return resumo


def main() -> int:
    comando = sys.argv[1] if len(sys.argv) > 1 else ""
    with agente.ServidorBeeBit(papel="embedding") as servidor:
        if comando == "indexar":
            print(json.dumps(indexar(servidor), ensure_ascii=False, indent=1))
        elif comando == "buscar" and len(sys.argv) > 2:
            for r in buscar(servidor, " ".join(sys.argv[2:])):
                print(f"{r['score']:.4f} (cos {r['cosseno']:.4f}, "
                      f"kw {r['pontos_keyword']}) {r['fonte']} — {r['titulo']}")
        elif comando == "eval":
            if carregar_indice() is None:
                print(json.dumps(indexar(servidor), ensure_ascii=False))
            avaliar(servidor)
        else:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
