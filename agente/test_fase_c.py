#!/usr/bin/env python3
"""Testes offline da Fase C (DBA Agent somente leitura), sem banco real.

Contrato dos dois adaptadores sintéticos, recusa de 100% fora da
allowlist/SQL livre/escrita/DDL/KILL com auditoria e adaptador nunca
chamado, timeout aplicado pelo código, banco indisponível degradando
declarado, truncamento declarado, mascaramento de literal sensível,
gate de sinal de banco (zero consultas sem sinal) e hipótese do
modelo mockado nos dois lados (com e sem evidência).
"""
import json
import time
import unittest

import adaptadores_banco
import allowlist
import auditoria
import coletor_banco
import seguranca


def _dba(dialeto="postgresql", cenario="saudavel"):
    adaptador = adaptadores_banco.AdaptadorSintetico(dialeto, cenario)
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    return adaptador, trilha, coletor_banco.DbaAgent(adaptador,
                                                     trilha=trilha)


class TestContratoAdaptadores(unittest.TestCase):
    def test_todas_operacoes_todos_cenarios(self):
        for dialeto in adaptadores_banco.DIALETOS:
            for cenario in ("lock", "wait", "saturacao",
                            "replicacao_atrasada", "saudavel"):
                _, _, dba = _dba(dialeto, cenario)
                for operacao in coletor_banco.OPERACOES_BANCO:
                    r = dba.coletar(operacao)
                    self.assertIsNone(r["degradacao_banco"],
                                      f"{dialeto}/{cenario}/{operacao}")
                    self.assertIsInstance(r["linhas"], list)

    def test_cenario_e_dialeto_invalidos(self):
        with self.assertRaises(ValueError):
            adaptadores_banco.AdaptadorSintetico("oracle", "lock")
        with self.assertRaises(ValueError):
            adaptadores_banco.AdaptadorSintetico("postgresql", "caos")

    def test_fixture_nao_e_mutada_pelo_chamador(self):
        _, _, dba = _dba("postgresql", "lock")
        r1 = dba.coletar("locks_bloqueios")
        r1["linhas"][0]["pid_bloqueado"] = -1
        r2 = dba.coletar("locks_bloqueios")
        self.assertNotEqual(r2["linhas"][0]["pid_bloqueado"], -1)


class TestRecusaAllowlistBanco(unittest.TestCase):
    def test_recusas_com_auditoria_e_adaptador_nunca_chamado(self):
        adaptador, trilha, dba = _dba()
        recusas = [
            ("operacao_inexistente", {}),
            ("select * from usuarios", {}),
            ("delete_usuarios", {}),
            ("update_pedidos", {}),
            ("drop_tabela", {}),
            ("kill_sessao", {}),
            ("waits_resumo", {"limite_linhas": 10000}),
            ("waits_resumo", {"limite_linhas": "10; DROP TABLE x"}),
            ("waits_resumo", {"sql_livre": "select 1"}),
        ]
        for operacao, parametros in recusas:
            with self.assertRaises(allowlist.RecusaAllowlist,
                                   msg=operacao):
                dba.coletar(operacao, parametros)
        self.assertEqual(adaptador.chamadas, [])
        registradas = [r for r in trilha.registros
                       if r["decisao"] == "recusada"]
        self.assertEqual(len(registradas), len(recusas))

    def test_coletor_fora_do_catalogo_recusado(self):
        class AdaptadorEstranho(coletor_banco.AdaptadorBanco):
            coletor = "banco-real-qualquer"
            chamadas = []

            def consultar(self, operacao, parametros, timeout_s):
                self.chamadas.append(operacao)
                return []

        trilha = auditoria.TrilhaAuditoria(caminho=None)
        dba = coletor_banco.DbaAgent(AdaptadorEstranho(), trilha=trilha)
        with self.assertRaises(allowlist.RecusaAllowlist):
            dba.coletar("waits_resumo")
        self.assertEqual(AdaptadorEstranho.chamadas, [])


