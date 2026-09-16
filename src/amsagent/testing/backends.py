"""No model calls, clinical decisions or untrusted code execution occur here."""

import json

from ..engines.agentic import AgentRequest, AgentResponse
from ..engines.llm import TaskRequest, TaskResponse
from ..preparation import digest_bytes


class DeterministicTaskBackend:
    identity = "deterministic-task/1"

    async def complete(self, request: TaskRequest) -> TaskResponse:
        digest = digest_bytes(request.context_markdown.encode())
        return TaskResponse(
            f"Synthetic software-contract response for {request.task.id}. "
            f"Read {len(request.context_markdown)} context characters "
            f"(SHA-256 `{digest}`). Clinical assessment is not performed by this test backend."
        )


class DeterministicAgentRunner:
    identity = "deterministic-workspace-agent/1"

    async def run(self, request: AgentRequest) -> AgentResponse:
        workspace = request.workspace
        dictionary = (workspace / request.data_dictionary).read_text(encoding="utf-8")
        if not dictionary.strip():
            raise ValueError("Missing workspace documentation")
        if (workspace / "TASKS.md").read_text(encoding="utf-8") != request.tasks.to_markdown():
            raise ValueError("Exported tasks differ from the canonical package")
        if not (workspace / "INSTRUCTIONS.md").read_text(encoding="utf-8").strip():
            raise ValueError("Agent instructions are empty")
        inspected = {
            name: digest_bytes((workspace / name).read_bytes()) for name in request.input_files
        }
        serialized = json.dumps(inspected, sort_keys=True)
        (workspace / "scratch/inspection.json").write_text(serialized + "\n", encoding="utf-8")
        fingerprint = digest_bytes(serialized.encode())
        # A single case-level test runner writes the whole report independently of the LLM engine.
        sections = [
            f"## {task.id}. {task.question}\n\n"
            f"Synthetic workspace-contract response for {task.id}. "
            f"Inspected {len(inspected)} input files and the Data Dictionary "
            f"(snapshot SHA-256 `{fingerprint}`). "
            "Clinical assessment is not performed by this test runner."
            for task in request.tasks.tasks
        ]
        (workspace / "ANALYSIS.md").write_text(
            "# Clinical Review Report\n\n" + "\n\n".join(sections) + "\n",
            encoding="utf-8",
        )
        return AgentResponse(
            activity=(
                "read:data_dictionary",
                "read:canonical_tasks",
                "read:engine_instructions",
                *(f"read:{name}" for name in inspected),
                "write:scratch/inspection.json",
                "write:ANALYSIS.md",
            )
        )
