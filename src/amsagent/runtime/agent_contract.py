"""Dependency-light Agent configuration and stable identity contract."""

from dataclasses import asdict, dataclass, field

from ..preparation import canonical_json, digest_bytes
from .sandbox import SandboxConfig

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }
    for name, description, properties, required in [
        (
            "run_python",
            "Execute Python source in the case workspace.",
            {"code": {"type": "string"}},
            ["code"],
        ),
        (
            "run_bash",
            "Execute a Bash command in the case workspace.",
            {"command": {"type": "string"}},
            ["command"],
        ),
        (
            "search_clinical_knowledge",
            "Find external clinical reference passages.",
            {"query": {"type": "string"}, "top_k": {"type": "integer", "minimum": 1, "maximum": 3}},
            ["query"],
        ),
        ("submit", "Submit the completed ANALYSIS.md report.", {}, []),
    ]
]


@dataclass(frozen=True)
class AgentRuntimeConfig:
    step_limit: int = 40
    tool_limit: int = 120
    wall_time_seconds: float = 7200
    max_consecutive_format_errors: int = 5
    context_soft_limit_tokens: int = 0
    context_finalization_steps: int = 2
    sandbox: SandboxConfig = field(default_factory=SandboxConfig)

    def __post_init__(self):
        if (
            min(
                self.step_limit,
                self.tool_limit,
                self.wall_time_seconds,
                self.max_consecutive_format_errors,
                self.context_finalization_steps,
            )
            <= 0
        ):
            raise ValueError("Agent runtime limits must be positive")
        if self.context_soft_limit_tokens < 0:
            raise ValueError("Context threshold must not be negative")


def agent_identity(profile, config, instructions):
    payload = {
        "profile": {
            key: value
            for key, value in profile.safe_config().items()
            if key != "structured_output_mode"
        },
        "runtime": asdict(config),
        "instructions": instructions,
        "tools": TOOLS,
        "mini_version": "2.4.6",
    }
    return "mini-swe/2:" + digest_bytes(canonical_json(payload).encode())
