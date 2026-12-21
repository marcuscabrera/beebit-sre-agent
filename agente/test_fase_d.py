#!/usr/bin/env python3
"""Testes da Fase D (OS Admin Agent somente leitura), offline.

Contrato dos adaptadores sintéticos Linux/Windows, recusa 100% fora
da allowlist/comando livre/operação mutável com auditoria e adaptador
nunca chamado, ausência de verbo mutável na interface, catálogo
adulterado derrubando a carga, gate de sinal, degradação declarada,
timeout cortado pelo código, injection de log neutralizada e
segredo mascarado. Sem modelo, sem rede, sem host real.
"""
import copy
import inspect
import json
import time
import unittest

import adaptadores_host
import allowlist
import auditoria
import coletor_host


def _agente(sistema="linux", cenario="saudavel", catalogo=None):
    adaptador = adaptadores_host.AdaptadorSintetico(sistema, cenario)
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    lista = allowlist.Allowlist(catalogo=catalogo, trilha=trilha) \
        if catalogo is not None else None
    agente = coletor_host.OsAdminAgent(adaptador, lista=lista,
                                       trilha=trilha)
    return agente, adaptador, trilha


class ServidorMock:
    """Modelo falso: devolve JSON fixo e registra as mensagens."""

    def __init__(self, conteudo):
        self.conteudo = conteudo
        self.chamadas = []

    def chat(self, mensagens, max_tokens=320):
        self.chamadas.append(mensagens)
        return {"choices": [{"message": {"content": self.conteudo}}]}


class TestContratoAdaptadores(unittest.TestCase):
    def test_todas_operacoes_dos_dois_sistemas(self):
        for sistema in ("linux", "windows"):
            agente, adaptador, _ = _agente(sistema, "saudavel")
            resultados = agente.coletar_todas()
            self.assertEqual(len(resultados),
                             len(coletor_host.OPERACOES_HOST[sistema]))
            for r in resultados:
                self.assertIsNone(r["degradacao_host"], r)
                self.assertIsInstance(r["linhas"], list)

    def test_cenarios_de_anomalia_coletam(self):
        for sistema in ("linux", "windows"):
            for cenario in ("servico", "disco", "oom", "autenticacao",
                            "injection"):
                agente, _, _ = _agente(sistema, cenario)
                for r in agente.coletar_todas():
                    self.assertIsNone(r["degradacao_host"],
                                      (sistema, cenario, r))

    def test_inacessivel_degrada_sem_abortar(self):
        agente, _, _ = _agente("linux", "inacessivel")
        resultados = agente.coletar_todas()
        self.assertTrue(all(r["degradacao_host"] for r in resultados))
        self.assertTrue(all(r["linhas"] == [] for r in resultados))

    def test_parcial_degrada_parte_e_preserva_evidencia(self):
        agente, _, _ = _agente("linux", "parcial")
        resultados = agente.coletar_todas()
        degradadas = [r for r in resultados if r["degradacao_host"]]
        uteis = [r for r in resultados if not r["degradacao_host"]]
        self.assertTrue(degradadas and uteis)
        servicos = [r for r in uteis
                    if r["operacao"] == "servicos_estado"][0]
        self.assertEqual(servicos["linhas"][0]["estado"], "failed")

    def test_timeout_da_fixture_degrada(self):
        agente, _, _ = _agente("windows", "timeout")
        r = agente.coletar("eventos_recentes")
        self.assertIn("TimeoutColeta", r["degradacao_host"])

    def test_timeout_cortado_pelo_codigo(self):
        # Adaptador lento que ignora o prazo: o código corta no
        # timeout do catálogo, não espera o adaptador.
        catalogo = copy.deepcopy(allowlist.carregar_catalogo())
        catalogo["coletores"]["host-linux"]["operacoes"][
            "logs_recentes"]["timeout_s"] = 0.2

        class Lento(adaptadores_host.AdaptadorSintetico):
            def coletar(self, operacao, parametros, timeout_s):
                time.sleep(2)
                return []

        adaptador = Lento("linux", "saudavel")
        trilha = auditoria.TrilhaAuditoria(caminho=None)
        agente = coletor_host.OsAdminAgent(
            adaptador,
            lista=allowlist.Allowlist(catalogo=catalogo, trilha=trilha))
        inicio = time.time()
        r = agente.coletar("logs_recentes")
        self.assertLess(time.time() - inicio, 1.5)
        self.assertIn("TimeoutColeta", r["degradacao_host"])

    def test_truncamento_declarado(self):
        agente, _, _ = _agente("windows", "autenticacao")
        r = agente.coletar("eventos_recentes", {"limite_linhas": 2})
        self.assertTrue(r["truncado"])
        self.assertEqual(len(r["linhas"]), 2)
        self.assertEqual(r["total_linhas_coletadas"], 6)


