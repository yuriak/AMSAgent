"""Real API model adapters and restricted tool execution."""

from .litellm_backend import LiteLLMTaskBackend
from .profile import ModelProfile, ModelTransport

__all__ = [
    "AgentRuntimeConfig",
    "LiteLLMTaskBackend",
    "MiniSweAgentRunner",
    "ModelProfile",
    "ModelTransport",
]


def __getattr__(name):
    if name in {"AgentRuntimeConfig", "MiniSweAgentRunner"}:
        from . import mini

        return getattr(mini, name)
    raise AttributeError(name)
