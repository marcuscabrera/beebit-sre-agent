#!/usr/bin/env bash
# Para os residentes subidos por scripts/subir-residentes.sh.
# Só encerra PID registrado em pidfile e cuja linha de comando ainda é
# o beebit servindo o modelo do papel — nunca processo alheio.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BEEBIT_DIR="${BEEBIT_DIR:-$RAIZ/beebit}"
ESTADO="$BEEBIT_DIR/residentes"

parar() {  # $1=papel $2=modelo
  local papel="$1" modelo="$2" pidfile="$ESTADO/$1.pid"
  if [[ ! -f "$pidfile" ]]; then
    echo "$papel: sem pidfile, nada a parar"
    return 0
  fi
  local pid; pid="$(cat "$pidfile")"
  if [[ ! -r "/proc/$pid/cmdline" ]]; then
    echo "$papel: pid $pid não existe mais; removendo pidfile"
    rm -f "$pidfile"
    return 0
  fi
  local cmdline; cmdline="$(tr '\0' ' ' <"/proc/$pid/cmdline")"
  if [[ "$cmdline" != *beebit*"$modelo"* ]]; then
    echo "$papel: pid $pid não é o beebit com $modelo" \
         "($cmdline); não encerro" >&2
    return 1
  fi
  kill "$pid"
  for _ in $(seq 1 15); do
    [[ -r "/proc/$pid/cmdline" ]] || break
    sleep 1
  done
  if [[ -r "/proc/$pid/cmdline" ]]; then
    kill -9 "$pid"
  fi
  rm -f "$pidfile"
  echo "$papel: parado (pid $pid)"
}

parar escalado "${BEEBIT_ESCALADO_MODELO:-Qwen3-4B-Instruct-2507-Q4_K_M.gguf}"
parar embedding "${BEEBIT_EMBEDDING_MODELO:-Qwen3-Embedding-0.6B-Q8_0.gguf}"
parar chat "${BEEBIT_CHAT_MODELO:-Qwen3-1.7B-Q4_K_M.gguf}"
