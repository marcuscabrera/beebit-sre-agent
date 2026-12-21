#!/usr/bin/env python3
"""Testes da Fase E (integração dos especialistas ao loop), offline.

Roteamento determinístico dos 4 desfechos + negação genérica,
auditoria da decisão sem texto bruto, agregados determinísticos
(contagem, percentual, repetição deduplicada), consolidação citada/
ruído, correlação sintoma × evidência, consenso/conflito, validador
do relatório de 9 seções, loop sem sinal com 0 coletas, degradação
declarada, agregado chegando ao prompt do especialista e A/B
estrutural. Servidor mock despacha por papel (triagem/DBA/OS) pelo
prompt de sistema. Sem modelo, sem rede, sem host real.
"""
import json
import unittest

import adaptadores_banco
import adaptadores_host
import agente
import auditoria
import coletor_banco
import coletor_host
import consolidacao
import relatorio
import roteador
import seguranca


class ServidorMock:
    """Modelo falso por papel: triagem, DBA e OS respondem JSON fixo
    configurável; registra os prompts para provar o que chegou."""

    modelo = "mock"
    embedding = None
    degradacao_rag = "mock sem embedding; fallback por palavra-chave"

    def __init__(self, triagem=None, dba=None, os_admin=None):
        self.respostas = {
            "triagem": triagem or {
                "severidade": "alta", "servico": "api-exemplo",
                "causa_provavel": "degradacao em investigacao",
                "proximo_passo": "Verificar evidencias somente leitura"},
            "dba": dba or {
                "hipotese_banco": True,
                "causa_provavel": "lock de transacao bloqueando sessoes",
                "evidencia_citada": "locks_bloqueios: wait Lock "
                                    "transactionid, bloqueador 4187",
                "proximo_passo": "Verificar a sessao bloqueadora "
                                 "somente leitura"},
            "os": os_admin or {
                "hipotese_host": True,
                "causa_provavel": "falhas de autenticacao em volume",
                "evidencia_citada": "240 falhas de autenticacao na "
                                    "janela (patch_autenticacao_resumo)",
                "proximo_passo": "Verificar eventos de autenticacao "
                                 "somente leitura"},
        }
        self.prompts = []
        self.max_tokens = []

    def chat(self, mensagens, max_tokens=220):
        self.prompts.append(mensagens)
        self.max_tokens.append(max_tokens)
        sistema = mensagens[0]["content"]
        if "DBA Agent" in sistema:
            papel = "dba"
        elif "OS Admin Agent" in sistema:
            papel = "os"
        else:
            papel = "triagem"
        conteudo = self.respostas[papel]
        if not isinstance(conteudo, str):
            conteudo = json.dumps(conteudo)
        return {"choices": [{"message": {"content": conteudo}}]}


def _especialistas(cenario_banco="lock", cenario_host="autenticacao",
                   sistema_host="windows", dialeto="postgresql"):
    adaptador_banco = adaptadores_banco.AdaptadorSintetico(
        dialeto, cenario_banco)
    adaptador_host = adaptadores_host.AdaptadorSintetico(
        sistema_host, cenario_host)
    trilha = auditoria.TrilhaAuditoria(caminho=None)
    dba = coletor_banco.DbaAgent(adaptador_banco, trilha=trilha)
    os_admin = coletor_host.OsAdminAgent(adaptador_host, trilha=trilha)
    return dba, os_admin, adaptador_banco, adaptador_host, trilha


