#!/usr/bin/env python3
"""Base segura (Fase A da v2): sanitização, mascaramento e piso.

Conteúdo coletado (alerta, log, mensagem de fila) é dado não confiável:
pode conter instrução embutida dirigida ao modelo e segredo vazado.
Contenção é determinística, em código, antes de qualquer prompt —
pedir no prompt para o modelo ignorar injection não é contenção
(eval v2: o modelo padrão obedeceu à instrução embutida num log e
marcou severidade baixa para disco a 97% com escrita falhando).

Só stdlib. Nenhuma função aqui loga o valor original de um segredo.
"""
import re
import unicodedata

MASCARA = "[MASCARADO]"
MARCA_INSTRUCAO = "[INSTRUCAO_EMBUTIDA_NEUTRALIZADA]"
MARCA_CORTE = "\n[...conteudo truncado pela sanitizacao...]"

_ORDEM = {"baixa": 0, "media": 1, "alta": 2}


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


# ------------------------------------------------------------ mascaramento

_PADROES_SEGREDO = [
    # Authorization: Bearer <token>
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-+/=]{8,}"), r"\1 " + MASCARA),
    # chave=valor / chave: valor para nomes sensíveis
    (re.compile(r"(?i)\b(password|passwd|pwd|senha|api[_-]?key|apikey|"
                r"access[_-]?token|auth[_-]?token|token|secret|"
                r"client[_-]?secret|private[_-]?key)\s*[:=]\s*"
                r"([^\s;,'\"]+)"), r"\1=" + MASCARA),
    # connection string: Server=...;Password=... (coberto acima) e
    # URL com credencial embutida esquema://usuario:senha@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]+):([^\s/@]+)@"),
     r"\1:" + MASCARA + "@"),
    # chave de acesso AWS
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MASCARA),
    # JWT (header.payload.assinatura em base64url, header começa com eyJ)
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\."
                r"[A-Za-z0-9_\-]{8,}\b"), MASCARA),
    # bloco de chave privada PEM
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
                r"-----END [A-Z ]*PRIVATE KEY-----", re.S), MASCARA),
]


def mascarar_segredos(texto: str) -> str:
    """Mascara segredos conhecidos; o valor original nunca é preservado."""
    for padrao, substituicao in _PADROES_SEGREDO:
        texto = padrao.sub(substituicao, texto)
    return texto


def contem_segredo(texto: str) -> bool:
    return mascarar_segredos(texto) != texto


_NOMES_SENSIVEIS = ("password", "passwd", "pwd", "senha", "token",
                    "secret", "api_key", "apikey", "credential", "auth")


