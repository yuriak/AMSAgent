"""Minimal in-process Run/Attempt execution, not a persistent job service."""

import asyncio
import fcntl
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .engines.base import (
    BackendOutputError,
    BackendRequestError,
    BackendUnavailable,
    EngineIdentity,
    EngineOutput,
    ReasoningEngine,
    Usage,
)
from .preparation import InputIntegrityError, PreparedRun, canonical_json, digest_bytes
from .reports import ClinicalReviewReport, ReportValidation, validate_report
from .tasks import TaskPackage


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_json(path: Path, payload: object) -> None:
    with path.open("x", encoding="utf-8") as handle:
        handle.write(canonical_json(payload) + "\n")


@dataclass(frozen=True)
class AnalysisRun:
    id: str
    prepared_id: str
    engine: EngineIdentity
    task_package_id: str
    task_package_version: str
    task_package_digest: str
    created_at: str


@dataclass(frozen=True)
class ExecutionAttempt:
    run_id: str
    number: int
    status: str
    started_at: str
    finished_at: str
    elapsed_seconds: float
    retryable: bool
    failure_code: str | None
    output: EngineOutput | None
    validation: ReportValidation | None


@dataclass
class _RunState:
    run: AnalysisRun
    attempts: list[ExecutionAttempt] = field(default_factory=list)
    active: bool = False


