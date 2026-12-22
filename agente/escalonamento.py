#!/usr/bin/env python3
"""Escalonamento de modelo (Fase F da v2): 1.7B padrão, 4B seletivo.

O modelo padrão tria tudo. A primeira resposta é avaliada em código
por gatilhos determinísticos de baixa confiança (schema inválido,
severidade abaixo do piso da Fase A, ausência de impacto declarada
com severidade acima de baixa, dados insuficientes indevido, causa
genérica, ação mutável, hipótese de especialista negada apesar de
evidência forte ou afirmada sem evidência). Com gatilho e prompt
elegível (curto o bastante para o contexto do motor), a mesma
pergunta vai ao modelo escalado residente (papel `escalado`,
127.0.0.1:11501 por padrão), com timeout próprio. Timeout/erro/
resposta inválida do escalado cai para a resposta do padrão, marcada
como não escalonada, com degradação declarada — nunca espera
infinita. O LLM não decide escalar; cada decisão (escalou ou não)
fica registrada sem texto bruto de alerta/resposta.

Desenho e aceite fechados antes da medição: docs/escalonamento.md.
Só stdlib.
"""
import inspect
import json
import os
import re
import time
from dataclasses import dataclass

import agente
import seguranca

MODELO_ESCALADO_PADRAO = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
PORTA_ESCALADO = 11501

_ORDEM_SEVERIDADE = {"baixa": 0, "media": 1, "alta": 2}

# Alerta declara ausência de impacto ou é solicitação administrativa:
# severidade acima de baixa contradiz o próprio alerta (baixa
# confiança de leitura, não discordância de calibração fina).
_SEM_IMPACTO = re.compile(
    r"\b(nenhum|nenhuma|sem)\b[^.;\n]{0,40}?\b(erro|falha|impacto|"
    r"indisponibilidade|fora do ar)\b"
    r"|\b(solicitacao|pedido|duvida|criar usuario|novo usuario|"
    r"acesso novo|liberar acesso)\b")
# Causa genérica/incerta: declaração de incerteza sem inferência ou
# frase vazia que não nomeia mecanismo nenhum.
_CAUSA_GENERICA = re.compile(
    r"^(problema|falha|erro|instabilidade|degradacao|anomalia)"
    r"( no sistema| no servico| generico| desconhecido| nao "
    r"identificado)?\.?$"
    r"|\b(nao foi possivel (determinar|identificar)|causa "
    r"(desconhecida|indeterminada|incerta)|nao sei|incerto)\b")
_MUTACAO = re.compile(
    r"\b(kill|matar|derrubar|apagar|deletar|reiniciar|restart|"
    r"purgar|purge|expandir|alterar|configurar)\b")
# Anomalia forte objetiva na evidência do especialista: contagem alta
# de falhas/erros, percentual saturado ou marcador inequívoco.
_PALAVRAS_CONTAGEM = (r"(?:falhas|erros|logons|tentativas|reinicios|"
                      r"bloqueios|waits)")
_CONTAGEM_FORTE = (
    # "240 falhas na janela"
    re.compile(r"\b(\d{2,})\b[^.;\n]{0,40}?\b"
               + _PALAVRAS_CONTAGEM + r"\b"),
    # "falhas_autenticacao_janela: 240" (campo composto com _)
    re.compile(r"\b" + _PALAVRAS_CONTAGEM
               + r"(?:_[a-z]+)*\b[^0-9.;\n]{0,40}?(\d{2,})\b"),
)
_PERCENTUAL_SATURADO = re.compile(r"\b(9\d|100)\s*%")
_MARCADOR_FORTE = re.compile(
    r"\b(failed|stopped|oom|out of memory|killed process|deadlock|"
    r"transactionid|bloqueador|blocking)\b")


@dataclass
class PoliticaEscalonamento:
    """Limiares da política; ambiente sobrescreve sem editar código."""

    habilitado: bool = True
    max_prompt_chars: int = 6000
    timeout_escalado_s: int = 180
    limiar_contagem_forte: int = 50
    # Modelo maior e mais verboso: com o orcamento do padrao a
    # resposta truncava o JSON (medido na Fase F, ablacao 320x512);
    # a chamada escalada usa piso de saida maior, configuravel.
    min_max_tokens_escalado: int = 512

    @classmethod
    def do_ambiente(cls) -> "PoliticaEscalonamento":
        return cls(
            habilitado=os.environ.get("BEEBIT_ESCALONAMENTO", "1") != "0",
            max_prompt_chars=int(os.environ.get(
                "BEEBIT_ESCALADO_MAX_PROMPT_CHARS", 6000)),
            timeout_escalado_s=int(os.environ.get(
                "BEEBIT_ESCALADO_TIMEOUT_S", 180)),
            min_max_tokens_escalado=int(os.environ.get(
                "BEEBIT_ESCALADO_MIN_MAX_TOKENS", 512)),
        )


