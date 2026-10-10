"""Identity-only adapters: never import or instantiate model execution clients."""

from importlib.resources import files

from .agent_contract import AgentRuntimeConfig, agent_identity


class TaskIdentity:
    def __init__(self, profile):
        if profile.structured_output_mode == "auto":
            raise ValueError("Inspection requires a frozen structured output mode")
        self.profile = profile

    @property
    def identity(self):
        return "litellm-task/2:" + self.profile.identity


class AgentIdentity:
    def __init__(self, profile, transport=None, *, config=None):
        self.profile = profile
        self.config = config or AgentRuntimeConfig()
        self.instructions = files("amsagent").joinpath("resources/agentic/runtime.md").read_text()

    @property
    def identity(self):
        return agent_identity(self.profile, self.config, self.instructions)
