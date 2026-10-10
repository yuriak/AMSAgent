# Shared project-contained runtime locations. Source only from install/start scripts.
export UV_CACHE_DIR="$repo_dir/.cache/uv"
export UV_PYTHON_INSTALL_DIR="$repo_dir/.tools/python"
export UV_PYTHON_BIN_DIR="$repo_dir/.tools/bin"
export UV_PROJECT_ENVIRONMENT="$repo_dir/.venv"
export UV_PYTHON_PREFERENCE=only-managed
export XDG_CACHE_HOME="$repo_dir/.cache"
export HF_HOME="$repo_dir/.cache/huggingface"
export MSWEA_GLOBAL_CONFIG_DIR="$repo_dir/.cache/mini-swe-agent"
export MSWEA_SILENT_STARTUP=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
export PYTHONDONTWRITEBYTECODE=1
