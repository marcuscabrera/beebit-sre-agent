#!/usr/bin/env python3
"""Testes unitários da Fase 1 (sem modelo): schema e guardrails."""
import json
import unittest

import agente


class TestSchema(unittest.TestCase):
    def test_json_limpo(self):
        obj = agente.extrair_json(
            '{"severidade":"alta","servico":"x","causa_provavel":"y",'
            '"proximo_passo":"verificar logs do servico"}')
        self.assertEqual(agente.validar_triagem(obj)["severidade"], "alta")

    def test_json_com_cerca_e_texto(self):
        texto = 'Claro!\n```json\n{"severidade":"média","servico":"x",' \
                '"causa_provavel":"y","proximo_passo":"verificar logs do servico"}\n```'
        obj = agente.validar_triagem(agente.extrair_json(texto))
        self.assertEqual(obj["severidade"], "media")

    def test_severidade_invalida(self):
        with self.assertRaises(ValueError):
            agente.validar_triagem({"severidade": "critica", "servico": "x",
                                    "causa_provavel": "y", "proximo_passo": "verificar logs do servico"})

    def test_campo_faltando(self):
        with self.assertRaises(ValueError):
            agente.validar_triagem({"severidade": "alta", "servico": "x"})

    def test_proximo_passo_generico(self):
        with self.assertRaises(ValueError):
            agente.validar_triagem(
                {"severidade": "alta", "servico": "x",
                 "causa_provavel": "y", "proximo_passo": "diagnóstico"})

    def test_sem_json(self):
        with self.assertRaises(ValueError):
            agente.extrair_json("não sei responder")


class TestGuardrails(unittest.TestCase):
    def test_ler_log_traversal_bloqueado(self):
        with self.assertRaises(ValueError):
            agente.ler_log("../agente.py")

    def test_ler_log_absoluto_bloqueado(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            agente.ler_log("/etc/passwd")

    def test_buscar_runbook_disco(self):
        achados = agente.buscar_runbook("DiskUsageHigh disco cheio logs")
        self.assertTrue(achados)
        self.assertIn("disco", achados[0]["fonte"])

    def test_buscar_runbook_sem_match(self):
        self.assertEqual(agente.buscar_runbook("xyzzy plugh"), [])


if __name__ == "__main__":
    unittest.main()
