"""mini-SWE-agent runtime with narrow AMS tool and lifecycle hooks."""

import asyncio
import json
import math
import threading
import time
from dataclasses import asdict, dataclass, field
from importlib.resources import files

import litellm
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import FormatError, LimitsExceeded
from minisweagent.models.litellm_model import LitellmModel

from ..engines.agentic import AgentResponse
from ..engines.base import BackendOutputError, BackendRequestError, BackendUnavailable, Usage
from ..preparation import canonical_json, digest_bytes
from .litellm_backend import normalize_error
from .profile import ModelTransport
from .sandbox import BubblewrapEnvironment, SandboxConfig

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


def terminal(code):
    return LimitsExceeded(
        {"role": "exit", "content": code, "extra": {"exit_status": code, "submission": ""}}
    )


class NativeClinicalModel(LitellmModel):
    # One API transport attempt per upstream query. Whole-attempt retry is owned
    # by RunExecutor; no hidden ten-attempt upstream transport retry chain.
    abort_exceptions = (BackendRequestError, BackendUnavailable)

    def __init__(self, profile, transport, stop, deadline):
        self.profile, self.transport, self.stop, self.deadline = profile, transport, stop, deadline
        self.calls = []
        super().__init__(
            model_name=profile.model,
            model_kwargs=profile.generation_kwargs(),
            cost_tracking="ignore_errors",
            litellm_model_registry=None,
        )

    def _query(self, messages, **kwargs):
        if self.stop.is_set():
            raise BackendUnavailable("cancelled")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BackendRequestError("wall_time_limit")
        start = time.monotonic()
        record = {"status": "failed"}
        try:
            response = litellm.completion(
                model=self.profile.model,
                custom_llm_provider=self.profile.provider,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                timeout=min(self.profile.timeout, remaining),
                num_retries=0,
                drop_params=False,
                **self.profile.generation_kwargs(),
                **self.transport.kwargs(),
            )
            usage = getattr(response, "usage", None)
            record.update(
                status="returned",
                input_tokens=getattr(usage, "prompt_tokens", None),
                output_tokens=getattr(usage, "completion_tokens", None),
            )
            record["finish_reason"] = (
                response.choices[0].finish_reason if response.choices else None
            )
            if record["finish_reason"] == "length":
                record.update(status="failed", error_code="output_truncated")
                raise BackendOutputError("output_truncated", dict(record))
            return response
        except BackendOutputError:
            raise
        except Exception as exc:  # noqa: BLE001 -- normalize provider errors without payloads
            error = normalize_error(exc)
            record["error_code"] = str(error)
            raise error from None
        finally:
            record["elapsed_seconds"] = time.monotonic() - start
            self.calls.append(record)

    def _parse_actions(self, response):
        calls = response.choices[0].message.tool_calls or []
        actions = []

        def invalid():
            return FormatError(
                {
                    "role": "user",
                    "content": "Use the available tools with their specified arguments. Call submit alone after writing the report.",
                    "extra": {"interrupt_type": "FormatError"},
                }
            )

        if not calls:
            raise invalid()
        for call in calls:
            try:
                args = json.loads(call.function.arguments)
            except (TypeError, ValueError):
                raise invalid() from None
            name = call.function.name
            if not isinstance(args, dict):
                raise invalid()
            if name in {"run_python", "run_bash"}:
                key = "code" if name == "run_python" else "command"
                valid = set(args) == {key} and isinstance(args[key], str)
            elif name == "search_clinical_knowledge":
                valid = (
                    set(args) <= {"query", "top_k"}
                    and isinstance(args.get("query"), str)
                    and type(args.get("top_k", 3)) is int
                    and 1 <= args.get("top_k", 3) <= 3
                )
            else:
                valid = name == "submit" and not args
            if not valid:
                raise invalid()
            actions.append({"tool_name": name, "tool_call_id": call.id, **args})
        if any(a["tool_name"] == "submit" for a in actions) and len(actions) != 1:
            raise invalid()
        return actions

    def serialize(self):
        return {"info": {"model_profile": self.profile.safe_config(), "model_calls": self.calls}}


def safe_messages(messages):
    """Retain clinical conversation/reasoning, not arbitrary raw response transport fields."""
    retained = []
    allowed = {
        "role",
        "content",
        "tool_calls",
        "tool_call_id",
        "reasoning_content",
        "thinking_blocks",
    }
    for message in messages:
        entry = {k: v for k, v in message.items() if k in allowed}
        extra = message.get("extra", {})
        entry["extra"] = {
            k: v
            for k, v in extra.items()
            if k
            in {
                "actions",
                "cost",
                "timestamp",
                "exit_status",
                "submission",
                "interrupt_type",
                "returncode",
                "exception_info",
                "elapsed_seconds",
                "output_truncated",
                "output_bytes",
            }
        }
        response = extra.get("response")
        if isinstance(response, dict):
            # Failed action parsing can otherwise lose its billed model response.
            entry["extra"]["response"] = {
                "usage": {
                    key: value
                    for key, value in (response.get("usage") or {}).items()
                    if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                    and type(value) is int
                    and value >= 0
                },
                "choices": [
                    {
                        "finish_reason": c.get("finish_reason"),
                        "message": {k: v for k, v in c.get("message", {}).items() if k in allowed},
                    }
                    for c in response.get("choices", [])
                ],
            }
        retained.append(entry)
    return retained


