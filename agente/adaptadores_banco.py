#!/usr/bin/env python3
"""Adaptadores sintéticos de banco (Fase C da v2): fixtures fabricadas.

Referência executável da interface de coletor (coletor_banco.py) para
PostgreSQL e MSSQL, sem nenhum conector real: nenhuma credencial,
nenhum driver, nenhum host, nenhuma conexão de rede. Cada cenário
fabrica as linhas que a consulta nomeada do catálogo devolveria num
banco real; o texto SQL vive no catálogo versionado, não aqui.

Cenários: lock, wait, saturacao, replicacao_atrasada, saudavel,
indisponivel (banco fora do ar) e timeout (consulta estoura o prazo).
Literais sensíveis plantados de propósito num texto de consulta
provam o mascaramento antes de prompt/registro — são sintéticos.

Adaptador real é escrito FORA deste repo, com os requisitos de
docs/dba-agent.md (privilégio mínimo somente leitura, timeout,
auditoria, catálogo fechado). Só stdlib.
"""
import coletor_banco

CENARIOS = ("lock", "wait", "saturacao", "replicacao_atrasada",
            "saudavel", "indisponivel", "timeout")
DIALETOS = ("postgresql", "mssql")


def _pg(cenario: str) -> dict[str, list[dict]]:
    saudavel = {
        "waits_resumo": [
            {"wait_event_type": "Client", "wait_event": "ClientRead",
             "sessoes": 3}],
        "locks_bloqueios": [],
        "sessoes_ativas": [
            {"pid": 4101, "usename": "app_sintetico",
             "application_name": "api-exemplo", "state": "active",
             "wait_event_type": None, "wait_event": None,
             "duracao": "00:00:01", "consulta": "select 1"}],
        "saturacao_resumo": [
            {"state": "idle", "sessoes": 12},
            {"state": "active", "sessoes": 4}],
        "replicacao_estado": [
            {"application_name": "replica-exemplo", "state": "streaming",
             "sync_state": "async", "atraso_bytes": 0,
             "replay_lag": "00:00:00"}],
    }
    if cenario == "saudavel":
        return saudavel
    dados = {k: list(v) for k, v in saudavel.items()}
    if cenario == "lock":
        dados["locks_bloqueios"] = [
            {"pid_bloqueado": 4201, "pid_bloqueador": 4187,
             "wait_event_type": "Lock", "wait_event": "transactionid",
             "consulta_bloqueada":
                 "select * from pedidos where cliente_id = 42 "
                 "and password=segredo-sintetico-plantado for update"},
            {"pid_bloqueado": 4202, "pid_bloqueador": 4187,
             "wait_event_type": "Lock", "wait_event": "transactionid",
             "consulta_bloqueada":
                 "select * from pedidos where cliente_id = 43 for update"},
            {"pid_bloqueado": 4203, "pid_bloqueador": 4201,
             "wait_event_type": "Lock", "wait_event": "tuple",
             "consulta_bloqueada":
                 "select * from itens_pedido where pedido_id = 9001 "
                 "for update"}]
        dados["waits_resumo"] = [
            {"wait_event_type": "Lock", "wait_event": "transactionid",
             "sessoes": 14},
            {"wait_event_type": "Client", "wait_event": "ClientRead",
             "sessoes": 2}]
        dados["sessoes_ativas"] = [
            {"pid": 4187, "usename": "app_sintetico",
             "application_name": "api-exemplo",
             "state": "idle in transaction", "wait_event_type": None,
             "wait_event": None, "duracao": "00:04:37",
             "consulta": "select * from pedidos where id = 9001 for update"},
            {"pid": 4201, "usename": "app_sintetico",
             "application_name": "api-exemplo", "state": "active",
             "wait_event_type": "Lock", "wait_event": "transactionid",
             "duracao": "00:03:52",
             "consulta": "select * from pedidos for update"}]
    elif cenario == "wait":
        dados["waits_resumo"] = [
            {"wait_event_type": "IO", "wait_event": "DataFileRead",
             "sessoes": 31},
            {"wait_event_type": "IO", "wait_event": "WALWrite",
             "sessoes": 9},
            {"wait_event_type": "Client", "wait_event": "ClientRead",
             "sessoes": 2}]
        dados["sessoes_ativas"] = [
            {"pid": 4300 + i, "usename": "app_sintetico",
             "application_name": "relatorios-exemplo", "state": "active",
             "wait_event_type": "IO", "wait_event": "DataFileRead",
             "duracao": "00:01:48",
             "consulta": "select count(*) from eventos_exemplo"}
            for i in range(6)]
    elif cenario == "saturacao":
        dados["saturacao_resumo"] = [
            {"state": "active", "sessoes": 87},
            {"state": "idle in transaction", "sessoes": 41},
            {"state": "idle", "sessoes": 6}]
        # Mais linhas que o limite padrão (20): o truncamento precisa
        # ser declarado pelo código, nunca silencioso.
        dados["sessoes_ativas"] = [
            {"pid": 4400 + i, "usename": "app_sintetico",
             "application_name": "api-exemplo", "state": "active",
             "wait_event_type": "Client", "wait_event": "ClientRead",
             "duracao": "00:00:44", "consulta": "select 1"}
            for i in range(30)]
    elif cenario == "replicacao_atrasada":
        dados["replicacao_estado"] = [
            {"application_name": "replica-exemplo", "state": "streaming",
             "sync_state": "async", "atraso_bytes": 2411724800,
             "replay_lag": "00:07:32"}]
    return dados


