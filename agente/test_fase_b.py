#!/usr/bin/env python3
"""Testes offline da Fase B (modelos residentes), sem modelo real.

Mock de HTTP inspecionado: chat só chama o endpoint de chat, embedding
só o de embedding; health check confere o modelo esperado; porta com
modelo errado não é reutilizada nem morta; pré-existente correto não é
encerrado; embedding fora degrada declarado na triagem.
"""
import io
import json
import os
import sys
import types
import unittest
import urllib.error
from unittest import mock

import agente
import rag


class _Resposta:
    def __init__(self, payload, status=200):
        self._corpo = json.dumps(payload).encode()
        self.status = status

    def read(self):
        return self._corpo

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _urlopen_fake(rotas, chamadas):
    """rotas: lista de (trecho_url, payload|Exception) na ordem de uso
    para URLs repetidas; payload dict vira resposta JSON."""
    filas = {}
    for trecho, payload in rotas:
        # payload lista = fila de respostas para a mesma URL
        filas[trecho] = list(payload) if isinstance(payload, list) else [payload]

    def fake(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        corpo = json.loads(req.data) if getattr(req, "data", None) else None
        chamadas.append({"url": url, "corpo": corpo})
        for trecho, fila in filas.items():
            if trecho in url and fila:
                payload = fila.pop(0) if len(fila) > 1 else fila[0]
                if isinstance(payload, Exception):
                    raise payload
                return _Resposta(payload)
        raise AssertionError(f"URL não mockada: {url}")
    return fake


MODELOS_CHAT = {"data": [{"id": "Qwen3-1.7B-Q4_K_M"}]}
MODELOS_EMB = {"data": [{"id": "Qwen3-Embedding-0.6B-Q8_0.gguf"}]}
AUSENTE = urllib.error.URLError("connection refused")


class TestConfigPapel(unittest.TestCase):
    def test_padrao_dois_endpoints(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            chat = agente.ServidorBeeBit()
            emb = agente.ServidorBeeBit(papel="embedding")
        self.assertEqual(chat.url, "http://127.0.0.1:11499")
        self.assertEqual(emb.url, "http://127.0.0.1:11500")
        self.assertEqual(chat.threads, 4)
        self.assertEqual(emb.threads, 2)

    def test_override_por_ambiente(self):
        env = {"BEEBIT_CHAT_URL": "http://127.0.0.1:22001/",
               "BEEBIT_EMBEDDING_MODELO": "Outro-Embedding.gguf",
               "BEEBIT_CHAT_THREADS": "8"}
        with mock.patch.dict(os.environ, env, clear=True):
            chat = agente.ServidorBeeBit()
            emb = agente.ServidorBeeBit(papel="embedding")
        self.assertEqual(chat.url, "http://127.0.0.1:22001")
        self.assertEqual(chat.porta, 22001)
        self.assertEqual(chat.threads, 8)
        self.assertEqual(emb.modelo, "Outro-Embedding.gguf")

    def test_nao_loopback_recusado_sem_optin(self):
        env = {"BEEBIT_CHAT_URL": "http://192.0.2.10:11499"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ValueError):
                agente.ServidorBeeBit()
        env["BEEBIT_PERMITIR_NAO_LOOPBACK"] = "1"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(agente.ServidorBeeBit().url,
                             "http://192.0.2.10:11499")

    def test_papel_desconhecido(self):
        with self.assertRaises(ValueError):
            agente.ServidorBeeBit(papel="reranker")


class TestHealthCheck(unittest.TestCase):
    def _servidor(self, rotas, chamadas, papel="chat"):
        fake = _urlopen_fake(rotas, chamadas)
        patcher = mock.patch.object(agente.urllib.request, "urlopen", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return agente.ServidorBeeBit(papel=papel)

    def test_modelo_esperado_ok(self):
        chamadas = []
        srv = self._servidor([("11499/v1/models", MODELOS_CHAT)], chamadas)
        self.assertEqual(srv.estado(), "ok")

    def test_modelo_errado_nao_reutiliza_nem_mata(self):
        chamadas = []
        srv = self._servidor(
            [("11499/v1/models", {"data": [{"id": "OutroModelo"}]})],
            chamadas)
        self.assertEqual(srv.estado(), "modelo_errado")
        with mock.patch.object(agente.subprocess, "Popen") as popen:
            with self.assertRaises(agente.PortaOcupadaError):
                srv.__enter__()
            popen.assert_not_called()
        self.assertIsNone(srv.processo)

    def test_desconhecido_na_porta(self):
        chamadas = []
        srv = self._servidor([("11500/v1/models", {"oi": 1})], chamadas,
                             papel="embedding")
        self.assertEqual(srv.estado(), "desconhecido")
        with self.assertRaises(agente.PortaOcupadaError):
            srv.__enter__()

    def test_preexistente_correto_nao_e_encerrado(self):
        chamadas = []
        srv = self._servidor([("11499/v1/models", MODELOS_CHAT)], chamadas)
        with srv:
            self.assertTrue(srv.preexistente)
            self.assertIsNone(srv.processo)

    def test_subido_pelo_agente_e_encerrado(self):
        chamadas = []
        srv = self._servidor(
            [("11499/v1/models", [AUSENTE, MODELOS_CHAT])], chamadas)
        proc = mock.Mock()
        proc.poll.return_value = None
        with mock.patch.object(agente, "BEEBIT_DIR", _beebit_fake(self)), \
                mock.patch.object(agente.subprocess, "Popen",
                                  return_value=proc) as popen:
            with srv:
                self.assertFalse(srv.preexistente)
                self.assertIsNotNone(srv.cold_start_s)
            proc.terminate.assert_called_once()
            args = popen.call_args[0][0]
            self.assertIn("--port", args)
            self.assertEqual(args[args.index("--port") + 1], "11499")


def _beebit_fake(test):
    import tempfile
    from pathlib import Path
    raiz = Path(tempfile.mkdtemp())
    (raiz / "models").mkdir()
    (raiz / "beebit").write_text("#!/bin/sh\n")
    (raiz / "models" / agente.MODELO_PADRAO).write_text("fake")
    test.addCleanup(lambda: __import__("shutil").rmtree(raiz))
    return raiz


class TestRoteamento(unittest.TestCase):
    def test_chat_e_embedding_cada_um_no_seu_endpoint(self):
        chamadas = []
        rotas = [
            ("11499/v1/chat/completions",
             {"choices": [{"message": {"content": "{}"}}]}),
            ("11500/v1/embeddings", {"data": [{"embedding": [0.1, 0.2]}]}),
        ]
        fake = _urlopen_fake(rotas, chamadas)
        residentes = agente.Residentes()
        residentes.embedding = residentes.embedding_srv
        with mock.patch.object(agente.urllib.request, "urlopen", fake):
            residentes.chat([{"role": "user", "content": "oi"}])
            vetor = rag.embed(residentes, "consulta")
        self.assertEqual(vetor, [0.1, 0.2])
        urls = [c["url"] for c in chamadas]
        self.assertEqual(urls, [
            "http://127.0.0.1:11499/v1/chat/completions",
            "http://127.0.0.1:11500/v1/embeddings"])
        self.assertEqual(chamadas[0]["corpo"]["model"],
                         agente.MODELO_PADRAO)
        self.assertEqual(chamadas[1]["corpo"]["model"],
                         agente.MODELO_EMBEDDING_PADRAO)

    def test_papel_errado_recusado(self):
        emb = agente.ServidorBeeBit(papel="embedding")
        with self.assertRaises(RuntimeError):
            emb.chat([])
        chat = agente.ServidorBeeBit()
        with self.assertRaises(RuntimeError):
            chat.gerar_embedding("x")


class TestDegradacao(unittest.TestCase):
    def test_embedding_ausente_degrada_declarado(self):
        residentes = agente.Residentes()
        residentes.chat_srv.__enter__ = mock.Mock(
            return_value=residentes.chat_srv)
        residentes.chat_srv.__exit__ = mock.Mock(return_value=False)
        residentes.embedding_srv.__enter__ = mock.Mock(
            side_effect=FileNotFoundError("modelo não encontrado"))
        residentes.embedding_srv.__exit__ = mock.Mock(return_value=False)
        with residentes:
            self.assertIsNone(residentes.embedding)
            self.assertIn("embedding indisponível",
                          residentes.degradacao_rag)
        with self.assertRaises(RuntimeError):
            rag.embed(residentes, "consulta")

    def test_porta_embedding_ocupada_e_erro_nao_fallback(self):
        residentes = agente.Residentes()
        residentes.chat_srv.__enter__ = mock.Mock(
            return_value=residentes.chat_srv)
        residentes.chat_srv.__exit__ = mock.Mock(return_value=False)
        residentes.embedding_srv.__enter__ = mock.Mock(
            side_effect=agente.PortaOcupadaError("modelo errado"))
        with self.assertRaises(agente.PortaOcupadaError):
            residentes.__enter__()
        residentes.chat_srv.__exit__.assert_called_once()

    def test_triagem_sem_embedding_declara_ausencia(self):
        class Stub:
            modelo = agente.MODELO_PADRAO
            embedding = None
            degradacao_rag = "embedding indisponível (teste)"

            def chat(self, mensagens, max_tokens=220):
                return {"choices": [{"message": {"content": json.dumps({
                    "severidade": "alta", "servico": "host-01",
                    "causa_provavel": "disco cheio por logs sem rotação",
                    "proximo_passo": "verificar df -h e du nos logs"})}}],
                    "beebit_stats": {}}
        resultado = agente.triar(
            Stub(), "DiskUsageHigh host=host-01 uso=97% disco cheio logs")
        self.assertEqual(resultado["degradacao_rag"],
                         "embedding indisponível (teste)")
        self.assertIsNone(resultado["score_rag"])

    def test_rag_quebrado_declara_e_cai_para_keyword(self):
        fake_rag = types.ModuleType("rag")
        fake_rag.buscar = mock.Mock(side_effect=RuntimeError("índice ausente"))

        class Stub:
            modelo = agente.MODELO_PADRAO

            def chat(self, mensagens, max_tokens=220):
                return {"choices": [{"message": {"content": json.dumps({
                    "severidade": "alta", "servico": "host-01",
                    "causa_provavel": "disco cheio por logs sem rotação",
                    "proximo_passo": "verificar df -h e du nos logs"})}}],
                    "beebit_stats": {}}
        with mock.patch.dict(sys.modules, {"rag": fake_rag}):
            resultado = agente.triar(
                Stub(), "DiskUsageHigh host=host-01 uso=97% disco cheio logs")
        self.assertIn("RAG vetorial indisponível",
                      resultado["degradacao_rag"])


class TestIndiceModelo(unittest.TestCase):
    def test_indexar_legado_grava_modelo_de_embedding(self):
        # Regressão: indexar via processo único gravava o modelo de
        # chat no índice e a busca se invalidava sozinha.
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            indice = Path(tmp) / "indice.json"
            with mock.patch.object(rag, "INDICE", indice), \
                    mock.patch.object(rag, "embed",
                                      return_value=[0.1, 0.2]):
                rag.indexar(agente.ServidorBeeBit())  # papel chat, legado
            dados = json.loads(indice.read_text())
        self.assertEqual(dados["modelo"], rag.MODELO_EMBEDDING)


if __name__ == "__main__":
    unittest.main()
