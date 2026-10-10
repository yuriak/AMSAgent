#!/usr/bin/env bash
set -euo pipefail
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source "$repo_dir/scripts/local_env.sh"
exec "${PYTHON:-python3}" -B "$repo_dir/scripts/install_local.py" "$@"
