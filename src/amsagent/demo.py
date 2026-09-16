"""Synthetic end-to-end example, usable from an installed wheel without this repository."""

from datetime import datetime
from importlib.resources import as_file, files
from pathlib import Path

from .adapters.synthetic import prepare_synthetic
from .engines.agentic import AgenticReasoningEngine
from .engines.llm import LLMReasoningEngine
from .execution import RunExecutor
from .tasks import load_task_package
from .testing.backends import DeterministicAgentRunner, DeterministicTaskBackend


async def run_demo(output: Path, engine: str = "both") -> dict:
    if engine not in {"llm", "agentic", "both"}:
        raise ValueError("Select llm, agentic or both")
    output.mkdir(parents=True, exist_ok=False)
    resource = files("amsagent").joinpath("resources/examples/case.json")
    with as_file(resource) as source:
        prepared = prepare_synthetic(
            source,
            case_id="synthetic-case-001",
            specimen_id="synthetic-blood-001",
            review_time=datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
            output=output / "prepared",
        )
    tasks = load_task_package()
    engines = {
        "llm": LLMReasoningEngine(DeterministicTaskBackend()),
        "agentic": AgenticReasoningEngine(DeterministicAgentRunner()),
    }
    executor = RunExecutor(output / "runs")
    results = []
    for name in engines if engine == "both" else (engine,):
        selected = engines[name]
        run = executor.create_run(prepared, selected, tasks, run_id=name)
        attempt = await executor.execute(run, prepared, selected, tasks)
        results.append(
            {
                "engine": name,
                "run_id": run.id,
                "status": attempt.status,
                "covered_tasks": len(attempt.validation.covered_tasks) if attempt.validation else 0,
                "failure_code": attempt.failure_code,
                "report": f"runs/{name}/report.md" if attempt.status == "completed" else None,
            }
        )
    prepared.verify()
    return {"synthetic": True, "prepared_id": prepared.id, "runs": results}