class TestRoteador(unittest.TestCase):
    def test_quatro_desfechos(self):
        casos = [
            ("Latencia subiu, lock no banco PostgreSQL", "dba"),
            ("Servico caiu no host Linux", "os"),
            ("Lock no banco PostgreSQL e servico caiu no host Linux",
             "ambos"),
            ("Certificado TLS expira em 3 dias", "nenhum"),
        ]
        for alerta, esperado in casos:
            decisao = roteador.rotear(
                seguranca.preparar_nao_confiavel(alerta))
            self.assertEqual(decisao["desfecho"], esperado, alerta)
            self.assertEqual(decisao["aciona_dba"],
                             esperado in ("dba", "ambos"))
            self.assertEqual(decisao["aciona_os"],
                             esperado in ("os", "ambos"))

    def test_sinais_casados_por_especialista(self):
        decisao = roteador.rotear(
            "queries esperando em lock no banco, servico caiu no host")
        self.assertIn("lock", decisao["sinais"]["dba"])
        self.assertIn("servico caiu", decisao["sinais"]["os"])
        self.assertIn("lock", decisao["motivo"])

    def test_negacao_nao_aciona(self):
        decisao = roteador.rotear(seguranca.preparar_nao_confiavel(
            "Nenhum servico fora do ar, nenhum erro no host, nenhuma "
            "falha de autenticacao; apenas duvida de manutencao"))
        self.assertEqual(decisao["desfecho"], "nenhum")
        self.assertTrue(decisao["sinais_negados"]["os"])

    def test_negacao_nao_suprime_sinal_real_em_outra_oracao(self):
        decisao = roteador.rotear(
            "nenhum erro no login. Servico caiu no host Linux")
        self.assertEqual(decisao["desfecho"], "os")

    def test_auditoria_da_decisao_sem_texto_bruto(self):
        trilha = auditoria.TrilhaAuditoria(caminho=None)
        alerta = ("lock no banco password=segredo-sintetico-plantado")
        decisao = roteador.rotear(
            seguranca.preparar_nao_confiavel(alerta))
        registro = roteador.registrar_decisao(trilha, "inv-teste",
                                              decisao)
        self.assertEqual(registro["coletor"], "roteador")
        self.assertEqual(registro["operacao"], "rotear_sinais")
        self.assertEqual(registro["decisao"], "permitida")
        self.assertNotIn("segredo-sintetico-plantado",
                         json.dumps(registro))
        # Sem sinal: decisão recusada registrada também.
        decisao2 = roteador.rotear("certificado expira em 3 dias")
        registro2 = roteador.registrar_decisao(trilha, "inv-teste",
                                               decisao2)
        self.assertEqual(registro2["decisao"], "recusada")


class TestAgregados(unittest.TestCase):
    def test_contagem_240_citada(self):
        evidencias = [{
            "operacao": "patch_autenticacao_resumo",
            "linhas": [{"patch_pendente": 3,
                        "falhas_autenticacao_janela": 240}],
            "total_linhas_coletadas": 1, "truncado": False}]
        textos = consolidacao.agregados_textuais(evidencias)
        self.assertIn("240 falhas de autenticacao na janela "
                      "(patch_autenticacao_resumo)", textos)

    def test_percentual_saturado_e_repeticao_deduplicada(self):
        evidencias = [
            {"operacao": "disco_inode_resumo",
             "linhas": [{"filesystem": "/dev/sda1", "uso_pct": 97}],
             "total_linhas_coletadas": 1, "truncado": False},
            {"operacao": "logs_recentes",
             "linhas": [{"mensagem": f"falha de logon, tentativa {i}"}
                        for i in range(6)],
             "total_linhas_coletadas": 6, "truncado": False},
        ]
        textos = consolidacao.agregados_textuais(evidencias)
        self.assertTrue(any("97%" in t for t in textos), textos)
        self.assertTrue(any(t.startswith("6 linhas semelhantes")
                            for t in textos), textos)

    def test_contagem_baixa_nao_vira_agregado(self):
        evidencias = [{
            "operacao": "patch_autenticacao_resumo",
            "linhas": [{"falhas_autenticacao_janela": 1}],
            "total_linhas_coletadas": 1, "truncado": False}]
        self.assertEqual(consolidacao.agregados_textuais(evidencias),
                         [])


class TestConsolidacaoECorrelacao(unittest.TestCase):
    def test_citada_e_ruido(self):
        dba, _, _, _, _ = _especialistas()
        resultado = dba.investigar(
            ServidorMock(), "lock no banco PostgreSQL")
        consolidacao_ = consolidacao.consolidar({"dba": resultado})
        citadas = [e for e in consolidacao_["evidencias"] if e["citada"]]
        self.assertTrue(any(e["operacao"] == "locks_bloqueios"
                            for e in citadas))
        self.assertTrue(consolidacao_["ruido"])
        for ev in consolidacao_["evidencias"]:
            self.assertTrue(ev["coletor"].startswith("banco-"))
            self.assertTrue(ev["id"].startswith("ev-"))

    def test_correlacao_latencia_lock_e_erro_servico(self):
        evidencias = [
            {"id": "ev-01", "especialista": "dba",
             "coletor": "banco-postgresql",
             "operacao": "locks_bloqueios", "linhas_total": 3,
             "agregados": ["3 linhas coletadas em locks_bloqueios"],
             "citada": True},
            {"id": "ev-02", "especialista": "os",
             "coletor": "host-linux", "operacao": "servicos_estado",
             "linhas_total": 1, "agregados": [], "citada": True},
        ]
        ancoras = consolidacao.correlacionar(
            "latencia alta e erro 500 na aplicacao", evidencias)
        sintomas = {a["sintoma"] for a in ancoras}
        self.assertEqual(sintomas, {"latencia", "erro"})


