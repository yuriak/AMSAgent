"""Validate newly supplied operator defaults without loading models or changing identities."""

import json
import math
from dataclasses import asdict

from ..engines.knowledge_policy import KnowledgePolicy
from ..engines.llm import LLMReasoningEngine
from ..runtime.agent_contract import AgentRuntimeConfig
from ..runtime.sandbox import SandboxConfig


class OperatorConfigError(ValueError):
    """Safe operator guidance with no supplied values or credentials."""


def read_operator_file(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise OperatorConfigError(
            "Cannot read --config file; check its path and permissions"
        ) from None
    except (ValueError, UnicodeError):
        raise OperatorConfigError(
            "Invalid --config JSON; check syntax and UTF-8 encoding"
        ) from None


def _numbers(values, defaults, prefix):
    for key, value in values.items():
        expected = defaults[key]
        if isinstance(expected, int):
            if type(value) is not int:
                raise ValueError(f"{prefix}.{key} must be an integer")
        elif type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{prefix}.{key} must be a finite number")


def validate_engine_defaults(options):
    for engine, supplied in options.items():
        try:
            values = dict(supplied)
            if engine == "llm":
                policy = values.pop("knowledge_policy", None)
                if "knowledge_policy" in supplied:
                    if not isinstance(policy, dict):
                        raise ValueError("Knowledge policy must be an object")
                    policy = dict(policy)
                    if "overrides" in policy:
                        policy["overrides"] = tuple(tuple(pair) for pair in policy["overrides"])
                    numeric = {k: v for k, v in policy.items() if k not in {"default", "overrides"}}
                    _numbers(numeric, asdict(KnowledgePolicy()), "llm.knowledge_policy")
                    KnowledgePolicy(**policy)
                _numbers(values, {"concurrency": 4, "task_attempts": 1}, "llm")
                LLMReasoningEngine(None, **values)
            else:
                sandbox = values.pop("sandbox", {})
                if not isinstance(sandbox, dict):
                    raise ValueError("Sandbox options must be an object")
                sandbox_defaults = asdict(SandboxConfig())
                sandbox_defaults["timeout"] = float(sandbox_defaults["timeout"])
                _numbers(sandbox, sandbox_defaults, "agentic.sandbox")
                defaults = asdict(AgentRuntimeConfig())
                defaults["wall_time_seconds"] = float(defaults["wall_time_seconds"])
                _numbers(values, defaults, "agentic")
                AgentRuntimeConfig(**values, sandbox=SandboxConfig(**sandbox))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid {engine} defaults; check supported fields/types in docs/configuration.md"
            ) from exc