class RunExecutor:
    """Reserve unique run directories and execute attempts within this process.

    Completed results are never overwritten. Retry requires the same registered
    Run and an explicitly retryable failure. Existing artifacts can be explicitly loaded.
    """

    def __init__(self, output_root: Path):
        self.output_root = output_root.resolve()
        self._states: dict[str, _RunState] = {}

    def create_run(
        self,
        prepared: PreparedRun,
        engine: ReasoningEngine,
        tasks: TaskPackage,
        *,
        run_id: str | None = None,
    ) -> AnalysisRun:
        prepared.verify()
        if self.output_root.is_relative_to(prepared.root.resolve()):
            raise ValueError("Run output must be outside the fixed PreparedRun")
        run_id = run_id or uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", run_id):
            raise ValueError("Run ID must be a safe directory name")
        run = AnalysisRun(
            run_id, prepared.id, engine.identity, tasks.id, tasks.version, tasks.digest, _now()
        )
        root = self.output_root / run_id
        root.mkdir(parents=True, exist_ok=False)
        _write_json(root / "run.json", asdict(run))
        (root / "run.sha256").write_text(digest_bytes((root / "run.json").read_bytes()))
        self._states[run_id] = _RunState(run)
        return run

    def attempts(self, run: AnalysisRun) -> tuple[ExecutionAttempt, ...]:
        return tuple(self._state(run).attempts)

    def _state(self, run: AnalysisRun) -> _RunState:
        state = self._states.get(run.id)
        if state is None or state.run != run:
            raise ValueError("Run is not registered with this executor")
        return state

    def load_run(self, run_id: str, prepared: PreparedRun, engine, tasks) -> AnalysisRun:
        """Register a verified existing run; incomplete attempts are never made retryable."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", run_id):
            raise ValueError("Invalid Run ID")
        root = self.output_root / run_id
        prepared.verify()
        payload = json.loads((root / "run.json").read_text())
        seal = root / "run.sha256"
        if seal.exists() and seal.read_text() != digest_bytes((root / "run.json").read_bytes()):
            raise InputIntegrityError("Run metadata changed")
        identity = payload.pop("engine")
        identity["configuration"] = tuple(tuple(p) for p in identity["configuration"])
        run = AnalysisRun(engine=EngineIdentity(**identity), **payload)
        if (
            run.id != run_id
            or run.prepared_id != prepared.id
            or run.engine != engine.identity
            or run.task_package_id != tasks.id
            or run.task_package_version != tasks.version
            or run.task_package_digest != tasks.digest
        ):
            raise InputIntegrityError("Run identities do not match")
        attempts = []
        for number, directory in enumerate(sorted((root / "attempts").glob("*")), 1):
            if directory.name != f"{number:04d}":
                raise InputIntegrityError("Noncontiguous attempt history")
            if attempts and not attempts[-1].retryable:
                raise InputIntegrityError("Attempt after terminal result")
            metadata = directory / "attempt.json"
            if not metadata.is_file():
                raise InputIntegrityError("Unfinished attempt; cannot resume")
            m = json.loads(metadata.read_text())
            seal = directory / "attempt.sha256"
            if seal.exists() and seal.read_text() != digest_bytes(metadata.read_bytes()):
                raise InputIntegrityError("Attempt metadata changed")
            if (
                m["run_id"] != run.id
                or m["prepared_id"] != run.prepared_id
                or m["attempt"] != number
                or m["engine"] != json.loads(canonical_json(asdict(run.engine)))
                or m["task_package_digest"] != tasks.digest
                or m["status"] not in {"completed", "failed"}
                or type(m["retryable"]) is not bool
            ):
                raise InputIntegrityError("Inconsistent attempt")
            output = validation = None
            if m["report_sha256"] is not None:
                report = ClinicalReviewReport((directory / "candidate.md").read_text())
                if digest_bytes(report.markdown.encode()) != m["report_sha256"]:
                    raise InputIntegrityError("Candidate report changed")
                validation = validate_report(report, tasks)
                expected = {
                    "valid": validation.valid,
                    "covered_tasks": list(validation.covered_tasks),
                    "issues": [asdict(i) for i in validation.issues],
                }
                if m["validation"] != expected:
                    raise InputIntegrityError("Report validation changed")
                output = EngineOutput(
                    report,
                    m["backend_calls"],
                    m["internal_retries"],
                    Usage(**m["usage"]),
                    tuple(m["activity"]),
                )
            if m["status"] == "completed":
                if (
                    m["retryable"]
                    or m["failure_code"]
                    or not validation
                    or not validation.valid
                    or json.loads((root / "result.json").read_text()) != m
                    or (root / "report.md").read_bytes()
                    != (directory / "candidate.md").read_bytes()
                ):
                    raise InputIntegrityError("Inconsistent completed result")
            elif not m["failure_code"]:
                raise InputIntegrityError("Failure has no cause")
            attempts.append(
                ExecutionAttempt(
                    run.id,
                    number,
                    m["status"],
                    m["started_at"],
                    m["finished_at"],
                    m["elapsed_seconds"],
                    m["retryable"],
                    m["failure_code"],
                    output,
                    validation,
                )
            )
        if ((root / "result.json").exists() or (root / "report.md").exists()) and (
            not attempts or attempts[-1].status != "completed"
        ):
            raise InputIntegrityError("Uncommitted terminal artifacts")
        self._states[run.id] = _RunState(run, attempts)
        return run

    async def execute(self, run, prepared, engine, tasks):
        # Kernel lock also protects callers outside the application scheduler.
        with (self.output_root / run.id / "execution.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("An attempt for this Run is already active") from exc
            try:
                state = self._state(run)
                if len(list((self.output_root / run.id / "attempts").glob("*"))) != len(
                    state.attempts
                ):
                    raise ValueError("Run history changed; reload before execution")
                return await self._execute(run, prepared, engine, tasks)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    async def _execute(
        self,
        run: AnalysisRun,
        prepared: PreparedRun,
        engine: ReasoningEngine,
        tasks: TaskPackage,
    ) -> ExecutionAttempt:
        state = self._state(run)
        if state.active:
            raise ValueError("An attempt for this Run is already active")
        if state.attempts and not state.attempts[-1].retryable:
            raise ValueError("Run is completed or terminally failed; create a new Analysis Run")
        if (
            run.prepared_id != prepared.id
            or run.engine != engine.identity
            or run.task_package_digest != tasks.digest
        ):
            raise ValueError("Run input, engine or task configuration changed; create a new Run")
        number = len(state.attempts) + 1
        attempt_dir = self.output_root / run.id / "attempts" / f"{number:04d}"
        attempt_dir.mkdir(parents=True, exist_ok=False)
        state.active = True
        started_at, start = _now(), time.monotonic()
        output = None
        validation = None
        failure_code = None
        retryable = False
        cancelled = False
        try:
            try:
                prepared.verify()
                try:
                    output = await engine.execute(prepared, tasks, attempt_dir)
                finally:
                    prepared.verify()
                if run.engine != engine.identity:
                    raise ValueError("Engine configuration mutated during execution")
                with (attempt_dir / "candidate.md").open("x", encoding="utf-8") as handle:
                    handle.write(output.report.markdown)
                validation = validate_report(output.report, tasks)
                if not validation.valid:
                    failure_code = "invalid_report"
                else:
                    with (self.output_root / run.id / "report.md").open("x", encoding="utf-8") as f:
                        f.write(output.report.markdown)
            except asyncio.CancelledError:
                failure_code, retryable, cancelled = "cancelled", True, True
            except BackendRequestError as exc:
                code = str(exc)
                failure_code = "backend_request:" + (
                    code if re.fullmatch(r"[a-z_]{1,64}", code) else "invalid_request"
                )
            except BackendOutputError as exc:
                code = str(exc)
                failure_code = "backend_output:" + (
                    code if re.fullmatch(r"[a-z_]{1,64}", code) else "incomplete"
                )
                retryable = True
            except BackendUnavailable:
                failure_code, retryable = "backend_unavailable", True
            except InputIntegrityError:
                failure_code = "input_integrity"
            except Exception as exc:  # noqa: BLE001 -- execution boundary records backend failures
                # Keep backend exception payloads (potentially credentials/URLs) out of metadata.
                failure_code = f"execution_error:{type(exc).__name__}"

            attempt = ExecutionAttempt(
                run.id,
                number,
                "failed" if failure_code else "completed",
                started_at,
                _now(),
                time.monotonic() - start,
                retryable,
                failure_code,
                output,
                validation,
            )
            metadata = {
                "run_id": run.id,
                "prepared_id": prepared.id,
                "attempt": number,
                "status": attempt.status,
                "started_at": attempt.started_at,
                "finished_at": attempt.finished_at,
                "elapsed_seconds": attempt.elapsed_seconds,
                "retryable": retryable,
                "failure_code": failure_code,
                "engine": asdict(run.engine),
                "task_package_digest": tasks.digest,
                "report_sha256": digest_bytes(output.report.markdown.encode()) if output else None,
                "backend_calls": output.backend_calls if output else None,
                "internal_retries": output.internal_retries if output else None,
                "usage": asdict(output.usage) if output else None,
                "activity": output.activity if output else (),
                "validation": {
                    "valid": validation.valid,
                    "covered_tasks": validation.covered_tasks,
                    "issues": [asdict(issue) for issue in validation.issues],
                }
                if validation
                else None,
            }
            _write_json(attempt_dir / "attempt.json", metadata)
            (attempt_dir / "attempt.sha256").write_text(
                digest_bytes((attempt_dir / "attempt.json").read_bytes())
            )
            state.attempts.append(attempt)
            if not failure_code:
                _write_json(self.output_root / run.id / "result.json", metadata)
            if cancelled:
                raise asyncio.CancelledError
            return attempt
        finally:
            state.active = False