class TestRelatorio(unittest.TestCase):
    def _relatorio_valido(self):
        dba, os_admin, _, _, trilha = _especialistas()
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Latencia subiu, lock no banco PostgreSQL e falhas de "
            "autenticacao no servidor Windows",
            dba=dba, os_admin=os_admin, trilha=trilha)
        return r

    def test_relatorio_do_loop_valido(self):
        r = self._relatorio_valido()
        self.assertEqual(r["relatorio_erros"], [])
        self.assertEqual(relatorio.validar_relatorio(r["relatorio_md"]),
                         [])
        for secao in relatorio.SECOES:
            self.assertIn(f"## {secao}", r["relatorio_md"])
        self.assertIn("America/Sao_Paulo", r["relatorio_md"])
        self.assertIn(relatorio.AUSENCIA, r["relatorio_md"])

    def test_secao_faltando_reprova(self):
        md = self._relatorio_valido()["relatorio_md"]
        sem_secao = md.replace(f"## {relatorio.SECOES[3]}",
                               "## Kubernetes (renomeada)")
        self.assertTrue(relatorio.validar_relatorio(sem_secao))

    def test_hipotese_sem_contraria_reprova(self):
        md = self._relatorio_valido()["relatorio_md"]
        linhas = [l for l in md.splitlines()
                  if not l.startswith("- Evidência contrária:")]
        erros = relatorio.validar_relatorio("\n".join(linhas))
        self.assertTrue(any("contrária" in e for e in erros), erros)

    def test_causa_provavel_sem_evidencia_reprova(self):
        md = self._relatorio_valido()["relatorio_md"]
        adulterado = md.replace(
            "- Evidência favorável: locks_bloqueios",
            "- Evidência favorável: nenhuma; locks_bloqueios", 1)
        erros = relatorio.validar_relatorio(adulterado)
        self.assertTrue(any("sem evidencia" in e for e in erros),
                        erros)

    def test_lacuna_omitida_reprova(self):
        md = self._relatorio_valido()["relatorio_md"]
        cabeca, _, _ = md.partition(f"## {relatorio.SECOES[8]}")
        sem_lacunas = cabeca + f"## {relatorio.SECOES[8]}\n\n" \
            "- Repetir a coleta pelo catalogo aprovado.\n"
        erros = relatorio.validar_relatorio(sem_lacunas)
        self.assertTrue(any("lacuna" in e for e in erros), erros)


