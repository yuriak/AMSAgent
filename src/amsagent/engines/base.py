"""Small shared engine contract; backend-specific execution remains in each engine."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..preparation import PreparedRun, canonical_json, digest_bytes
from ..reports import ClinicalReviewReport
from ..tasks import TaskPackage


class BackendUnavailable(RuntimeError):
    """Explicitly retryable backend/infrastructure failure."""


class BackendOutputError(BackendUnavailable):
    """Retryable incomplete model output with safe, private response telemetry."""

    def __init__(self, code, telemetry):
        super().__init__(code)
        self.telemetry = telemetry


class BackendRequestError(RuntimeError):
    """Non-retryable request/configuration failure with a safe error code."""


@dataclass(frozen=True)
class EngineIdentity:
    name: str
    backend: str
    configuration: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.name not in {"llm", "agentic"} or not self.backend:
            raise ValueError("Expected a named backend for LLM or Agentic Reasoning")
        if not isinstance(self.configuration, tuple) or not all(
            isinstance(pair, tuple)
            and len(pair) == 2
            and all(isinstance(value, str) for value in pair)
            for pair in self.configuration
        ):
            raise TypeError("Configuration identity must be immutable string pairs")
        if len(dict(self.configuration)) != len(self.configuration):
            raise ValueError("Configuration identity has duplicate keys")

    @property
    def digest(self) -> str:
        return digest_bytes(
            canonical_json(
                {
                    "name": self.name,
                    "backend": self.backend,
                    "config": dict(self.configuration),
                }
            ).encode()
        )


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class EngineOutput:
    report: ClinicalReviewReport
    backend_calls: int = 0
    internal_retries: int = 0
    usage: Usage = field(default_factory=Usage)
    activity: tuple[str, ...] = ()


class ReasoningEngine(Protocol):
    @property
    def identity(self) -> EngineIdentity: ...

    async def execute(
        self,
        prepared: PreparedRun,
        tasks: TaskPackage,
        attempt_dir: Path,
    ) -> EngineOutput: ...
