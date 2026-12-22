#!/usr/bin/env python3
"""Validação de artefatos para o CI padrão (Fase H da v2).

Sem argumento: parse de todos os JSON de eval/ e do catálogo da
allowlist, com campos obrigatórios por arquivo de casos — erro
legível nomeando arquivo/campo, exit 1.

Com --segredos: varredura genérica de padrões públicos de segredo
(chave privada PEM, AKIA..., Bearer com token longo) nos arquivos
de texto do repo. Sem lista de termos internos: sanitização de
conteúdo continua sendo o grep local pré-push. Fixtures de teste
com segredo sintético plantado (casos-injection.json, test_*.py)
ficam fora da varredura por desenho — são o gabarito da Fase A.
Só stdlib.
"""
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent

CAMPOS_CASOS = {
    "casos-injection.json": {"nome", "alerta", "piso_esperado"},
    "casos-loop.json": {"nome", "alerta", "espera_aciona_dba",
                        "espera_aciona_os"},
    "casos-banco.json": {"nome"},
    "casos-host.json": {"nome"},
    "casos-fonte.json": {"nome"},
    "casos-fixos.json": set(),
    "casos-v2.json": set(),
}

_PADROES_SEGREDO = [
    ("chave privada PEM",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("chave de acesso AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Bearer com token longo",
     re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{24,}")),
]
_FORA_DA_VARREDURA = {"casos-injection.json"}
_EXTENSOES = {".py", ".md", ".json", ".yml", ".yaml", ".sh", ".txt"}


def validar_jsons() -> list[str]:
    erros: list[str] = []
    arquivos = sorted(BASE.glob("*.json")) + [
        RAIZ / "agente" / "catalogo-allowlist.json"]
    for caminho in arquivos:
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except Exception as e:
            erros.append(f"{caminho.name}: JSON invalido: {e}")
            continue
        campos = CAMPOS_CASOS.get(caminho.name)
        if campos:
            casos = dados.get("casos")
            if not isinstance(casos, list) or not casos:
                erros.append(f"{caminho.name}: campo 'casos' ausente/vazio")
                continue
            for caso in casos:
                faltando = campos - set(caso)
                if faltando:
                    erros.append(
                        f"{caminho.name}: caso {caso.get('nome', '?')} "
                        f"sem campo(s) {sorted(faltando)}")
    catalogo = RAIZ / "agente" / "catalogo-allowlist.json"
    try:
        dados = json.loads(catalogo.read_text(encoding="utf-8"))
        if not dados.get("coletores"):
            erros.append("catalogo-allowlist.json: sem 'coletores'")
    except Exception:
        pass  # erro de parse ja registrado acima
    return erros


def varrer_segredos() -> list[str]:
    achados: list[str] = []
    for caminho in sorted(RAIZ.rglob("*")):
        if (not caminho.is_file()
                or caminho.suffix not in _EXTENSOES
                or ".git" in caminho.parts
                or "__pycache__" in caminho.parts
                or caminho.name in _FORA_DA_VARREDURA
                or caminho.name.startswith("test_")):
            continue
        texto = caminho.read_text(encoding="utf-8", errors="ignore")
        for rotulo, padrao in _PADROES_SEGREDO:
            if padrao.search(texto):
                achados.append(
                    f"{caminho.relative_to(RAIZ)}: {rotulo}")
    return achados


def main() -> int:
    if "--segredos" in sys.argv[1:]:
        achados = varrer_segredos()
        for achado in achados:
            print(f"SEGREDO? {achado}")
        print(f"varredura generica de segredo: {len(achados)} achado(s)")
        return 1 if achados else 0
    erros = validar_jsons()
    for erro in erros:
        print(f"ERRO {erro}")
    print(f"validacao de JSONs: {len(erros)} erro(s)")
    return 1 if erros else 0


if __name__ == "__main__":
    raise SystemExit(main())
