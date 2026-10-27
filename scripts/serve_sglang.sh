#!/usr/bin/env bash
set -euo pipefail
if [[ ${1:-} == --help || $# == 0 ]]; then
  echo 'Usage: serve_sglang.sh MODEL [extra SGLang args...]'
  echo 'Environment: PYTHON=python HOST=127.0.0.1 PORT=8001 TP=1 DRY_RUN=0'
  exit 0
fi
model=$1
shift
args=("${PYTHON:-python}" -m sglang.launch_server --model-path "$model" --host "${HOST:-127.0.0.1}" --port "${PORT:-8001}" --tp-size "${TP:-1}" "$@")
if [[ ${DRY_RUN:-0} == 1 ]]; then printf '%q ' "${args[@]}"; printf '\n'; exit 0; fi
command -v "${PYTHON:-python}" >/dev/null && "${PYTHON:-python}" -c 'import importlib.util; assert importlib.util.find_spec("sglang.launch_server")' 2>/dev/null || { echo 'SGLang unavailable. Install it in your selected Python serving environment.' >&2; exit 127; }
exec "${args[@]}"