class TestLoop(unittest.TestCase):
    def test_sem_sinal_zero_coletas_zero_registros_de_coletor(self):
        dba, os_admin, ad_banco, ad_host, trilha = _especialistas()
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Nenhum servico fora do ar, nenhum erro no host; apenas "
            "duvida sobre janela de manutencao",
            dba=dba, os_admin=os_admin, trilha=trilha)
        self.assertEqual(r["roteamento"]["desfecho"], "nenhum")
        self.assertEqual(ad_banco.chamadas, [])
        self.assertEqual(ad_host.chamadas, [])
        coletores = [x for x in trilha.registros
                     if x["coletor"] != "roteador"]
        self.assertEqual(coletores, [])
        self.assertEqual(len(trilha.registros), 1)  # só o roteador
        self.assertEqual(r["relatorio_erros"], [])

    def test_agregado_chega_ao_prompt_do_especialista(self):
        dba, os_admin, _, _, trilha = _especialistas()
        mock = ServidorMock()
        r = consolidacao.investigar_loop(
            mock,
            "Falhas de autenticacao em massa no servidor Windows",
            dba=dba, os_admin=os_admin, trilha=trilha)
        self.assertEqual(r["roteamento"]["desfecho"], "os")
        prompts_os = [m[-1]["content"] for m in mock.prompts
                      if "OS Admin Agent" in m[0]["content"]]
        self.assertTrue(any(
            "240 falhas de autenticacao na janela" in p
            for p in prompts_os), prompts_os)
        self.assertIn("240 falhas de autenticacao na janela",
                      r["relatorio_md"])
        # Com agregados, orcamento de saida maior (resposta citando
        # numeros estourava 320 tokens: JSON incompleto, Fase E).
        self.assertIn(448, mock.max_tokens)

    def test_degradacao_declarada_investigacao_completa(self):
        dba, os_admin, _, _, trilha = _especialistas(
            cenario_banco="indisponivel")
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Timeout de consulta, banco PostgreSQL nao responde",
            dba=dba, os_admin=os_admin, trilha=trilha)
        self.assertTrue(r["degradacoes"])
        self.assertEqual(r["relatorio_erros"], [])
        secao6 = r["relatorio_md"].split(
            f"## {relatorio.SECOES[5]}")[1].split("## ")[0]
        self.assertIn("degrad", secao6.lower())

    def test_especialista_nao_configurado_degrada(self):
        r = consolidacao.investigar_loop(
            ServidorMock(), "lock no banco PostgreSQL",
            dba=None, os_admin=None,
            trilha=auditoria.TrilhaAuditoria(caminho=None))
        self.assertTrue(any("não configurado" in d
                            for d in r["degradacoes"]))
        self.assertEqual(r["relatorio_erros"], [])

    def test_triagem_quebrada_degrada_sem_abortar(self):
        dba, os_admin, _, _, trilha = _especialistas()
        mock = ServidorMock(triagem="resposta sem json")
        r = consolidacao.investigar_loop(
            mock, "lock no banco PostgreSQL",
            dba=dba, os_admin=os_admin, trilha=trilha)
        self.assertIsNone(r["triagem"])
        self.assertTrue(r["degradacao_triagem"])
        self.assertEqual(r["relatorio_erros"], [])

    def test_conflito_ambos_com_hipotese_declarado(self):
        dba, os_admin, _, _, trilha = _especialistas()
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Latencia subiu, lock no banco PostgreSQL e falhas de "
            "autenticacao no servidor Windows",
            dba=dba, os_admin=os_admin, trilha=trilha)
        self.assertEqual(r["roteamento"]["desfecho"], "ambos")
        self.assertTrue(r["consenso_conflito"])
        self.assertIn("conflito", r["relatorio_md"].lower())

    def test_ab_estrutural_sem_especialista(self):
        dba, os_admin, ad_banco, ad_host, trilha = _especialistas()
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Latencia subiu, lock no banco PostgreSQL e falhas de "
            "autenticacao no servidor Windows",
            dba=dba, os_admin=os_admin, trilha=trilha,
            com_especialistas=False)
        # Roteamento registrado, mas nenhuma coleta executada.
        self.assertEqual(r["roteamento"]["desfecho"], "ambos")
        self.assertEqual(ad_banco.chamadas, [])
        self.assertEqual(ad_host.chamadas, [])
        self.assertEqual(r["especialistas"], {"dba": None, "os": None})
        self.assertEqual(r["relatorio_erros"], [])
        registro = trilha.registros[0]
        self.assertEqual(registro["decisao"], "recusada")
        self.assertIn("A/B", registro["motivo"])

    def test_mesma_investigacao_e_trilha_compartilhada(self):
        dba, os_admin, _, _, trilha = _especialistas()
        r = consolidacao.investigar_loop(
            ServidorMock(),
            "Latencia subiu, lock no banco PostgreSQL e falhas de "
            "autenticacao no servidor Windows",
            dba=dba, os_admin=os_admin, trilha=trilha)
        ids = {x["investigacao_id"] for x in trilha.registros}
        self.assertEqual(ids, {r["investigacao_id"]})
        coletores = {x["coletor"] for x in trilha.registros}
        self.assertIn("roteador", coletores)
        self.assertIn("banco-postgresql", coletores)
        self.assertIn("host-windows", coletores)

    def test_ferramenta_registrada(self):
        self.assertIn("investigar_loop", agente.FERRAMENTAS)


if __name__ == "__main__":
    unittest.main()