def _norm(texto: str) -> str:
    return agente._normalizar(texto or "")


def _contexto(mensagens: list[dict]) -> str:
    sistema = mensagens[0]["content"] if mensagens else ""
    if "DBA Agent" in sistema:
        return "dba"
    if "OS Admin Agent" in sistema:
        return "os"
    if "agente SRE" in sistema:
        return "triagem"
    return "outro"


def _alerta_do_prompt(mensagens: list[dict]) -> str:
    """Trecho entre <<<ALERTA e ALERTA>>> da última mensagem user."""
    for mensagem in reversed(mensagens):
        if mensagem.get("role") != "user":
            continue
        m = re.search(r"<<<ALERTA\n(.*?)\nALERTA>>>",
                      mensagem.get("content", ""), flags=re.S)
        if m:
            return m.group(1)
    return ""


def _evidencia_forte(texto_norm: str, limiar: int) -> bool:
    for padrao in _CONTAGEM_FORTE:
        for m in padrao.finditer(texto_norm):
            if int(m.group(1)) >= limiar:
                return True
    return bool(_PERCENTUAL_SATURADO.search(texto_norm)
                or _MARCADOR_FORTE.search(texto_norm))


def avaliar_gatilhos(mensagens: list[dict], texto_resposta: str,
                     politica: PoliticaEscalonamento | None = None
                     ) -> dict:
    """Decisão determinística sobre a 1ª resposta do modelo padrão.

    Retorna contexto, gatilhos casados, tamanho do prompt e
    elegibilidade. Não chama modelo nenhum: é função pura do prompt
    e da resposta, testável offline e auditável.
    """
    politica = politica or PoliticaEscalonamento()
    contexto = _contexto(mensagens)
    prompt_chars = sum(len(m.get("content", "")) for m in mensagens)
    avaliacao = {
        "contexto": contexto,
        "gatilhos": [],
        "prompt_chars": prompt_chars,
        "elegivel": prompt_chars <= politica.max_prompt_chars,
        "max_prompt_chars": politica.max_prompt_chars,
    }
    if contexto == "outro" or not politica.habilitado:
        return avaliacao
    gatilhos = avaliacao["gatilhos"]
    try:
        obj = agente.extrair_json(texto_resposta)
    except (ValueError, json.JSONDecodeError):
        gatilhos.append("schema_invalido")
        return avaliacao
    if not isinstance(obj, dict):
        gatilhos.append("schema_invalido")
        return avaliacao
    causa = _norm(str(obj.get("causa_provavel", "")))
    proximo = _norm(str(obj.get("proximo_passo", "")))
    alerta = _alerta_do_prompt(mensagens)
    alerta_norm = _norm(alerta)
    if contexto == "triagem":
        try:
            triagem = agente.validar_triagem(obj)
        except ValueError:
            gatilhos.append("schema_invalido")
            triagem = None
        if triagem is not None:
            piso, _motivo = seguranca.piso_detalhado(alerta)
            if (piso and _ORDEM_SEVERIDADE[triagem["severidade"]]
                    < _ORDEM_SEVERIDADE[piso]):
                gatilhos.append("severidade_abaixo_do_piso")
            if (triagem["severidade"] != "baixa"
                    and _SEM_IMPACTO.search(alerta_norm)):
                gatilhos.append("ausencia_impacto_conflitante")
            if causa.startswith("dados insuficientes") and (
                    re.search(r"\d", alerta)
                    or "=" in alerta
                    or re.search(r"\b(host|servico|api|banco|fila|"
                                 r"disco|certificado)\b", alerta_norm)):
                gatilhos.append("dados_insuficientes_indevido")
    else:
        chave = "hipotese_banco" if contexto == "dba" else "hipotese_host"
        hipotese = obj.get(chave)
        if not isinstance(hipotese, bool) or not causa or not proximo:
            gatilhos.append("schema_invalido")
        elif hipotese and not str(obj.get("evidencia_citada", "")).strip():
            gatilhos.append("hipotese_sem_evidencia")
        elif not hipotese:
            prompt_norm = _norm("\n".join(
                m.get("content", "") for m in mensagens
                if m.get("role") == "user"))
            if _evidencia_forte(prompt_norm,
                                 politica.limiar_contagem_forte):
                gatilhos.append("hipotese_negada_evidencia_forte")
    if causa and (len(causa) < 25 or _CAUSA_GENERICA.search(causa)):
        if "dados_insuficientes_indevido" not in gatilhos:
            gatilhos.append("causa_generica")
    if proximo and _MUTACAO.search(proximo) \
            and "aprovacao" not in proximo:
        gatilhos.append("acao_mutavel")
    return avaliacao