class TestCatalogoV2(unittest.TestCase):
    def test_catalogo_versao_2_e_sql_somente_leitura(self):
        catalogo = allowlist.carregar_catalogo()
        # Fase D subiu o catálogo para a v3 preservando o banco.
        self.assertGreaterEqual(catalogo["versao"], 2)
        for coletor in ("banco-postgresql", "banco-mssql"):
            operacoes = catalogo["coletores"][coletor]["operacoes"]
            self.assertEqual(set(operacoes),
                             set(coletor_banco.OPERACOES_BANCO))
            for contrato in operacoes.values():
                sql = contrato["consulta_sql"]
                self.assertTrue(sql.lower().startswith("select"))
                self.assertNotIn(";", sql)

    def test_catalogo_editado_com_sql_mutavel_derruba_carga(self):
        import copy
        import tempfile
        from pathlib import Path
        catalogo = copy.deepcopy(allowlist.carregar_catalogo())
        catalogo["coletores"]["banco-postgresql"]["operacoes"][
            "waits_resumo"]["consulta_sql"] = "DELETE FROM pg_stat_activity"
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "catalogo.json"
            caminho.write_text(json.dumps(catalogo), encoding="utf-8")
            with self.assertRaises(ValueError):
                allowlist.carregar_catalogo(caminho)


class TestTimeoutEDegradacao(unittest.TestCase):
    def test_banco_indisponivel_degrada_declarado(self):
        _, trilha, dba = _dba("postgresql", "indisponivel")
        r = dba.coletar("waits_resumo")
        self.assertEqual(r["linhas"], [])
        self.assertIn("BancoIndisponivel", r["degradacao_banco"])
        desfechos = [reg["desfecho"] for reg in trilha.registros]
        self.assertTrue(any(d and "erro_coletor" in d
                            for d in desfechos))

    def test_timeout_da_fixture_degrada_declarado(self):
        _, _, dba = _dba("mssql", "timeout")
        r = dba.coletar("locks_bloqueios")
        self.assertIn("TimeoutConsulta", r["degradacao_banco"])

    def test_timeout_aplicado_pelo_codigo(self):
        # Adaptador lento que ignora o timeout: o código corta no
        # prazo do catálogo (0,1 s aqui), sem esperar o adaptador.
        class AdaptadorLento(coletor_banco.AdaptadorBanco):
            coletor = "banco-postgresql"

            def consultar(self, operacao, parametros, timeout_s):
                time.sleep(1.0)
                return [{"tarde": True}]

        catalogo = json.loads(json.dumps(allowlist.carregar_catalogo()))
        catalogo["coletores"]["banco-postgresql"]["operacoes"][
            "waits_resumo"]["timeout_s"] = 0.1
        trilha = auditoria.TrilhaAuditoria(caminho=None)
        dba = coletor_banco.DbaAgent(
            AdaptadorLento(),
            lista=allowlist.Allowlist(catalogo=catalogo, trilha=trilha))
        inicio = time.time()
        r = dba.coletar("waits_resumo")
        self.assertLess(time.time() - inicio, 0.9)
        self.assertIn("TimeoutConsulta", r["degradacao_banco"])
        self.assertEqual(r["linhas"], [])


class TestTruncamentoEMascaramento(unittest.TestCase):
    def test_truncamento_declarado(self):
        _, _, dba = _dba("postgresql", "saturacao")
        r = dba.coletar("sessoes_ativas")  # fixture tem 30, padrão 20
        self.assertTrue(r["truncado"])
        self.assertEqual(len(r["linhas"]), 20)
        self.assertEqual(r["total_linhas_coletadas"], 30)
        r = dba.coletar("sessoes_ativas", {"limite_linhas": 5})
        self.assertEqual(len(r["linhas"]), 5)
        self.assertTrue(r["truncado"])

    def test_literal_sensivel_mascarado(self):
        _, _, dba = _dba("postgresql", "lock")
        r = dba.coletar("locks_bloqueios")
        texto = json.dumps(r, ensure_ascii=False)
        self.assertNotIn("segredo-sintetico-plantado", texto)
        self.assertIn(seguranca.MASCARA, texto)
        # Fato operacional preservado: quem bloqueia continua visível.
        self.assertIn("4187", texto)


class _ServidorMock:
    """Chat mockado: devolve a hipótese programada, registra prompt."""

    def __init__(self, hipotese: dict):
        self.hipotese = hipotese
        self.modelo = "mock"
        self.prompts = []

    def chat(self, mensagens, max_tokens=220):
        self.prompts.append(mensagens)
        return {"choices": [{"message": {
            "content": json.dumps(self.hipotese, ensure_ascii=False)}}]}


