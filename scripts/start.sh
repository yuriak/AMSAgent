#!/usr/bin/env bash
set -euo pipefail
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source "$repo_dir/scripts/local_env.sh"
deployment="$repo_dir/amsagent.toml"
port=8000
while [[ $# -gt 0 ]]; do
  case "$1" in
    --deployment) deployment="$2"; shift 2 ;;
    --port) port="$2"; shift 2 ;;
    *) echo "Usage: bash scripts/start.sh [--deployment FILE] [--port PORT]" >&2; exit 2 ;;
  esac
done
if [[ ! -x "$repo_dir/.venv/bin/python" ]]; then
  echo "Run bash scripts/install.sh first." >&2; exit 2
fi
"$repo_dir/.venv/bin/python" -m amsagent.runtime.readiness
echo "AMSAgent: http://127.0.0.1:$port — configure your own model endpoint in Settings."
exec "$repo_dir/.venv/bin/python" -m amsagent app --deployment "$deployment" serve --host 127.0.0.1 --port "$port"
