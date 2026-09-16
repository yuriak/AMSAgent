import asyncio
import json
from dataclasses import replace

import pytest

from amsagent.engines.agentic import AgenticReasoningEngine
from amsagent.engines.base import BackendUnavailable
from amsagent.engines.llm import LLMReasoningEngine, TaskResponse
from amsagent.execution import RunExecutor
from amsagent.preparation import file_inventory
from amsagent.testing.backends import DeterministicAgentRunner, DeterministicTaskBackend


async def test_same_prepared_run_both_engines_shared_validation(prepared, tasks, tmp_path):
    before = file_inventory(prepared.root)
    executor = RunExecutor(tmp_path / "runs")
    engines = [
        LLMReasoningEngine(DeterministicTaskBackend()),
        AgenticReasoningEngine(DeterministicAgentRunner()),
    ]
    reports = []
    for engine in engines:
        run = executor.create_run(prepared, engine, tasks)
        result = await executor.execute(run, prepared, engine, tasks)
        assert result.status == "completed"
        assert result.validation.valid
        assert len(result.validation.covered_tasks) == 24
        assert run.prepared_id == prepared.id
        assert result.output.usage.input_tokens is None
        assert result.output.usage.output_tokens is None
        metadata = json.loads((tmp_path / "runs" / run.id / "result.json").read_text())
        assert metadata["prepared_id"] == prepared.id
        assert metadata["validation"]["valid"]
        reports.append(result.output.report.markdown)
    assert reports[0] != reports[1]
    assert before == file_inventory(prepared.root)


async def test_task_requests_share_context_but_not_generated_answers(prepared, tasks, tmp_path):
    class RecordingBackend:
        identity = "recording/1"

        def __init__(self):
            self.requests = []
            self.active = self.peak = 0

        async def complete(self, request):
            self.requests.append(request)
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0.002)
            self.active -= 1
            return TaskResponse(f"GENERATED_SENTINEL_{request.task.id}")

    backend = RecordingBackend()
    engine = LLMReasoningEngine(backend, concurrency=3)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed"
    assert 1 < backend.peak <= 3
    assert len(backend.requests) == 24
    assert len({r.context_markdown for r in backend.requests}) == 1
    assert all("GENERATED_SENTINEL" not in str(r) for r in backend.requests)
    assert tuple(s.task_id for s in result.validation.sections) == tuple(t.id for t in tasks.tasks)


async def test_task_retry_is_not_a_new_execution_attempt(prepared, tasks, tmp_path):
    class OncePerTask(DeterministicTaskBackend):
        identity = "once-per-task/1"

        def __init__(self):
            self.seen = set()

        async def complete(self, request):
            if request.task.id not in self.seen:
                self.seen.add(request.task.id)
                raise BackendUnavailable("temporary")
            return await super().complete(request)

    engine = LLMReasoningEngine(OncePerTask(), task_attempts=2)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed"
    assert result.output.backend_calls == 48
    assert result.output.internal_retries == 24
    assert len(executor.attempts(run)) == 1


async def test_agent_retry_gets_fresh_scratch_and_same_run(prepared, tasks, tmp_path):
    class RetryAgent(DeterministicAgentRunner):
        identity = "retry-agent/1"

        def __init__(self):
            self.calls = 0
            self.workspaces = []

        async def run(self, request):
            self.calls += 1
            self.workspaces.append(request.workspace)
            assert not list((request.workspace / "scratch").iterdir())
            if self.calls == 1:
                (request.workspace / "scratch/failed.txt").write_text("failed attempt")
                raise BackendUnavailable("retry fixture")
            return await super().run(request)

    runner = RetryAgent()
    engine = AgenticReasoningEngine(runner)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    failed = await executor.execute(run, prepared, engine, tasks)
    assert failed.status == "failed" and failed.retryable
    assert failed.failure_code == "backend_unavailable"
    assert not (tmp_path / "runs" / run.id / "report.md").exists()
    completed = await executor.execute(run, prepared, engine, tasks)
    assert completed.status == "completed" and not completed.retryable
    assert completed.run_id == failed.run_id == run.id
    assert completed.number == 2
    assert runner.workspaces[0] != runner.workspaces[1]
    assert (runner.workspaces[1] / "scratch/inspection.json").is_file()
    prepared.verify()


async def test_completed_run_cannot_be_reexecuted_or_overwritten(prepared, tasks, tmp_path):
    engine = LLMReasoningEngine(DeterministicTaskBackend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks, run_id="first")
    await executor.execute(run, prepared, engine, tasks)
    original = file_inventory(tmp_path / "runs/first")
    with pytest.raises(ValueError, match="completed"):
        await executor.execute(run, prepared, engine, tasks)
    with pytest.raises(FileExistsError):
        executor.create_run(prepared, engine, tasks, run_id="first")
    other_executor = RunExecutor(tmp_path / "runs")
    with pytest.raises(FileExistsError):
        other_executor.create_run(prepared, engine, tasks, run_id="first")
    second = executor.create_run(prepared, engine, tasks)
    assert second.id != run.id
    assert (await executor.execute(second, prepared, engine, tasks)).status == "completed"
    assert file_inventory(tmp_path / "runs/first") == original


