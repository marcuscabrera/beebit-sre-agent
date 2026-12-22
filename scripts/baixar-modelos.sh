#!/usr/bin/env bash
# Baixa os modelos GGUF usados na PoC dos repositórios públicos originais,
# com verificação de SHA-256. Nenhum modelo é redistribuído neste repo;
# cada um mantém a licença do autor (ver docs/modelos-compativeis.md).
#
# Uso:
#   scripts/baixar-modelos.sh              # mínimo p/ rodar: chat + embedding
#   scripts/baixar-modelos.sh --escalado   # mínimo + 4B-2507 (escalonamento, Fase F)
#   scripts/baixar-modelos.sh --todos      # + 4B-2507, Embedding-4B, Coder-7B,
#                                          #   Llama-3.1-8B, MoE 30B-A3B (~35 GB no total)
#   BEEBIT_DIR=/caminho scripts/baixar-modelos.sh
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BEEBIT_DIR="${BEEBIT_DIR:-$RAIZ/beebit}"
MODELS_DIR="$BEEBIT_DIR/models"
mkdir -p "$MODELS_DIR"

# repo|arquivo|sha256
MINIMO=(
  "unsloth/Qwen3-1.7B-GGUF|Qwen3-1.7B-Q4_K_M.gguf|b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897"
  "Qwen/Qwen3-Embedding-0.6B-GGUF|Qwen3-Embedding-0.6B-Q8_0.gguf|06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439"
)
EXTRAS=(
  "unsloth/Qwen3-4B-Instruct-2507-GGUF|Qwen3-4B-Instruct-2507-Q4_K_M.gguf|3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
  "Qwen/Qwen3-Embedding-4B-GGUF|Qwen3-Embedding-4B-Q4_K_M.gguf|2b0cf8f17b4c723c27303015383c27ec4bf2d8314bb677d05e920dd70bb0f16b"
  "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF|Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf|1664fccab734674a50763490a8c6931b70e3f2f8ec10031b54806d30e5f956b6"
  "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF|Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf|7b064f5842bf9532c91456deda288a1b672397a54fa729aa665952863033557c"
  "unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF|Qwen3-30B-A3B-Instruct-2507-Q4_K_M.gguf|6c997b8af17debdfb01d890214400ccbab00db6acc0ba8da5de1cc906c4774d0"
)

LISTA=("${MINIMO[@]}")
if [[ "${1:-}" == "--todos" ]]; then
  LISTA+=("${EXTRAS[@]}")
elif [[ "${1:-}" == "--escalado" ]]; then
  LISTA+=("${EXTRAS[0]}")  # só o Qwen3-4B-Instruct-2507
fi

for item in "${LISTA[@]}"; do
  IFS='|' read -r repo arquivo sha <<<"$item"
  destino="$MODELS_DIR/$arquivo"
  if [[ -f "$destino" ]] && echo "$sha  $destino" | sha256sum -c - >/dev/null 2>&1; then
    echo "ok (já existe, SHA confere): $arquivo"
    continue
  fi
  echo "baixando $repo/$arquivo"
  curl -L --fail -C - -o "$destino" \
    "https://huggingface.co/$repo/resolve/main/$arquivo"
  echo "$sha  $destino" | sha256sum -c -
done

echo "modelos em $MODELS_DIR"
