"""Case-level LLM orchestration with bounded task concurrency and no answer propagation."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..preparation import PreparedRun, digest_bytes
from ..reports import ClinicalReviewReport
from ..tasks import Task, TaskPackage, load_instructions
from .base import BackendUnavailable, EngineIdentity, EngineOutput, Usage


@dataclass(frozen=True)
class TaskRequest:
    task: Task
    context_markdown: str
    instructions: str


@dataclass(frozen=True)
class TaskResponse:
    markdown: str
    usage: Usage = field(default_factory=Usage)


class TaskBackend(Protocol):
    @property
    def identity(self) -> str: ...

    async def complete(self, request: TaskRequest) -> TaskResponse: ...


class LLMReasoningEngine:
    def __init__(self, backend: TaskBackend, *, concurrency: int = 4, task_attempts: int = 1):
        if concurrency < 1 or task_attempts < 1:
            raise ValueError("Concurrency and task_attempts must be positive")
        self.backend = backend
        self.concurrency = concurrency
        self.task_attempts = task_attempts
        self.instructions = load_instructions("llm")

    @property
    def identity(self) -> EngineIdentity:
        return EngineIdentity(
            "llm",
            self.backend.identity,
            (
                ("engine_version", "1"),
                ("concurrency", str(self.concurrency)),
                ("task_attempts", str(self.task_attempts)),
                ("instructions_sha256", digest_bytes(self.instructions.encode())),
            ),
        )

    async def execute(
        self,
        prepared: PreparedRun,
        tasks: TaskPackage,
        attempt_dir: Path,
    ) -> EngineOutput:
        context = prepared.context.read(prepared.root)
        semaphore = asyncio.Semaphore(self.concurrency)

        async def complete(task: Task) -> tuple[TaskResponse, int]:
            request = TaskRequest(task, context, self.instructions)
            async with semaphore:
                for attempt in range(1, self.task_attempts + 1):
                    try:
                        return await self.backend.complete(request), attempt
                    except BackendUnavailable:
                        if attempt == self.task_attempts:
                            raise
            raise AssertionError("Unreachable task execution")

        pending = [asyncio.create_task(complete(task)) for task in tasks.tasks]
        try:
            results = await asyncio.gather(*pending)
        except BaseException:
            # Never leave task work running after its case-level attempt has ended.
            for job in pending:
                job.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            raise
        sections = [
            f"## {task.id}. {task.question}\n\n{response.markdown}"
            for task, (response, _) in zip(tasks.tasks, results, strict=True)
        ]
        report = ClinicalReviewReport("# Clinical Review Report\n\n" + "\n\n".join(sections) + "\n")

        def total(field: str) -> int | None:
            values = [getattr(response.usage, field) for response, _ in results]
            return sum(values) if all(value is not None for value in values) else None

        return EngineOutput(
            report,
            backend_calls=sum(attempts for _, attempts in results),
            internal_retries=sum(attempts - 1 for _, attempts in results),
            usage=Usage(total("input_tokens"), total("output_tokens")),
            activity=tuple(f"completed:{task.id}" for task in tasks.tasks),
        )
