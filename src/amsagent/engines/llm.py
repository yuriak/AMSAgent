"""Bounded task orchestration with optional assessment, retrieval and final synthesis."""

import asyncio
import json
from dataclasses import asdict, dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from ..knowledge.formatting import format_knowledge
from ..preparation import PreparedRun, canonical_json, digest_bytes
from ..reports import ClinicalReviewReport
from ..tasks import Task, TaskPackage, load_instructions
from .answer_formatting import nest_answer_headings
from .base import (
    BackendOutputError,
    BackendRequestError,
    BackendUnavailable,
    EngineIdentity,
    EngineOutput,
    Usage,
)
from .knowledge_policy import KnowledgePolicy
from .relevance import RelevanceRequest, relevance_instructions, retrieve_filtered


@dataclass(frozen=True)
class TaskRequest:
    task: Task
    context_markdown: str
    instructions: str
    preliminary_assessment: str | None = None
    retrieved_knowledge: str | None = None


@dataclass(frozen=True)
class PreliminaryRequest:
    task: Task
    context_markdown: str
    instructions: str


class PreliminaryAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    preliminary_assessment: str = Field(min_length=1)
    need_retrieval: bool
    queries: list[str]


@dataclass(frozen=True)
class TaskResponse:
    markdown: str
    usage: Usage = field(default_factory=Usage)
    telemetry: dict = field(default_factory=dict)


class TaskBackend(Protocol):
    """Each complete call is independent; implementations must not retain chat history."""

    @property
    def identity(self) -> str: ...
    async def complete(
        self, request: TaskRequest | PreliminaryRequest | RelevanceRequest
    ) -> TaskResponse: ...


