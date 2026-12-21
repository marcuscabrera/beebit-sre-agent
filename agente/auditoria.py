#!/usr/bin/env python3
"""Trilha de auditoria (Fase A da v2): registro estruturado JSONL.

Toda operação proposta a um coletor — permitida ou recusada — gera um
registro com ID de investigação, fonte/coletor, operação, decisão da
allowlist, parâmetros mascarados, latência e desfecho. Recusa também
é registrada: é ela que prova que a allowlist está de pé.

Parâmetros passam por mascarar_segredos antes de gravar; segredo não
vaza para a trilha. Só stdlib.
"""
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import seguranca

BASE = Path(__file__).resolve().parent
TRILHA_PADRAO = BASE / "logs" / "auditoria.jsonl"


def novo_id_investigacao() -> str:
    return uuid.uuid4().hex[:16]


class TrilhaAuditoria:
    """Append-only JSONL. caminho=None mantém em memória (testes)."""

    def __init__(self, caminho: Path | str | None = TRILHA_PADRAO):
        self.caminho = Path(caminho) if caminho else None
        self.registros: list[dict] = []

    def registrar(self, *, investigacao_id: str, coletor: str,
                  operacao: str, decisao: str, parametros: dict | None = None,
                  latencia_ms: float | None = None,
                  desfecho: str | None = None,
                  motivo: str | None = None) -> dict:
        if decisao not in ("permitida", "recusada"):
            raise ValueError(f"decisao invalida: {decisao!r}")
        registro = {
            "investigacao_id": investigacao_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "coletor": coletor,
            "operacao": operacao,
            "decisao": decisao,
            "parametros": _mascarar_valores(parametros or {}),
            "latencia_ms": latencia_ms,
            "desfecho": desfecho,
            "motivo": motivo,
        }
        self.registros.append(registro)
        if self.caminho:
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
            with self.caminho.open("a", encoding="utf-8") as f:
                f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return registro


def _mascarar_valores(valor):
    if isinstance(valor, str):
        return seguranca.mascarar_segredos(valor)
    if isinstance(valor, dict):
        return {k: (seguranca.MASCARA if _nome_sensivel(k)
                    else _mascarar_valores(v)) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_mascarar_valores(v) for v in valor]
    return valor


def _nome_sensivel(nome: str) -> bool:
    nome = nome.lower()
    return any(p in nome for p in ("password", "passwd", "pwd", "senha",
                                    "token", "secret", "api_key", "apikey",
                                    "credential", "auth"))


class Cronometro:
    def __enter__(self):
        self.inicio = time.monotonic()
        return self

    def __exit__(self, *exc):
        self.ms = round((time.monotonic() - self.inicio) * 1000, 1)
        return False