async def test_invalid_report_keeps_candidate_but_no_final(prepared, tasks, tmp_path):
    class EmptyBackend(DeterministicTaskBackend):
        async def complete(self, request):
            return TaskResponse("" if request.task.id == "E3" else "Synthetic answer")

    engine = LLMReasoningEngine(EmptyBackend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "failed" and not result.retryable
    assert result.failure_code == "invalid_report"
    assert not result.validation.valid
    root = tmp_path / "runs" / run.id
    assert (root / "attempts/0001/candidate.md").is_file()
    assert not (root / "report.md").exists()
    assert not (root / "result.json").exists()
    with pytest.raises(ValueError, match="terminally failed"):
        await executor.execute(run, prepared, engine, tasks)


@pytest.mark.parametrize("target", ["data/case.json", "TASKS.md", "unexpected.txt"])
async def test_agent_input_mutation_or_wrong_output_location_fails(
    prepared, tasks, tmp_path, target
):
    class MutatingRunner(DeterministicAgentRunner):
        async def run(self, request):
            response = await super().run(request)
            (request.workspace / target).write_text("changed")
            return response

    engine = AgenticReasoningEngine(MutatingRunner())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.failure_code == "input_integrity"
    assert not result.retryable
    prepared.verify()


async def test_prepared_tamper_prevents_backend_execution(prepared, tasks, tmp_path):
    class NeverCalled(DeterministicTaskBackend):
        async def complete(self, request):
            raise AssertionError("Backend must not see changed input")

    engine = LLMReasoningEngine(NeverCalled())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    (prepared.root / "context.md").write_text("tampered")
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.failure_code == "input_integrity"


async def test_changed_engine_or_tasks_require_a_new_run(prepared, tasks, tmp_path):
    engine = LLMReasoningEngine(DeterministicTaskBackend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    other = LLMReasoningEngine(DeterministicTaskBackend(), concurrency=2)
    with pytest.raises(ValueError, match="configuration changed"):
        await executor.execute(run, prepared, other, tasks)
    with pytest.raises(ValueError, match="configuration changed"):
        await executor.execute(run, prepared, engine, replace(tasks, version="different"))
    assert not executor.attempts(run)


def test_outputs_cannot_mutate_prepared_snapshot(prepared, tasks):
    executor = RunExecutor(prepared.root / "runs")
    with pytest.raises(ValueError, match="outside"):
        executor.create_run(prepared, LLMReasoningEngine(DeterministicTaskBackend()), tasks)
    prepared.verify()


async def test_concurrent_attempt_is_rejected(prepared, tasks, tmp_path):
    started, release = asyncio.Event(), asyncio.Event()

    class WaitingBackend(DeterministicTaskBackend):
        async def complete(self, request):
            started.set()
            await release.wait()
            return await super().complete(request)

    engine = LLMReasoningEngine(WaitingBackend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    first = asyncio.create_task(executor.execute(run, prepared, engine, tasks))
    await started.wait()
    try:
        with pytest.raises(ValueError, match="already active"):
            await executor.execute(run, prepared, engine, tasks)
    finally:
        release.set()
    assert (await first).status == "completed"


async def test_cancellation_records_attempt_and_stops_task_work(prepared, tasks, tmp_path):
    started = asyncio.Event()

    class WaitingBackend(DeterministicTaskBackend):
        active = 0

        async def complete(self, request):
            self.active += 1
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.active -= 1

    backend = WaitingBackend()
    engine = LLMReasoningEngine(backend)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    pending = asyncio.create_task(executor.execute(run, prepared, engine, tasks))
    await started.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert backend.active == 0
    assert executor.attempts(run)[0].failure_code == "cancelled"
    assert executor.attempts(run)[0].retryable


async def test_agent_runs_do_not_inherit_previous_run_outputs(prepared, tasks, tmp_path):
    class InspectFresh(DeterministicAgentRunner):
        async def run(self, request):
            assert not (request.workspace / "ANALYSIS.md").exists()
            assert not list((request.workspace / "scratch").iterdir())
            return await super().run(request)

    engine = AgenticReasoningEngine(InspectFresh())
    executor = RunExecutor(tmp_path / "runs")
    for _ in range(2):
        run = executor.create_run(prepared, engine, tasks)
        assert (await executor.execute(run, prepared, engine, tasks)).status == "completed"


async def test_fake_outputs_depend_on_patient_inputs(tmp_path, tasks):
    from datetime import datetime
    from importlib.resources import files

    from amsagent.adapters.synthetic import prepare_synthetic

    payload = json.loads(files("amsagent").joinpath("resources/examples/case.json").read_text())
    reports = {"llm": [], "agentic": []}
    for index in range(2):
        payload["cases"][0]["records"][0]["text"] = f"Synthetic identity variant {index}"
        source = tmp_path / f"source-{index}.json"
        source.write_text(json.dumps(payload))
        prepared = prepare_synthetic(
            source,
            case_id="synthetic-case-001",
            specimen_id="synthetic-blood-001",
            review_time=datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
            output=tmp_path / f"prepared-{index}",
        )
        executor = RunExecutor(tmp_path / f"runs-{index}")
        for engine in (
            LLMReasoningEngine(DeterministicTaskBackend()),
            AgenticReasoningEngine(DeterministicAgentRunner()),
        ):
            run = executor.create_run(prepared, engine, tasks)
            result = await executor.execute(run, prepared, engine, tasks)
            assert result.status == "completed"
            reports[engine.identity.name].append(result.output.report.markdown)
    assert all(outputs[0] != outputs[1] for outputs in reports.values())