class LLMReasoningEngine:
    def __init__(
        self,
        backend: TaskBackend,
        *,
        concurrency: int = 4,
        task_attempts: int = 1,
        knowledge=None,
        knowledge_policy: KnowledgePolicy | None = None,
    ):
        if concurrency < 1 or task_attempts < 1:
            raise ValueError("Concurrency and task_attempts must be positive")
        self.backend = backend
        self.concurrency = concurrency
        self.task_attempts = task_attempts
        self.knowledge = knowledge
        # Without a selected collection, the ordinary patient-only configuration
        # remains one final call. An explicit adaptive policy is still honored.
        self.knowledge_policy = knowledge_policy or (
            KnowledgePolicy()
            if knowledge is not None
            else KnowledgePolicy(default="never", overrides=())
        )
        self.instructions = load_instructions("llm")
        self.preliminary_instructions = (
            files("amsagent").joinpath("resources/llm/preliminary.md").read_text()
        )

    @property
    def identity(self):
        return EngineIdentity(
            "llm",
            self.backend.identity,
            (
                ("engine_version", "5"),
                ("relevance_instructions_sha256", digest_bytes(relevance_instructions().encode())),
                ("relevance_policy", "candidates6-attempts2"),
                ("concurrency", str(self.concurrency)),
                ("task_attempts", str(self.task_attempts)),
                ("instructions_sha256", digest_bytes(self.instructions.encode())),
                (
                    "preliminary_instructions_sha256",
                    digest_bytes(self.preliminary_instructions.encode()),
                ),
                (
                    "knowledge_identity",
                    self.knowledge.identity if self.knowledge is not None else "none",
                ),
                ("knowledge_policy", canonical_json(asdict(self.knowledge_policy))),
            ),
        )

    async def execute(self, prepared: PreparedRun, tasks: TaskPackage, attempt_dir: Path):
        context = prepared.context.read(prepared.root)
        if self.knowledge is not None:
            self.knowledge.snapshot.verify()
        semaphore = asyncio.Semaphore(self.concurrency)
        traces = attempt_dir / "task_traces"
        traces.mkdir(parents=True, exist_ok=True)

        async def complete(task):
            trace = {
                "task_id": task.id,
                "policy": self.knowledge_policy.for_task(task.id),
                "preliminary_attempts": [],
                "retrieval": {
                    "status": "not_requested",
                    "requested": False,
                    "filter": {"status": "not_requested", "attempts": []},
                },
                "final_attempts": 0,
            }
            usages = []
            calls = 0
            assessment = None
            knowledge_text = None
            async with semaphore:
                try:
                    if trace["policy"] == "adaptive":
                        request = PreliminaryRequest(task, context, self.preliminary_instructions)
                        for number in range(self.knowledge_policy.preliminary_retries + 1):
                            calls += 1
                            try:
                                response = await self.backend.complete(request)
                                usages.append(response.usage)
                                trace.setdefault("model_calls", []).append(response.telemetry)
                            except BackendOutputError as exc:
                                trace.setdefault("model_calls", []).append(exc.telemetry)
                                usages.append(Usage(**exc.telemetry["usage"]))
                                trace["preliminary_attempts"].append(
                                    {"status": "incomplete_output", "error_code": str(exc)}
                                )
                                continue
                            except BackendRequestError:
                                trace["preliminary_attempts"].append({"status": "request_failure"})
                                raise
                            except Exception as exc:  # noqa: BLE001 -- preliminary backend failure falls back
                                trace["preliminary_attempts"].append(
                                    {"status": "backend_failure", "error_type": type(exc).__name__}
                                )
                                usages.append(Usage())
                                continue
                            try:
                                parsed = PreliminaryAssessment.model_validate_json(
                                    response.markdown
                                )
                                if not parsed.preliminary_assessment.strip():
                                    raise ValueError("Empty assessment")
                            except ValueError:
                                trace["preliminary_attempts"].append({"status": "invalid_output"})
                                continue
                            trace["preliminary_attempts"].append({"status": "valid"})
                            assessment = parsed.preliminary_assessment
                            trace["preliminary_assessment"] = assessment
                            trace["retrieval"]["requested"] = parsed.need_retrieval
                            if parsed.need_retrieval:
                                queries = [q.strip() for q in parsed.queries if q.strip()][
                                    : self.knowledge_policy.max_queries
                                ]
                                trace["retrieval"]["queries"] = queries
                                if not queries:
                                    trace["retrieval"]["status"] = "no_queries"
                                    trace["retrieval"]["filter"]["status"] = "no_queries"
                                elif self.knowledge is None:
                                    trace["retrieval"]["status"] = "no_collection"
                                else:
                                    try:
                                        hits, records = await retrieve_filtered(
                                            self.backend,
                                            self.knowledge,
                                            task.question,
                                            queries,
                                            self.knowledge_policy,
                                            trace["retrieval"],
                                            usages,
                                            trace.setdefault("model_calls", []),
                                        )
                                        knowledge_text = format_knowledge(hits) or None
                                        trace["retrieval"].update(
                                            status="hits" if hits else "zero_hits",
                                            per_query=records,
                                            results=[asdict(hit) for hit in hits],
                                        )
                                    except BackendRequestError:
                                        raise
                                    except Exception as exc:  # noqa: BLE001 -- retrieval is optional evidence
                                        trace["retrieval"].update(
                                            status="failure",
                                            error_type=getattr(
                                                exc, "error_type", type(exc).__name__
                                            ),
                                            per_query=getattr(exc, "records", []),
                                        )
                            break
                        else:
                            trace["retrieval"]["status"] = "preliminary_failed"
                    # A fresh request: no chat transcript or other task answers.
                    request = TaskRequest(
                        task, context, self.instructions, assessment, knowledge_text
                    )
                    for attempt in range(1, self.task_attempts + 1):
                        calls += 1
                        trace["final_attempts"] = attempt
                        try:
                            response = await self.backend.complete(request)
                            usages.append(response.usage)
                            trace.setdefault("model_calls", []).append(response.telemetry)
                            trace["final_answer"] = response.markdown
                            trace["answer_heading_adjusted"] = (
                                nest_answer_headings(response.markdown) != response.markdown
                            )
                            retries = max(0, len(trace["preliminary_attempts"]) - 1) + attempt - 1
                            filter_calls = len(trace["retrieval"]["filter"]["attempts"])
                            return (
                                response,
                                calls + filter_calls,
                                retries + max(0, filter_calls - 1),
                                usages,
                            )
                        except BackendUnavailable as exc:
                            if isinstance(exc, BackendOutputError):
                                trace.setdefault("model_calls", []).append(exc.telemetry)
                                usages.append(Usage(**exc.telemetry["usage"]))
                            else:
                                usages.append(Usage())
                            if attempt == self.task_attempts:
                                raise
                    raise AssertionError("Unreachable")
                finally:
                    (traces / f"{task.id}.json").write_text(
                        json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )

        pending = [asyncio.create_task(complete(task)) for task in tasks.tasks]
        try:
            results = await asyncio.gather(*pending)
        except BaseException:
            for job in pending:
                job.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            raise
        if self.knowledge is not None:
            self.knowledge.snapshot.verify()
        sections = [
            f"## {task.id}. {task.question}\n\n{nest_answer_headings(result[0].markdown)}"
            for task, result in zip(tasks.tasks, results, strict=True)
        ]
        report = ClinicalReviewReport("# Clinical Review Report\n\n" + "\n\n".join(sections) + "\n")

        def total(name):
            values = [getattr(usage, name) for result in results for usage in result[3]]
            return sum(values) if all(v is not None for v in values) else None

        return EngineOutput(
            report,
            backend_calls=sum(r[1] for r in results),
            internal_retries=sum(r[2] for r in results),
            usage=Usage(total("input_tokens"), total("output_tokens")),
            activity=tuple(f"completed:{task.id}" for task in tasks.tasks),
        )