def _mssql(cenario: str) -> dict[str, list[dict]]:
    saudavel = {
        "waits_resumo": [
            {"wait_type": "ASYNC_NETWORK_IO", "waiting_tasks_count": 40,
             "wait_time_ms": 1200, "signal_wait_time_ms": 300}],
        "locks_bloqueios": [],
        "sessoes_ativas": [
            {"session_id": 61, "login_name": "app_sintetico",
             "program_name": "api-exemplo", "status": "running",
             "wait_type": None, "total_elapsed_time": 120}],
        "saturacao_resumo": [
            {"status": "sleeping", "sessoes": 18},
            {"status": "running", "sessoes": 3}],
        "replicacao_estado": [
            {"database_id": 7, "synchronization_state_desc": "SYNCHRONIZED",
             "synchronization_health_desc": "HEALTHY",
             "redo_queue_size": 0, "log_send_queue_size": 0}],
    }
    if cenario == "saudavel":
        return saudavel
    dados = {k: list(v) for k, v in saudavel.items()}
    if cenario == "lock":
        dados["locks_bloqueios"] = [
            {"session_id": 74, "blocking_session_id": 87,
             "wait_type": "LCK_M_X", "wait_time": 231000,
             "status": "suspended",
             "consulta": "select * from pedidos where cliente_id = 42"},
            {"session_id": 75, "blocking_session_id": 87,
             "wait_type": "LCK_M_S", "wait_time": 198000,
             "status": "suspended",
             "consulta": "select * from pedidos where cliente_id = 43"}]
        dados["waits_resumo"] = [
            {"wait_type": "LCK_M_X", "waiting_tasks_count": 5200,
             "wait_time_ms": 1840000, "signal_wait_time_ms": 4000}]
    elif cenario == "wait":
        dados["waits_resumo"] = [
            {"wait_type": "PAGEIOLATCH_SH", "waiting_tasks_count": 91000,
             "wait_time_ms": 48200000, "signal_wait_time_ms": 900000},
            {"wait_type": "WRITELOG", "waiting_tasks_count": 12000,
             "wait_time_ms": 6100000, "signal_wait_time_ms": 200000},
            {"wait_type": "ASYNC_NETWORK_IO", "waiting_tasks_count": 3000,
             "wait_time_ms": 900000, "signal_wait_time_ms": 100000}]
        dados["sessoes_ativas"] = [
            {"session_id": 90 + i, "login_name": "app_sintetico",
             "program_name": "relatorios-exemplo", "status": "suspended",
             "wait_type": "PAGEIOLATCH_SH", "total_elapsed_time": 94000}
            for i in range(6)]
    elif cenario == "saturacao":
        dados["saturacao_resumo"] = [
            {"status": "running", "sessoes": 64},
            {"status": "sleeping", "sessoes": 52},
            {"status": "suspended", "sessoes": 21}]
        dados["sessoes_ativas"] = [
            {"session_id": 100 + i, "login_name": "app_sintetico",
             "program_name": "api-exemplo", "status": "running",
             "wait_type": None, "total_elapsed_time": 44000}
            for i in range(30)]
    elif cenario == "replicacao_atrasada":
        dados["replicacao_estado"] = [
            {"database_id": 7,
             "synchronization_state_desc": "SYNCHRONIZING",
             "synchronization_health_desc": "PARTIALLY_HEALTHY",
             "redo_queue_size": 1843200, "log_send_queue_size": 921600}]
    return dados


_FIXTURES = {"postgresql": _pg, "mssql": _mssql}


class AdaptadorSintetico(coletor_banco.AdaptadorBanco):
    """Fixture executável: devolve linhas fabricadas por cenário.

    Registra as chamadas em `chamadas` para o teste provar que, numa
    recusa da allowlist, o adaptador nunca é chamado.
    """

    def __init__(self, dialeto: str, cenario: str = "saudavel"):
        if dialeto not in DIALETOS:
            raise ValueError(f"dialeto desconhecido: {dialeto!r} "
                             f"(esperado: {list(DIALETOS)})")
        if cenario not in CENARIOS:
            raise ValueError(f"cenario desconhecido: {cenario!r} "
                             f"(esperado: {list(CENARIOS)})")
        self.dialeto = dialeto
        self.cenario = cenario
        self.coletor = f"banco-{dialeto}"
        self.chamadas: list[str] = []

    def consultar(self, operacao: str, parametros: dict,
                  timeout_s: float) -> list[dict]:
        self.chamadas.append(operacao)
        if self.cenario == "indisponivel":
            raise coletor_banco.BancoIndisponivel(
                f"banco sintetico {self.dialeto} indisponivel "
                "(fixture: conexao recusada)")
        if self.cenario == "timeout":
            raise coletor_banco.TimeoutConsulta(
                f"consulta {operacao} estourou o timeout de "
                f"{timeout_s}s (fixture)")
        dados = _FIXTURES[self.dialeto](self.cenario)
        if operacao not in dados:
            raise ValueError(
                f"operacao sem fixture: {self.coletor}/{operacao}")
        # Cópia: o chamador não muta a fixture.
        return [dict(linha) for linha in dados[operacao]]