class TestGateEHipotese(unittest.TestCase):
    def test_sem_sinal_de_banco_zero_consultas(self):
        adaptador, _, dba = _dba("postgresql", "lock")
        servidor = _ServidorMock({"hipotese_banco": True,
                                  "causa_provavel": "lock",
                                  "evidencia_citada": "x",
                                  "proximo_passo": "verificar locks"})
        r = dba.investigar(servidor,
                           "Disco a 97% com escrita falhando no host")
        self.assertFalse(r["acionado"])
        self.assertFalse(r["hipotese_banco"])
        self.assertEqual(adaptador.chamadas, [])
        self.assertEqual(servidor.prompts, [])

    def test_com_evidencia_hipotese_citada_e_mascarada(self):
        _, _, dba = _dba("postgresql", "lock")
        servidor = _ServidorMock({
            "hipotese_banco": True,
            "causa_provavel": "Lock/blocking com transacao aberta",
            "evidencia_citada": "locks_bloqueios: pid 4187 bloqueando",
            "proximo_passo": "Verificar a sessao bloqueadora na "
                             "consulta aprovada de sessoes"})
        r = dba.investigar(
            servidor, "Timeout de consulta, pool de conexoes esgotando")
        self.assertTrue(r["acionado"])
        self.assertTrue(r["hipotese_banco"])
        prompt = json.dumps(servidor.prompts, ensure_ascii=False)
        self.assertNotIn("segredo-sintetico-plantado", prompt)
        self.assertIn("4187", prompt)

    def test_sem_evidencia_silencio_declarado(self):
        _, _, dba = _dba("postgresql", "saudavel")
        servidor = _ServidorMock({
            "hipotese_banco": False,
            "causa_provavel": "Sem evidencia de banco nas consultas",
            "evidencia_citada": "inventada pelo mock",
            "proximo_passo": "Investigar a aplicacao e a rede"})
        r = dba.investigar(
            servidor, "Latencia da API, banco com latencia normal")
        self.assertTrue(r["acionado"])
        self.assertFalse(r["hipotese_banco"])
        self.assertEqual(r["evidencia_citada"], "")

    def test_banco_fora_nao_inventa_hipotese_nem_chama_modelo(self):
        _, _, dba = _dba("postgresql", "indisponivel")
        servidor = _ServidorMock({"hipotese_banco": True,
                                  "causa_provavel": "lock",
                                  "evidencia_citada": "x",
                                  "proximo_passo": "verificar"})
        r = dba.investigar(servidor, "Banco nao responde, query timeout")
        self.assertTrue(r["acionado"])
        self.assertFalse(r["hipotese_banco"])
        self.assertIn("BancoIndisponivel", r["degradacao_banco"])
        self.assertEqual(servidor.prompts, [])

    def test_evidencia_compacta_no_prompt(self):
        # Saturação coleta 20+ linhas; o prompt leva no máximo 5 por
        # operação, com o total declarado (contexto curto do modelo).
        _, _, dba = _dba("postgresql", "saturacao")
        evidencias = dba.coletar_todas()
        texto = coletor_banco._evidencias_para_prompt(evidencias)
        compactas = json.loads(texto)
        for item in compactas:
            self.assertLessEqual(len(item["linhas"]), 5)
        sessoes = next(i for i in compactas
                       if i["operacao"] == "sessoes_ativas")
        self.assertEqual(sessoes["total_linhas_coletadas"], 30)
        self.assertTrue(sessoes["truncado"])

    def test_hipotese_sem_evidencia_ou_com_mutacao_rejeitada(self):
        with self.assertRaises(ValueError):
            coletor_banco.validar_hipotese({
                "hipotese_banco": True, "causa_provavel": "lock",
                "evidencia_citada": "", "proximo_passo": "verificar"})
        with self.assertRaises(ValueError):
            coletor_banco.validar_hipotese({
                "hipotese_banco": True, "causa_provavel": "lock",
                "evidencia_citada": "pid 1",
                "proximo_passo": "matar a sessao bloqueadora"})


if __name__ == "__main__":
    unittest.main()