class ClinicalAgent(DefaultAgent):
    """Hooks only: DefaultAgent.run/step and its recovery loop remain upstream."""

    def __init__(self, model, env, runtime, instructions):
        self.runtime = runtime
        self.tool_calls = 0
        self.context_warning_call = None
        super().__init__(
            model,
            env,
            system_template=instructions,
            instance_template="Read the workspace instructions and complete ANALYSIS.md.",
            step_limit=runtime.step_limit,
            cost_limit=0,
            wall_time_limit_seconds=math.ceil(runtime.wall_time_seconds),
            max_consecutive_format_errors=runtime.max_consecutive_format_errors,
            output_path=env.runtime / "trajectory.json",
        )

    def query(self):
        if self.env.stop.is_set():
            raise terminal("Cancelled")
        if time.monotonic() >= self.model.deadline:
            raise terminal("TimeExceeded")
        if (
            self.context_warning_call is not None
            and self.n_calls >= self.context_warning_call + self.runtime.context_finalization_steps
        ):
            raise terminal("ContextBudgetExceeded")
        try:
            return super().query()
        finally:
            # Count usage even when the model reply failed action parsing.
            tokens = self.model.calls[-1].get("input_tokens") if self.model.calls else None
            if (
                self.context_warning_call is None
                and self.runtime.context_soft_limit_tokens
                and tokens is not None
                and tokens >= self.runtime.context_soft_limit_tokens
            ):
                self.context_warning_call = self.n_calls

    def execute_actions(self, message):
        actions = message.get("extra", {}).get("actions", [])
        if self.tool_calls + len(actions) > self.runtime.tool_limit:
            raise terminal("CommandLimitExceeded")
        outputs = []
        for action in actions:
            if self.env.stop.is_set():
                raise terminal("Cancelled")
            if time.monotonic() >= self.model.deadline:
                raise terminal("TimeExceeded")
            self.tool_calls += 1
            output = self.env.execute(action)
            outputs.append(output)
            if output.get("returncode") != 0 or output.get("exception_info"):
                break
        observations = self.add_messages(
            *self.model.format_observation_messages(message, outputs, {})
        )
        if self.context_warning_call == self.n_calls:
            self.add_messages(
                {
                    "role": "user",
                    "content": "Complete and verify ANALYSIS.md, then submit as soon as possible.",
                }
            )
        return observations

    def handle_uncaught_exception(self, exc):
        return self.add_messages(
            {
                "role": "exit",
                "content": "Model or tool execution failed.",
                "extra": {"exit_status": type(exc).__name__, "submission": ""},
            }
        )

    def serialize(self, *extra_dicts):
        return {
            "info": {
                "runtime": asdict(self.runtime),
                "model_profile": self.model.profile.safe_config(),
                "model_calls": self.model.calls,
                "tool_calls": self.tool_calls,
                "format_errors": sum(
                    m.get("extra", {}).get("interrupt_type") == "FormatError" for m in self.messages
                ),
                "context_warning_call": self.context_warning_call,
                "exit_status": self.messages[-1].get("extra", {}).get("exit_status")
                if self.messages
                else None,
            },
            "messages": safe_messages(self.messages),
            "trajectory_format": "amsagent-mini/1",
        }


class MiniSweAgentRunner:
    def __init__(self, profile, transport=None, *, config=None):
        self.profile = profile
        self.transport = transport or ModelTransport()
        self.config = config or AgentRuntimeConfig()
        self.instructions = files("amsagent").joinpath("resources/agentic/runtime.md").read_text()

    @property
    def identity(self):
        config = {
            "profile": {
                key: value
                for key, value in self.profile.safe_config().items()
                if key != "structured_output_mode"
            },
            "runtime": asdict(self.config),
            "instructions": self.instructions,
            "tools": TOOLS,
            "mini_version": "2.4.6",
        }
        return "mini-swe/2:" + digest_bytes(canonical_json(config).encode())

    async def run(self, request):
        stop = threading.Event()
        env = BubblewrapEnvironment(request, config=self.config.sandbox, stop=stop)
        deadline = time.monotonic() + self.config.wall_time_seconds
        env.deadline = deadline
        model = NativeClinicalModel(self.profile, self.transport, stop, deadline)
        agent = ClinicalAgent(model, env, self.config, self.instructions)
        job = asyncio.create_task(asyncio.to_thread(agent.run))
        try:
            result = await asyncio.shield(job)
        except asyncio.CancelledError:
            env.cancel()
            # Wait for bounded in-flight API work before allowing attempt integrity checks.
            await asyncio.gather(job, return_exceptions=True)
            raise
        finally:
            env.cancel()
            agent.save(env.runtime / "trajectory.json")
        if result.get("exit_status") != "Submitted":
            code = result.get("exit_status", "agent_failure")
            raise BackendRequestError(
                {
                    "LimitsExceeded": "agent_step_limit",
                    "CommandLimitExceeded": "agent_tool_limit",
                    "TimeExceeded": "agent_time_limit",
                    "ContextBudgetExceeded": "agent_context_limit",
                    "RepeatedFormatError": "agent_format_limit",
                    "Cancelled": "agent_cancelled",
                }.get(code, "agent_failure")
            )

        def total(key):
            values = [r.get(key) for r in model.calls]
            return sum(values) if all(v is not None for v in values) else None

        return AgentResponse(
            backend_calls=len(model.calls),
            usage=Usage(total("input_tokens"), total("output_tokens")),
            activity=("submitted", f"tool_calls:{agent.tool_calls}"),
        )
