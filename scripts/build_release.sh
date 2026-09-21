#!/usr/bin/env bash
# Build browser assets first; uv builds the wheel/sdist containing those assets.
set -euo pipefail
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
npm --prefix "$repo_dir/frontend" ci
npm --prefix "$repo_dir/frontend" run typecheck
npm --prefix "$repo_dir/frontend" run lint
npm --prefix "$repo_dir/frontend" run build
uv build "$repo_dir" "$@"
