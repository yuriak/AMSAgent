#!/usr/bin/env bash
set -euo pipefail
if [[ ${1:-} == --help || $# == 0 ]]; then
  echo 'Usage: serve_vllm.sh MODEL [extra vllm args...]'
  echo 'Environment: HOST=127.0.0.1 PORT=8001 TP=1 DRY_RUN=0'
  exit 0
fi
model=$1
shift
args=(vllm serve "$model" --host "${HOST:-127.0.0.1}" --port "${PORT:-8001}" --tensor-parallel-size "${TP:-1}" "$@")
if [[ ${DRY_RUN:-0} == 1 ]]; then printf '%q ' "${args[@]}"; printf '\n'; exit 0; fi
command -v vllm >/dev/null || { echo 'vllm executable unavailable. Install vLLM in your serving environment.' >&2; exit 127; }
exec "${args[@]}"
