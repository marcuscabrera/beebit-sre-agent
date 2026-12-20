#!/usr/bin/env bash
# Sobe o BeeBit manualmente em loopback (o agente também sobe sozinho
# se o servidor não estiver no ar, e o encerra ao sair).
#
# Uso: scripts/subir-beebit.sh [modelo.gguf] [threads]
# Pré-requisito: binário em $BEEBIT_DIR/beebit (ver README, seção Motor).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BEEBIT_DIR="${BEEBIT_DIR:-$RAIZ/beebit}"
MODELO="${1:-Qwen3-1.7B-Q4_K_M.gguf}"
THREADS="${2:-4}"

if [[ ! -x "$BEEBIT_DIR/beebit" ]]; then
  echo "binário não encontrado em $BEEBIT_DIR/beebit" >&2
  echo "baixe/compile o BeeBit do upstream e coloque em beebit/ (ver README)" >&2
  exit 1
fi
if [[ ! -f "$BEEBIT_DIR/models/$MODELO" ]]; then
  echo "modelo não encontrado: $BEEBIT_DIR/models/$MODELO" >&2
  echo "rode scripts/baixar-modelos.sh" >&2
  exit 1
fi

# Bind padrão do BeeBit é 127.0.0.1. Não exponha fora de loopback sem
# --api-key e uma decisão explícita de segurança.
cd "$BEEBIT_DIR"
exec ./beebit serve "models/$MODELO" --port 11499 -t "$THREADS"