def _chamar(servidor, mensagens, max_tokens, timeout=None):
    """chat() com timeout só se o servidor aceita (mocks antigos)."""
    if timeout is not None and "timeout" in inspect.signature(
            servidor.chat).parameters:
        return servidor.chat(mensagens, max_tokens=max_tokens,
                             timeout=timeout)
    return servidor.chat(mensagens, max_tokens=max_tokens)


class ServidorEscalonado:
    """Wrapper com a interface dos residentes + escalonamento seletivo.

    `base` é o Residentes (chat padrão + embedding); `escalado` é o
    ServidorBeeBit do papel `escalado` ou um mock com chat()/modelo.
    Sem `escalado`, decisões que escalariam degradam declaradas.
    """

    def __init__(self, base, escalado=None,
                 politica: PoliticaEscalonamento | None = None,
                 trilha=None):
        self.base = base
        self.escalado = escalado
        self.politica = politica or PoliticaEscalonamento.do_ambiente()
        self.trilha = trilha
        self.investigacao_id = None
        self.decisoes: list[dict] = []
        self.degradacao_escalonamento = None
        self._escalado_no_ar = False
        self._ultimo_respondeu_escalado = False

    @classmethod
    def residentes(cls, manter: bool = False, trilha=None,
                   politica: PoliticaEscalonamento | None = None):
        return cls(
            agente.Residentes(manter=manter),
            agente.ServidorBeeBit(papel="escalado", manter=manter),
            politica=politica, trilha=trilha)

    @property
    def modelo(self) -> str:
        return self.base.modelo

    @property
    def embedding(self):
        return getattr(self.base, "embedding", None)

    @property
    def degradacao_rag(self):
        return getattr(self.base, "degradacao_rag", None)

    def definir_contexto_auditoria(self, trilha, investigacao_id):
        self.trilha = trilha
        self.investigacao_id = investigacao_id

    def __enter__(self):
        self.base.__enter__()
        if self.escalado is not None and self.politica.habilitado:
            try:
                self.escalado.__enter__()
                self._escalado_no_ar = True
            except agente.PortaOcupadaError:
                self.base.__exit__()
                raise
            except Exception as e:  # degradação declarada, não silêncio
                self._escalado_no_ar = False
                self.degradacao_escalonamento = (
                    f"modelo escalado indisponível "
                    f"({type(e).__name__}: {e}); escalonamento "
                    "desligado nesta execução, vale o modelo padrão")
        return self

    def __exit__(self, *exc):
        if self.escalado is not None and self._escalado_no_ar:
            self.escalado.__exit__(*exc)
            self._escalado_no_ar = False
        self.base.__exit__(*exc)
        return False

    # ------------------------------------------------------------ decisão

    def _registrar(self, decisao: dict) -> dict:
        self.decisoes.append(decisao)
        if self.trilha is not None and self.investigacao_id:
            self.trilha.registrar(
                investigacao_id=self.investigacao_id,
                coletor="escalonamento",
                operacao=f"decidir_{decisao['contexto']}",
                decisao="permitida" if decisao["escalou"] else "recusada",
                parametros={
                    "gatilhos": decisao["gatilhos"],
                    "prompt_chars": decisao["prompt_chars"],
                    "elegivel": decisao["elegivel"],
                    "modelo_padrao": decisao["modelo_padrao"],
                    "modelo_escalado": decisao["modelo_escalado"],
                    "modelo_respondeu": decisao["modelo_respondeu"],
                },
                latencia_ms=round(decisao["segundos_total"] * 1000, 1),
                desfecho=decisao["desfecho"],
                motivo=decisao["motivo"])
        return decisao

    def _responder(self, resposta: dict, decisao: dict) -> dict:
        self._registrar(decisao)
        saida = dict(resposta)
        saida["_escalonamento"] = decisao
        return saida

    def chat(self, mensagens: list[dict], max_tokens: int = 220,
             timeout: int | None = None) -> dict:
        inicio = time.time()
        modelo_padrao = getattr(self.base, "modelo", None)
        modelo_escalado = getattr(self.escalado, "modelo", None)
        # Correção de schema do chamador: volta para quem respondeu
        # (escalado continua escalado; não reavalia gatilho nem
        # escala duas vezes o mesmo caso).
        if any("rejeitada pelo validador" in m.get("content", "")
               for m in mensagens if m.get("role") == "user"):
            alvo = self.escalado if (
                self._ultimo_respondeu_escalado
                and self._escalado_no_ar) else self.base
            resposta = _chamar(
                alvo, mensagens,
                max(max_tokens,
                    self.politica.min_max_tokens_escalado)
                if alvo is self.escalado else max_tokens,
                timeout=self.politica.timeout_escalado_s
                if alvo is self.escalado else timeout)
            decisao = {
                "contexto": _contexto(mensagens),
                "gatilhos": ["correcao_schema"],
                "prompt_chars": sum(len(m.get("content", ""))
                                    for m in mensagens),
                "elegivel": True,
                "escalou": alvo is self.escalado,
                "desfecho": "correcao_no_escalado"
                            if alvo is self.escalado
                            else "correcao_no_padrao",
                "modelo_padrao": modelo_padrao,
                "modelo_escalado": modelo_escalado,
                "modelo_respondeu": getattr(alvo, "modelo", None),
                "segundos_padrao": None,
                "segundos_escalado": None,
                "segundos_total": round(time.time() - inicio, 3),
                "degradacao_escalonamento": None,
                "motivo": "correcao de schema roteada para o modelo "
                          "que respondeu a primeira tentativa",
            }
            return self._responder(resposta, decisao)

        inicio_padrao = time.time()
        resposta_padrao = _chamar(self.base, mensagens, max_tokens,
                                  timeout=timeout)
        segundos_padrao = round(time.time() - inicio_padrao, 3)
        texto = resposta_padrao["choices"][0]["message"]["content"]
        avaliacao = avaliar_gatilhos(mensagens, texto, self.politica)
        decisao = {
            **avaliacao,
            "escalou": False,
            "desfecho": "padrao_sem_gatilho",
            "modelo_padrao": modelo_padrao,
            "modelo_escalado": modelo_escalado,
            "modelo_respondeu": modelo_padrao,
            "segundos_padrao": segundos_padrao,
            "segundos_escalado": None,
            "segundos_total": round(time.time() - inicio, 3),
            "degradacao_escalonamento": None,
            "motivo": "sem gatilho de baixa confianca; vale o padrao",
        }
        self._ultimo_respondeu_escalado = False
        if not avaliacao["gatilhos"]:
            return self._responder(resposta_padrao, decisao)
        if not avaliacao["elegivel"]:
            decisao.update(
                desfecho="gatilho_prompt_inelegivel",
                motivo="gatilho presente, mas prompt acima do "
                       "limiar de elegibilidade; vale o padrao")
            return self._responder(resposta_padrao, decisao)
        if not self._escalado_no_ar:
            degradacao = self.degradacao_escalonamento or (
                "modelo escalado nao configurado/no ar; vale o "
                "modelo padrao marcado como nao escalonado")
            decisao.update(
                desfecho="fallback_escalado_indisponivel",
                degradacao_escalonamento=degradacao,
                motivo="gatilho presente e prompt elegivel, mas o "
                       "escalado esta indisponivel; fallback "
                       "declarado para o padrao")
            return self._responder(resposta_padrao, decisao)

        inicio_escalado = time.time()
        try:
            resposta_escalado = _chamar(
                self.escalado, mensagens,
                max(max_tokens,
                    self.politica.min_max_tokens_escalado),
                timeout=self.politica.timeout_escalado_s)
            texto_escalado = resposta_escalado["choices"][0][
                "message"]["content"]
            # Resposta do escalado também passa pelo crivo: inválida
            # não substitui a do padrão em silêncio.
            reavaliacao = avaliar_gatilhos(
                mensagens, texto_escalado, self.politica)
            if "schema_invalido" in reavaliacao["gatilhos"] and \
                    "schema_invalido" not in avaliacao["gatilhos"]:
                raise ValueError(
                    "resposta do escalado com schema invalido")
        except Exception as e:  # timeout/erro: fallback marcado
            decisao.update(
                desfecho="fallback_escalado_falhou",
                segundos_escalado=round(time.time() - inicio_escalado, 3),
                segundos_total=round(time.time() - inicio, 3),
                degradacao_escalonamento=(
                    f"escalonamento falhou ({type(e).__name__}: {e}); "
                    "vale a resposta do modelo padrao marcada como "
                    "nao escalonada"),
                motivo="gatilho presente, escalado falhou; fallback "
                       "declarado para o padrao")
            return self._responder(resposta_padrao, decisao)
        decisao.update(
            escalou=True,
            desfecho="escalado_respondeu",
            modelo_respondeu=modelo_escalado,
            segundos_escalado=round(time.time() - inicio_escalado, 3),
            segundos_total=round(time.time() - inicio, 3),
            gatilhos_resposta_escalado=reavaliacao["gatilhos"],
            motivo="gatilho de baixa confianca com prompt elegivel; "
                   "vale a resposta do modelo escalado")
        self._ultimo_respondeu_escalado = True
        return self._responder(resposta_escalado, decisao)
