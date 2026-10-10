"""Real API model adapters and restricted tool execution."""

from .agent_contract import AgentRuntimeConfig
from .profile import ModelProfile, ModelTransport

__all__ = [
    "AgentRuntimeConfig",
    "LiteLLMTaskBackend",
    "MiniSweAgentRunner",
    "ModelProfile",
    "ModelTransport",
]


def __getattr__(name):
    if name == "LiteLLMTaskBackend":
        from .litellm_backend import LiteLLMTaskBackend

        return LiteLLMTaskBackend
    if name == "MiniSweAgentRunner":
        from . import mini

        return getattr(mini, name)
    raise AttributeError(name)