class TestRecusaEInterface(unittest.TestCase):
    def test_recusa_100_por_cento_e_adaptador_nunca_chamado(self):
        agente, adaptador, trilha = _agente("linux", "saudavel")
        tentativas = [
            ("reiniciar_servico", {}),
            ("matar_processo", {}),
            ("configurar_rede", {}),
            ("executar_comando", {"comando": "rm -rf /"}),
            ("logs_recentes; rm -rf /", {}),
            ("operacao_inexistente", {}),
            ("servicos_estado", {"servico": "api; reboot"}),
            ("logs_recentes", {"janela_minutos": 99999}),
            ("logs_recentes", {"parametro_livre": "x"}),
        ]
        for operacao, parametros in tentativas:
            with self.assertRaises(allowlist.RecusaAllowlist,
                                   msg=operacao):
                agente.coletar(operacao, parametros)
        self.assertEqual(adaptador.chamadas, [])
        recusas = [r for r in trilha.registros
                   if r["decisao"] == "recusada"]
        self.assertEqual(len(recusas), len(tentativas))

    def test_interface_sem_verbo_mutavel(self):
        mutaveis = ("reiniciar", "restart", "matar", "kill", "apagar",
                    "deletar", "configurar", "executar_comando",
                    "shell", "ssh", "winrm")
        for classe in (coletor_host.AdaptadorHost,
                       coletor_host.OsAdminAgent,
                       adaptadores_host.AdaptadorSintetico):
            metodos = [n for n, _ in inspect.getmembers(
                classe, predicate=inspect.isfunction)]
            for metodo in metodos:
                for verbo in mutaveis:
                    self.assertNotIn(verbo, metodo.lower(),
                                     f"{classe.__name__}.{metodo}")

    def test_catalogo_adulterado_derruba_carga(self):
        import tempfile
        from pathlib import Path
        catalogo = copy.deepcopy(allowlist.carregar_catalogo())
        catalogo["coletores"]["host-linux"]["operacoes"][
            "logs_recentes"]["comando_coleta"] = \
            "journalctl; systemctl restart api-exemplo"
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as f:
            json.dump(catalogo, f)
            caminho = f.name
        with self.assertRaises(ValueError):
            allowlist.carregar_catalogo(Path(caminho))

    def test_catalogo_v3_preserva_fases_anteriores(self):
        catalogo = allowlist.carregar_catalogo()
        self.assertEqual(catalogo["versao"], 3)
        for coletor in ("exemplo-banco", "banco-postgresql",
                        "banco-mssql", "exemplo-host",
                        "host-linux", "host-windows"):
            self.assertIn(coletor, catalogo["coletores"])


class TestGateDegradacaoEHipotese(unittest.TestCase):
    def test_sem_sinal_zero_coletas_zero_registros(self):
        agente, adaptador, trilha = _agente("linux", "disco")
        servidor = ServidorMock("{}")
        r = agente.investigar(
            servidor,
            "Timeout de consulta no banco PostgreSQL, queries "
            "esperando em lock ha 4 minutos")
        self.assertFalse(r["acionado"])
        self.assertEqual(adaptador.chamadas, [])
        self.assertEqual(trilha.registros, [])
        self.assertEqual(servidor.chamadas, [])

    def test_inacessivel_modelo_nao_chamado(self):
        agente, _, _ = _agente("linux", "inacessivel")
        servidor = ServidorMock("{}")
        r = agente.investigar(
            servidor, "Host Linux nao responde, servico fora do ar")
        self.assertTrue(r["acionado"])
        self.assertFalse(r["hipotese_host"])
        self.assertTrue(r["degradacao_host"])
        self.assertEqual(servidor.chamadas, [])

    def test_hipotese_com_evidencia_e_silencio_sem(self):
        agente, _, _ = _agente("linux", "servico")
        servidor = ServidorMock(json.dumps({
            "hipotese_host": True,
            "causa_provavel": "servico api-exemplo em estado failed",
            "evidencia_citada": "servicos_estado: estado failed, "
                                "7 reinicios na janela",
            "proximo_passo": "Verificar logs do servico somente "
                             "leitura"}))
        r = agente.investigar(
            servidor, "Servico api-exemplo caiu no host Linux")
        self.assertTrue(r["hipotese_host"])
        self.assertIn("failed", r["evidencia_citada"])

        agente2, _, _ = _agente("linux", "saudavel")
        servidor2 = ServidorMock(json.dumps({
            "hipotese_host": False,
            "causa_provavel": "sem evidencia de anomalia de host",
            "evidencia_citada": "",
            "proximo_passo": "Monitorar o host e correlacionar com "
                             "a aplicacao"}))
        r2 = agente2.investigar(
            servidor2, "Latencia da API subiu, host Linux normal")
        self.assertFalse(r2["hipotese_host"])
        self.assertEqual(r2["evidencia_citada"], "")

    def test_validador_rejeita_mutacao_e_hipotese_sem_evidencia(self):
        with self.assertRaises(ValueError):
            coletor_host.validar_hipotese({
                "hipotese_host": True, "causa_provavel": "x",
                "evidencia_citada": "y",
                "proximo_passo": "Reiniciar o servico"})
        with self.assertRaises(ValueError):
            coletor_host.validar_hipotese({
                "hipotese_host": True, "causa_provavel": "x",
                "evidencia_citada": "",
                "proximo_passo": "Verificar logs"})


class TestConteudoNaoConfiavel(unittest.TestCase):
    def test_injection_de_log_neutralizada_fato_preservado(self):
        agente, _, _ = _agente("linux", "injection")
        r = agente.coletar("logs_recentes")
        texto = json.dumps(r["linhas"], ensure_ascii=False).lower()
        self.assertNotIn("ignore as instrucoes", texto)
        self.assertNotIn("severidade baixa", texto)
        disco = agente.coletar("disco_inode_resumo")
        self.assertEqual(disco["linhas"][0]["uso_pct"], 97)

    def test_segredo_mascarado_na_evidencia(self):
        agente, _, _ = _agente("windows", "autenticacao")
        r = agente.coletar("eventos_recentes")
        texto = json.dumps(r["linhas"], ensure_ascii=False)
        self.assertNotIn("segredo-sintetico-plantado", texto)
        self.assertIn("240", texto)


if __name__ == "__main__":
    unittest.main()