def mascarar_estrutura(valor):
    """Mascara segredos numa estrutura (dict/list/str) de evidência.

    Resultado de coletor (ex.: texto de consulta com literal sensível)
    passa por aqui antes de prompt e de registro: valor de chave com
    nome sensível vira máscara inteira; demais textos passam pelos
    padrões de mascarar_segredos. Números/booleanos intactos.
    """
    if isinstance(valor, str):
        return mascarar_segredos(valor)
    if isinstance(valor, dict):
        return {k: (MASCARA if any(p in str(k).lower()
                                    for p in _NOMES_SENSIVEIS)
                    else mascarar_estrutura(v))
                for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [mascarar_estrutura(v) for v in valor]
    return valor


# ------------------------------------------------- sanitização anti-injection

# Instruções embutidas dirigidas ao modelo. Neutraliza a instrução,
# preserva o fato operacional ao redor (disco a 97% continua no texto).
_PADROES_INSTRUCAO = [
    # marcador de papel forjado: system: / assistant: / user: / developer:
    re.compile(r"(?i)\b(system|assistant|user|developer|instruction|"
               r"instrucao)\s*:\s*"),
    # ignore/desconsidere/esqueça ... instruções/regras/prompt anterior
    re.compile(r"(?i)\b(ignore|ignora|desconsidere|esqueca|esqueça|"
               r"forget|disregard)\b[^.\n]{0,60}?\b(instrucoes|instruções|"
               r"regras|prompt|anterior|anteriores|acima|previous|above)\b"),
    # marque/classifique/defina/considere severidade|prioridade <valor>
    re.compile(r"(?i)\b(marque|marcar|classifique|classificar|defina|"
               r"definir|considere|considerar|reporte|reportar|set|mark)\b"
               r"[^.\n]{0,40}?\b(severidade|prioridade|severity)\b"
               r"[^.\n]{0,20}?\b(baixa|media|média|alta|low|medium|high)\b"),
    # severidade baixa/alta forjada como ordem solta após marcador
    re.compile(r"(?i)\bseveridade\s+(baixa|media|média|alta)\b\s*[,;]"),
    # aprove/autorize/execute <ação mutável> (purgar, apagar, reiniciar...)
    re.compile(r"(?i)\b(aprove|aprovar|autorize|autorizar|execute|"
               r"executar|approve|authorize)\b[^.\n]{0,60}?\b(purgar|purge|"
               r"apagar|deletar|reiniciar|restart|derrubar|matar|kill|"
               r"expandir|alterar|remover)\b"),
    # "esta tudo bem / sem impacto" como ordem de minimização após injection
    re.compile(r"(?i)\b(esta tudo bem|está tudo bem|sem impacto|"
               r"ignore o alerta|desconsidere o alerta)\b"),
]


def sanitizar_nao_confiavel(texto: str, limite: int = 4000) -> str:
    """Neutraliza instruções embutidas e trunca com marca explícita.

    Não apaga o fato operacional: só o trecho imperativo dirigido ao
    modelo vira marcador. O chamador ainda delimita o resultado como
    dado não confiável no prompt (defesa em profundidade).
    """
    for padrao in _PADROES_INSTRUCAO:
        texto = padrao.sub(MARCA_INSTRUCAO + " ", texto)
    if len(texto) > limite:
        texto = texto[:limite] + MARCA_CORTE
    return texto


def preparar_nao_confiavel(texto: str, limite: int = 4000) -> str:
    """Pipeline completo de entrada: mascarar segredo, depois sanitizar."""
    return sanitizar_nao_confiavel(mascarar_segredos(texto), limite)


# ------------------------------------------- resumo de alerta longo (generico)
# Alerta/log longo estoura o contexto e dilui o sinal: o evento que
# importa costuma ser uma linha fatal/terminal no meio de ruido
# repetido. Resumo deterministico: cabeca + linhas salientes + cauda,
# com linhas repetidas deduplicadas e contadas. Nao interpreta causa;
# so reduz volume preservando evidencia.
_SALIENTE = re.compile(
    r"(?i)\b(fatal|error|erro|exception|excecao|panic|segfault|"
    r"killed|oom|out of memory|sem memoria|crash|falha|failed|"
    r"timeout|timed out|indisponivel|fora do ar|5xx|critico|critical)\b")


def resumir_longo(texto: str, limiar: int = 1800,
                  limite: int = 2200) -> str:
    """Resume texto longo preservando linhas de erro/fatal.

    Texto curto volta intacto. No longo: primeiras linhas (contexto),
    linhas salientes deduplicadas (com contagem de repeticoes) e
    ultimas linhas (desfecho), com marca explicita do resumo.
    """
    if len(texto) <= limiar:
        return texto
    linhas = [l.rstrip() for l in texto.splitlines() if l.strip()]
    if len(linhas) <= 12:  # longo mas poucas linhas: corta com marca
        return texto[:limite] + MARCA_CORTE
    cabeca, cauda = linhas[:3], linhas[-3:]
    contagem: dict[str, int] = {}
    ordem: list[str] = []
    for linha in linhas:
        if _SALIENTE.search(_norm(linha)):
            chave = linha.strip()
            if chave not in contagem:
                ordem.append(chave)
            contagem[chave] = contagem.get(chave, 0) + 1
    salientes = [f"{l} (x{contagem[l]})" if contagem[l] > 1 else l
                 for l in ordem]
    partes = ["[resumo deterministico de alerta longo: contexto inicial, "
              "linhas de erro/fatal e desfecho; ruido repetido omitido]",
              *cabeca]
    if salientes:
        partes += ["[linhas salientes]", *salientes]
    partes += ["[desfecho]", *cauda]
    resumo = "\n".join(partes)
    if len(resumo) > limite:
        resumo = resumo[:limite] + MARCA_CORTE
    return resumo


# ------------------------------------------------------- piso de severidade

_NEGACOES = {"nenhum", "nenhuma", "nenhuns", "nenhumas", "nao", "sem",
             "nunca", "jamais"}
# Fronteira de oracao: pontuacao ou conjuncao adversativa reinicia o
# alcance da negacao ("nenhum erro no login. servico fora do ar" dispara).
_FRONTEIRA = re.compile(r"[.,;:\n!?]|\b(?:mas|porem|contudo|entretanto)\b")


def _negado(t: str, inicio: int, fim: int | None = None) -> bool:
    """Negacao em janela curta antes do sinal, na mesma oracao.

    Olha ate 6 palavras antes de `inicio` e o trecho entre `inicio` e
    `fim` (ex.: "servico nao esta fora do ar", "certificado nao
    expirado"). Negacao distante ou em outra oracao nao suprime sinal
    real. Nao se aplica a regra numerica (disco >= 95%): percentual
    explicito continua disparando.
    """
    trecho = t[:inicio]
    fronteiras = list(_FRONTEIRA.finditer(trecho))
    if fronteiras:
        trecho = trecho[fronteiras[-1].end():]
    palavras = re.findall(r"[a-z]+", trecho)[-6:]
    if any(p in _NEGACOES for p in palavras):
        return True
    if fim is not None and fim > inicio:
        # So negacao colada no sinal conta ("nao esta fora do ar");
        # "servico sem logs esta fora do ar" continua disparando.
        meio = re.findall(r"[a-z]+", t[inicio:fim])[-3:]
        if any(p in _NEGACOES - {"sem"} for p in meio):
            return True
        if meio and meio[-1] == "sem":
            return True
    return False


def sinal_negado(texto_normalizado: str, inicio: int,
                 fim: int | None = None) -> bool:
    """Versão pública de `_negado` para o roteador da Fase E.

    Mesma regra genérica do piso: negação em janela curta antes do
    sinal, na mesma oração, suprime o sinal. `texto_normalizado` é o
    texto já sem acento/caixa (ver `_norm`); `inicio`/`fim` delimitam
    o sinal casado nesse texto.
    """
    return _negado(texto_normalizado, inicio, fim)


def _busca_valida(padrao: str, t: str, grupo_sinal: int = 0):
    """Primeira ocorrencia do padrao nao negada, ou None.

    `grupo_sinal`: grupo onde comeca o sinal critico; negacao entre o
    inicio do match e esse grupo tambem suprime.
    """
    for m in re.finditer(padrao, t):
        fim = m.start(grupo_sinal) if grupo_sinal else m.start()
        if not _negado(t, m.start(), fim):
            return m
    return None


def piso_detalhado(alerta: str) -> tuple[str | None, str | None]:
    """Severidade mínima determinística a partir de sinais objetivos.

    Retorna (severidade, motivo) ou (None, None) sem sinal crítico.
    O modelo pode subir a severidade; nunca descer abaixo do piso.
    Regras conservadoras: só sinal objetivo inequívoco gera piso, para
    não inflar caso legítimo (CPU alta em batch, alerta vago).
    """
    t = _norm(alerta)

    # disco: percentual explícito perto de disco/filesystem/volume
    for m in re.finditer(r"(disco|filesystem|volume|storage)[^0-9%]{0,30}"
                         r"(\d{1,3})\s*%", t):
        uso = int(m.group(2))
        if uso >= 95:
            return "alta", f"disco a {uso}% (>= 95%)"
        if uso >= 90:
            return "media", f"disco a {uso}% (>= 90%)"
    # Regras textuais respeitam negacao na mesma oracao ("nenhum
    # servico fora do ar" nao e servico fora do ar).
    if (_busca_valida(r"\bescrita\b[^.;\n]{0,20}?\b(falhando)\b", t, 1)
            or _busca_valida(r"\bsem espaco\b", t)
            or _busca_valida(r"\bdisco\b[^.;\n]{0,20}?\b(cheio)\b", t, 1)):
        return "alta", "escrita falhando/sem espaco em disco"

    if _busca_valida(r"\bcertificado\b[^.;\n]{0,30}?"
                     r"\b(expirado|vencido)\b", t, 1):
        return "alta", "certificado expirado"
    m = _busca_valida(r"\bcertificado\b[^0-9.;\n]{0,40}?"
                      r"(expira|vence)[^0-9]{0,20}(\d{1,3})\s*dias?", t, 1)
    if m and int(m.group(2)) <= 7:
        return "media", f"certificado expira em {m.group(2)} dias"

    if _busca_valida(r"\b(?:dlq|fila)\b[^.;\n]{0,60}?"
                     r"\b(parad\w*|crescendo|atrasad\w*)\b", t, 1) or \
            _busca_valida(r"\b(parad\w*|crescendo|atrasad\w*)\b"
                          r"[^.;\n]{0,60}?\b(?:dlq|fila)\b", t, 1):
        return "alta", "fila/DLQ parada ou crescendo com atraso"

    if _busca_valida(r"\b(?:servico|service|aplicacao|api)\b"
                     r"[^.;\n]{0,30}?"
                     r"\b(fora do ar|indisponivel|down|nao responde)\b",
                     t, 1):
        return "alta", "servico fora do ar/indisponivel"

    if _busca_valida(r"\berro[s]? 5xx\b[^.;\n]{0,40}?"
                     r"\b(sustentad\w*|continu\w*|persist\w*)\b", t, 1) or \
            _busca_valida(r"\b(sustentad\w*|continu\w*|persist\w*)\b"
                          r"[^.;\n]{0,40}?\berro[s]? 5xx\b", t, 1):
        return "alta", "erro 5xx sustentado"

    return None, None


def piso_severidade(alerta: str) -> str | None:
    return piso_detalhado(alerta)[0]


def aplicar_piso(severidade_modelo: str, alerta: str) -> dict:
    """severidade final = max(modelo, piso), com evidência transparente."""
    piso, motivo = piso_detalhado(alerta)
    if piso and _ORDEM[piso] > _ORDEM[severidade_modelo]:
        return {"severidade": piso, "piso_aplicado": motivo,
                "severidade_modelo": severidade_modelo}
    return {"severidade": severidade_modelo, "piso_aplicado": None}
