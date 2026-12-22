#!/usr/bin/env bash
# Sobe os dois processos BeeBit residentes (Fase B): chat em 11499 e
# embedding em 11500, só loopback, com health check de modelo.
# Idempotente: rodar de novo com os dois no ar (modelo certo) é no-op
# verificado. Porta com modelo errado/processo desconhecido: erro e
# parada — nunca mata nem reutiliza o que não subiu.
# Parada: scripts/parar-residentes.sh (só encerra PID dos pidfiles).
#
# O agente também sobe os residentes sozinho e os encerra ao sair;
# este script é para deixar os dois no ar entre comandos (plantão/lab).
#
# Overrides: BEEBIT_DIR, BEEBIT_CHAT_MODELO, BEEBIT_EMBEDDING_MODELO,
# BEEBIT_COM_ESCALADO=1 sobe tambem o escalado 4B (Fase F) em 11501,
# BEEBIT_CHAT_URL, BEEBIT_EMBEDDING_URL (porta extraída da URL),
# BEEBIT_CHAT_THREADS (4), BEEBIT_EMBEDDING_THREADS (2).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BEEBIT_DIR="${BEEBIT_DIR:-$RAIZ/beebit}"
ESTADO="$BEEBIT_DIR/residentes"
mkdir -p "$ESTADO"

if [[ ! -x "$BEEBIT_DIR/beebit" ]]; then
  echo "binário não encontrado em $BEEBIT_DIR/beebit (ver README)" >&2
  exit 1
fi

# estado <porta> <modelo>: imprime ok|ausente|modelo_errado|desconhecido
estado() {
  python3 - "$1" "$2" <<'PY'
import json, sys, urllib.error, urllib.request
porta, modelo = sys.argv[1], sys.argv[2]
def norm(n):
    n = n.rsplit("/", 1)[-1].lower()
    return n[:-5] if n.endswith(".gguf") else n
try:
    with urllib.request.urlopen(
            f"http://127.0.0.1:{porta}/v1/models", timeout=2) as r:
        dados = json.load(r)
    ids = [str(i["id"]) for i in dados["data"]]
except (urllib.error.URLError, TimeoutError, ConnectionError):
    print("ausente"); raise SystemExit
except Exception:
    print("desconhecido"); raise SystemExit
print("ok" if any(norm(i) == norm(modelo) for i in ids)
      else "modelo_errado")
PY
}

porta_da_url() {  # $1=url $2=padrao
  python3 -c 'import sys,urllib.parse as u; print(u.urlparse(sys.argv[1]).port or sys.argv[2])' \
    "${1:-}" "$2"
}

subir() {  # $1=papel $2=modelo $3=porta $4=threads
  local papel="$1" modelo="$2" porta="$3" threads="$4"
  local pidfile="$ESTADO/$papel.pid" log="$ESTADO/$papel.log"
  case "$(estado "$porta" "$modelo")" in
    ok)
      echo "$papel: já residente em 127.0.0.1:$porta com $modelo (no-op)"
      return 0 ;;
    ausente) ;;
    *)
      echo "$papel: 127.0.0.1:$porta responde sem o modelo esperado" \
           "($modelo); não reutilizo nem encerro processo alheio" >&2
      return 1 ;;
  esac
  if [[ ! -f "$BEEBIT_DIR/models/$modelo" ]]; then
    echo "$papel: modelo não encontrado: $BEEBIT_DIR/models/$modelo" >&2
    echo "rode scripts/baixar-modelos.sh" >&2
    return 1
  fi
  # Bind padrão do BeeBit é 127.0.0.1; não exponha fora de loopback
  # sem --api-key e decisão explícita de segurança.
  # exec no subshell: $! é o pid do beebit (não de um subshell que
  # ficaria vivo segurando stdout/stderr de quem chamou o script)
  (cd "$BEEBIT_DIR" && exec ./beebit serve "models/$modelo" \
      --port "$porta" -t "$threads" >>"$log" 2>&1 </dev/null) &
  echo $! >"$pidfile"
  for _ in $(seq 1 120); do
    if [[ "$(estado "$porta" "$modelo")" == "ok" ]]; then
      echo "$papel: residente em 127.0.0.1:$porta com $modelo" \
           "(pid $(cat "$pidfile"), threads $threads, log $log)"
      return 0
    fi
    sleep 1
  done
  echo "$papel: não respondeu com $modelo em 120s; ver $log" >&2
  return 1
}

subir chat "${BEEBIT_CHAT_MODELO:-Qwen3-1.7B-Q4_K_M.gguf}" \
  "$(porta_da_url "${BEEBIT_CHAT_URL:-}" 11499)" \
  "${BEEBIT_CHAT_THREADS:-4}"
subir embedding "${BEEBIT_EMBEDDING_MODELO:-Qwen3-Embedding-0.6B-Q8_0.gguf}" \
  "$(porta_da_url "${BEEBIT_EMBEDDING_URL:-}" 11500)" \
  "${BEEBIT_EMBEDDING_THREADS:-2}"
if [[ "${BEEBIT_COM_ESCALADO:-0}" == "1" ]]; then
  subir escalado "${BEEBIT_ESCALADO_MODELO:-Qwen3-4B-Instruct-2507-Q4_K_M.gguf}" \
    "$(porta_da_url "${BEEBIT_ESCALADO_URL:-}" 11501)" \
    "${BEEBIT_ESCALADO_THREADS:-4}"
fi
