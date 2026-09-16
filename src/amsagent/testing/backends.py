"""Deterministic local backends used by public-safe contract tests."""

import json

from ..engines.agentic import AgentRequest, AgentResponse
from ..engines.llm import TaskRequest, TaskResponse


def _context_facts(markdown: str) -> str:
    facts = []
    for line in markdown.splitlines():
        text = line.strip()
        if text.startswith("- ["):
            facts.append(text.split("] ", 1)[-1])
    return " ".join(facts) or "No patient-specific record was available."


class DeterministicTaskBackend:
    identity = "deterministic-task/2"

    async def complete(self, request: TaskRequest) -> TaskResponse:
        fact = _context_facts(request.context_markdown)
        return TaskResponse(f"Available patient record: {fact}")


class DeterministicAgentRunner:
    identity = "deterministic-workspace-agent/2"

    async def run(self, request: AgentRequest) -> AgentResponse:
        workspace = request.workspace
        dictionary = (workspace / request.data_dictionary).read_text(encoding="utf-8")
        if not dictionary.strip():
            raise ValueError("Missing workspace documentation")
        if (workspace / "TASKS.md").read_text(encoding="utf-8") != request.tasks.to_markdown():
            raise ValueError("Exported tasks differ from the task resource")
        if not (workspace / "INSTRUCTIONS.md").read_text(encoding="utf-8").strip():
            raise ValueError("Agent instructions are empty")
        inspected = {name: (workspace / name).stat().st_size for name in request.input_files}
        (workspace / "scratch/inspection.json").write_text(
            json.dumps(inspected, sort_keys=True) + "\n", encoding="utf-8"
        )
        case_path = workspace / "data/case.json"
        case = json.loads(case_path.read_text(encoding="utf-8")) if case_path.exists() else {}
        first_record = next(iter(case.get("records", [])), {})
        fact = first_record.get("text") or "No patient-specific record was available."
        sections = [
            f"## {task.id}. {task.question}\n\nAvailable case record: {fact}"
            for task in request.tasks.tasks
        ]
        (workspace / "ANALYSIS.md").write_text(
            "# Clinical Review Report\n\n" + "\n\n".join(sections) + "\n",
            encoding="utf-8",
        )
        return AgentResponse(
            activity=(
                "read:data_dictionary",
                "read:tasks",
                "read:instructions",
                *(f"read:{name}" for name in inspected),
                "write:scratch/inspection.json",
                "write:ANALYSIS.md",
            )
        )
