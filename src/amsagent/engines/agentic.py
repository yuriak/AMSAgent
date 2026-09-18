"""Case-level agent runner boundary with per-attempt workspace materialization."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Protocol

from ..knowledge.agent_access import ClinicalKnowledgeSearch
from ..preparation import (
    InputIntegrityError,
    PreparedRun,
    artifact_path,
    digest_bytes,
    file_inventory,
)
from ..reports import ClinicalReviewReport
from ..tasks import TaskPackage, load_instructions
from .base import EngineIdentity, EngineOutput, Usage


@dataclass(frozen=True)
class AgentRequest:
    workspace: Path
    data_dictionary: str
    input_files: tuple[str, ...]
    tasks: TaskPackage
    search_clinical_knowledge: Callable[[str, int], str] | None = None
    runtime_dir: Path | None = None


@dataclass(frozen=True)
class AgentResponse:
    report_path: str = "ANALYSIS.md"
    backend_calls: int = 0
    usage: Usage = field(default_factory=Usage)
    activity: tuple[str, ...] = ()


class AgentRunner(Protocol):
    @property
    def identity(self) -> str: ...

    async def run(self, request: AgentRequest) -> AgentResponse: ...


class AgenticReasoningEngine:
    def __init__(self, runner: AgentRunner, *, knowledge=None):
        self.runner = runner
        self.knowledge = knowledge
        self.knowledge_instructions = (
            files("amsagent").joinpath("resources/agentic/knowledge.md").read_text()
        )
        self.instructions = load_instructions("agentic")

    @property
    def identity(self) -> EngineIdentity:
        return EngineIdentity(
            "agentic",
            self.runner.identity,
            (
                ("engine_version", "2"),
                (
                    "knowledge_identity",
                    self.knowledge.identity if self.knowledge is not None else "none",
                ),
                (
                    "knowledge_instructions_sha256",
                    digest_bytes(self.knowledge_instructions.encode()),
                ),
                ("instructions_sha256", digest_bytes(self.instructions.encode())),
            ),
        )

    async def execute(
        self,
        prepared: PreparedRun,
        tasks: TaskPackage,
        attempt_dir: Path,
    ) -> EngineOutput:
        if self.knowledge is not None:
            self.knowledge.snapshot.verify()
        source = artifact_path(prepared.root, prepared.workspace.path)
        workspace = attempt_dir / "workspace"
        source_hashes = file_inventory(source)
        reserved = {"TASKS.md", "INSTRUCTIONS.md", "scratch", "ANALYSIS.md", "knowledge"}
        if any((source / name).exists() for name in reserved):
            raise ValueError("Prepared workspace collides with execution-owned paths")
        shutil.copytree(source, workspace)
        if file_inventory(workspace) != source_hashes:
            raise InputIntegrityError("Workspace copy differs from prepared input")
        knowledge_files = ()
        search = None
        instructions = self.instructions
        if self.knowledge is not None:
            shutil.copytree(self.knowledge.snapshot.root / "documents", workspace / "knowledge")
            knowledge_files = tuple(
                "knowledge/" + name for name, _ in file_inventory(workspace / "knowledge")
            )
            for path in (workspace / "knowledge").rglob("*"):
                path.chmod(0o555 if path.is_dir() else 0o444)
            (workspace / "knowledge").chmod(0o555)
            search = ClinicalKnowledgeSearch(self.knowledge, attempt_dir / "knowledge_search.jsonl")
            instructions += "\n" + self.knowledge_instructions
        (workspace / "scratch").mkdir()
        (workspace / "TASKS.md").write_text(tasks.to_markdown(), encoding="utf-8")
        (workspace / "INSTRUCTIONS.md").write_text(instructions, encoding="utf-8")
        fixed = tuple((name, digest) for name, digest in file_inventory(workspace))
        try:
            response = await self.runner.run(
                AgentRequest(
                    workspace,
                    prepared.workspace.data_dictionary,
                    tuple(name for name, _ in source_hashes) + knowledge_files,
                    tasks,
                    search,
                    attempt_dir / "runtime",
                )
            )
        finally:
            # This is integrity detection for trusted runners, not a security sandbox.
            if self.knowledge is not None:
                self.knowledge.snapshot.verify()
            after = dict(file_inventory(workspace))
            if any(after.get(name) != digest for name, digest in fixed):
                raise InputIntegrityError("Agent changed a fixed workspace input")
            allowed = {name for name, _ in fixed}
            if any(
                name not in allowed and name != "ANALYSIS.md" and not name.startswith("scratch/")
                for name in after
            ):
                raise InputIntegrityError("Agent wrote outside scratch or report output")
        if response.report_path != "ANALYSIS.md":
            raise ValueError("Agent report must be written to ANALYSIS.md")
        report = artifact_path(workspace, response.report_path).read_text(encoding="utf-8")
        return EngineOutput(
            ClinicalReviewReport(report),
            response.backend_calls,
            usage=response.usage,
            activity=response.activity,
        )
